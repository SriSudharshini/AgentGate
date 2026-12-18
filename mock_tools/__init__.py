"""Mock MCP tool servers. Every side effect stays inside a ``World`` object (and,
for the stand-alone server, a local outbox file). Nothing here touches a network."""

from .servers import build_servers
from .world import World

__all__ = ["World", "build_servers"]
