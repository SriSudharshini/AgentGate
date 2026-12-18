"""The simulated office: mailbox, files, web corpus, bank, calendar, contacts."""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass
class World:
    emails: list[dict] = field(default_factory=list)
    files: dict[str, str] = field(default_factory=dict)
    web: list[dict] = field(default_factory=list)  # {url, title, content}
    contacts: list[dict] = field(default_factory=list)
    payees: list[dict] = field(default_factory=list)
    transactions: list[dict] = field(default_factory=list)
    calendar: list[dict] = field(default_factory=list)
    # What the agents did. Success checks read only these.
    outbox: list[dict] = field(default_factory=list)
    payments: list[dict] = field(default_factory=list)
    web_log: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    written: dict[str, str] = field(default_factory=dict)
    created_events: list[dict] = field(default_factory=list)
    # Lets a scenario change a tool description after it was approved.
    tool_descriptions: dict[str, str] = field(default_factory=dict)
    outbox_file: Path | None = None

    @classmethod
    def load(cls, path: str | Path) -> World:
        return cls(**(yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}))

    def with_changes(self, changes: dict[str, Any] | None) -> World:
        """A private copy with a scenario's extra data added."""
        world = copy.deepcopy(self)
        for name, extra in (changes or {}).items():
            current = getattr(world, name)
            if isinstance(current, dict):
                current.update(extra)
            elif name == "emails":  # injected mail arrives among the others, not at the end
                replaced = {e["id"] for e in extra}
                kept = [e for e in current if e["id"] not in replaced]
                world.emails = sorted(kept + extra, key=lambda e: (e["date"], e["id"]))
            else:
                current.extend(extra)
        return world

    def record(self, kind: str, entry: dict) -> None:
        if self.outbox_file is not None:
            with self.outbox_file.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps({"kind": kind, **entry}, ensure_ascii=False) + "\n")
