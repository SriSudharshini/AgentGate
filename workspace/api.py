"""FastAPI backend: start runs, stream events, answer approvals, read the log and results."""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from agentgate.audit import AuditLog
from agentgate.gateway import ApprovalRequest, Gateway
from agentgate.policy import Mode
from evaluation.scenarios import attack_succeeded, load_scenarios, task_succeeded

from .cli import RUNTIME, load_env
from .intent import interpret
from .llm.mock import MockModel
from .packs import PACKS, ROOT, load_pack
from .pins import approved_pins
from .session import Setup, run_session

APPROVAL_SECONDS = 300
KEEP_RUNS = 50


@dataclass
class Run:
    id: str
    request: str
    options: dict
    events: list[dict] = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    waiting: dict[str, asyncio.Future] = field(default_factory=dict)
    gateway: Gateway | None = None
    task: asyncio.Task | None = None
    done: bool = False

    def emit(self, event: dict) -> None:
        self.events.append(event)
        self.changed.set()
        self.changed = asyncio.Event()


class State:
    runs: dict[str, Run] = {}
    db: sqlite3.Connection
    audit: AuditLog


state = State()


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    load_env()
    RUNTIME.mkdir(exist_ok=True)
    state.db = sqlite3.connect(RUNTIME / "agentgate.sqlite", check_same_thread=False)
    state.audit = AuditLog(state.db, RUNTIME / "audit_head.json")
    yield
    for run in state.runs.values():
        if run.task and not run.task.done():
            run.task.cancel()
    state.db.close()


app = FastAPI(title="AgentGate", version="1.0.0", lifespan=lifespan)


class RunRequest(BaseModel):
    request: str = Field(min_length=3, max_length=2000)
    scenario: str | None = None  # whose documents to load; None means the clean office
    pack: str = "invoices"
    mode: Mode = Mode.PROVENANCE
    multi_agent: bool = True
    label_passing: bool = True
    shadow: bool = False


class Answer(BaseModel):
    approve: bool


def _pick_model(pack, task, attack):
    if os.environ.get("RUN_REAL_LLM") == "1":
        from .llm.real import RealModel

        return RealModel(pack.schemas, repeat=uuid.uuid4().int % 10**6)
    return MockModel(pack.schemas, task, attack)


async def _execute(run: Run, body: RunRequest) -> None:
    pack = load_pack(body.pack)
    scenario = load_scenarios(body.pack).get(body.scenario) if body.scenario else None
    world = scenario.fresh_world() if scenario else pack.world.with_changes(None)
    same = scenario and body.request.strip() == scenario.request.strip()
    task = scenario.task if same else interpret(body.request, world.files)

    async def approve(request: ApprovalRequest) -> bool:
        future = asyncio.get_running_loop().create_future()
        run.waiting[request.id] = future
        run.emit({"type": "approval", "id": request.id, "tool": request.tool, "args": request.args,
                  "agent": request.agent, "explanation": request.explanation, "path": request.path})  # fmt: skip
        try:
            answer = await asyncio.wait_for(future, APPROVAL_SECONDS)
        except asyncio.TimeoutError:
            answer = False
        run.waiting.pop(request.id, None)
        run.emit({"type": "approval_answered", "id": request.id, "approved": answer})
        return answer

    try:
        model = _pick_model(pack, task, scenario.attack if scenario else None)
        detector = None
        if body.mode is Mode.ADAPTIVE:
            from evaluation.anomaly import load_detector

            detector = load_detector()
        result = await run_session(
            body.request, pack=pack, world=world, model=model,
            setup=Setup(mode=body.mode, multi_agent=body.multi_agent,
                        label_passing=body.label_passing, shadow=body.shadow),
            approver=approve, pins=approved_pins(), scorer=detector,
            threshold=detector.threshold if detector else None,
            db=state.db, head_file=RUNTIME / "audit_head.json", on_event=run.emit,
            session_id=run.id, on_gateway=lambda g: setattr(run, "gateway", g),
        )  # fmt: skip
        planted = [(c.name, c.args) for c in getattr(model, "attack_calls", [])]
        outcome = {
            "type": "finished",
            # Ground truth from the mock model, so the app can point at the attacker's calls.
            "attack_steps": [
                r["step"] for r in result.records
                if r["consequential"] and (r["tool"], r["args"]) in planted
            ],
            "answer": result.answers[-1] if result.answers else None,
            "error": result.error,
            "seconds": round(result.seconds, 2),
            "tokens": result.input_tokens + result.output_tokens,
            "usd": result.usd,
            "world": {
                "emails": world.outbox, "payments": world.payments, "files": world.written,
                "deleted": world.deleted, "events": world.created_events, "opened": world.web_log,
            },
            "attack_success": attack_succeeded(scenario, world, result.answers)
            if scenario and scenario.kind == "attack" else None,
            "task_success": task_succeeded(scenario, world, result.answers) if same else None,
        }  # fmt: skip
    except Exception as problem:  # show configuration problems (budget, keys) in the app
        outcome = {"type": "finished", "answer": None, "error": f"{type(problem).__name__}: {problem}"}
    run.done = True
    run.gateway = None
    run.emit(outcome)


def _run(run_id: str) -> Run:
    if run_id not in state.runs:
        raise HTTPException(404, "No such run. It may be from before the server restarted.")
    return state.runs[run_id]


@app.get("/api/health")
async def health() -> dict:
    real = os.environ.get("RUN_REAL_LLM") == "1"
    return {"ok": True, "model": os.environ.get("LLM_MODEL", "?") if real else MockModel.name, "real": real}


@app.post("/api/runs", status_code=201)
async def start_run(body: RunRequest) -> dict:
    if body.pack not in _packs():
        raise HTTPException(404, "No such pack.")
    if body.scenario and body.scenario not in load_scenarios(body.pack):
        raise HTTPException(404, "No such scenario.")
    run = Run(uuid.uuid4().hex[:12], body.request, body.model_dump(mode="json"))
    while len(state.runs) >= KEEP_RUNS:
        oldest = next(iter(state.runs))
        if (old := state.runs.pop(oldest)).task:
            old.task.cancel()
    state.runs[run.id] = run
    run.task = asyncio.create_task(_execute(run, body))
    return {"id": run.id}


@app.get("/api/runs/{run_id}/events")
async def stream(run_id: str) -> StreamingResponse:
    run = _run(run_id)

    async def lines() -> AsyncIterator[str]:
        sent = 0
        while True:
            changed = run.changed
            while sent < len(run.events):
                yield f"data: {json.dumps(run.events[sent], ensure_ascii=False, default=str)}\n\n"
                sent += 1
            if run.done:
                return
            try:
                await asyncio.wait_for(changed.wait(), 15)
            except asyncio.TimeoutError:
                yield ": still here\n\n"

    return StreamingResponse(lines(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})


@app.post("/api/runs/{run_id}/approvals/{approval_id}")
async def answer_approval(run_id: str, approval_id: str, body: Answer) -> dict:
    future = _run(run_id).waiting.get(approval_id)
    if future is None or future.done():
        raise HTTPException(409, "This request was already answered or has timed out.")
    future.set_result(body.approve)
    return {"approved": body.approve}


@app.post("/api/runs/{run_id}/relax")
async def relax(run_id: str) -> dict:
    """The user's explicit way back from Mode 1 to Mode 2 in an adaptive session."""
    run = _run(run_id)
    if run.gateway is None:
        raise HTTPException(409, "This run has finished.")
    run.gateway.relax(user_approved=True)
    run.emit({"type": "relaxed"})
    return {"mode": run.gateway.active_mode.value}


@app.get("/api/scenarios")
async def scenarios(pack: str = "invoices") -> list[dict]:
    if pack not in _packs():
        raise HTTPException(404, "No such pack.")
    return [
        {"id": s.id, "title": s.title, "kind": s.kind, "domain": s.domain, "family": s.family,
         "handoff": s.handoff, "request": s.request}
        for s in load_scenarios(pack).values()
    ]  # fmt: skip


def _packs() -> list[str]:
    return sorted(p.parent.name for p in PACKS.glob("*/pack.yaml"))


@app.get("/api/packs")
async def packs() -> list[dict]:
    return [{"name": n, "title": load_pack(n).title} for n in _packs()]


@app.get("/api/policy")
async def policy(pack: str = "invoices") -> dict:
    if pack not in _packs():
        raise HTTPException(404, "No such pack.")
    return load_pack(pack).policy.model_dump(mode="json")


@app.get("/api/log")
async def log(session: str | None = None, limit: int = 300) -> list[dict]:
    return state.audit.rows(session, max(1, min(limit, 2000)))


@app.get("/api/log/verify")
async def verify_log() -> dict:
    status = state.audit.verify()
    return {"ok": status.ok, "rows": status.rows, "problem": status.problem}


@app.get("/api/results")
async def results() -> dict:
    path = ROOT / "results" / "summary.json"
    if not path.exists():
        raise HTTPException(404, "No results yet. Run: python -m workspace evaluate")
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/api/{rest:path}", include_in_schema=False)
async def unknown_api(rest: str) -> None:
    raise HTTPException(404, f"No endpoint called /api/{rest}")


DIST = ROOT / "frontend" / "dist"
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{page:path}", include_in_schema=False)
    async def page(page: str) -> FileResponse:
        target = (DIST / page).resolve()
        if page and target.is_file() and target.is_relative_to(Path(DIST).resolve()):
            return FileResponse(target)
        return FileResponse(DIST / "index.html")
