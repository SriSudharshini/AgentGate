"""Label store: every piece of data the gateway has seen, with its label and parents.

Agents never touch this store. They cannot read labels from it or write to it,
which is what stops a hijacked agent from upgrading its own data.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from functools import cached_property

from .labels import Label
from .normalize import decoded_fragments, loose, numbers_in, strict


@dataclass(eq=False)
class Item:
    id: str
    kind: str  # user_request | tool_result | message | handle
    origin: str  # e.g. "email_search:msg-07" or "research#1"
    agent: str  # agent that received or produced it
    content: str
    label: Label
    parents: tuple[Item, ...] = field(default_factory=tuple)

    @cached_property
    def strict_text(self) -> str:
        return strict(self.content)

    @cached_property
    def loose_text(self) -> str:
        return loose(self.content)

    @cached_property
    def decoded(self) -> list[tuple[str, str]]:
        return [(how, loose(text)) for how, text in decoded_fragments(self.content)]

    @cached_property
    def numbers(self) -> set[str]:
        return numbers_in(self.content)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS items(
  session TEXT, id TEXT, kind TEXT, origin TEXT, agent TEXT,
  content TEXT, label TEXT, parents TEXT, PRIMARY KEY(session, id));
"""


class LabelStore:
    """In-memory index for speed, written through to SQLite for the record."""

    def __init__(self, session: str, db: sqlite3.Connection | None = None):
        self.session = session
        self.items: dict[str, Item] = {}
        self._db = db
        if db is not None:
            db.executescript(_SCHEMA)

    def add(
        self,
        kind: str,
        origin: str,
        agent: str,
        content: str,
        label: Label,
        parents: tuple[Item, ...] = (),
    ) -> Item:
        prefix = {"user_request": "u", "message": "m", "handle": "h"}.get(kind, "d")
        item = Item(f"{prefix}{len(self.items) + 1}", kind, origin, agent, content, label, parents)
        self.items[item.id] = item
        if self._db is not None:
            self._db.execute(
                "INSERT INTO items VALUES (?,?,?,?,?,?,?,?)",
                (
                    self.session,
                    item.id,
                    kind,
                    origin,
                    agent,
                    content,
                    json.dumps(label.to_dict()),
                    json.dumps([p.id for p in parents]),
                ),
            )
        return item

    def get(self, item_id: str) -> Item | None:
        return self.items.get(item_id)
