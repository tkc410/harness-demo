"""Runtime policy check. Every tool call passes through check() before it executes.

check(principal, tool, args, ctx) -> PolicyDecision(verdict in {allow, deny, require_human}, reason)

ctx keys (all optional):
  calls_made       int   calls this principal already made in this job
  budget_remaining int   job-wide tool-call budget left
  lane             str   'auto' | 'human' | 'halt' | None (not scored yet)
  human_approved   dict  set when a human approved the job (make approve)
  listing_id       str   the listing this job is about (write scope)
"""
from __future__ import annotations

from dataclasses import dataclass

from harness.config import write_allowlist
from tools.stubs import TOOL_KINDS

ALLOW, DENY, REQUIRE_HUMAN = "allow", "deny", "require_human"


@dataclass(frozen=True)
class PolicyDecision:
    verdict: str
    reason: str


def check(principal, tool: str, args: dict, ctx: dict | None = None) -> PolicyDecision:
    ctx = ctx or {}
    if tool not in TOOL_KINDS:
        return PolicyDecision(DENY, f"unknown tool '{tool}'")
    if tool not in principal.tools:
        return PolicyDecision(DENY, f"'{tool}' is not in principal '{principal.name}'")
    made = int(ctx.get("calls_made", 0))
    if made >= principal.max_calls:
        return PolicyDecision(DENY, f"call cap reached ({made}/{principal.max_calls})")
    if int(ctx.get("budget_remaining", 1)) <= 0:
        return PolicyDecision(DENY, "job tool-call budget exhausted")

    if TOOL_KINDS[tool] == "write":
        if not principal.writes:
            return PolicyDecision(DENY, f"principal '{principal.name}' may not write")
        allow = write_allowlist()
        if tool not in allow:
            return PolicyDecision(DENY, f"'{tool}' is not in tools/write_allowlist.yaml")
        rule = allow[tool] or {}
        if rule.get("scope") == "job_listing" and args.get("listing_id") != ctx.get("listing_id"):
            return PolicyDecision(DENY, f"listing_id {args.get('listing_id')!r} is outside this job's scope")
        if rule.get("requires") == "auto_or_human":
            if ctx.get("human_approved"):
                return PolicyDecision(ALLOW, f"human approved by {ctx['human_approved'].get('by')}")
            if ctx.get("lane") == "auto":
                return PolicyDecision(ALLOW, "auto lane")
            return PolicyDecision(REQUIRE_HUMAN, f"lane '{ctx.get('lane')}' needs human approval for '{tool}'")
    return PolicyDecision(ALLOW, "ok")
