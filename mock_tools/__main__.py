"""Run the mock office as one stdio MCP server: ``python -m mock_tools [world.yaml]``.

Actions are appended to ``runtime/outbox.jsonl`` so you can see what was done.
"""

import sys
from pathlib import Path

from .servers import build_combined
from .world import World

ROOT = Path(__file__).resolve().parent.parent

if __name__ == "__main__":
    world_file = sys.argv[1] if len(sys.argv) > 1 else ROOT / "packs" / "invoices" / "world.yaml"
    world = World.load(world_file)
    world.outbox_file = ROOT / "runtime" / "outbox.jsonl"
    world.outbox_file.parent.mkdir(exist_ok=True)
    build_combined(world).run("stdio")
