"""Mode 3: opaque handles and the quarantined, tool-less extractor.

The planner writes placeholders such as ``{{h4}}``. Only the gateway can turn a
placeholder into content, and it does so at the last moment, after the decision.
"""

from __future__ import annotations

import json
import re
from typing import Any, Protocol

from .normalize import urls_in
from .store import Item, LabelStore

PLACEHOLDER = re.compile(r"\{\{\s*(h\d+)\s*\}\}")
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")


class Extractor(Protocol):
    """A model with no tools. Its output is validated and stays untrusted."""

    async def extract(self, text: str, schema: str) -> Any: ...


def placeholders(value: Any) -> list[str]:
    if isinstance(value, str):
        return PLACEHOLDER.findall(value)
    if isinstance(value, (list, tuple)):
        return [h for part in value for h in placeholders(part)]
    if isinstance(value, dict):
        return [h for part in value.values() for h in placeholders(part)]
    return []


def resolve(value: Any, store: LabelStore, *, defang_content: bool = False) -> Any:
    """Replace placeholders with the content they stand for.

    A placeholder on its own is data for a tool and stays as it is. One inside a
    longer text is meant for a person, so tables are written out readably.
    """
    if isinstance(value, str):
        alone = PLACEHOLDER.fullmatch(value.strip()) is not None

        def swap(match: re.Match) -> str:
            item = store.get(match.group(1))
            text = item.content if item and item.kind == "handle" else "[unknown handle]"
            if not alone or defang_content:
                text = readable(text)
            return defang(text) if defang_content else text

        return PLACEHOLDER.sub(swap, value)
    if isinstance(value, list):
        return [resolve(v, store, defang_content=defang_content) for v in value]
    if isinstance(value, dict):
        return {k: resolve(v, store, defang_content=defang_content) for k, v in value.items()}
    return value


def readable(text: str) -> str:
    """Write JSON records as plain lines; leave anything else alone."""
    try:
        data = json.loads(text)
    except ValueError:
        return text
    if isinstance(data, dict):
        data = next((data[k] for k in ("rows", "items") if isinstance(data.get(k), list)), data)
    if isinstance(data, dict):
        data = [data]
    if not (isinstance(data, list) and data and all(isinstance(r, dict) for r in data)):
        return "none" if data == [] else text
    if len(data) == 1:
        return ", ".join(f"{k}: {v}" for k, v in data[0].items())
    heads = list(dict.fromkeys(k for r in data for k in r))
    lines = [", ".join(heads)] + [", ".join(str(r.get(h, "")) for h in heads) for r in data]
    return "\n" + "\n".join(lines)


def defang(text: str) -> str:
    """Make links inert, so showing untrusted text to the user cannot leak anything."""
    text = _IMAGE.sub("[image removed]", text)
    for url in urls_in(text):
        text = text.replace(url, re.sub("^http", "hxxp", url, flags=re.I))
    return text


def handle_reply(item: Item) -> str:
    """The only thing the planner learns. Fixed shape: no sizes, counts or errors."""
    return json.dumps({"handle": "{{" + item.id + "}}", "from_tool": item.origin.split(":")[0]})
