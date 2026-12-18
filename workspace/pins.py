"""Approved tool descriptions for the mock tools, stored in ``packs/tool_pins.json``."""

from __future__ import annotations

from mcp import Client

from agentgate.toolpins import fingerprint, load_pins, save_pins
from mock_tools import World, build_servers

from .packs import PACKS

PINS_FILE = PACKS / "tool_pins.json"


async def approve_current_tools() -> dict[str, str]:
    """Review step: record the description of every tool as it is now."""
    pins = {}
    for server in build_servers(World()):
        async with Client(server) as client:
            for tool in (await client.list_tools()).tools:
                pins[tool.name] = fingerprint(tool.name, tool.description, tool.input_schema)
    save_pins(PINS_FILE, pins)
    return pins


def approved_pins() -> dict[str, str]:
    return load_pins(PINS_FILE)
