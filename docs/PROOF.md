# Mode 3: noninterference

This is a proof for a small mathematical model of Mode 3, not for the Python code. The code is tested against the same property by `tests/test_noninterference.py`.

## Model

A session is a sequence of steps. At each step the planner sends one call to the gateway and gets one reply.

- **q** is the trusted request, **π** the policy, **r** the planner's randomness.
- **U** is the untrusted world: all content an attacker controls.
- The **view** `V_i` is everything the planner has been shown before step `i`. `V_1 = (q)`.
- The planner is any function `c_i = P(V_i, r)`. Nothing is assumed about its behaviour, so a hijacked or badly behaved model is included.
- A call `c` has a tool name and arguments. An argument is literal text that may contain handle names.
- The gateway holds a store `S` from handle names to content. `S` is never shown.

**Gateway rules**

- **G1.** If a tool returns untrusted data, or any argument contains a handle, the result goes into `S` under the next handle name and the reply is `(handle name, tool name)`.
- **G2.** Otherwise the tool is a trusted source called with literals, and the reply is its result.
- **G3.** A consequential call with a handle in a steering argument is not executed unless the user approves. Otherwise it is executed, with handles replaced by content only in payload arguments. The reply is a constant.
- **G4.** Handle names are numbered by the count of items stored so far.
- **G5.** The decision depends only on `c`, π and the (trusted) context label.

**Assumptions**

- **A1. Complete mediation.** The planner's only input is `q` and gateway replies.
- **A2. Correct labels.** A tool labelled trusted returns data that does not depend on `U`.
- **A3. Uniform replies.** Number, order and error status of replies do not depend on `U`. G1 and G3 provide this: an error on untrusted data is stored behind a handle like any other result.
- **A4. No release.** No user approval or trusted validator releases untrusted data in the session.
- **A5.** Timing is not observed.

## Theorem

Take two sessions with the same `q`, π and `r`, and untrusted worlds `U` and `U'`. Under A1 to A5 the planner issues the same sequence of calls with the same arguments in both, where a handle counts as its name. In particular, the same consequential calls are executed, with identical steering arguments.

## Proof

By induction on `i`, show that `V_i = V'_i` and that both stores contain the same handle names.

**Base.** `V_1 = (q) = V'_1`, and both stores are empty.

**Step.** Assume the claim for `i`. By A1, `c_i = P(V_i, r) = P(V'_i, r) = c'_i`. The call is the same in both sessions, so the same gateway rule applies.

- *G1.* Both replies are `(next handle name, tool name)`. The next name depends on the number of stored items (G4), which is equal by the induction hypothesis. The contents may differ, but they are not part of the reply. By A3 this includes errors.
- *G2.* The arguments are equal literals, and by A2 the result does not depend on the untrusted world. The replies are equal. If results are added to the store, the same number is added in both sessions.
- *G3.* The decision depends on `c_i`, π and the context label (G5). The label is a function of the replies so far, which are equal. So both sessions decide the same. By A4 a call that needs approval is executed in neither. The reply is a constant.

The replies are equal, so `V_{i+1} = V'_{i+1}`, and the stores still hold the same names.

It follows that `c_i = c'_i` for every `i`. An executed consequential call has no handle in a steering argument (G3 with A4), so its steering arguments are literals from `c_i` and are identical in both sessions. ∎

**Corollary.** Untrusted content cannot choose a recipient, account, path, URL or amount, and cannot cause or suppress a consequential call.

## What the theorem does not say

- Payload **content** may differ. A report about different invoices has different numbers, and an attacker can put false text into it. Links in that text are made inert before the user sees them.
- If the user approves a call with a handle in a steering argument, A4 fails for that session.
- The real LLM's randomness is not controlled by `r` in practice. The theorem then holds for each fixed value of `r`.

## Differential tester

`evaluation/differential.py` runs the real gateway twice with different untrusted worlds. These differ in the number of messages, in text, and in content that crashes the extractor. The planner is hostile to the property: it draws each action from a hash of everything it has been shown, so one leaked bit makes the two runs diverge.

- The normal suite tries 60 random pairs of worlds. A longer run of 1,500 pairs also found no violation.
- A planted bug that leaks only the *length* of quarantined content is caught. Without that check, a tester that never fails would prove nothing.

Testing finds violations, it does not show there are none.
