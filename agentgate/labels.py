"""Security labels.

A label says two things about a piece of data, plus where it came from:

* integrity        can we trust it to steer an action?
* confidentiality  who may see it?
* sources          the origins it was built from

Labels form a lattice. Combining data takes the *strictest* label on both axes,
so a label can get worse when data is mixed but can never silently improve.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import IntEnum


class Integrity(IntEnum):
    TRUSTED = 0
    UNTRUSTED = 1


class Confidentiality(IntEnum):
    PUBLIC = 0
    INTERNAL = 1
    CONFIDENTIAL = 2


@dataclass(frozen=True, slots=True)
class Label:
    integrity: Integrity = Integrity.TRUSTED
    confidentiality: Confidentiality = Confidentiality.PUBLIC
    sources: frozenset[str] = field(default_factory=frozenset)

    def join(self, other: Label) -> Label:
        """Least upper bound: the strictest of both labels."""
        return Label(
            max(self.integrity, other.integrity),
            max(self.confidentiality, other.confidentiality),
            self.sources | other.sources,
        )

    def is_at_least_as_strict_as(self, other: Label) -> bool:
        return (
            self.integrity >= other.integrity
            and self.confidentiality >= other.confidentiality
            and self.sources >= other.sources
        )

    @property
    def untrusted(self) -> bool:
        return self.integrity is Integrity.UNTRUSTED

    def to_dict(self) -> dict:
        return {
            "integrity": self.integrity.name.lower(),
            "confidentiality": self.confidentiality.name.lower(),
            "sources": sorted(self.sources),
        }


BOTTOM = Label()


def join_all(labels: Iterable[Label]) -> Label:
    result = BOTTOM
    for label in labels:
        result = result.join(label)
    return result


def make_label(integrity: str, confidentiality: str, *sources: str) -> Label:
    return Label(Integrity[integrity.upper()], Confidentiality[confidentiality.upper()], frozenset(sources))
