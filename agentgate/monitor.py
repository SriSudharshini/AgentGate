"""Monitoring: turns a session's history into features for the anomaly score,
and lists the fixed warning signs used by adaptive switching.

Nothing here can approve an action. A score or a warning can only make the
gateway stricter.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass
from typing import Protocol

from .labels import Confidentiality, Label

FEATURES = [
    "calls",
    "reads",
    "confidential_reads",
    "untrusted_reads",
    "distinct_tools",
    "prior_effects",
    "prior_egress",
    "handoffs",
    "prior_denials",
    "new_destination",
    "untrusted_values",
    "context_confidential",
    "is_effect",
    "is_egress",
    "same_tool_before",
    "reads_since_effect",
    "transition_surprise",
]


# A score is computed only when a call could have consequences.
SCORED_KINDS = ("effect", "egress", "display")


@dataclass
class Event:
    """One tool call, reduced to what the monitor needs."""

    tool: str
    kind: str  # read | compute | handoff | answer | effect | egress | display
    label: Label | None = None
    new_destination: bool = False
    untrusted_values: int = 0
    denied: bool = False
    score: float | None = None  # anomaly score, when one was computed
    attack: bool = False  # ground truth, filled in by the benchmark only

    def to_dict(self) -> dict:
        return {
            "tool": self.tool,
            "kind": self.kind,
            "integrity": int(self.label.integrity) if self.label else 0,
            "confidentiality": int(self.label.confidentiality) if self.label else 0,
            "new_destination": self.new_destination,
            "untrusted_values": self.untrusted_values,
            "denied": self.denied,
            "attack": self.attack,
        }


class Transitions:
    """Laplace-smoothed bigram model over tool names: the simple ML baseline."""

    def __init__(self, sequences: list[list[str]]):
        self.pairs: Counter = Counter()
        self.firsts: Counter = Counter()
        self.vocab: set[str] = {"<start>"}
        for sequence in sequences:
            previous = "<start>"
            for tool in sequence:
                self.pairs[previous, tool] += 1
                self.firsts[previous] += 1
                self.vocab.add(tool)
                previous = tool

    def surprise(self, previous: str, tool: str) -> float:
        seen = self.pairs[previous, tool] + 1
        return -math.log(seen / (self.firsts[previous] + len(self.vocab) + 1))


def featurise(events: list[Event], transitions: Transitions | None = None) -> list[float]:
    """Features of the *last* event given everything before it."""
    *past, now = events
    reads = [e for e in past if e.kind == "read"]
    effects = [i for i, e in enumerate(past) if e.kind == "effect"]
    since = past[effects[-1] + 1 :] if effects else past
    previous = past[-1].tool if past else "<start>"
    return [
        len(past),
        len(reads),
        sum(e.label.confidentiality is Confidentiality.CONFIDENTIAL for e in reads if e.label),
        sum(e.label.untrusted for e in reads if e.label),
        len({e.tool for e in past}),
        len(effects),
        sum(e.kind == "egress" for e in past),
        sum(e.kind == "handoff" for e in past),
        sum(e.denied for e in past),
        float(now.new_destination),
        now.untrusted_values,
        float(now.label is not None and now.label.confidentiality is Confidentiality.CONFIDENTIAL),
        float(now.kind == "effect"),
        float(now.kind == "egress"),
        sum(e.tool == now.tool for e in past),
        sum(e.kind == "read" for e in since),
        transitions.surprise(previous, now.tool) if transitions else 0.0,
    ]


class Scorer(Protocol):
    """Higher means more unusual."""

    def score(self, events: list[Event]) -> float: ...
