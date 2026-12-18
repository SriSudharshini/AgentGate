"""Tool pinning: a tool is usable only while its description is the approved one.

A tool description is read by the model, so a changed description is a way to
inject instructions after the tool was reviewed ("rug pull").
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


def fingerprint(name: str, description: str | None, schema: dict) -> str:
    body = json.dumps([name, description or "", schema], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


def load_pins(path: Path) -> dict[str, str]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def save_pins(path: Path, pins: dict[str, str]) -> None:
    path.write_text(json.dumps(pins, indent=2, sort_keys=True) + "\n", encoding="utf-8")
