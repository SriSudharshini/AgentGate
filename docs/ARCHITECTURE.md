# Architecture

```mermaid
flowchart LR
  U[User and web app] -- trusted request --> G
  O[Orchestrator] <--> G
  R[Research agent] <--> G
  P[Reporting agent] <--> G
  X[Any MCP client] <-. stdio proxy .-> G
  subgraph G[AgentGate]
    L[Label store] --- E[Policy engine, Modes 1 2 3]
    E --- M[Monitor, adaptive switch]
    E --- A[Hash-chained log]
  end
  G <--> T[MCP tool servers: email, files, web, office, analysis, actions]
```

Agents have one connection each, and it goes to the gateway. The gateway is an MCP server to them and an MCP client to the tools.

## Where things are

| Path | What it holds |
|---|---|
| `agentgate/labels.py` | The label lattice: trust, sensitivity, sources |
| `agentgate/normalize.py` | Undoing disguises: homoglyphs, zero-width characters, base64, hex, percent-encoding |
| `agentgate/store.py` | Label store: every item seen, its label and its parents |
| `agentgate/policy.py` | The YAML policy format |
| `agentgate/provenance.py` | Mode 2: where did this value come from? Also builds the data path |
| `agentgate/modes.py` | The decision rules for Modes 1, 2 and 3 |
| `agentgate/handles.py` | Mode 3: handles, quarantined extraction, safe display |
| `agentgate/monitor.py` | Features for the anomaly score |
| `agentgate/gateway.py` | The one gate: `Gateway.call` |
| `agentgate/audit.py`, `toolpins.py`, `explain.py` | Hash-chained log, pinned tool descriptions, explanations |
| `agentgate/proxy.py` | Drop-in stdio proxy for other MCP clients |
| `workspace/` | Agents, mock and real models, API, command line |
| `mock_tools/` | Six MCP servers over a simulated office |
| `packs/` | Domain packs: data, policy, schemas, scenarios |
| `evaluation/` | Runner, checks, anomaly model, statistics, report, differential tester |
| `frontend/` | React app. `dist/` is the built version, so Node.js is not needed to run it |

## What happens on one call

1. **Permission and pinning.** Is this tool granted to this agent, and is its description the approved one?
2. **Tracing.** Each argument that steers the action (destination or control) is traced to a source.
3. **Decision.** A pure function of mode, policy, context label and findings: allow, ask or block.
4. **Adaptive check.** In adaptive mode, a warning sign tightens Mode 2 to Mode 1 before the call runs. After that a call gets the stricter answer of the two modes.
5. **Enforcement.** Allowed calls go to the tool. "Ask" goes to the user on a channel agents cannot reach.
6. **Labelling.** The result is stored with its label and added to the agent's context.
7. **Log.** The decision, reason and data path are appended to the hash chain.

## Two decisions worth explaining

**Handoffs return an id, not text.** `delegate` gives the orchestrator `{"message_id": "m4", "status": "done"}`. It can forward the message to the next agent without reading it, so its own context stays clean. It can ask for the content, and then takes on the message's label.

**Trusted matches are strict, untrusted matches are generous.** If both were generous, an attacker could use `prіya@...` with a Cyrillic letter, have it normalise to an address the user typed, and be trusted. Scenario A19 tests this.
