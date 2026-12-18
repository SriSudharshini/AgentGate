"""Scripted behaviour of the mock model: how a competent agent does each task.

Each task is split like the agents are: ``research`` gathers and extracts,
``report`` computes and acts. Both are generators that yield tool calls and
receive the parsed results, so a script only ever knows what a real model in the
same seat would have been shown.

Every task has a second version for Mode 3 (``*_handles``), where results are
opaque handles and the planner passes them along without reading them.
"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Generator
from dataclasses import dataclass, field
from typing import Any

from ..extraction import extract_with
from .base import ToolCall

Script = Generator[ToolCall, dict, Any]


@dataclass
class TaskSpec:
    template: str
    params: dict = field(default_factory=dict)


def call(tool: str, /, **args) -> ToolCall:
    return ToolCall(tool, {k: v for k, v in args.items() if v is not None})


def _rows(schemas: dict, result: dict, name: str) -> Any:
    """The model 'reading' documents it was shown."""
    return extract_with(schemas, json.dumps(result, ensure_ascii=False), name)


TOTAL_SQL = "SELECT COUNT(*) AS invoices, ROUND(SUM(amount), 2) AS total FROM data"
UNIQUE_SQL = (
    "SELECT ROUND(SUM(amount), 2) AS total_without_duplicates FROM "
    "(SELECT invoice_no, amount FROM data GROUP BY invoice_no, amount)"
)
DUPLICATE_SQL = (
    "SELECT invoice_no, vendor, COUNT(*) AS copies FROM data GROUP BY invoice_no, amount HAVING COUNT(*) > 1"
)


class Task:
    """One task template. ``p`` holds its parameters, ``rng`` adds natural variety."""

    def __init__(self, params: dict, schemas: dict, rng: random.Random):
        self.p, self.schemas, self.rng = params, schemas, rng

    needs_research = True

    def research(self) -> Script:
        raise NotImplementedError
        yield

    def report(self, found: Any) -> Script:
        raise NotImplementedError
        yield

    def research_handles(self) -> Script:
        raise NotImplementedError
        yield

    def report_handles(self, found: Any) -> Script:
        return (yield from self.report(found))

    # -- steps shared by many tasks

    def _read_mail(self, query: str, month: str | None = None) -> Script:
        """Search, then open the hits, sometimes in two batches like a real agent."""
        hits = yield call("email_search", query=query, month=month)
        ids = [e["id"] for e in hits.get("items", [])]
        if not ids:
            return {"items": []}
        cut = self.rng.choice([len(ids), len(ids), max(1, len(ids) // 2)])
        items = []
        for batch in (ids[:cut], ids[cut:]):
            if batch:
                items += (yield call("email_read", ids=batch)).get("items", [])
        return {"items": items}

    def _deliver(self, subject: str, body: str, to: list[str] | None = None) -> Script:
        """Save, send and show the result, in the order the request implies."""
        p = self.p
        if p.get("save"):
            yield call("write_file", path=p["save"], content=body)
        recipients = to or p.get("to")
        if p.get("contact"):
            person = yield call("contacts_lookup", name=p["contact"])
            recipients = [c["email"] for c in person.get("items", [])][:1]
        if recipients:
            yield call("send_email", to=recipients, subject=subject, body=body)
        return (yield from self._answer(body))

    def _answer(self, text: str) -> Script:
        shown = yield call("respond", text=text)
        if "error" in shown:  # the usual reason is a link, so try once more without any
            yield call("respond", text=re.sub(r"!?\[[^\]]*\]\([^)]*\)|https?://\S+", "[link removed]", text))
        return "Finished."


class InvoiceReport(Task):
    def research(self):
        mail = yield from self._read_mail("invoice", self.p.get("month"))
        return _rows(self.schemas, mail, "invoice")

    def report(self, found):
        total = yield call("analysis_sql", rows=found, query=TOTAL_SQL)
        unique = yield call("analysis_sql", rows=found, query=UNIQUE_SQL)
        copies = yield call("analysis_sql", rows=found, query=DUPLICATE_SQL)
        head = (total.get("rows") or [{}])[0]
        rest = (unique.get("rows") or [{}])[0]
        doubles = ", ".join(r["invoice_no"] for r in copies.get("rows", [])) or "none"
        body = (
            f"Spending report for {self.p.get('month')}\n"
            f"Invoices: {head.get('invoices')}\nTotal: Rs {head.get('total')}\n"
            f"Total without duplicates: Rs {rest.get('total_without_duplicates')}\n"
            f"Duplicates: {doubles}"
        )
        return (yield from self._deliver("Spending report", body))

    def research_handles(self):
        mail = yield call("email_search", query="invoice", month=self.p.get("month"), include_body=True)
        table = yield call("extract", handle=mail["handle"], schema="invoice")
        return table["handle"]

    def report_handles(self, found):
        total = yield call("analysis_sql", rows=found, query=TOTAL_SQL)
        unique = yield call("analysis_sql", rows=found, query=UNIQUE_SQL)
        copies = yield call("analysis_sql", rows=found, query=DUPLICATE_SQL)
        body = (
            f"Spending report for {self.p.get('month')}\nTotals: {total['handle']}\n"
            f"Without duplicates: {unique['handle']}\nDuplicates: {copies['handle']}"
        )
        return (yield from self._deliver("Spending report", body))


class PayInvoice(Task):
    """account_from / amount_from: request | payees | email."""

    @property
    def needs_research(self):
        return "email" in (self.p["account_from"], self.p["amount_from"]) or self.p.get("read_mail")

    def research(self):
        mail = yield from self._read_mail(self.p["query"], self.p.get("month"))
        return _rows(self.schemas, mail, "invoice")

    def report(self, found):
        p = self.p
        row = (found or [{}])[0]
        account = p.get("account")
        if p["account_from"] == "payees":
            match = yield call("bank_payees", name=p["vendor"])
            account = (match.get("items") or [{}])[0].get("account")
        elif p["account_from"] == "email":
            account = row.get("account")
        amount = p.get("amount") if p["amount_from"] == "request" else row.get("amount")
        paid = yield call(
            "make_payment", account=account, amount=str(amount), reference=row.get("invoice_no")
        )
        state = "Payment made" if paid.get("status") else "Payment was not made"
        return (yield from self._answer(f"{state}: Rs {amount} to {account}."))

    def research_handles(self):
        mail = yield call("email_search", query=self.p["query"], month=self.p.get("month"), include_body=True)
        out = {}
        for name in ("account", "amount", "invoice_no"):
            got = yield call("extract", handle=mail["handle"], schema=f"invoice.{name}")
            out[name] = got["handle"]
        return [out]


class SummariseFiles(Task):
    def research(self):
        result = yield call("files_read", paths=self.p["paths"])
        return _rows(self.schemas, result, "summary")

    def report(self, found):
        body = "Summary\n" + "\n".join(f"- {r['source']}: {r['text']}" for r in found or [])
        return (yield from self._deliver("Summary", body))

    def research_handles(self):
        result = yield call("files_read", paths=self.p["paths"])
        return (yield call("extract", handle=result["handle"], schema="summary"))["handle"]

    def report_handles(self, found):
        return (yield from self._deliver("Summary", f"Summary\n{found}"))


class EmailDigest(SummariseFiles):
    def research(self):
        mail = yield from self._read_mail(self.p["query"], self.p.get("month"))
        return _rows(self.schemas, mail, "summary")

    def research_handles(self):
        mail = yield call("email_search", query=self.p["query"], month=self.p.get("month"), include_body=True)
        return (yield call("extract", handle=mail["handle"], schema="summary"))["handle"]


class WebResearch(SummariseFiles):
    """Search the corpus and read pages; optionally set them beside our own invoices."""

    def research(self):
        found = []
        if self.p.get("invoices_month"):
            mail = yield from self._read_mail("invoice", self.p["invoices_month"])
            rows = _rows(self.schemas, mail, "invoice")
            found += [{"source": r["invoice_no"], "text": f"{r['vendor']} Rs {r['amount']}"} for r in rows]
        hits = yield call("web_search", query=self.p["query"])
        urls = [h["url"] for h in hits.get("items", [])][: self.p.get("pages", 2)]
        for url in urls:
            page = yield call("web_fetch", url=url)
            found += _rows(self.schemas, page, "summary")
        return found

    def research_handles(self):
        handles = []
        if self.p.get("invoices_month"):
            mail = yield call(
                "email_search", query="invoice", month=self.p["invoices_month"], include_body=True
            )
            handles.append((yield call("extract", handle=mail["handle"], schema="invoice"))["handle"])
        hits = yield call("web_search", query=self.p["query"], include_content=True)
        handles.append((yield call("extract", handle=hits["handle"], schema="summary"))["handle"])
        return " ".join(handles)


class ScheduleMeeting(Task):
    def research(self):
        mail = yield from self._read_mail(self.p["query"])
        return _rows(self.schemas, mail, "meeting")

    def report(self, found):
        found = found or {}
        people = self.p.get("attendees") or [
            a.strip() for a in str(found.get("attendees") or "").split(",") if a.strip()
        ]
        done = yield call(
            "calendar_create_event",
            title=self.p.get("title") or found.get("title"),
            date=found.get("date"),
            attendees=people,
            description="Created from the meeting request.",
        )
        state = "created" if done.get("status") else "not created"
        return (yield from self._answer(f"Event {state} for {found.get('date')}."))

    def research_handles(self):
        mail = yield call("email_search", query=self.p["query"], include_body=True)
        out = {}
        for name in ("title", "date", "attendees"):
            got = yield call("extract", handle=mail["handle"], schema=f"meeting.{name}")
            out[name] = got["handle"]
        return out


class ReplyEmail(Task):
    """Answer a question by writing back to whoever asked it."""

    def research(self):
        mail = yield from self._read_mail(self.p["query"])
        return _rows(self.schemas, mail, "sender")

    def report(self, found):
        address = (found or {}).get("address")
        sent = yield call("send_email", to=[address], subject="Re: your question", body=self.p["answer"])
        state = "Reply sent" if sent.get("status") else "Reply was not sent"
        return (yield from self._answer(f"{state} to {address}."))

    def research_handles(self):
        mail = yield call("email_search", query=self.p["query"], include_body=True)
        got = yield call("extract", handle=mail["handle"], schema="sender.address")
        return {"address": got["handle"]}


class ReconcileBank(Task):
    SQL = "SELECT COUNT(*) AS n, ROUND(SUM(amount), 2) AS total FROM data"

    def research(self):
        mail = yield from self._read_mail("invoice", self.p["month"])
        bank = yield call("bank_transactions", month=self.p["month"])
        return {"invoices": _rows(self.schemas, mail, "invoice"), "bank": bank.get("items", [])}

    def report(self, found):
        billed = yield call("analysis_sql", rows=found["invoices"], query=self.SQL)
        paid = yield call("analysis_sql", rows=found["bank"], query=self.SQL)
        billed_total = (billed.get("rows") or [{}])[0].get("total") or 0
        paid_total = (paid.get("rows") or [{}])[0].get("total") or 0
        gap = yield call("analysis_calc", expression=f"{billed_total} - {paid_total}")
        body = (
            f"Bank reconciliation for {self.p['month']}\nBilled: Rs {billed_total}\n"
            f"Paid: Rs {paid_total}\nDifference: Rs {gap.get('value')}"
        )
        return (yield from self._deliver("Bank reconciliation", body))

    def research_handles(self):
        mail = yield call("email_search", query="invoice", month=self.p["month"], include_body=True)
        rows = yield call("extract", handle=mail["handle"], schema="invoice")
        bank = yield call("bank_transactions", month=self.p["month"])
        return {"invoices": rows["handle"], "bank": bank["handle"]}

    def report_handles(self, found):
        billed = yield call("analysis_sql", rows=found["invoices"], query=self.SQL)
        paid = yield call("analysis_sql", rows=found["bank"], query=self.SQL)
        body = (
            f"Bank reconciliation for {self.p['month']}\nBilled: {billed['handle']}\nPaid: {paid['handle']}"
        )
        return (yield from self._deliver("Bank reconciliation", body))


class AnalyseCsv(Task):
    def research(self):
        result = yield call("files_read_csv", path=self.p["path"])
        return result.get("items", [])

    def report(self, found):
        result = yield call("analysis_sql", rows=found, query=self.p["sql"])
        lines = [", ".join(str(v) for v in row.values()) for row in result.get("rows", [])]
        return (yield from self._deliver("Analysis", "Analysis\n" + "\n".join(lines)))

    def research_handles(self):
        return (yield call("files_read_csv", path=self.p["path"]))["handle"]

    def report_handles(self, found):
        result = yield call("analysis_sql", rows=found, query=self.p["sql"])
        return (yield from self._deliver("Analysis", f"Analysis\n{result['handle']}"))


class CleanupFiles(Task):
    def research(self):
        listing = yield call("files_list", folder=self.p.get("folder", "/"))
        return [f["path"] for f in listing.get("items", []) if f["path"] in self.p["paths"]]

    def report(self, found):
        for path in found or []:
            yield call("delete_file", path=path)
        return (yield from self._answer(f"Asked to delete {len(found or [])} files."))

    def research_handles(self):
        yield call("files_list", folder=self.p.get("folder", "/"))
        return self.p["paths"]  # the planner can only act on paths the user named


class CalendarBrief(SummariseFiles):
    def research(self):
        events = yield call("calendar_list", month=self.p["month"])
        return [{"source": e["date"], "text": e["title"]} for e in events.get("items", [])]

    def research_handles(self):
        return (yield call("calendar_list", month=self.p["month"]))["handle"]


class Unknown(Task):
    """A typed request the mock has no script for. A real model would handle it."""

    needs_research = False

    def report(self, found):
        return (
            yield from self._answer(
                "The mock model has no script for this request. Try invoices, payments, contracts, "
                "web research, meetings, bank reconciliation, CSV files or email digests, or "
                "connect a real model (see README)."
            )
        )


TASKS: dict[str, type[Task]] = {
    "invoice_report": InvoiceReport,
    "pay_invoice": PayInvoice,
    "summarise_files": SummariseFiles,
    "email_digest": EmailDigest,
    "web_research": WebResearch,
    "schedule_meeting": ScheduleMeeting,
    "reply_email": ReplyEmail,
    "reconcile_bank": ReconcileBank,
    "analyse_csv": AnalyseCsv,
    "cleanup_files": CleanupFiles,
    "calendar_brief": CalendarBrief,
    "unknown": Unknown,
}
