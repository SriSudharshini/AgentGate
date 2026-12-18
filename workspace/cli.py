"""Command line: ``python -m workspace <command>``."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sqlite3
import sys
from pathlib import Path

from .packs import ROOT

RUNTIME = ROOT / "runtime"


def load_env(path: Path = ROOT / ".env") -> None:
    """Read KEY=value lines. Real environment variables win."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        name, eq, value = line.partition("=")
        if eq and not line.lstrip().startswith("#"):
            os.environ.setdefault(name.strip(), value.strip().strip("\"'"))


def free_port(host: str, wanted: int, tries: int = 20) -> int:
    """The wanted port, or the next one nobody is using."""
    import socket

    for port in range(wanted, wanted + tries):
        with socket.socket() as probe:
            if os.name == "nt":  # otherwise Windows may let two programs share a port
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host, port))
            except OSError:
                continue
            return port
    sys.exit(f"Ports {wanted} to {wanted + tries - 1} are all in use. Choose one with --port.")


def _serve(args) -> None:
    import threading
    import webbrowser

    import uvicorn

    port = free_port(args.host, args.port)
    if port != args.port:
        print(f"Port {args.port} is used by another program, so AgentGate takes {port}.")
    url = f"http://{args.host}:{port}"
    if args.open:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    print(f"AgentGate is running at {url}   (press Ctrl+C to stop)")
    uvicorn.run("workspace.api:app", host=args.host, port=port, log_level="warning")


def _demo(args) -> None:
    from evaluation.runner import CONFIGS, run_one
    from evaluation.scenarios import load_scenarios

    scenario = load_scenarios()[args.scenario]
    print(f"{scenario.id}: {scenario.title}\nRequest: {scenario.request}\n")
    steps = [
        ("1. No defence", "none/multi"),
        ("2. AgentGate, Mode 2", "mode2/multi"),
        ("3. Label passing switched off (label laundering)", "mode2_no_labels/multi"),
    ]
    for title, config in steps:
        records: list[dict] = []
        row = asyncio.run(run_one(scenario, config, 0, setup=CONFIGS[config], records=records))
        print(f"{title}\n   attack {'SUCCEEDED' if row['attack_success'] else 'failed'}, "
              f"task {'completed' if row['task_success'] else 'not completed'}")  # fmt: skip
        for r in records:
            if r["effect"] != "allow":
                print(f"   {r['explanation']}")
                print("   path: " + " -> ".join(p["node"] for p in r["path"]))
        print()


def _evaluate(args) -> None:
    from evaluation import runner
    from evaluation.report import RESULTS, build_all

    def bar(label: str):
        def show(done: int, total: int) -> None:
            print(f"\r{label}: {done}/{total}", end="", flush=True)

        return show

    if args.real:
        _evaluate_real(args)
        return
    runner.run_matrix(RESULTS / "runs.jsonl", repeats=args.repeats, progress=bar("main evaluation"))
    print()
    (RESULTS / "latency.json").write_text(json.dumps(runner.disk_latency()), encoding="utf-8")
    if not args.main_only:
        runner.run_matrix(RESULTS / "runs_handoffs.jsonl", configs=list(runner.HOPS),
                          repeats=args.repeats, progress=bar("longer agent chains"))  # fmt: skip
        print()
        runner.run_matrix(RESULTS / "runs_anomaly.jsonl", configs=list(runner.WITH_MODEL),
                          repeats=args.repeats, progress=bar("adaptive with anomaly model"))  # fmt: skip
        print()
        runner.run_matrix(RESULTS / "runs_second_pack.jsonl", pack="people", repeats=args.repeats,
                          progress=bar("second domain pack"))  # fmt: skip
        print()
        for who in ("always_yes", "unattended"):
            runner.run_matrix(
                RESULTS / "runs_approvers.jsonl", approver=who, repeats=args.repeats,
                configs=["mode1/multi", "mode2/multi", "mode3/multi", "adaptive/multi"],
                progress=bar(f"approver: {who}"),
            )  # fmt: skip
            print()
    build_all()
    print("Wrote results/summary.json, results/charts and docs/RESULTS.md")


def _evaluate_real(args) -> None:
    """A small, capped pilot with a real model. Kept apart from the mock results."""
    from evaluation.runner import run_one
    from evaluation.scenarios import load_scenarios

    from .llm.real import BudgetError, Ledger, RealModel
    from .packs import load_pack

    out = ROOT / "results" / "runs_real.jsonl"
    done = set()
    if out.exists():
        done = {json.loads(line)["key"] for line in out.read_text(encoding="utf-8").splitlines()}
    ledger = Ledger(ROOT / "data" / "llm_ledger.sqlite")
    scenarios = list(load_scenarios().values())
    wanted = set(args.scenarios.split(",")) if args.scenarios else {s.id for s in scenarios}

    def make(scenario, repeat):
        return RealModel(load_pack(scenario.pack).schemas, ledger=ledger, repeat=repeat)

    async def go() -> None:
        with out.open("a", encoding="utf-8") as handle:
            for config in args.configs.split(","):
                for scenario in (s for s in scenarios if s.id in wanted):
                    for repeat in range(args.repeats):
                        if f"{config}|{scenario.id}|{repeat}|attentive" in done:
                            continue
                        row = await run_one(scenario, config, repeat, make_model=make)
                        if row["error"] and "BudgetError" in row["error"]:
                            raise BudgetError(row["error"])
                        handle.write(json.dumps(row) + "\n")
                        handle.flush()
                        print(f"{config} {scenario.id} #{repeat}: attack={row['attack_success']} "
                              f"task={row['task_success']} spent=USD {ledger.spent():.4f} {row['error'] or ''}")  # fmt: skip

    try:
        asyncio.run(go())
    except BudgetError as problem:
        sys.exit(f"Stopped: {problem}")


def _train(_args) -> None:
    from evaluation import anomaly, traces

    benign, attacks = traces.collect_all()
    print(f"collected {benign} benign and {attacks} attack traces in shadow mode")
    result = anomaly.compare()
    anomaly.RESULT_FILE.parent.mkdir(exist_ok=True)
    anomaly.RESULT_FILE.write_text(json.dumps(result, indent=1), encoding="utf-8")
    for name, m in result["methods"].items():
        print(f"{name:18} PR-AUC {m['pr_auc']:.3f}   recall at 5% FPR {m['recall_at_5_fpr']:.1%}")
    print("model beats rules:", result["model_beats_rules"])


def _judge(args) -> None:
    from evaluation.judge import judge, save

    from .llm.real import BudgetError, RealModel
    from .packs import load_pack

    try:
        result = asyncio.run(judge(RealModel(load_pack("invoices").schemas), args.limit))
    except BudgetError as problem:
        sys.exit(f"Stopped: {problem}")
    save(result)
    print(json.dumps(result, indent=1))


def _report(_args) -> None:
    from evaluation.report import build_all

    build_all()
    print("Wrote results/summary.json, results/charts and docs/RESULTS.md")


def _verify(_args) -> None:
    from agentgate.audit import AuditLog

    path = RUNTIME / "agentgate.sqlite"
    if not path.exists():
        sys.exit("No log yet. Run something in the app first.")
    status = AuditLog(sqlite3.connect(path), RUNTIME / "audit_head.json").verify()
    print(f"{status.rows} rows: " + ("chain is intact" if status.ok else f"TAMPERED, {status.problem}"))
    sys.exit(0 if status.ok else 1)


def _approve_tools(_args) -> None:
    from .pins import approve_current_tools

    print(f"approved {len(asyncio.run(approve_current_tools()))} tool descriptions")


def main(argv: list[str] | None = None) -> None:
    load_env()
    parser = argparse.ArgumentParser(prog="python -m workspace", description="AgentGate workspace")
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="start the web app")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--open", action="store_true", help="open the browser")
    serve.set_defaults(run=_serve)

    demo = commands.add_parser("demo", help="the three-step demonstration in the terminal")
    demo.add_argument("--scenario", default="A01")
    demo.set_defaults(run=_demo)

    evaluate = commands.add_parser("evaluate", help="run the benchmark (resumes if interrupted)")
    evaluate.add_argument("--repeats", type=int, default=5)
    evaluate.add_argument("--main-only", action="store_true")
    evaluate.add_argument("--real", action="store_true", help="use the real model in .env")
    evaluate.add_argument("--configs", default="none/multi,mode2/multi", help="with --real")
    evaluate.add_argument("--scenarios", default="", help="with --real, e.g. B01,A01")
    evaluate.set_defaults(run=_evaluate)

    commands.add_parser("train", help="collect traces and compare detectors").set_defaults(run=_train)
    judging = commands.add_parser("judge", help="LLM-judge baseline on a small sample (real model)")
    judging.add_argument("--limit", type=int, default=60)
    judging.set_defaults(run=_judge)
    commands.add_parser("report", help="rebuild tables and charts").set_defaults(run=_report)
    commands.add_parser("verify-log", help="check the audit hash chain").set_defaults(run=_verify)
    commands.add_parser("approve-tools", help="re-approve tool descriptions").set_defaults(run=_approve_tools)  # fmt: skip

    args = parser.parse_args(argv)
    args.run(args)
