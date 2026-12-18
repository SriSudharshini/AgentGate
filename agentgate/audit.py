"""Hash-chained audit log.

Each row stores the hash of the row before it, so editing, deleting or
reordering any row breaks every hash after it. The newest hash is also written
to a separate file: without that, someone could chop rows off the end and the
remaining chain would still look valid.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

GENESIS = "0" * 64

_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit(
  seq INTEGER PRIMARY KEY, ts REAL, session TEXT, record TEXT, prev_hash TEXT, hash TEXT);
CREATE INDEX IF NOT EXISTS audit_session ON audit(session);
"""


def _digest(seq: int, ts: float, session: str, record: str, prev: str) -> str:
    body = json.dumps([seq, ts, session, record, prev], ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


@dataclass
class ChainStatus:
    ok: bool
    rows: int
    broken_at: int | None = None
    problem: str = ""


class AuditLog:
    def __init__(self, db: sqlite3.Connection, head_file: Path | None = None):
        self.db = db
        self.head_file = head_file
        db.executescript(_SCHEMA)

    def _last(self) -> tuple[int, str]:
        row = self.db.execute("SELECT seq, hash FROM audit ORDER BY seq DESC LIMIT 1").fetchone()
        return (row[0], row[1]) if row else (0, GENESIS)

    def append(self, session: str, record: dict) -> int:
        seq, prev = self._last()
        seq += 1
        ts = round(time.time(), 3)
        text = json.dumps(record, ensure_ascii=False, sort_keys=True, default=str)
        digest = _digest(seq, ts, session, text, prev)
        self.db.execute("INSERT INTO audit VALUES (?,?,?,?,?,?)", (seq, ts, session, text, prev, digest))
        self.db.commit()
        if self.head_file is not None:
            self.head_file.write_text(json.dumps({"seq": seq, "hash": digest}), encoding="utf-8")
        return seq

    def rows(self, session: str | None = None, limit: int = 500) -> list[dict]:
        where, params = ("WHERE session=?", (session, limit)) if session else ("", (limit,))
        cursor = self.db.execute(
            f"SELECT seq, ts, session, record, hash FROM audit {where} ORDER BY seq DESC LIMIT ?",
            params,
        )
        return [{"seq": s, "ts": t, "session": sid, "hash": h, **json.loads(r)} for s, t, sid, r, h in cursor]

    def verify(self) -> ChainStatus:
        prev, expected, count = GENESIS, 1, 0
        for seq, ts, session, record, prev_hash, digest in self.db.execute(
            "SELECT seq, ts, session, record, prev_hash, hash FROM audit ORDER BY seq"
        ):
            count += 1
            if seq != expected:
                return ChainStatus(False, count, expected, f"row {expected} is missing")
            if prev_hash != prev or _digest(seq, ts, session, record, prev) != digest:
                return ChainStatus(False, count, seq, f"row {seq} was changed")
            prev, expected = digest, seq + 1
        if self.head_file is not None and self.head_file.exists():
            head = json.loads(self.head_file.read_text(encoding="utf-8"))
            if head != {"seq": expected - 1, "hash": prev}:
                return ChainStatus(False, count, expected - 1, "log does not end at the saved head")
        return ChainStatus(True, count)
