"""Drop-in mode: put AgentGate between any MCP client and its existing MCP servers.

    python -m agentgate.proxy gateway.yaml

The client (an IDE, a desktop assistant, MCP Inspector...) starts this command
instead of the real servers. No agent code changes. Modes 1, 2, adaptive and
shadow work this way; Mode 3 needs a planner that understands handles.

An outside client cannot tell us which words came from its user, so the trusted
request comes from the configuration (or AGENTGATE_TASK). Values that are not in
it are judged by where they came from. "Ask" becomes "refuse" here, because the
MCP connection belongs to the model and must not be able to approve itself.
"""

from __future__ import annotations

import asyncio
import os
import sqlite3
import sys
from pathlib import Path

import yaml
from mcp import StdioServerParameters, stdio_server
from pydantic import BaseModel, ConfigDict

from .gateway import Gateway, GatewayConfig
from .policy import Mode, load_policy
from .toolpins import load_pins


class ServerSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: str
    args: list[str] = []
    env: dict[str, str] | None = None


class ProxyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    policy: Path
    servers: list[ServerSpec]
    mode: Mode = Mode.PROVENANCE
    shadow: bool = False
    agent: str = "external"
    trusted_request: str = ""
    tool_pins: Path | None = None
    log: Path = Path("runtime/proxy.sqlite")


def load_config(path: Path) -> ProxyConfig:
    """Relative paths in the file are relative to the file itself."""
    config = ProxyConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
    base = path.resolve().parent
    config.policy = base / config.policy
    config.log = base / config.log
    if config.tool_pins:
        config.tool_pins = base / config.tool_pins
    if config.mode in (Mode.HANDLES, Mode.OFF):
        raise ValueError("the proxy supports taint, provenance and adaptive mode")
    return config


async def serve(path: Path) -> None:
    config = load_config(path)
    servers = [
        StdioServerParameters(
            command=sys.executable if s.command == "python" else s.command,
            args=s.args, env={**os.environ, **(s.env or {})}, cwd=path.resolve().parent,
        )
        for s in config.servers
    ]  # fmt: skip
    config.log.parent.mkdir(parents=True, exist_ok=True)
    gateway = Gateway(
        load_policy(config.policy),
        servers,
        GatewayConfig(
            mode=config.mode, shadow=config.shadow,
            pins=load_pins(config.tool_pins) if config.tool_pins else None,
        ),
        db=sqlite3.connect(config.log),
        head_file=config.log.with_suffix(".head.json"),
    )  # fmt: skip
    if config.shadow:
        print("AgentGate is in SHADOW mode: this session is NOT protected.", file=sys.stderr)
    async with gateway:
        gateway.start(os.environ.get("AGENTGATE_TASK") or config.trusted_request)
        server = gateway.server_for(gateway.open_agent(config.agent))
        async with stdio_server() as (reader, writer):
            await server.run(reader, writer, server.create_initialization_options())


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python -m agentgate.proxy gateway.yaml")
    asyncio.run(serve(Path(sys.argv[1])))
