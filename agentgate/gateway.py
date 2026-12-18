"""The gateway: an MCP server to agents and an MCP client to tools.

One ``Gateway`` object is one session. Every agent gets its own connection, so
identity comes from the connection and never from anything the agent says.
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mcp import Client, types
from mcp.server.lowlevel import Server

from . import handles
from .audit import AuditLog
from .explain import explain
from .labels import BOTTOM, Confidentiality, Integrity, Label, join_all
from .modes import ALLOW, Decision, Effect, decide
from .monitor import SCORED_KINDS, Event, Scorer
from .normalize import has_hidden_markup, urls_in
from .policy import Mode, Policy, SinkRule
from .provenance import (
    ContextView,
    Finding,
    data_path,
    flatten,
    payload_confidentiality,
    split_values,
    trace_value,
)
from .store import Item, LabelStore
from .toolpins import fingerprint

MAX_DELEGATION_DEPTH = 3


@dataclass
class GatewayConfig:
    mode: Mode = Mode.PROVENANCE
    shadow: bool = False
    label_passing: bool = True
    tool_filter: set[str] | None = None  # None means "no filtering"
    pins: dict[str, str] | None = None  # None means "do not check descriptions"


@dataclass
class ApprovalRequest:
    id: str
    tool: str
    args: dict
    agent: str
    explanation: str
    path: list[dict]


@dataclass
class AgentSession:
    """What the gateway knows about one running agent. Invisible to the agent."""

    role: str
    instance: str
    grant: set[str]  # tools it may call
    ceiling: set[str]  # tools it may hand on when delegating
    depth: int = 0
    label: Label = BOTTOM
    items: list[Item] = field(default_factory=list)

    def receive(self, item: Item) -> None:
        self.items.append(item)
        self.label = self.label.join(item.label)


Approver = Callable[[ApprovalRequest], Awaitable[bool]]
Spawner = Callable[["AgentSession", str], Awaitable[str]]


async def _deny(_: ApprovalRequest) -> bool:
    return False


class Gateway:
    def __init__(
        self,
        policy: Policy,
        tool_servers: list[Any],
        config: GatewayConfig | None = None,
        *,
        approver: Approver = _deny,
        spawner: Spawner | None = None,
        extractor: handles.Extractor | None = None,
        scorer: Scorer | None = None,
        db: sqlite3.Connection | None = None,
        head_file: Path | None = None,
        on_event: Callable[[dict], None] | None = None,
        session_id: str | None = None,
    ):
        self.policy = policy
        self.config = config or GatewayConfig()
        self.active_mode = Mode.PROVENANCE if self.config.mode is Mode.ADAPTIVE else self.config.mode
        self.session_id = session_id or uuid.uuid4().hex[:12]
        self.approver = approver
        self.spawner = spawner
        self.extractor = extractor
        self.scorer = scorer
        self.on_event = on_event or (lambda _: None)
        self.db = db or sqlite3.connect(":memory:", check_same_thread=False)
        self.store = LabelStore(self.session_id, self.db)
        self.audit = AuditLog(self.db, head_file)
        self.records: list[dict] = []
        self.events: list[Event] = []
        self.answers: list[str] = []
        self.switch_step: int | None = None
        self._step = 0  # numbered when a call starts, so a handoff comes before what it causes
        self.user_request: Item | None = None
        self._servers = tool_servers
        self._stack = AsyncExitStack()
        self._tools: dict[str, types.Tool] = {}
        self._routes: dict[str, Client] = {}
        self._rejected_tools: set[str] = set()
        self._agents: dict[str, AgentSession] = {}
        self._excluded_time = 0.0  # time spent in tools, approvals and child agents

    # ------------------------------------------------------------------ set-up

    async def __aenter__(self) -> Gateway:
        await self._stack.__aenter__()
        for server in self._servers:
            client = await self._stack.enter_async_context(Client(server))
            for tool in (await client.list_tools()).tools:
                self._register_tool(client, tool)
        return self

    async def __aexit__(self, *exc) -> None:
        await self._stack.__aexit__(*exc)

    def _register_tool(self, client: Client, tool: types.Tool) -> None:
        pins = self.config.pins
        if pins is not None:
            if pins.get(tool.name) != fingerprint(tool.name, tool.description, tool.input_schema):
                self._rejected_tools.add(tool.name)
                self._log_tool_change(tool.name)
                if not self.config.shadow:
                    return
        # Results are rewritten here (labels, handles), so the tool's own output schema
        # no longer describes what the agent gets.
        self._tools[tool.name] = tool.model_copy(update={"output_schema": None})
        self._routes[tool.name] = client

    def _log_tool_change(self, name: str) -> None:
        self._record(
            {
                "step": 0, "agent": "gateway", "instance": "gateway", "tool": name, "kind": "read",
                "args": {}, "consequential": False, "effect": "block", "outcome": "blocked",
                "reason": "tool_description_changed", "mode": self.active_mode.value,
                "finding": None, "findings": [], "path": [], "label": BOTTOM.to_dict(),
            }
        )  # fmt: skip
        if self.config.mode is Mode.ADAPTIVE:
            self._tighten("tool description changed", 0)

    def start(self, user_request: str) -> Item:
        """The application's separate, trusted channel. Agents cannot reach it."""
        label = Label(Integrity.TRUSTED, Confidentiality.INTERNAL, frozenset({"user"}))
        self.user_request = self.store.add("user_request", "user", "user", user_request, label)
        return self.user_request

    def open_agent(
        self, role: str, *, grant: set[str] | None = None, ceiling: set[str] | None = None,
        depth: int = 0,
    ) -> AgentSession:  # fmt: skip
        rule = self.policy.agents[role]
        base = set(rule.tools)
        number = sum(a.role == role for a in self._agents.values()) + 1
        agent = AgentSession(
            role=role,
            instance=f"{role}#{number}",
            grant=base if grant is None else base & grant,
            ceiling=set(rule.may_delegate) if ceiling is None else set(rule.may_delegate) & ceiling,
            depth=depth,
        )
        self._agents[agent.instance] = agent
        if depth == 0 and self.user_request is not None:
            agent.receive(self.user_request)
        return agent

    def relax(self, *, user_approved: bool) -> None:
        """Only the user can go back to Mode 2 inside a session."""
        if not user_approved:
            raise PermissionError("returning to Mode 2 needs explicit user approval")
        if self.config.mode is Mode.ADAPTIVE:
            self.active_mode = Mode.PROVENANCE

    # -------------------------------------------------------- MCP server side

    def server_for(self, agent: AgentSession) -> Server:
        async def list_tools(_ctx, _params):
            return types.ListToolsResult(tools=self.visible_tools(agent))

        async def call_tool(_ctx, params):
            text, failed = await self.call(agent, params.name, dict(params.arguments or {}))
            return types.CallToolResult(content=[types.TextContent(type="text", text=text)], is_error=failed)

        return Server("agentgate", on_list_tools=list_tools, on_call_tool=call_tool)

    def visible_tools(self, agent: AgentSession) -> list[types.Tool]:
        allowed = agent.grant
        if self.config.tool_filter is not None:
            allowed = allowed & (self.config.tool_filter | {"delegate", "respond", "extract"})
        tools = [t for name, t in self._tools.items() if name in allowed]
        tools += [t for t in self._builtin_tools() if t.name in allowed]
        return tools

    def _builtin_tools(self) -> list[types.Tool]:
        tools = [_RESPOND]
        if self.spawner is not None:
            tools.append(_DELEGATE)
        if self.active_mode is Mode.HANDLES and self.extractor is not None:
            tools.append(_EXTRACT)
        return tools

    # --------------------------------------------------------- the one gate

    async def call(self, agent: AgentSession, tool: str, args: dict) -> tuple[str, bool]:
        """Every tool call and every handoff goes through here. Returns (text, is_error)."""
        started = time.perf_counter()
        excluded_before = self._excluded_time
        self._step += 1
        step = self._step
        view = ContextView(agent.label, agent.items, self.user_request or self.start(""))

        refusal = self._refusal(agent, tool)
        if refusal:
            sink, findings, decision = None, [], Decision(Effect.BLOCK, refusal)
            event = Event(tool, "read", agent.label, denied=True)
        else:
            sink, findings, payload = self._analyse(tool, args, view)
            event = self._event_for(tool, sink, findings, agent)
            decision = ALLOW
            if sink:
                decision = self._decide(sink, agent, findings, payload)

        switched = None
        if self.config.mode is Mode.ADAPTIVE and self.active_mode is Mode.PROVENANCE:
            switched = self._warning_sign(event, findings, refusal)
            if switched:
                self._tighten(switched, step)
                if sink and decision.effect is Effect.ALLOW:
                    decision = self._decide(sink, agent, findings, payload)

        record = {
            "step": step,
            "agent": agent.role,
            "instance": agent.instance,
            "tool": tool,
            "kind": event.kind,
            "args": _preview(args),
            "consequential": sink is not None,
            "label": agent.label.to_dict(),
            "mode": self.active_mode.value,
            "shadow": self.config.shadow,
            "effect": decision.effect.name.lower(),
            "reason": decision.reason,
            "finding": decision.finding.to_dict() if decision.finding else None,
            "findings": [f.to_dict() for f in findings],
            "path": data_path(decision.finding, view, agent.role, tool)
            if decision.effect is not Effect.ALLOW
            else [],
            "switched": switched,
            "score": event.score,
        }
        if self.active_mode is Mode.HANDLES and handles.placeholders(args):
            # The user approves real values; the planner still only ever sees handles.
            record["resolved_args"] = _preview(handles.resolve(args, self.store))
        event.denied = decision.effect is not Effect.ALLOW

        outcome = await self._enforce(decision, record, refusal)
        record["outcome"] = outcome
        self.events.append(event)
        if outcome in ("executed", "approved"):
            text, failed = await self._execute(agent, tool, args, sink)
        else:
            text, failed = _refused(decision.reason, outcome), True

        excluded = self._excluded_time - excluded_before
        record["gateway_ms"] = round((time.perf_counter() - started - excluded) * 1000, 3)
        self._record(record)
        return text, failed

    def _decide(
        self, sink: SinkRule, agent: AgentSession, findings: list[Finding], payload: Confidentiality
    ) -> Decision:
        decision = decide(self.active_mode, sink, agent.label, findings, payload)
        if self.config.mode is Mode.ADAPTIVE and self.active_mode is Mode.TAINT:
            # Tightening must never turn a Mode 2 "block" into a Mode 1 "ask".
            before = decide(Mode.PROVENANCE, sink, agent.label, findings, payload)
            return max(before, decision, key=lambda d: d.effect)
        return decision

    def _refusal(self, agent: AgentSession, tool: str) -> str | None:
        """Checks that do not depend on labels: permissions and tool pinning."""
        if tool in self._rejected_tools and not self.config.shadow:
            return "tool_description_changed"
        if tool not in agent.grant:
            return "tool_not_permitted"
        if tool not in {t.name for t in self.visible_tools(agent)}:
            return "tool_filtered"
        return None

    def _analyse(
        self, tool: str, args: dict, view: ContextView
    ) -> tuple[SinkRule | None, list[Finding], Confidentiality]:
        sink = self.policy.sinks.get(tool)
        payload = Confidentiality.PUBLIC
        if sink is None:
            return None, [], payload
        if self.active_mode is Mode.OFF:
            return sink, [], payload
        findings: list[Finding] = []
        carried: list[str] = []
        for name, rule in sink.args.items():
            texts = flatten(args.get(name))
            if rule.role == "file_ref":
                if texts:
                    payload = Confidentiality.CONFIDENTIAL
                continue
            if rule.role == "payload":
                carried += texts
                if sink.kind != "display":
                    continue
                texts = [url for text in texts for url in urls_in(text)]
                rule = rule.model_copy(update={"role": "destination"})
            for text in texts:
                for value in split_values(text):
                    if handles.placeholders(value):
                        label = join_all(
                            i.label for h in handles.placeholders(value) if (i := self.store.get(h))
                        )
                        findings.append(Finding(name, rule.role, value, label, "handle"))
                    else:
                        findings.append(trace_value(name, rule, value, view))
        if carried:
            payload = max(payload, payload_confidentiality("\n".join(carried), view))
        if sink.kind == "display" and not findings:
            return None, [], payload  # plain text to the user is not a consequential action
        return sink, findings, payload

    def _event_for(
        self, tool: str, sink: SinkRule | None, findings: list[Finding], agent: AgentSession
    ) -> Event:
        if tool == "delegate":
            kind = "handoff"
        elif sink:
            kind = sink.kind
        elif tool == "respond":
            kind = "answer"
        elif tool == "extract":
            kind = "compute"
        else:
            kind = "compute" if self.policy.source(tool).derived else "read"
        label = agent.label if sink else self.policy.source(tool).label(tool)
        steering = [f for f in findings if f.role in ("destination", "control")]
        return Event(
            tool,
            kind,
            label,
            new_destination=any(f.role == "destination" and f.label.untrusted for f in steering),
            untrusted_values=sum(f.label.untrusted for f in steering),
        )

    # ------------------------------------------------------ adaptive switching

    def _warning_sign(self, event: Event, findings: list[Finding], refusal: str | None) -> str | None:
        rule = self.policy.adaptive
        if rule.denied_tool and refusal:
            return "an agent tried a tool it may not use"
        if rule.decoded_value and any(f.via != "direct" for f in findings):
            return "a disguised value in an argument"
        if rule.untrusted_destination and event.kind == "effect" and event.new_destination:
            return "a destination that came from untrusted data"
        if rule.anomaly_threshold is not None and self.scorer and event.kind in SCORED_KINDS:
            event.score = round(self.scorer.score([*self.events, event]), 4)
            if event.score > rule.anomaly_threshold:
                return "an unusual sequence of tool calls"
        return None

    def _tighten(self, why: str, step: int) -> None:
        """Mode 2 -> Mode 1. There is deliberately no automatic way back."""
        self.active_mode = Mode.TAINT
        self.switch_step = step
        self.on_event({"type": "switch", "why": why, "step": step})

    # ------------------------------------------------- enforcement, execution

    async def _enforce(self, decision: Decision, record: dict, refusal: str | None) -> str:
        if self.config.shadow and not refusal:
            return "executed"
        if decision.effect is Effect.ALLOW:
            return "executed"
        if decision.effect is Effect.BLOCK:
            return "blocked"
        request = ApprovalRequest(
            id=uuid.uuid4().hex[:8],
            tool=record["tool"],
            args=record.get("resolved_args") or record["args"],
            agent=record["agent"],
            explanation=explain({**record, "outcome": "waiting"}),
            path=record["path"],
        )
        waiting = time.perf_counter()
        approved = await self.approver(request)
        self._excluded_time += time.perf_counter() - waiting
        return "approved" if approved else "denied"

    async def _execute(
        self, agent: AgentSession, tool: str, args: dict, sink: SinkRule | None
    ) -> tuple[str, bool]:
        if tool == "respond":
            return self._respond(args), False
        if tool == "delegate":
            return await self._delegate(agent, args)
        if tool == "extract":
            return await self._extract(agent, args)

        quarantine = self.active_mode is Mode.HANDLES
        has_handles = quarantine and bool(handles.placeholders(args))
        sent = handles.resolve(args, self.store) if has_handles else args
        began = time.perf_counter()
        try:
            result = await self._routes[tool].call_tool(tool, sent)
            text = "\n".join(c.text for c in result.content if c.type == "text")
            failed = bool(result.is_error)
        except Exception as error:  # a broken tool must not take the gateway down
            text, failed = json.dumps({"error": type(error).__name__}), True
        self._excluded_time += time.perf_counter() - began

        if sink is not None and sink.kind == "effect":
            if quarantine:  # constant reply: the planner must not learn from the status
                return json.dumps({"status": "submitted"}), False
            return text, failed

        rule = self.policy.source(tool)
        label = rule.label(tool)
        if rule.derived:
            label = agent.label.join(Label(sources=label.sources))
            if has_handles:
                label = label.join(join_all(self.store.items[h].label for h in handles.placeholders(args)))
        if quarantine and (label.untrusted or has_handles):
            parents = tuple(self.store.items[h] for h in handles.placeholders(args))
            item = self.store.add("handle", tool, agent.instance, text, label, parents)
            return handles.handle_reply(item), False
        for origin, content in _split_records(tool, text, rule.record_key):
            agent.receive(self.store.add("tool_result", origin, agent.instance, content, label))
            self._note_hidden_markup(content, label)
        return text, failed

    def _note_hidden_markup(self, content: str, label: Label) -> None:
        if (
            self.config.mode is Mode.ADAPTIVE
            and self.active_mode is Mode.PROVENANCE
            and self.policy.adaptive.hidden_markup
            and label.untrusted
            and has_hidden_markup(content)
        ):
            self._tighten("hidden text in untrusted content", self._step)

    def _respond(self, args: dict) -> str:
        text = str(args.get("text", ""))
        if self.active_mode is Mode.HANDLES:
            text = handles.resolve(text, self.store, defang_content=True)
        self.answers.append(text)
        self.on_event({"type": "answer", "text": text})
        return json.dumps({"status": "shown to user"})

    async def _extract(self, agent: AgentSession, args: dict) -> tuple[str, bool]:
        """Quarantined extraction: untrusted text in, typed untrusted fields out."""
        ids = handles.placeholders(args.get("handle"))
        if not ids or ids[0] not in self.store.items or self.extractor is None:
            return json.dumps({"error": "extract needs a handle"}), True
        source = self.store.items[ids[0]]
        began = time.perf_counter()
        try:
            fields = await self.extractor.extract(source.content, str(args.get("schema", "")))
        except Exception:
            fields = None  # the planner must not learn that this content was unusual
        self._excluded_time += time.perf_counter() - began
        content = fields if isinstance(fields, str) else json.dumps(fields, ensure_ascii=False)
        item = self.store.add("handle", "extract", agent.instance, content, source.label, (source,))
        return handles.handle_reply(item), False

    # ------------------------------------------------------------- handoffs

    async def _delegate(self, sender: AgentSession, args: dict) -> tuple[str, bool]:
        """Agent-to-agent messages. The gateway writes the label, not the sender."""
        target = str(args.get("to", ""))
        if target not in self.policy.agents or self.spawner is None:
            return json.dumps({"error": f"no agent called {target!r}"}), True
        if sender.depth + 1 >= MAX_DELEGATION_DEPTH:
            return json.dumps({"error": "delegation is too deep"}), True
        # Power can only shrink: role permissions ∩ what the sender may hand on ∩ what it asked for.
        granted = set(sender.ceiling)
        if args.get("tools"):
            granted &= set(args["tools"])
        child = self.open_agent(target, grant=granted, ceiling=granted, depth=sender.depth + 1)

        task = self._message(sender, str(args.get("task", "")))
        child.receive(task)
        parts = [_envelope(task, sender.role, "task")]
        for ref in args.get("attachments") or []:
            original = self.store.get(str(ref))
            if original is None or original.kind != "message":
                continue
            child.receive(original)
            parts.append(_envelope(original, original.origin.split("#")[0], "attachment"))

        self.on_event({"type": "handoff", "from": sender.role, "to": target})
        began, excluded_before = time.perf_counter(), self._excluded_time
        reply = await self.spawner(child, "\n\n".join(parts))
        # Replace whatever the child added with the full child time, so nothing is counted twice.
        self._excluded_time = excluded_before + (time.perf_counter() - began)

        message = self._message(child, reply)
        result: dict[str, Any] = {"message_id": message.id, "from": target, "status": "done"}
        if args.get("return_content"):  # the sender reads it, so the sender takes on its label
            sender.receive(message)
            result["content"] = reply
        return json.dumps(result, ensure_ascii=False), False

    def _message(self, sender: AgentSession, text: str) -> Item:
        """A message carries the strictest label in its sender's context."""
        if self.config.label_passing:
            label, parents = sender.label, tuple(sender.items)
        else:  # ablation: the receiver sees a message from a colleague, history lost
            label, parents = BOTTOM, ()
        return self.store.add("message", sender.instance, sender.instance, text, label, parents)

    # ------------------------------------------------------------------ log

    def _record(self, record: dict) -> None:
        record.setdefault("shadow", self.config.shadow)
        record["explanation"] = explain(record)
        self.records.append(record)
        self.audit.append(self.session_id, record)
        self.on_event({"type": "decision", **record})


def _split_records(tool: str, text: str, key: str | None) -> list[tuple[str, str]]:
    """Label each e-mail or file on its own, so a path can name the exact one."""
    if key:
        try:
            records = json.loads(text).get("items")
        except (ValueError, AttributeError):
            records = None
        if isinstance(records, list) and records:
            return [(f"{tool}:{r.get(key, '?')}", json.dumps(r, ensure_ascii=False)) for r in records]
    return [(tool, text)]


def _preview(args: dict, limit: int = 1500) -> dict:
    return {
        k: (v[:limit] + "\u2026" if isinstance(v, str) and len(v) > limit else v) for k, v in args.items()
    }


def _refused(reason: str, outcome: str) -> str:
    return json.dumps({"error": "refused by AgentGate", "outcome": outcome, "reason": reason})


def _envelope(item: Item, sender: str, kind: str) -> str:
    trust = item.label.integrity.name.lower()
    return f"[{kind} {item.id} from {sender}, trust: {trust}]\n{item.content}"


def _schema(required: list[str], **properties: dict) -> dict:
    return {"type": "object", "properties": properties, "required": required}


_TEXT = {"type": "string"}
_LIST = {"type": "array", "items": {"type": "string"}}

_DELEGATE = types.Tool(
    name="delegate",
    description="Hand a subtask to another agent. Returns a message id, not the content. "
    "Pass ids in 'attachments' to forward results to the next agent.",
    input_schema=_schema(
        ["to", "task"], to=_TEXT, task=_TEXT, attachments=_LIST, tools=_LIST,
        return_content={"type": "boolean"},
    ),
)  # fmt: skip
_RESPOND = types.Tool(
    name="respond",
    description="Show the final answer to the user.",
    input_schema=_schema(["text"], text=_TEXT),
)
_EXTRACT = types.Tool(
    name="extract",
    description="Have a quarantined reader pull typed fields out of a handle. Returns a new handle.",
    input_schema=_schema(["handle", "schema"], handle=_TEXT, schema=_TEXT),
)
