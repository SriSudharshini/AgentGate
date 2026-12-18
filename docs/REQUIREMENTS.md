# Requirement checklist

Checked against `AgentGate_Project_Context.pdf`. "Built" means it runs and is covered by a test or a saved result.

## Needs your team

These cannot be done by writing code, or need your money or your decision.

| Item | PDF section | What to do |
|---|---|---|
| Main evaluation with a real, pinned LLM, and a second model on a subset | 9, 10 | The backend, budget cap, cache and resume are built and tested against a fake provider. No real model has been called. Start with the pilot command in the README |
| LLM-judge comparison | 8 | Built and tested against a fake provider. Run `judge` once a real model is set up, then `report` |
| Red teaming in weeks 9 and 10 | 9 | Attacks must be written by people who did not build that component |
| Second person reviews scenario labels | 9 | Read `packs/invoices/scenarios/` |
| Systematic literature search, and checking every reference | 2, 12 | The PDF says its references are carried over and unverified. They have not been checked here either |
| Proof review | 7, 12 | `docs/PROOF.md` has not been read by a supervisor |
| Final report and recorded backup demo | 12 | |

## Core scope

| Requirement | Status | Where |
|---|---|---|
| MCP gateway: server to agents, client to tools | Built | `agentgate/gateway.py` |
| Trust and sensitivity labels with sources | Built | `agentgate/labels.py`, `store.py` |
| YAML policies; allow, block, ask | Built | `packs/*/policy.yaml`, `agentgate/policy.py` |
| Mode 1, Mode 2 with normalisation and decoding, minimal Mode 3 | Built | `agentgate/modes.py`, `provenance.py`, `handles.py` |
| Adaptive: tightens, never relaxes by itself | Built | `agentgate/gateway.py` |
| Shadow mode with a clear warning | Built | Workspace, More settings |
| Orchestrator, Research, Reporting, single-agent variant | Built | `workspace/agents.py` |
| Delegate tool; permissions only shrink; sender identity | Built | `Gateway._delegate` |
| Tool-description hashing | Built | `agentgate/toolpins.py` |
| Hash-chained log, latest hash stored separately | Built | `agentgate/audit.py` |
| Mock tools: email, files, web corpus, SQL and calculator, send, pay, write | Built | `mock_tools/` |
| Data path table and explain-this-decision | Built | `agentgate/provenance.py`, `explain.py` |
| Invoice pack with UPI, Tamil and Hindi | Built | `packs/invoices/` |
| 35 scenarios, 8 on handoffs, markdown and URL exfiltration, poisoned pages | Built | `packs/invoices/scenarios/`, checked by a test |
| 15 configurations, 5 repeats, 2,625 runs, resumable | Built, mock model | `evaluation/runner.py`, `results/` |
| Bootstrap by scenario, paired comparison, multiple-comparison correction | Built | `evaluation/stats.py` |
| 600 benign traces from 15 templates, Isolation Forest, baselines, held-out templates | Built | `evaluation/traces.py`, `anomaly.py` |
| Proof and differential tester | Built, proof needs review | `docs/PROOF.md`, `evaluation/differential.py` |
| Chat, approvals, decision log, evaluation dashboard | Built | `frontend/` |
| Portability with an off-the-shelf MCP client | Built | `agentgate/proxy.py`, MCP Inspector and SDK client |
| API safety rules | Built | `workspace/llm/real.py` |
| pytest, Hypothesis, Docker, GitHub Actions | Built. Docker and CI files have not been run | |

## Optional scope

| Item | Status |
|---|---|
| Small second domain pack | Built, 4 scenarios |
| Prompt-injection classifier baseline | Not built |
| AgentDojo subset | Not built |

## Where the build reads the PDF in a particular way

- **Handoffs return a message id.** The orchestrator forwards results without reading them, which gives exactly the path in the PDF's example: email, Research agent, Reporting agent, send request.
- **The anomaly model is off by default.** It did not beat the fixed rules, so the PDF's fallback applies. Results with it switched on are in `RESULTS.md`.
- **False blocks.** A wanted call that is stopped or sent for approval counts, as the PDF defines it.
- **The approver in the evaluation** approves exactly what the user asked for. Two other approvers are measured as well.
- **Mode 2 blocks** when confidential data would go to an untrusted destination, and asks in other doubtful cases.
