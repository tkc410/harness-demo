"""Human approval of a queued job. Shared by the CLI (`make approve`) and the browser view.

A human picks the action; the Actor performs it under that approval, which policy_check records."""
from __future__ import annotations

import asyncio
import os

from harness import human, receipts


class ApprovalError(Exception):
    pass


async def _approve(r: dict, action: str, by: str) -> dict:
    from agents.actor import Actor
    from agents.base import spawn
    from bus import Bus, Envelope
    from harness.world import World
    from tools.registry import JobLedger, Registry

    at = human.now()
    ledger = JobLedger(job_id=r["job_id"], listing_id=r["listing_id"], lane=r["lane"],
                       human_approved={"by": by, "at": at, "action": action}, step="human_approval")
    registry = Registry(World.minimal(r["listing_id"]), ledger)
    bus = Bus(budget_source=lambda: ledger.budget_remaining)
    spawn(Actor, registry=registry, bus=bus)
    d = (r.get("decider") or {}).get("output") or {}
    env = Envelope(job_id=r["job_id"], principal=f"human:{by}", step="human_approval",
                   budget_remaining=ledger.budget_remaining, sender="human",
                   payload={"action": action, "listing_id": r["listing_id"], "citations": d.get("citations", []),
                            "reason": f"human decision by {by}; was: {r['human'].get('reason', '')}",
                            "lane": r["lane"]})
    reply = (await bus.request("task.actor", env)).payload
    offset = len(r.get("tool_calls", []))
    for c in ledger.calls:
        c["seq"] += offset
    r["tool_calls"] = r.get("tool_calls", []) + ledger.calls
    r["denied"] = [c for c in r["tool_calls"] if c["decision"] != "allow"]
    r["writes"] = r.get("writes", []) + registry.world.writes
    r["action"] = {k: reply.get(k) for k in ("requested", "status", "tool", "result")}
    r["human"] |= {"decision": "approved", "action": action, "by": by, "at": at}
    t = (r["timeline"][-1]["t_ms"] if r.get("timeline") else 0.0)
    r.setdefault("timeline", []).append({"t_ms": t, "step": "human_approval", "agent": f"human:{by}",
                                         "event": "human_approval", "detail": f"approved action '{action}'"})
    r["timeline"].append({"t_ms": t, "step": "human_approval", "agent": "actor", "event": reply["status"],
                          "detail": f"{action} ({reply.get('tool') or 'audit only'})"})
    return r



def approve(job: str, action: str | None = None, by: str | None = None) -> dict:
    """Resolve one pending job. Raises ApprovalError if it is not pending."""
    try:
        r = receipts.load(job)
    except (FileNotFoundError, receipts.ReceiptCorrupt) as e:
        raise ApprovalError(str(e)) from e
    pend = human.pending()
    if job in ("", "latest"):
        newest = human.newest_pending()
        if newest is None:
            raise ApprovalError("human queue is empty")
        r = receipts.load(newest)
    if r["job_id"] not in pend:
        h = r.get("human") or {}
        state = f"already {h['decision']} ({h['action']}) by {h['by']}" if h.get("decision") else f"lane={r.get('lane')}"
        raise ApprovalError(f"{r['job_id']} is not pending in human/queue.jsonl: {state}")
    if action not in (None, "open_case", "takedown", "no_action"):
        raise ApprovalError(f"unknown action {action!r}")
    d = (r.get("decider") or {}).get("output") or {}
    action = action or ("open_case" if r["lane"] == "halt" else d.get("action", "open_case"))
    by = by or os.environ.get("REVIEWER", "human_reviewer")
    r = asyncio.run(_approve(r, action, by))
    receipts.write(r)
    human.resolve(r["job_id"], {"decision": "approved", "action": action, "by": by,
                                "result": r["action"].get("status")})
    return r
