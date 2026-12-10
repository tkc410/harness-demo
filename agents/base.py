"""Generic agent runner. The runner knows nothing about any specific agent's permissions:
the principal is injected at spawn, and the agent only ever sees the tools mounted from it."""
from __future__ import annotations

import json
import re

from bus import Bus, Envelope
from harness.config import load_json, models as models_cfg, path
from harness.principals import load_principal
from harness.schema import parse_json_object, validate
from tools.registry import Registry, ToolRefused


def prompt_for(name: str) -> tuple[str, str]:
    p = path("prompts", f"{name}.md")
    if not p.exists():
        return "", "none"
    text = p.read_text()
    m = re.search(r"^version:\s*(\S+)", text, flags=re.M)
    return text, (m.group(1) if m else "unversioned")


class Agent:
    name = "agent"
    uses_model = False

    def __init__(self, principal, surface, model, bus: Bus, registry: Registry):
        self.principal = principal
        self.surface = surface
        self.model = model if self.uses_model else None
        self.bus = bus
        self.registry = registry
        self.prompt, self.prompt_version = prompt_for(self.name)
        self.refused: list[dict] = []

    # -- tools -------------------------------------------------------------------------
    def call(self, tool: str, args: dict | None = None):
        try:
            return self.surface.call(tool, args)
        except ToolRefused as e:
            self.refused.append({"tool": tool, "decision": e.decision, "reason": e.reason})
            return None

    # -- model calls: validate, reject and retry, never patch ----------------------------
    async def ask(self, payload: dict, schema_rel: str) -> tuple[dict | None, dict]:
        schema = load_json(schema_rel)
        payload = {**payload, "output_schema": schema}
        retries = int(models_cfg().get("schema_retries", 2))
        attempts = []
        for i in range(1 + retries):
            raw = await self.model.complete(self.name, self.prompt, payload)
            try:
                obj = parse_json_object(raw)
                errs = validate(obj, schema)
            except (json.JSONDecodeError, ValueError) as e:
                obj, errs = None, [f"not JSON: {e}"]
            attempts.append({"attempt": i + 1, "valid": not errs, "errors": errs[:5]})
            if not errs:
                return obj, {"schema": schema.get("$id"), "valid": True, "attempts": attempts}
        return None, {"schema": schema.get("$id"), "valid": False, "attempts": attempts}

    # -- bus ---------------------------------------------------------------------------
    async def _on_task(self, env: Envelope) -> dict:
        self.refused = []
        reply = await self.handle(env.payload, env)
        reply.setdefault("refused", self.refused)
        reply.setdefault("prompt_version", self.prompt_version)
        reply.setdefault("model", self.model.label if self.model else "deterministic")
        return reply

    async def handle(self, payload: dict, env: Envelope) -> dict:  # pragma: no cover
        raise NotImplementedError


def spawn(cls, *, registry: Registry, bus: Bus, model=None, principal=None) -> Agent:
    """Generic spawn: load the principal (unless injected), mount its tools, subscribe to the bus."""
    principal = principal or load_principal(cls.name)
    surface = registry.mount(principal)
    agent = cls(principal, surface, model, bus, registry)
    bus.subscribe(f"task.{cls.name}", agent._on_task)
    return agent
