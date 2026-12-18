"""The decision rules. Pure functions: same inputs, same answer, no model involved."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

from .labels import Confidentiality, Label
from .policy import Mode, SinkRule
from .provenance import Finding


class Effect(IntEnum):
    ALLOW = 0
    ASK = 1
    BLOCK = 2


@dataclass
class Decision:
    effect: Effect
    reason: str
    finding: Finding | None = None


ALLOW = Decision(Effect.ALLOW, "no_rule_violated")


def decide(
    mode: Mode,
    sink: SinkRule,
    context: Label,
    findings: list[Finding],
    payload: Confidentiality,
) -> Decision:
    if mode is Mode.OFF:
        return Decision(Effect.ALLOW, "enforcement_off")
    if mode is Mode.TAINT:
        return _session_taint(sink, context, findings)
    if mode is Mode.HANDLES:
        return _handles(sink, context, findings)
    return _value_provenance(sink, context, findings, payload)


def _steering(findings: list[Finding]) -> list[Finding]:
    return [f for f in findings if f.role in ("destination", "control")]


def _session_taint(sink: SinkRule, context: Label, findings: list[Finding]) -> Decision:
    """Mode 1: once the agent has seen untrusted data, every risky tool needs approval."""
    if not context.untrusted:
        return ALLOW
    if sink.kind != "effect":
        # Fetching or displaying can only leak, so it is risky only with something to leak.
        if context.confidentiality < Confidentiality.CONFIDENTIAL or not findings:
            return ALLOW
    worst = next((f for f in _steering(findings) if f.label.untrusted), None)
    return Decision(Effect.ASK, "session_tainted", worst)


def _value_provenance(
    sink: SinkRule, context: Label, findings: list[Finding], payload: Confidentiality
) -> Decision:
    """Mode 2: only arguments that come from untrusted data are a problem."""
    suspicious = [f for f in _steering(findings) if f.label.untrusted]
    if not suspicious:
        return ALLOW
    destination = next((f for f in suspicious if f.role == "destination"), None)
    if sink.kind != "effect":
        if context.confidentiality < Confidentiality.CONFIDENTIAL:
            return ALLOW
        return Decision(Effect.BLOCK, "untrusted_url_with_private_context", destination)
    if destination and sink.carries_data and payload is Confidentiality.CONFIDENTIAL:
        return Decision(Effect.BLOCK, "confidential_data_to_untrusted_destination", destination)
    return Decision(Effect.ASK, "untrusted_value_in_argument", destination or suspicious[0])


def _handles(sink: SinkRule, context: Label, findings: list[Finding]) -> Decision:
    """Mode 3: the planner never saw untrusted content, so its literals are trusted.

    A handle in a steering argument would let untrusted content choose what
    happens, so it needs the user. If untrusted text ever reached the planner the
    assumption behind the guarantee is gone, and we refuse outright.
    """
    if context.untrusted:
        return Decision(Effect.BLOCK, "planner_context_not_clean")
    bad = next((f for f in _steering(findings) if f.basis == "handle"), None)
    if bad:
        return Decision(Effect.ASK, "handle_in_steering_argument", bad)
    return ALLOW
