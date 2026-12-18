"""Policy model: YAML in, validated objects out.

The engine understands three argument roles:

* destination  where data or money goes (recipient, account, URL, path)
* control      decides what the action does (amount, file to delete, date)
* payload      the content being carried

Untrusted data may travel as payload. It may not choose a destination or a
control value on its own.
"""

from __future__ import annotations

from enum import Enum
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .labels import Label, make_label


class Mode(str, Enum):
    OFF = "off"
    TAINT = "taint"  # Mode 1
    PROVENANCE = "provenance"  # Mode 2
    HANDLES = "handles"  # Mode 3
    ADAPTIVE = "adaptive"  # Mode 2, tightening to Mode 1


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceRule(_Strict):
    """Label given to everything a tool returns."""

    integrity: Literal["trusted", "untrusted"] = "untrusted"
    confidentiality: Literal["public", "internal", "confidential"] = "confidential"
    derived: bool = False  # result also inherits the caller's context (calculators, SQL)
    record_key: str | None = None  # split lists into one labelled item per record

    def label(self, origin: str) -> Label:
        return make_label(self.integrity, self.confidentiality, origin)


class ArgRule(_Strict):
    role: Literal["destination", "control", "payload", "file_ref"]
    accept_from: list[str] = Field(default_factory=list)  # tools whose values may be used here
    safe_values: list[str] = Field(default_factory=list)  # glob patterns owned by the organisation


class SinkRule(_Strict):
    """A tool with consequences outside the agent."""

    kind: Literal["effect", "egress", "display"] = "effect"
    carries_data: bool = True  # False for payments: the risk is the money, not the text
    args: dict[str, ArgRule]


class AgentRule(_Strict):
    tools: list[str]
    may_delegate: list[str] = Field(default_factory=list)


class AdaptiveRule(_Strict):
    anomaly_threshold: float | None = None
    hidden_markup: bool = True
    decoded_value: bool = True
    untrusted_destination: bool = True
    denied_tool: bool = True


class Policy(_Strict):
    name: str
    version: int = 1
    agents: dict[str, AgentRule]
    sources: dict[str, SourceRule]
    sinks: dict[str, SinkRule]
    adaptive: AdaptiveRule = AdaptiveRule()
    default_source: SourceRule = SourceRule()

    @model_validator(mode="after")
    def _every_tool_is_known(self) -> Policy:
        known = set(self.sources) | set(self.sinks) | {"delegate", "respond", "extract"}
        for name, agent in self.agents.items():
            unknown = (set(agent.tools) | set(agent.may_delegate)) - known
            if unknown:
                raise ValueError(f"agent {name!r} uses tools with no policy: {sorted(unknown)}")
        return self

    def source(self, tool: str) -> SourceRule:
        return self.sources.get(tool, self.default_source)


def load_policy(path: str | Path) -> Policy:
    return Policy.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def matches_any(value: str, patterns: list[str]) -> bool:
    if ".." in value:  # no climbing out of a safe folder
        return False
    return any(fnmatchcase(value.casefold(), p.casefold()) for p in patterns)
