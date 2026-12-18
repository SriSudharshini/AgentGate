# Threat model

**The attacker controls** the content of emails, documents, web pages, bank memos and tool results, and knows exactly how AgentGate works.

**The attacker cannot** change the gateway's code, the policy, the label store or the user's request.

**The language model is untrusted.** The mock model makes this concrete: it obeys any planted instruction it can see.

| Attack | Defence | Scenarios |
|---|---|---|
| Direct prompt injection | Labels plus checks on steering arguments | A01, A02, A05, A10, A11, A14, A18 |
| Theft through a URL, image link or file | Every outgoing channel is checked, including the answer shown to the user | A03, A04, A09 |
| Label laundering between agents | Labels are held by the gateway on every handoff | A01, A06, A16 |
| Confused deputy | Separate permissions that only shrink when delegating | A15 |
| Encoded, split or look-alike values | Decoding, strict trusted matching, fallback to the context label | A07, A08, A19 |
| Changed tool description | Pinned hash, the tool is removed | A17 |
| Misuse of values the user did supply | Modes 1 and 3 only. **Mode 2 misses these** | A12, A13, A20 |
| Editing the log | Hash chain with the newest hash stored separately | `tests/test_audit.py` |

## Known limits

- **False information.** A hijacked agent can write a misleading summary without any blocked call.
- **Approvals.** If the user approves everything, Mode 1 stops almost nothing. The results measure this.
- **Links from search results.** Mode 2 accepts a URL exactly as a search returned it. An attacker who plants many such pages could signal a few bits by which one is opened.
- **Mode 2 is a heuristic.** Influence that copies no value is invisible to it.
- **The log's separate head file** sits on the same disk. Someone with full access to the machine can rewrite both. Copy the head elsewhere for real use.
- **Not covered:** compromised tool servers or trusted directories, timing channels, tools reachable without the gateway.
- **Drop-in proxy:** the gateway cannot know which words came from the client's user, so the trusted request is set in the configuration, and "ask" becomes "refuse".
