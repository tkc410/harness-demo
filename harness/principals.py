"""Principals: who an agent is allowed to be for one run. Injected at spawn, never hard-coded."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

import yaml

from harness.config import path


@dataclass(frozen=True)
class Principal:
    name: str
    tools: tuple[str, ...] = field(default_factory=tuple)
    max_calls: int = 0
    writes: bool = False
    description: str = ""
    digest: str = ""

    def as_receipt(self) -> dict:
        return {
            "tools": list(self.tools),
            "max_calls": self.max_calls,
            "writes": self.writes,
            "digest": self.digest,
        }


def from_dict(name: str, body: dict, digest: str = "") -> Principal:
    return Principal(
        name=name,
        tools=tuple(body.get("tools") or ()),
        max_calls=int(body.get("max_calls", 0)),
        writes=bool(body.get("writes", False)),
        description=body.get("description", ""),
        digest=digest,
    )


def load_principal(name: str) -> Principal:
    p = path("principals", f"{name}.yaml")
    raw = p.read_bytes()
    data = yaml.safe_load(raw)
    if name not in data:
        raise ValueError(f"{p} does not define principal '{name}'")
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()[:16]
    return from_dict(name, data[name], digest)
