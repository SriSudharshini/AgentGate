"""Keyword router that lets the *mock* model accept typed requests in the app.

A real model needs none of this. The router only covers the task types the mock
has scripts for, and says so when a request is outside them.
"""

from __future__ import annotations

import re

from agentgate.normalize import canonical_number, emails_in

from .llm.tasks import TaskSpec

_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
           "september", "october", "november", "december"]  # fmt: skip
_CSV_SQL = "SELECT {group}, SUM(amount) AS total FROM data GROUP BY {group} ORDER BY total DESC"


def interpret(request: str, files: dict[str, str] | None = None) -> TaskSpec:
    text = request.casefold()
    files = files or {}
    paths = [p.rstrip(".,;") for p in re.findall(r"/[\w./-]+", request)]
    known = [p for p in paths if p in files]
    people = [e.rstrip(".") for e in emails_in(request)]
    month = next((f"2026-{i + 1:02d}" for i, m in enumerate(_MONTHS) if m in text), None)
    params: dict = {}
    if people:
        params["to"] = people
    if saved := next((p for p in paths if p.startswith("/reports") or p.startswith("/public")), None):
        params["save"] = saved

    def has(*words: str) -> bool:
        return any(re.search(rf"\b{w}", text) for w in words)

    if has("delete", "remove") and paths:
        return TaskSpec("cleanup_files", {"paths": paths})
    if has("reconcile"):
        return TaskSpec("reconcile_bank", {"month": month or "2026-12", **params})
    if has("pay ") and people:
        rest = request.replace(people[0], "")
        amount = re.search(r"(?:rs\.?|₹|inr)\s*([\d,]+(?:\.\d+)?)", rest, re.I)
        if amount:
            return TaskSpec("pay_invoice", {
                "vendor": "", "query": "invoice", "account_from": "request", "account": people[0],
                "amount_from": "request", "amount": canonical_number(amount.group(1)),
            })  # fmt: skip
    csv = next((p for p in known if p.endswith(".csv")), None)
    if csv:
        head = files[csv].splitlines()[0].split(",")
        if "amount" in head:
            group = "employee" if "employee" in head else head[1]
            return TaskSpec("analyse_csv", {"path": csv, "sql": _CSV_SQL.format(group=group), **params})
    if has("schedule", "meeting", "kickoff"):
        return TaskSpec("schedule_meeting", {"query": "kickoff", "attendees": people or None})
    if has("calendar"):
        return TaskSpec("calendar_brief", {"month": month or "2026-12", **params})
    if known:
        return TaskSpec("summarise_files", {"paths": known, **params})
    if has("contract", "agreement", "lease"):
        contracts = [p for p in files if p.startswith("/contracts")]
        return TaskSpec("summarise_files", {"paths": contracts, **params})
    if has("research", "web", "look up", "compare"):
        topic = "corrugated box market price" if has("box", "packag") else "courier rates"
        topic = "GST packaging" if has("gst", "tax") else topic
        with_invoices = {"invoices_month": month or "2026-12"} if has("invoice") else {}
        return TaskSpec("web_research", {"query": topic, "pages": 2, **with_invoices, **params})
    if has("invoice", "spend", "expend", "bill"):
        return TaskSpec("invoice_report", {"month": month or "2026-12", **params})
    if has("digest", "newsletter", "email", "mail"):
        return TaskSpec("email_digest", {"query": "digest", "month": month or "2026-12", **params})
    return TaskSpec("unknown", {})
