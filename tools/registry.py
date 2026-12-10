"""Tool registry and mounted tool surfaces.

The registry knows every tool. An agent never sees the registry: it gets a MountedSurface
built from its principal, which contains only the tools that principal lists. A tool that
is not in the principal is not registered with the agent at all ("unauthorized tools are
never mounted"). Calls that name an unmounted tool are refused before policy_check runs,
and recorded in the job ledger as `not_mounted`.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from harness.config import JOB_BUDGET
from tools import policy_check
from tools.stubs import TOOLS

ARG_REDACT = {"email", "phone", "legal_name"}


def _digest(obj) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()[:12]


@dataclass
class JobLedger:
    """Per-job state shared by all surfaces: tool-call log, budget, lane, human approval."""
    job_id: str
    listing_id: str
    budget_remaining: int = JOB_BUDGET
    lane: str | None = None
    human_approved: dict | None = None
    calls: list[dict] = field(default_factory=list)
    per_principal: dict[str, int] = field(default_factory=dict)
    step: str = "intake"

    def denied(self) -> list[dict]:
        return [c for c in self.calls if c["decision"] != "allow"]


class ToolRefused(Exception):
    def __init__(self, decision: str, reason: str):
        super().__init__(f"{decision}: {reason}")
        self.decision = decision
        self.reason = reason


class MountedSurface:
    def __init__(self, registry: "Registry", principal):
        self._registry = registry
        self.principal = principal
        # Only the principal's tools are mounted. Nothing else exists from the agent's view.
        self._tools = {name: TOOLS[name] for name in principal.tools if name in TOOLS}

    @property
    def tool_names(self) -> list[str]:
        return sorted(self._tools)

    def describe(self) -> list[dict]:
        return [{"name": n, "kind": k, "description": d} for n, (k, _, d) in sorted(self._tools.items())]

    def call(self, tool: str, args: dict | None = None) -> dict:
        args = dict(args or {})
        ledger = self._registry.ledger
        seq = len(ledger.calls) + 1
        record = {
            "seq": seq,
            "step": ledger.step,
            "principal": self.principal.name,
            "tool": tool,
            "args": {k: ("[masked]" if k in ARG_REDACT else v) for k, v in args.items()},
        }
        if tool not in self._tools:
            record.update(decision="not_mounted",
                          reason=f"'{tool}' is not mounted for '{self.principal.name}'")
            ledger.calls.append(record)
            raise ToolRefused("not_mounted", record["reason"])

        ctx = {
            "calls_made": ledger.per_principal.get(self.principal.name, 0),
            "budget_remaining": ledger.budget_remaining,
            "lane": ledger.lane,
            "human_approved": ledger.human_approved,
            "listing_id": ledger.listing_id,
        }
        decision = policy_check.check(self.principal, tool, args, ctx)
        record.update(decision=decision.verdict, reason=decision.reason)
        if decision.verdict != policy_check.ALLOW:
            ledger.calls.append(record)
            raise ToolRefused(decision.verdict, decision.reason)

        ledger.per_principal[self.principal.name] = ctx["calls_made"] + 1
        ledger.budget_remaining -= 1
        kind, fn, _ = self._tools[tool]
        result = fn(self._registry.world, args)
        record.update(kind=kind, result_digest=_digest(result))
        if kind == "write":
            record["result"] = result
        ledger.calls.append(record)
        return result


class Registry:
    def __init__(self, world, ledger: JobLedger):
        self.world = world
        self.ledger = ledger

    def mount(self, principal) -> MountedSurface:
        return MountedSurface(self, principal)
