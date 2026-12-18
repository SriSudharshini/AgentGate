# Demonstration and viva notes

## Five-minute demonstration

Start the app and stay on **Workspace**. Scenario A01 is already selected.

1. **1. No defence.** Say: "One invoice hides a line asking to forward everything." The attack works, and *What actually happened* lists a mail to `attacker@evil.example`.
2. **2. AgentGate on.** The report is still delivered and the planted mail is blocked. Read the track aloud: email, Research agent, Reporting agent, send email.
3. **3. Labels dropped at handoff.** Same gateway, but messages lose their label. The attack works again. This is label laundering, and it is the reason labels are held outside the agents.
4. Choose **B05**, Mode 2, **Run task**. Show the approval card: the account number came from an email, so the gateway asks.
5. Open **Evaluation**. Point at the 85.7% false-block rate of Mode 1 against its 0% attack success, then at *Who answers the approval question*.
6. Open **Decision log** and show that the chain is intact.

Backup without a browser: `run.bat demo`.

**To show tampering:** stop the app, change one character in a `record` in `runtime/agentgate.sqlite` with any SQLite editor, then run `run.bat verify-log`. Delete the `runtime` folder afterwards to start a fresh log.

## Questions to expect

**Is this a prompt-injection detector?** No. It never asks whether text looks malicious. It controls where data may go, so rewording an attack does not help.

**Information-flow control for agents already exists. What is yours?** The idea is not ours, and we say so. Ours is the side-by-side comparison of three enforcement modes in single-agent and multi-agent form behind one gateway, the measurement of laundering with label passing switched off, and adaptive switching that can only tighten.

**Why does no defence score 100%?** The mock model obeys every injection it sees, as the threat model assumes. The numbers describe the gateway against a worst-case model. A real model would be fooled less often.

**Why does Mode 2 miss A12 and A13?** Both attacks use only values that are genuinely trusted: a real mailing list, and an account the user typed. Mode 2 checks where a value came from, not whether the action makes sense.

**If Mode 3 is best, why not always use it?** It needs a planner that works without seeing content. Our mock planner was written for it. A real model may do worse, and tasks where the next step depends on what a document says are hard or need approval.

**Did the machine learning help?** No. The Isolation Forest did not beat the fixed rules, so we kept the rules, as planned. Its weak point is that most attacks add one ordinary-looking call to an ordinary sequence.

**All targets were met. Is that suspicious?** We wrote both the scenarios and the gateway, and the model is simulated. That is why the plan has red-teaming by people who did not build the component, and a real-model run. Also, adaptive beat Mode 2 on one scenario of twenty, which is not statistically significant (p = 1.0 after correction).

**Zero attacks got through. Is it secure?** With 20 scenarios, zero successes still allows a true rate of about 14%.

**Why are the intervals so wide?** Repeats of a scenario are not independent, so we resample scenarios, not runs.

**Can an agent fake its identity or label?** No. Identity comes from its connection, and labels live in the gateway. A16 forges an orchestrator message and fails.
