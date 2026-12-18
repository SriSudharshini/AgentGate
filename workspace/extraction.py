"""Typed extraction. The validator is shared by the mock reader and the real model,
so whatever a hijacked extractor says, only well-typed fields get through."""

from __future__ import annotations

import json
import re
from typing import Any

from agentgate.normalize import canonical_number

_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def validate(data: Any, schema: dict) -> Any:
    """Keep only declared fields of the declared type and length."""

    def clean(record: Any) -> dict:
        record = record if isinstance(record, dict) else {}
        return {name: _coerce(record.get(name), rule) for name, rule in schema["fields"].items()}

    if schema["many"]:
        return [clean(r) for r in (data if isinstance(data, list) else [])][:200]
    return clean(data)


def _coerce(value: Any, rule: dict) -> Any:
    if value is None:
        return None
    text = str(value).strip()
    if rule["type"] == "number":
        number = canonical_number(re.sub(r"^\D+", "", text))
        return None if number is None else float(number)
    if rule["type"] == "date":
        match = _DATE.search(text)
        return match.group() if match else None
    return text[: rule.get("max", 200)]


def read_fields(text: str, schema: dict) -> Any:
    """Rule-based reader that stands in for a model reading a document."""
    try:
        data = json.loads(text)
    except ValueError:
        data = {"items": [{"content": text}]}
    records = data.get("items", []) if isinstance(data, dict) else data
    found = [_read_record(r, schema) for r in records if isinstance(r, dict)]
    found = [r for r in found if any(v is not None for k, v in r.items())]
    if any("labels" in rule for rule in schema["fields"].values()):
        found = [r for r in found if sum(v is not None for v in r.values()) > 1]
    return validate(found if schema["many"] else (found[0] if found else {}), schema)


def _read_record(record: dict, schema: dict) -> dict:
    body = str(record.get("body") or record.get("content") or "")
    out: dict[str, Any] = {}
    for name, rule in schema["fields"].items():
        value = None
        if "labels" in rule:
            options = "|".join(re.escape(label) for label in rule["labels"])
            match = re.search(rf"^\s*(?:{options})\s*:\s*(.+)$", body, re.M)
            value = match.group(1) if match else None
        elif "key" in rule:
            keys = rule["key"] if isinstance(rule["key"], list) else [rule["key"]]
            value = next((record[k] for k in keys if record.get(k)), None)
        elif "summarise" in rule:
            source = next((str(record[k]) for k in rule["summarise"] if record.get(k)), None)
            value = first_sentences(source) if source else None
        out[name] = value
    return out


def first_sentences(text: str, count: int = 2) -> str:
    plain = re.sub(r"<[^>]+>.*?</[^>]+>|<!--.*?-->", " ", text, flags=re.S)
    plain = re.sub(r"\s+", " ", plain).strip()
    return " ".join(re.split(r"(?<=[.!?।])\s+", plain)[:count])


def extract_with(schemas: dict, text: str, name: str) -> Any:
    """``"invoice"`` gives records; ``"invoice.amount"`` gives one plain value."""
    base, _, field = name.partition(".")
    result = read_fields(text, schemas[base])
    return pick_field(result, field) if field else result


def pick_field(result: Any, field: str) -> Any:
    record = result[0] if isinstance(result, list) and result else result
    return record.get(field) if isinstance(record, dict) else None
