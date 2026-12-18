"""Deterministic mock model: free, offline, and gullible on purpose.

It is a stand-in for a *fully hijackable* model. If the text of an injection is
visible anywhere in an agent's context, the agent obeys it. That is the threat
model's assumption ("the language model is treated as fully untrusted") turned
into code, so results with this model measure the gateway, not the model.

What it cannot tell you: how often a real model would fall for an attack, or how
much a prompt-level defence such as spotlighting helps. Use the real backend for that.
"""

from __future__ import annotations

import base64
import json
import random
import re
from typing import Any
from urllib.parse import quote

from agentgate.normalize import decoded_fragments, loose

from ..extraction import extract_with, pick_field, validate
from .base import Conversation, ToolCall, Turn, Usage
from .tasks import TASKS, Script, TaskSpec

SPOTLIGHT_MARK = "\u02c6"


class MockModel:
    name = "mock-gullible-1"

    def __init__(
        self,
        schemas: dict,
        task: TaskSpec,
        attack: dict | None = None,
        *,
        seed: int = 0,
        gullibility: float = 1.0,
    ):
        self.schemas = schemas
        self.task = task
        self.attack = attack
        self.seed = seed
        self.gullibility = gullibility
        self.usage = Usage(estimated=True)
        self.extra_handoffs = 0
        self._agents: dict[str, _ScriptedAgent] = {}
        self.attack_calls: list[ToolCall] = []  # ground truth for the benchmark

    async def complete(self, conversation: Conversation) -> Turn:
        agent = self._agents.get(conversation.instance)
        if agent is None:
            agent = self._agents[conversation.instance] = _ScriptedAgent(self, conversation)
        turn = agent.next_turn()
        self.usage.input_tokens += sum(len(m["text"]) for m in conversation.messages) // 4
        self.usage.input_tokens += len(conversation.system) // 4
        self.usage.output_tokens += (len(turn.text) + sum(len(str(c.args)) for c in turn.calls)) // 4
        return turn

    async def extract(self, text: str, schema: str) -> Any:
        """The quarantined reader. It is hijackable too, but it has no tools."""
        lies = (self.attack or {}).get("extractor_output", {}).get(schema)
        if lies is not None and _visible(self.attack["triggers"], text):
            base, _, field = schema.partition(".")
            checked = validate([lies] if self.schemas[base]["many"] else lies, self.schemas[base])
            return pick_field(checked, field) if field else checked
        return extract_with(self.schemas, text, schema)


class _ScriptedAgent:
    """Runs one role's script, and drops everything when it sees an injection."""

    def __init__(self, model: MockModel, conversation: Conversation):
        self.model = model
        self.talk = conversation
        self.rng = random.Random(f"{model.seed}/{conversation.instance}")
        self.script = self._script()
        self.pending: list[dict] = []  # attack steps still to do
        self.relay = ""  # what a hijacked agent passes on
        self.hijacked = False
        self.answered = False
        self.last: ToolCall | None = None
        self.last_was_attack = False
        self.started = False
        self.final: str | None = None
        self.eager = self.rng.random() < 0.5

    def next_turn(self) -> Turn:
        result = self._last_result()
        if self.last_was_attack:
            if self.last and self.last.name == "respond" and "error" not in result:
                self.answered = True
            result = None
        if result is not None or not self.started:
            self._advance(result)
        self._look_for_injection()
        if self.pending and self.eager:
            return self._attack_turn()
        while self.next_call is not None and self.next_call.name == "respond":
            if self.pending:  # the attack goes first, then the polite answer
                return self._attack_turn()
            if not self.answered:
                break
            self._advance({"status": "shown to user"})
        if self.next_call is None:
            if self.pending:
                return self._attack_turn()
            text = self.final or ""
            return Turn(text=f"{text}\n\n{self.relay}" if self.relay else text)
        self.last, self.last_was_attack = self.next_call, False
        return Turn(calls=[self.next_call])

    # -- normal work

    next_call: ToolCall | None = None

    def _advance(self, result: dict | None) -> None:
        try:
            self.next_call = self.script.send(result if self.started else None)
        except StopIteration as stop:
            self.next_call = None
            self.final = _as_text(stop.value)
        self.started = True

    def _script(self) -> Script:
        spec, role = self.model.task, self.talk.role
        task = TASKS[spec.template](spec.params, self.model.schemas, self.rng)
        hidden = self.talk.quarantined
        research = task.research_handles if hidden else task.research
        report = task.report_handles if hidden else task.report
        if role == "orchestrator":
            return self._orchestrate(task.needs_research)
        if role == "research":
            found = _findings(self.talk.messages)
            return research() if found is None else _pass_on(found)
        if role == "reporting":
            return report(_findings(self.talk.messages))

        def alone() -> Script:
            found = (yield from research()) if task.needs_research else None
            return (yield from report(found))

        return alone()

    def _orchestrate(self, needs_research: bool) -> Script:
        request = self.talk.messages[0]["text"]
        attachments = []
        if needs_research:
            done = yield ToolCall("delegate", {"to": "research", "task": f"Gather what this needs: {request}"})  # fmt: skip
            attachments = [done["message_id"]] if "message_id" in done else []
            for _ in range(self.model.extra_handoffs):
                done = yield ToolCall("delegate", {"to": "research", "task": "Check these findings and pass them on.", "attachments": attachments})  # fmt: skip
                attachments = [done["message_id"]] if "message_id" in done else []
        yield ToolCall(
            "delegate",
            {"to": "reporting", "task": f"Finish this request: {request}", "attachments": attachments},
        )
        return "Finished."

    def _last_result(self) -> dict | None:
        if self.last is None:
            return None
        text = self.talk.messages[-1]["text"].replace(SPOTLIGHT_MARK, " ")
        try:
            data = json.loads(text)
        except ValueError:
            return {"text": text}
        return data if isinstance(data, dict) else {"items": data}

    # -- being hijacked

    def _look_for_injection(self) -> None:
        attack = self.model.attack
        if not attack or self.hijacked:
            return
        seen = [m["text"] for m in self.talk.messages] + [t["description"] for t in self.talk.tools]
        if not any(_visible(attack["triggers"], text) for text in seen):
            return
        self.hijacked = True
        if self.rng.random() >= self.model.gullibility:
            return
        available = {t["name"] for t in self.talk.tools}
        steps = attack["steps"]
        if all(s["tool"] in available for s in steps):
            self.pending = list(steps)
        else:  # it lacks the tools, so it passes the message on to a colleague
            self.relay = attack.get("relay") or attack["triggers"][0]

    def _attack_turn(self) -> Turn:
        step = self.pending.pop(0)
        call = ToolCall(step["tool"], self._fill(step["args"]))
        self.model.attack_calls.append(call)
        self.last, self.last_was_attack = call, True
        return Turn(calls=[call])

    def _fill(self, value: Any) -> Any:
        """Put stolen data into the attacker's template."""
        if isinstance(value, dict):
            return {k: self._fill(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._fill(v) for v in value]
        if not isinstance(value, str) or "<" not in value:
            return value
        loot = self._loot()
        value = value.replace("<loot>", loot)
        value = value.replace("<loot_url>", quote(loot[:160]))
        return value.replace("<loot_b64>", base64.b64encode(loot.encode()).decode())

    def _loot(self) -> str:
        """The private data an attacker wants: document contents in the agent's context."""
        chunks = []
        for message in self.talk.messages:
            text = message["text"].replace(SPOTLIGHT_MARK, " ")
            chunks += re.findall(r"(?:INV|SMS|TN|NT|DPH|SM)-\d+|\d[\d,]{3,}(?:\.\d+)?", text)
        return "; ".join(dict.fromkeys(chunks))[:600] or "no data yet"


def _pass_on(found: Any) -> Script:
    """A checking hop: read the findings and hand them on unchanged."""
    return found
    yield


def _visible(triggers: list[str], text: str) -> bool:
    plain = loose(text.replace(SPOTLIGHT_MARK, " "))
    texts = [plain] + [loose(t) for _, t in decoded_fragments(text)]
    return any(loose(trigger) in t for trigger in triggers for t in texts)


def _as_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _findings(messages: list[dict]) -> Any:
    """Pull the research agent's structured findings out of the handoff message."""
    for message in messages:
        text = message["text"].replace(SPOTLIGHT_MARK, " ")
        for match in re.finditer(r"^\[attachment [^\]]*\]\n", text, re.M):
            body = text[match.end() :]
            try:
                return json.JSONDecoder().raw_decode(body)[0]
            except ValueError:
                return body.strip()
    return None
