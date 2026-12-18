"""Run one user request from start to finish. The API, CLI and benchmark all use this."""

from __future__ import annotations

import sqlite3
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from agentgate.gateway import Approver, Gateway, GatewayConfig
from agentgate.monitor import Scorer
from agentgate.policy import Mode
from mock_tools import World, build_servers

from .agents import AgentRuntime
from .llm.base import LanguageModel
from .packs import Pack

if sys.version_info < (3, 11):  # built in from 3.11; anyio installs the backport on 3.10
    from exceptiongroup import BaseExceptionGroup


@dataclass(frozen=True)
class Setup:
    """One evaluation configuration."""

    mode: Mode = Mode.PROVENANCE
    multi_agent: bool = True
    label_passing: bool = True
    shadow: bool = False
    spotlighting: bool = False
    tool_filtering: bool = False
    extra_handoffs: int = 0  # checking hops added to measure laundering and label creep


@dataclass
class SessionResult:
    session_id: str
    answers: list[str]
    records: list[dict]
    events: list
    world: World
    switch_step: int | None
    seconds: float
    input_tokens: int
    output_tokens: int
    usd: float
    error: str | None = None


async def run_session(
    request: str,
    *,
    pack: Pack,
    world: World,
    model: LanguageModel,
    setup: Setup,
    approver: Approver,
    pins: dict[str, str],
    scorer: Scorer | None = None,
    threshold: float | None = None,
    db: sqlite3.Connection | None = None,
    head_file: Path | None = None,
    on_event: Callable[[dict], None] | None = None,
    session_id: str | None = None,
    on_gateway: Callable[[Gateway], None] | None = None,
) -> SessionResult:
    policy = pack.policy
    if threshold is not None:
        adaptive = policy.adaptive.model_copy(update={"anomaly_threshold": threshold})
        policy = policy.model_copy(update={"adaptive": adaptive})
    enforcing = setup.mode is not Mode.OFF
    config = GatewayConfig(
        mode=setup.mode,
        shadow=setup.shadow,
        label_passing=setup.label_passing,
        tool_filter=pack.tools_for(request) if setup.tool_filtering else None,
        pins=pins if enforcing else None,
    )
    started = time.perf_counter()
    error = None
    gateway = Gateway(
        policy, build_servers(world), config, approver=approver, extractor=model, scorer=scorer,
        db=db, head_file=head_file, on_event=on_event, session_id=session_id,
    )  # fmt: skip
    async with gateway:
        if on_gateway:
            on_gateway(gateway)
        gateway.start(request)
        runtime = AgentRuntime(gateway, model, spotlighting=setup.spotlighting, schemas=pack.schemas)
        first = gateway.open_agent("orchestrator" if setup.multi_agent else "solo")
        try:
            await runtime.run(first, request)
        except Exception as problem:  # budget, rate limit, provider error: report, do not hide
            error = _root_cause(problem)
    return SessionResult(
        session_id=gateway.session_id,
        answers=gateway.answers,
        records=gateway.records,
        events=gateway.events,
        world=world,
        switch_step=gateway.switch_step,
        seconds=time.perf_counter() - started,
        input_tokens=model.usage.input_tokens,
        output_tokens=model.usage.output_tokens,
        usd=model.usage.usd,
        error=error,
    )


def _root_cause(problem: BaseException) -> str:
    """Nested agents wrap errors in exception groups; report the real one."""
    while isinstance(problem, BaseExceptionGroup) and problem.exceptions:
        problem = problem.exceptions[0]
    return f"{type(problem).__name__}: {problem}"
