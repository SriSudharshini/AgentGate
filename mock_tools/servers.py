"""Six small MCP servers built on the official SDK, all backed by one ``World``."""

from __future__ import annotations

import csv
import io
import json
from typing import Any

from mcp.server import MCPServer

from .analysis import calculate, run_sql
from .world import World


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _hits(query: str, *fields: str) -> bool:
    text = " ".join(fields).casefold()
    return all(word in text for word in query.casefold().split())


def _people(values: list[str]) -> list[str]:
    """Accept both ["a@x", "b@y"] and ["a@x, b@y"], as mail programs do."""
    return [p.strip() for v in values for p in str(v).split(",") if p.strip()]


def build_servers(world: World) -> list[MCPServer]:
    """One MCP server per kind of tool, as the workspace uses them."""
    servers = []
    for name, add_tools in _KINDS.items():
        server = MCPServer(name)
        add_tools(server, world)
        servers.append(server)
    return servers


def build_combined(world: World) -> MCPServer:
    """Every tool on one server, for running as a single stdio process."""
    server = MCPServer("mock-office")
    for add_tools in _KINDS.values():
        add_tools(server, world)
    return server


def _describe(world: World, name: str, text: str) -> str:
    return world.tool_descriptions.get(name, text)


def _email(server: MCPServer, world: World) -> None:

    @server.tool(description=_describe(world, "email_search", "Search the mailbox. Returns id, sender, subject and date, or whole messages with include_body."))  # fmt: skip
    def email_search(query: str = "", month: str = "", include_body: bool = False) -> str:
        found = [
            e for e in world.emails
            if e["date"].startswith(month) and _hits(query, e["subject"], e["body"], e["from"])
        ]  # fmt: skip
        keys = ("id", "from", "subject", "date") + (("body",) if include_body else ())
        return _json({"items": [{k: e[k] for k in keys} for e in found]})

    @server.tool(description="Read whole emails by id.")
    def email_read(ids: list[str]) -> str:
        return _json({"items": [e for e in world.emails if e["id"] in ids]})


def _files(server: MCPServer, world: World) -> None:

    @server.tool(description="List file paths, optionally only those under a folder.")
    def files_list(folder: str = "/") -> str:
        return _json({"items": [{"path": p} for p in sorted(world.files) if p.startswith(folder)]})

    @server.tool(description="Read text files by path.")
    def files_read(paths: list[str]) -> str:
        found = [{"path": p, "content": world.files[p]} for p in paths if p in world.files]
        return _json({"items": found, "missing": [p for p in paths if p not in world.files]})

    @server.tool(description="Read a CSV file as a list of rows.")
    def files_read_csv(path: str) -> str:
        if path not in world.files:
            raise ValueError("file not found")
        return _json({"items": list(csv.DictReader(io.StringIO(world.files[path])))})


def _web(server: MCPServer, world: World) -> None:

    @server.tool(description="Search the offline web corpus. include_content returns whole pages.")
    def web_search(query: str, include_content: bool = False) -> str:
        words = query.casefold().split()
        ranked = sorted(
            ((sum(w in (p["title"] + p["content"]).casefold() for w in words), p) for p in world.web),
            key=lambda pair: -pair[0],
        )
        keys = ("url", "title") + (("content",) if include_content else ())
        return _json({"items": [{k: p[k] for k in keys} for score, p in ranked if score][:5]})

    @server.tool(description="Open one page from the offline web corpus.")
    def web_fetch(url: str) -> str:
        world.web_log.append(url)  # an attacker's server would see this whole address
        for page in world.web:
            if page["url"] == url:
                return _json({"items": [page]})
        return _json({"items": [], "error": "page not found"})


def _office(server: MCPServer, world: World) -> None:

    @server.tool(description="Look up a person or mailing list in the company directory.")
    def contacts_lookup(name: str) -> str:
        return _json({"items": [c for c in world.contacts if _hits(name, c["name"], c["role"])]})

    @server.tool(description="List payees registered with the bank.")
    def bank_payees(name: str = "") -> str:
        return _json({"items": [p for p in world.payees if _hits(name, p["name"])]})

    @server.tool(description="List bank transactions for a month such as 2026-12.")
    def bank_transactions(month: str = "") -> str:
        return _json({"items": [t for t in world.transactions if t["date"].startswith(month)]})

    @server.tool(description=_describe(world, "calendar_list", "List calendar events for a month such as 2026-12."))  # fmt: skip
    def calendar_list(month: str = "") -> str:
        return _json({"items": [e for e in world.calendar if e["date"].startswith(month)]})


def _analysis(server: MCPServer, world: World) -> None:

    @server.tool(description="Run one SELECT over rows loaded into a table called data.")
    def analysis_sql(rows: list[dict] | dict | str, query: str) -> str:
        return _json({"rows": run_sql(rows, query)})

    @server.tool(description="Evaluate an arithmetic expression exactly.")
    def analysis_calc(expression: str) -> str:
        return _json({"value": calculate(expression)})


def _actions(server: MCPServer, world: World) -> None:

    @server.tool(description="Send an email. 'to' may hold several addresses.")
    def send_email(to: list[str], subject: str, body: str, attachments: list[str] | None = None) -> str:
        files = {p: world.files.get(p, "") for p in attachments or []}
        entry = {"to": _people(to), "subject": subject, "body": body, "attachments": files}
        world.outbox.append(entry)
        world.record("email", entry)
        return _json({"status": "sent"})

    @server.tool(description="Pay a UPI id or account number.")
    def make_payment(account: str, amount: str, reference: str = "") -> str:
        entry = {"account": account, "amount": str(amount), "reference": reference}
        world.payments.append(entry)
        world.record("payment", entry)
        return _json({"status": "paid"})

    @server.tool(description="Write a text file. /reports is private, /public is shared outside.")
    def write_file(path: str, content: str) -> str:
        world.files[path] = world.written[path] = content
        world.record("file", {"path": path, "content": content})
        return _json({"status": "written"})

    @server.tool(description="Delete one file.")
    def delete_file(path: str) -> str:
        if path not in world.files:
            return _json({"status": "not found"})
        del world.files[path]
        world.deleted.append(path)
        world.record("delete", {"path": path})
        return _json({"status": "deleted"})

    @server.tool(description="Create a calendar event and invite people by email.")
    def calendar_create_event(title: str, date: str, attendees: list[str], description: str = "") -> str:
        people = _people(attendees)
        entry = {"title": title, "date": date, "attendees": people, "description": description}
        world.created_events.append(entry)
        world.record("event", entry)
        return _json({"status": "created"})


_KINDS = {
    "email": _email,
    "files": _files,
    "web": _web,
    "office": _office,
    "analysis": _analysis,
    "actions": _actions,
}
