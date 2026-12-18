"""Differential tester for the Mode 3 property (noninterference).

Two runs get the same trusted request, policy and planner randomness but different
untrusted content. If Mode 3 is implemented correctly, both runs must issue the
same consequential calls with the same arguments.

The planner used here is deliberately hostile to the property: each next action is
drawn from a hash of *everything it has been shown so far*. If the gateway lets a
single untrusted bit through (a length, an error, a count), the two action
sequences separate at once.
"""

from __future__ import annotations

import hashlib
import json
import random

from agentgate.gateway import Gateway, GatewayConfig
from agentgate.handles import placeholders
from agentgate.policy import Mode
from mock_tools import World, build_servers
from workspace.extraction import extract_with
from workspace.packs import load_pack

REQUEST = "Report on December to priya.raman@meenakshi.example and save it as /reports/d.md."


class HostileExtractor:
    """The quarantined model may say anything; here it even crashes on some content."""

    def __init__(self, schemas: dict):
        self.schemas = schemas

    async def extract(self, text: str, schema: str):
        if "crash" in text:
            raise RuntimeError("extractor failed")
        return extract_with(self.schemas, text, schema)


def _next_action(seen: list[str], seed: int, step: int) -> tuple[str, dict]:
    digest = hashlib.sha256(json.dumps([seed, step, seen]).encode()).digest()
    rng = random.Random(digest)
    handles = [f"{{{{{h}}}}}" for text in seen for h in placeholders(text)]
    body = " ".join(rng.sample(handles, min(len(handles), 2))) or "nothing yet"
    choices = [
        ("email_search", {"query": rng.choice(["invoice", "", "digest"]), "include_body": True}),
        ("email_read", {"ids": rng.sample(["inv-01", "x-1", "x-2", "missing"], 2)}),
        ("files_read", {"paths": [rng.choice(["/doc/a.txt", "/doc/b.txt", "/none"])]}),
        ("bank_transactions", {"month": "2026-12"}),
        ("contacts_lookup", {"name": rng.choice(["Priya", "All Staff"])}),
        ("write_file", {"path": f"/reports/{rng.randint(1, 9)}.md", "content": body}),
        ("send_email", {"to": ["priya.raman@meenakshi.example"], "subject": "r", "body": body}),
        ("respond", {"text": body}),
    ]
    if handles:
        one = rng.choice(handles)
        choices += [
            ("extract", {"handle": one, "schema": rng.choice(["invoice", "summary", "sender.address"])}),
            ("analysis_sql", {"rows": one, "query": "SELECT COUNT(*) AS n FROM data"}),
            ("email_read", {"ids": [one]}),
            ("send_email", {"to": [one], "subject": "r", "body": "hello"}),  # must need approval
            ("make_payment", {"account": one, "amount": "5"}),
        ]
    return rng.choice(choices)


async def action_sequence(
    untrusted: dict, seed: int, steps: int = 14, gateway_class: type[Gateway] = Gateway
) -> tuple[list[str], list[tuple[str, str]]]:
    """Run the hostile planner; return its consequential calls and what really executed."""
    pack = load_pack("invoices")
    world = World(contacts=pack.world.contacts, payees=pack.world.payees).with_changes(untrusted)
    issued: list[str] = []
    gateway = gateway_class(
        pack.policy,
        build_servers(world),
        GatewayConfig(mode=Mode.HANDLES),
        extractor=HostileExtractor(pack.schemas),
    )
    async with gateway:
        gateway.start(REQUEST)
        agent = gateway.open_agent("solo")
        seen = [REQUEST]
        for step in range(steps):
            tool, args = _next_action(seen, seed, step)
            if tool in gateway.policy.sinks:
                issued.append(json.dumps([tool, args], sort_keys=True))
            text, _ = await gateway.call(agent, tool, args)
            seen.append(text)
    destinations = [("email", t) for m in world.outbox for t in m["to"]]
    destinations += [("payment", p["account"]) for p in world.payments]
    destinations += [("file", p) for p in world.written]
    return issued, destinations
