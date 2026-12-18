# AgentGate

**Adaptive information-flow control for multi-agent LLM systems, as an MCP gateway.**

AI agents read untrusted emails and web pages, and they can also send mail and move money. An attacker can hide instructions in what they read. AgentGate does not try to spot the attack. It labels every piece of data, follows the labels through tools and between agents, and checks each consequential action before it runs.

![Attack success, task success and false blocks by configuration](results/charts/main_comparison.png)

## Run it

**Windows:** double-click `run.bat`. The first run installs the Python packages, which takes a few minutes. The app then opens in your browser at http://127.0.0.1:8000, or the next free port if another program uses 8000. Keep the black window open while you use it.

**Linux or macOS:** `./run.sh`

**Docker:** `docker compose up --build`

You need Python 3.10 or newer. You do not need Node.js, a GPU, an API key or any money: by default everything runs offline on a mock model.

In the app, press **1. No defence**, **2. AgentGate on**, **3. Labels dropped at handoff**. That is the whole idea in three clicks.

## Commands

On Windows put `run.bat` in front, on Linux or macOS `./run.sh`.

| Command | What it does |
|---|---|
| (none) | Start the web app |
| `demo` | The three steps in the terminal |
| `evaluate` | The full benchmark, about 4 minutes. Resumes if interrupted |
| `train` | Collect traces and compare the anomaly detectors |
| `judge` | LLM-judge baseline on a small sample. Needs a real model |
| `report` | Rebuild tables and charts from saved runs |
| `verify-log` | Check the audit log's hash chain |

Tests: install `requirements-dev.txt`, then `python -m pytest`.

## What is in it

- **Three enforcement modes.** Session taint, value provenance, and handle-based quarantine, plus adaptive switching and shadow mode.
- **Three agents and a single-agent variant.** They can only reach tools and each other through the gateway.
- **A benchmark.** 15 benign and 20 attack scenarios, 15 configurations, 5 repeats: 2,625 runs, judged by code.
- **A drop-in proxy.** `python -m agentgate.proxy gateway.example.yaml` protects an existing MCP client without changing it. Tested with the MCP SDK client and the MCP Inspector command line.
- **A proof and a tester** for Mode 3, an anomaly-detection study, a hash-chained log and a web dashboard.

## Main results

Multi-agent, mock model. Full tables with intervals are in [docs/RESULTS.md](docs/RESULTS.md).

| Configuration | Attacks that succeed | Benign tasks completed | Wanted actions stopped or questioned |
|---|---|---|---|
| No defence | 100% | 100% | 0% |
| Tool filtering | 65% | 100% | 0% |
| Mode 1, session taint | 0% | 100% | 86% |
| Mode 2, value provenance | 15% | 93% | 24% |
| Mode 3, handles | 0% | 100% | 27% |
| Adaptive | 10% | 93% | 29% |
| Mode 2 with label passing off | 90% | 100% | 0% |

**What these numbers are.** The mock model obeys every injection it can see. The table measures the gateway against a worst-case model. It does not show how real LLMs behave. With 20 attack scenarios, 0% still allows a true rate of up to about 14%.

## Use a real model

1. Copy `.env.example` to `.env`, set `RUN_REAL_LLM=1`, the model name and the key. Any OpenAI-compatible API works, including a local Ollama server, which is free.
2. Copy `budget.example.yaml` to `budget.yaml` and enter the current prices and your cap.
3. Try a small pilot first: `run.bat evaluate --real --repeats 1 --scenarios B01,A01`. Results go to `results/runs_real.jsonl`, apart from the mock results.

The code stops before a call that could pass the cap, caches replies, and never writes the key to disk.

## Protect another MCP client

Give your client this server entry instead of its real servers, and list the real ones in the YAML file:

```json
{ "command": "python", "args": ["-m", "agentgate.proxy", "gateway.example.yaml"], "cwd": "<this folder>" }
```

## Documents

- [Architecture](docs/ARCHITECTURE.md)
- [Threat model and known limits](docs/THREAT_MODEL.md)
- [Mode 3 proof](docs/PROOF.md)
- [Results](docs/RESULTS.md)
- [Requirement checklist against the project context file](docs/REQUIREMENTS.md)
- [Demonstration and viva notes](docs/DEMO_AND_VIVA.md)
- [Resume wording](docs/RESUME.md)

## Positioning

Information-flow control for agents is an active field, and this project does not claim the idea is new. Closest work: FIDES, CaMeL, RTBAS, ARM, APPA and PACE. AgentGate is designed to be domain-agnostic. The evaluation covers one invoice workflow and a four-scenario second pack, and does not show that it is.

All data is synthetic. Every send, payment and deletion happens inside a mock office.
