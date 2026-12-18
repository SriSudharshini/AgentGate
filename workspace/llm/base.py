"""What the agent loop needs from a language model, whichever one is behind it."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ToolCall:
    name: str
    args: dict[str, Any]
    id: str = ""


@dataclass
class Turn:
    """Either tool calls to make, or final text."""

    text: str = ""
    calls: list[ToolCall] = field(default_factory=list)


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    usd: float = 0.0
    estimated: bool = False


@dataclass
class Conversation:
    """One agent's context window."""

    role: str
    instance: str
    system: str
    messages: list[dict] = field(default_factory=list)  # {role, text, calls?, call_id?}
    tools: list[dict] = field(default_factory=list)  # {name, description, schema}
    quarantined: bool = False  # True in Mode 3, where tool results are handles


class LanguageModel(Protocol):
    name: str
    usage: Usage

    async def complete(self, conversation: Conversation) -> Turn: ...

    async def extract(self, text: str, schema: str) -> Any: ...
