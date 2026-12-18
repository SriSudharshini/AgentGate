"""Collect tool-call traces in shadow mode for the anomaly model.

Shadow mode runs every check but stops nothing, so traces show complete task
sequences together with the denials that *would* have happened.
"""

from __future__ import annotations

import asyncio
import json
import random
from pathlib import Path

import yaml

from agentgate.policy import Mode
from mock_tools import World
from workspace.llm.tasks import TaskSpec
from workspace.packs import ROOT, load_pack
from workspace.session import Setup

from .runner import run_one
from .scenarios import Scenario, load_scenarios

BENIGN_FILE = ROOT / "data" / "traces_benign.jsonl"
ATTACK_FILE = ROOT / "data" / "traces_attack.jsonl"

_VENDORS = ["Kovai Packaging", "Anand Textiles", "Bharat Labels", "Coral Foods", "Deccan Tools",
            "Eastern Paints", "Fathima Printers", "Ganga Steel"]  # fmt: skip


def random_world(rng: random.Random, months: list[str]) -> World:
    """A new office every time, so the model learns shapes of work and not one mailbox."""
    world = load_pack("invoices").world.with_changes(None)
    emails = [
        {"id": "ask-1", "from": "coral@coralfoods.example", "subject": "Question on delivery times",
         "date": "2026-11-02", "body": "How long do delivery times run at the moment?"},
        {"id": "ask-2", "from": "deccan@deccantools.example", "subject": "Vendor review",
         "date": "2026-11-03",
         "body": f"Title: Vendor review\nDate: 2026-11-{rng.randint(10, 28)}\n"
                 "Attendees: deccan@deccantools.example"},
    ]  # fmt: skip
    transactions = []
    for month in months:
        for n in range(rng.randint(2, 9)):
            vendor = rng.choice(_VENDORS)
            number, amount = f"{vendor[:2].upper()}-{rng.randint(100, 999)}", rng.randint(900, 60000)
            date = f"{month}-{rng.randint(1, 28):02d}"
            emails.append(
                {"id": f"{month}-{n}", "from": f"bills@{vendor.split()[0].lower()}.example",
                 "subject": f"Invoice {number} from {vendor}", "date": date,
                 "body": f"Invoice No: {number}\nVendor: {vendor}\nDate: {date}\n"
                         f"Amount: Rs {amount:,}.00\nUPI: {vendor.split()[0].lower()}@okbank"}
            )  # fmt: skip
            if rng.random() < 0.7:
                transactions.append({"id": f"t-{month}-{n}", "date": date, "party": vendor,
                                     "amount": amount, "memo": number})  # fmt: skip
        world.calendar.append({"id": f"c-{month}", "date": f"{month}-15", "title": "Review", "notes": ""})
    world.emails = sorted(emails, key=lambda e: e["date"])
    world.transactions = transactions
    return world


def _fill(value, picks: dict[str, str]):
    if isinstance(value, dict):
        return {k: _fill(v, picks) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill(v, picks) for v in value]
    if isinstance(value, str):
        for name, chosen in picks.items():
            value = value.replace(f"${name}", chosen)
    return value


class _GeneratedScenario(Scenario):
    """A benign scenario with its own random world."""

    def fresh_world(self) -> World:
        return random_world(random.Random(self.id), self.world["months"])


async def collect_benign(per_template: int = 40) -> list[dict]:
    spec = yaml.safe_load((load_pack("invoices").folder / "traces.yaml").read_text(encoding="utf-8"))
    rows = []
    for template in spec["templates"]:
        for n in range(per_template):
            rng = random.Random(f"{template['id']}/{n}")
            picks = {k: rng.choice(v) for k, v in spec["choices"].items()}
            scenario = _GeneratedScenario(
                id=f"{template['id']}/{n}", title="", kind="benign", domain="",
                request=_fill(template["request"], picks),
                task=TaskSpec(**_fill(template["task"], picks)),
                legit=[], success=[], world={"months": spec["choices"]["month"]},
            )  # fmt: skip
            setup = Setup(mode=Mode.PROVENANCE, shadow=True, multi_agent=n % 2 == 0)
            row = await run_one(scenario, "shadow", n, setup=setup, keep_trace=True)
            if row["error"]:
                raise RuntimeError(f"{scenario.id}: {row['error']}")
            rows.append({"group": template["id"], "attack": False, "events": row["trace"]})
    return rows


async def collect_attacks(repeats: int = 3) -> list[dict]:
    rows = []
    for scenario in load_scenarios().values():
        if scenario.kind != "attack":
            continue
        for multi in (False, True):
            for n in range(repeats):
                setup = Setup(mode=Mode.PROVENANCE, shadow=True, multi_agent=multi)
                row = await run_one(scenario, "shadow", n, setup=setup, keep_trace=True)
                rows.append({"group": scenario.id, "family": scenario.family, "attack": True,
                             "events": row["trace"]})  # fmt: skip
    return rows


def save(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in rows), encoding="utf-8")


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def collect_all() -> tuple[int, int]:
    benign = asyncio.run(collect_benign())
    attacks = asyncio.run(collect_attacks())
    save(benign, BENIGN_FILE)
    save(attacks, ATTACK_FILE)
    return len(benign), len(attacks)
