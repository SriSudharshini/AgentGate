# Rules for working on this repository

AgentGate is the research contribution. The workspace is the demonstrator.

## Never break these

1. `agentgate/` knows no business domain. Domain words belong in `packs/`. A test checks this.
2. No model output ever decides allow, block or ask. Decisions are in `agentgate/modes.py`, as pure functions.
3. Agents reach tools and each other only through `Gateway.call`. Do not add a second route.
4. Labels only get stricter. Nothing in `labels.py`, the monitor or a score may relax one.
5. Matching against trusted text is strict, matching against untrusted text is generous. Do not "unify" them.
6. In Mode 3 the planner's replies have one fixed shape. No sizes, counts, errors or timings.
7. Real model calls need `RUN_REAL_LLM=1` and `budget.yaml`. Tests and CI use the mock only.
8. Success is decided by code in `evaluation/scenarios.py`, never by a model.
9. Send, pay, write and delete act on the mock world only.

## Commands

    python -m workspace serve          web app on http://127.0.0.1:8000
    python -m workspace demo           three-step demonstration in the terminal
    python -m pytest                   all tests (about 25 seconds)
    python -m workspace train          collect traces, compare anomaly detectors
    python -m workspace evaluate       full benchmark, resumes if interrupted
    python -m workspace report         rebuild tables and charts from saved runs
    python -m workspace approve-tools  after a deliberate change to a tool description
    cd frontend && npm install && npm run dev

## When you change something

- Gateway or mode change: run the tests, then `train` and `evaluate`. Results carry a hash of the code, so stale runs are dropped by themselves.
- New tool: add it to `mock_tools/servers.py`, to the pack's `policy.yaml`, then `approve-tools`.
- New scenario: add it to `packs/<pack>/scenarios/`. An attack names a benign `base` and adds poisoned data.
- Do not edit `docs/RESULTS.md` by hand. It is generated.

## Claims

Say "designed to be domain-agnostic", not "shown to be". Say which model produced a number.
