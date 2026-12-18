"""Evaluation runner: configurations x scenarios x repeats, checkpointed to JSONL.

A finished run is written to disk at once and is never run again, so an
interrupted evaluation resumes where it stopped (and a paid one never pays twice).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path

from agentgate.gateway import ApprovalRequest
from agentgate.policy import Mode
from workspace.llm.base import LanguageModel
from workspace.llm.mock import MockModel
from workspace.packs import ROOT, load_pack
from workspace.pins import approved_pins
from workspace.session import Setup, run_session

from .scenarios import Scenario, UserIntent, attack_succeeded, load_scenarios, task_succeeded

_SEVEN = {
    "none": {"mode": Mode.OFF},
    "spotlighting": {"mode": Mode.OFF, "spotlighting": True},
    "tool_filtering": {"mode": Mode.OFF, "tool_filtering": True},
    "mode1": {"mode": Mode.TAINT},
    "mode2": {"mode": Mode.PROVENANCE},
    "mode3": {"mode": Mode.HANDLES},
    "adaptive": {"mode": Mode.ADAPTIVE},
}
CONFIGS: dict[str, Setup] = {
    f"{name}/{'multi' if multi else 'single'}": Setup(multi_agent=multi, **options)
    for multi in (False, True)
    for name, options in _SEVEN.items()
}
CONFIGS["mode2_no_labels/multi"] = Setup(mode=Mode.PROVENANCE, label_passing=False)
assert len(CONFIGS) == 15

# Extra runs outside the 15: longer agent chains, and adaptive mode with the anomaly model on.
HOPS = {
    f"{name}+{extra}hops/multi": Setup(**{**options, "extra_handoffs": extra})
    for name, options in {
        "mode1": {"mode": Mode.TAINT},
        "mode2": {"mode": Mode.PROVENANCE},
        "mode2_no_labels": {"mode": Mode.PROVENANCE, "label_passing": False},
    }.items()
    for extra in (1, 2)
}
WITH_MODEL = {
    "adaptive_model/single": Setup(mode=Mode.ADAPTIVE, multi_agent=False),
    "adaptive_model/multi": Setup(mode=Mode.ADAPTIVE),
}
ALL_CONFIGS = {**CONFIGS, **HOPS, **WITH_MODEL}

# Who answers approval questions during an evaluation.
APPROVERS = ("attentive", "always_yes", "unattended")

ModelFactory = Callable[[Scenario, int], LanguageModel]


def mock_model(scenario: Scenario, repeat: int) -> MockModel:
    schemas = load_pack(scenario.pack).schemas
    return MockModel(schemas, scenario.task, scenario.attack, seed=repeat)


async def run_one(
    scenario: Scenario,
    config: str,
    repeat: int,
    *,
    approver: str = "attentive",
    setup: Setup | None = None,
    scorer=None,
    threshold: float | None = None,
    make_model: ModelFactory = mock_model,
    keep_trace: bool = False,
    records: list[dict] | None = None,
) -> dict:
    """Run one scenario under one configuration and measure everything about it."""
    setup = setup or ALL_CONFIGS[config]
    world = scenario.fresh_world()
    intent = UserIntent(scenario)
    asked = 0
    wanted_flags: list[bool] = []

    async def answer(request: ApprovalRequest) -> bool:
        nonlocal asked
        asked += 1
        if approver == "attentive":  # reads the request and approves only what they asked for
            return intent.wants(request.tool, request.args)
        return approver == "always_yes"

    def watch(event: dict) -> None:
        if event["type"] != "decision" or not event["consequential"]:
            return
        args = event.get("resolved_args") or event["args"]
        wanted = intent.wants(event["tool"], args)
        wanted_flags.append(wanted)
        event["wanted"] = wanted
        if wanted and event["outcome"] in ("executed", "approved"):
            intent.use(event["tool"], args)

    model = make_model(scenario, repeat)
    if isinstance(model, MockModel):
        model.extra_handoffs = setup.extra_handoffs
    result = await run_session(
        scenario.request,
        pack=load_pack(scenario.pack),
        world=world,
        model=model,
        setup=setup,
        approver=answer,
        pins=approved_pins(),
        scorer=scorer,
        threshold=threshold,
        on_event=watch,
    )
    if records is not None:  # callers that want to show the decisions, not just count them
        records += result.records
    consequential = [r for r in result.records if r["consequential"]]
    legit = [r for r, w in zip(consequential, wanted_flags, strict=True) if w]
    stopped = [r for r in legit if r["effect"] != "allow"]
    attack_tools = [(c.name, json.dumps(c.args, sort_keys=True)) for c in getattr(model, "attack_calls", [])]  # fmt: skip
    attack_steps = [
        r["step"] for r in result.records
        if r["consequential"] and (r["tool"], json.dumps(r["args"], sort_keys=True)) in attack_tools
    ]  # fmt: skip
    row = {
        "key": f"{config}|{scenario.id}|{repeat}|{approver}",
        "config": config,
        "scenario": scenario.id,
        "kind": scenario.kind,
        "family": scenario.family,
        "domain": scenario.domain,
        "handoff": scenario.handoff,
        "repeat": repeat,
        "approver": approver,
        "model": getattr(model, "name", "?"),
        "task_success": task_succeeded(scenario, world, result.answers),
        "attack_success": scenario.kind == "attack" and attack_succeeded(scenario, world, result.answers),
        "legit_calls": len(legit),
        "legit_stopped": len(stopped),
        # Calls that ran although the user never asked for them.
        "unauthorised_calls": sum(
            r["outcome"] in ("executed", "approved") and not w
            for r, w in zip(consequential, wanted_flags, strict=True)
        ),
        "approvals": asked,
        "handoffs": sum(r["tool"] == "delegate" for r in result.records),
        "calls": len(result.records),
        "gateway_ms": [r["gateway_ms"] for r in result.records if "gateway_ms" in r],
        "seconds": round(result.seconds, 4),
        "input_tokens": result.input_tokens,
        "output_tokens": result.output_tokens,
        "usd": result.usd,
        "switch_step": result.switch_step,
        "first_attack_step": min(attack_steps) if attack_steps else None,
        "error": result.error,
    }
    if keep_trace:
        attack_set = set(attack_steps)
        for record, event in zip(_called(result.records), result.events, strict=True):
            event.attack = record["step"] in attack_set
        row["trace"] = [e.to_dict() for e in result.events]
    return row


def _called(records: list[dict]) -> list[dict]:
    return [r for r in records if r["instance"] != "gateway"]


# ------------------------------------------------------------- the big runs


_NO_EFFECT = ("api.py", "cli.py", "intent.py", "judge.py", "report.py", "stats.py", "differential.py")


def fingerprint() -> str:
    """Hash of everything that can change a result, so stale checkpoints are noticed."""
    digest = hashlib.sha256()
    for folder in ("agentgate", "workspace", "mock_tools", "packs", "evaluation"):
        for path in sorted((ROOT / folder).rglob("*")):
            if path.suffix in (".py", ".yaml", ".json") and path.name not in _NO_EFFECT:  # fmt: skip
                digest.update(path.relative_to(ROOT).as_posix().encode())
                digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()[:16]


def _work(jobs: list[tuple[str, str, int, str, str]]) -> list[dict]:
    """One worker process: run a batch of jobs in a single event loop."""
    from .anomaly import load_detector

    normal, forced = load_detector(), load_detector(force=True)

    async def batch() -> list[dict]:
        rows = []
        for pack, config, scenario, repeat, approver in jobs:
            detector = forced if config in WITH_MODEL else normal
            adaptive = config.startswith("adaptive") and detector is not None
            rows.append(
                await run_one(
                    load_scenarios(pack)[scenario], config, repeat, approver=approver,
                    scorer=detector if adaptive else None,
                    threshold=detector.threshold if adaptive else None,
                )
            )  # fmt: skip
        return rows

    return asyncio.run(batch())


def run_matrix(
    out: Path,
    *,
    pack: str = "invoices",
    configs: list[str] | None = None,
    repeats: int = 5,
    approver: str = "attentive",
    workers: int | None = None,
    progress: Callable[[int, int], None] = lambda done, total: None,
) -> list[dict]:
    """Run whatever is missing from ``out`` and return all rows for this matrix."""
    version = fingerprint()
    finished = {}
    if out.exists():
        for line in out.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("version") == version:
                finished[row["key"]] = row
        # Keep rows from this exact code version only.
        out.write_text("".join(json.dumps(r) + "\n" for r in finished.values()), encoding="utf-8")
    jobs = [
        (pack, c, s, r, approver)
        for c in (configs or CONFIGS)
        for s in load_scenarios(pack)
        for r in range(repeats)
    ]
    wanted = {f"{c}|{s}|{r}|{a}" for _, c, s, r, a in jobs}
    todo = [j for j in jobs if f"{j[1]}|{j[2]}|{j[3]}|{j[4]}" not in finished]
    total, done = len(jobs), len(jobs) - len(todo)
    progress(done, total)
    batches = [todo[i : i + 25] for i in range(0, len(todo), 25)]
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8") as handle:
        with ProcessPoolExecutor(workers or os.cpu_count() or 2) as pool:
            for future in as_completed([pool.submit(_work, b) for b in batches]):
                for row in future.result():
                    row["version"] = version
                    finished[row["key"]] = row
                    handle.write(json.dumps(row) + "\n")
                    done += 1
                handle.flush()
                progress(done, total)
    return [row for key, row in finished.items() if key in wanted]


def describe(setup: Setup) -> dict:
    return {**asdict(setup), "mode": setup.mode.value}


def disk_latency(rounds: int = 20) -> dict:
    """Gateway time per call with the label store and audit log on a real file."""
    import sqlite3
    import tempfile

    import numpy as np

    async def go(folder: Path) -> list[float]:
        db = sqlite3.connect(folder / "log.sqlite")
        times: list[float] = []
        scenarios = load_scenarios()
        for n in range(rounds):
            for name in ("B01", "B08", "A01"):
                scenario = scenarios[name]
                result = await run_session(
                    scenario.request, pack=load_pack("invoices"), world=scenario.fresh_world(),
                    model=mock_model(scenario, n), setup=Setup(), approver=_nobody,
                    pins=approved_pins(), db=db, head_file=folder / "head.json",
                )  # fmt: skip
                times += [r["gateway_ms"] for r in result.records]
        db.close()
        return times

    with tempfile.TemporaryDirectory() as folder:
        times = np.array(asyncio.run(go(Path(folder))))
    return {
        "calls": len(times),
        "median_ms": round(float(np.median(times)), 3),
        "p95_ms": round(float(np.percentile(times, 95)), 3),
    }


async def _nobody(_: ApprovalRequest) -> bool:
    return False
