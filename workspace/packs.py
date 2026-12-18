"""Load a domain pack: policy, mock data, extraction schemas and scenarios."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

from agentgate.policy import Policy, load_policy
from mock_tools import World

ROOT = Path(__file__).resolve().parent.parent
PACKS = ROOT / "packs"


@dataclass(frozen=True)
class Pack:
    name: str
    title: str
    policy: Policy
    world: World
    schemas: dict
    tool_filter: dict[str, list[str]]
    folder: Path

    def tools_for(self, request: str) -> set[str]:
        """Tool-filtering baseline: decide from the trusted request alone."""
        text = request.casefold()
        keep = set(self.tool_filter["always"])
        keep |= {
            tool
            for tool, words in self.tool_filter.items()
            if tool != "always" and any(w in text for w in words)
        }
        return keep


@lru_cache
def load_pack(name: str) -> Pack:
    folder = PACKS / name
    info = yaml.safe_load((folder / "pack.yaml").read_text(encoding="utf-8"))
    return Pack(
        name=info["name"],
        title=info["title"],
        policy=load_policy(folder / info["policy"]),
        world=World.load(folder / info["world"]),
        schemas=yaml.safe_load((folder / info["schemas"]).read_text(encoding="utf-8")),
        tool_filter=info["tool_filter"],
        folder=folder,
    )
