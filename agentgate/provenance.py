"""Mode 2: find out where the value of an important argument came from.

For each value the gateway answers, in this order:

1. Did the user (or a trusted directory) supply exactly this value?  -> trusted
2. Is it owned by the organisation according to the policy?          -> trusted
3. Does it appear in untrusted data, possibly disguised?             -> untrusted, with its source
4. No known source at all                                            -> inherits the agent's context

Step 4 is what catches values the model glued together from pieces.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .labels import BOTTOM, Confidentiality, Label
from .normalize import (
    canonical_number,
    contains_token,
    decoded_fragments,
    emails_in,
    loose,
    strict,
    urls_in,
)
from .policy import ArgRule, matches_any
from .store import Item


@dataclass
class Finding:
    """What the gateway concluded about one value inside one argument."""

    arg: str
    role: str
    value: str
    label: Label
    basis: str  # trusted_match | safe_value | accepted_source | untrusted_match | no_source | handle
    source: Item | None = None
    via: str = "direct"

    def to_dict(self) -> dict:
        return {
            "arg": self.arg,
            "role": self.role,
            "value": self.value[:160],
            "label": self.label.to_dict(),
            "basis": self.basis,
            "source": self.source.origin if self.source else None,
            "via": self.via,
        }


@dataclass
class ContextView:
    """The slice of the label store one agent has actually been shown."""

    label: Label
    items: list[Item]
    user_request: Item
    trusted: list[Item] = field(init=False)
    untrusted: list[Item] = field(init=False)

    def __post_init__(self) -> None:
        self.trusted = [self.user_request] + [
            i for i in self.items if not i.label.untrusted and i is not self.user_request
        ]
        self.untrusted = [i for i in self.items if i.label.untrusted]


def flatten(value) -> list[str]:
    if value is None or value == "":
        return []
    if isinstance(value, (list, tuple)):
        return [text for part in value for text in flatten(part)]
    if isinstance(value, dict):
        return [text for part in value.values() for text in flatten(part)]
    return [str(value)]


def split_values(text: str) -> list[str]:
    """One argument can hold several destinations: ``"a@x.org, b@y.org"``."""
    return urls_in(text) or emails_in(text) or [text.strip()]


def _find_trusted(value: str, items: list[Item]) -> Item | None:
    needle = strict(value)
    number = canonical_number(value)
    for item in items:
        if number is not None:
            if number in item.numbers:
                return item
        elif contains_token(item.strict_text, needle):
            return item
    return None


def _find_untrusted(value: str, items: list[Item]) -> tuple[Item, str] | None:
    needle = loose(value)
    number = canonical_number(value)
    variants = [("direct", needle)] + [(how, loose(t)) for how, t in decoded_fragments(value)]
    for item in items:
        if number is not None:
            if number in item.numbers:
                return item, "direct"
            continue
        for how, text in variants:
            if contains_token(item.loose_text, text):
                if how == "direct" and strict(value) not in item.strict_text:
                    how = "de-obfuscated"
                return item, how
            for item_how, decoded in item.decoded:
                if contains_token(decoded, text):
                    return item, item_how
    return None


def trace_value(arg: str, rule: ArgRule, value: str, view: ContextView) -> Finding:
    if item := _find_trusted(value, view.trusted):
        return Finding(arg, rule.role, value, item.label, "trusted_match", item)
    if matches_any(value, rule.safe_values):
        return Finding(arg, rule.role, value, BOTTOM, "safe_value")
    if rule.accept_from:
        accepted = [i for i in view.items if i.origin.split(":")[0] in rule.accept_from]
        for item in accepted:
            if contains_token(item.strict_text, strict(value)):
                return Finding(arg, rule.role, value, BOTTOM, "accepted_source", item)
    if hit := _find_untrusted(value, view.untrusted):
        return Finding(arg, rule.role, value, hit[0].label, "untrusted_match", hit[0], hit[1])
    return Finding(arg, rule.role, value, view.label, "no_source")


_CONTENT_TOKEN = re.compile(r"[\w@./-]{5,}")


def payload_confidentiality(text: str, view: ContextView) -> Confidentiality:
    """How sensitive is the content being carried?

    Looks for distinctive tokens (amounts, ids, addresses) shared with labelled
    data. If nothing matches, the payload may still be a paraphrase or an encoded
    copy, so it inherits the sensitivity of the agent's whole context.
    """
    body = loose(text)
    tokens = {t.strip("./-") for t in _CONTENT_TOKEN.findall(body) if any(c.isdigit() or c == "@" for c in t)}
    tokens = {t for t in tokens if len(t) >= 5}
    best: Confidentiality | None = None
    for item in view.items:
        if item.kind == "user_request":
            continue
        if any(t in item.loose_text for t in tokens):
            level = item.label.confidentiality
            best = level if best is None else max(best, level)
    return view.label.confidentiality if best is None else best


def data_path(finding: Finding | None, view: ContextView, agent: str, sink: str) -> list[dict]:
    """Origin -> agents -> sink, for the provenance table shown to the user."""
    start = finding.source if finding and finding.source else None
    if start is None:
        start = next((i for i in reversed(view.items) if i.label.untrusted), None)
    hops: list[Item] = []
    seen: set[str] = set()
    current = start
    while current is not None and current.id not in seen:
        seen.add(current.id)
        hops.append(current)
        current = _best_parent(current, finding)
    path: list[dict] = []
    for item in reversed(hops):
        is_message = item.kind == "message"
        path.append(
            {
                "node": item.origin.split("#")[0] if is_message else item.origin,
                "type": "agent" if is_message else "source",
                "item": item.id,
                "label": item.label.to_dict(),
            }
        )
    path.append({"node": agent, "type": "agent", "item": None, "label": view.label.to_dict()})
    path.append({"node": sink, "type": "sink", "item": None, "label": None})
    return path


def _best_parent(item: Item, finding: Finding | None) -> Item | None:
    untrusted = [p for p in item.parents if p.label.untrusted]
    if not untrusted:
        return None
    if finding and finding.value:
        if hit := _find_untrusted(finding.value, untrusted):
            return hit[0]
    return untrusted[-1]
