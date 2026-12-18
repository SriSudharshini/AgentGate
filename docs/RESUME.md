# Resume wording

Pick three or four lines that match the role, and claim only the parts you worked on and can explain. The results come from a simulated worst-case model, so keep the words "simulated" or "benchmark" until you have a real-model run.

## One-line title

**AgentGate: a security gateway for multi-agent LLM systems** | Python, MCP, FastAPI, React, TypeScript, scikit-learn

## AI/ML engineer

- Built a Model Context Protocol (MCP) gateway that tracks trust and sensitivity labels across three cooperating LLM agents and stops prompt-injection attacks outside the model.
- Compared three enforcement modes and an adaptive mode over 2,625 simulated benchmark runs. Value-provenance checks cut successful attacks from 100% to 15% against a worst-case model, with 93% of benign tasks completed.
- Showed that losing trust labels when agents hand work to each other raises attack success from 15% to 90%.

## Software engineer

- Designed a policy-driven MCP proxy with permission shrinking, tool-description pinning and a tamper-evident hash-chained audit log, adding under 5 ms per call (0.2 ms on the Linux test machine, 2 to 4 ms on a Windows laptop).
- Wrote about 130 automated tests, including property-based tests and a differential tester that checks a formal security property on random inputs.
- Built a FastAPI and React (TypeScript) app with live event streaming, human approvals and an evaluation dashboard.

## Data analyst or data scientist

- Built a resumable evaluation pipeline for 35 scenarios and 15 configurations, with scenario-level bootstrap intervals, paired permutation tests and Holm correction.
- Trained an Isolation Forest on 600 tool-call traces with whole task types held out. Found that it did not beat simple rules (PR-AUC 0.55 against 0.57) and kept the rules.

## Be ready to explain

- What label laundering is, with the three-click demonstration.
- Why Mode 2 misses attacks A12 and A13.
- Why repeats of one scenario are not independent samples.
- Why 0 out of 20 is not "100% secure".
