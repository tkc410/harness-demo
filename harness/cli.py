"""Command line: demo, approve, view, queue.

  uv run python -m harness.cli demo knife_clear
  uv run python -m harness.cli approve <JOB|latest> [--action open_case|takedown|no_action] [--by NAME]
  uv run python -m harness.cli view <JOB|latest>
  uv run python -m harness.cli queue
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys

from rich.console import Console

from harness import human, receipts
from harness.config import path
from harness.models.base import ModelUnavailable

console = Console()


def cmd_demo(args) -> int:
    from agents.supervisor import run_job
    case_file = path("demo", "cases", f"{args.case}.json")
    if not case_file.exists():
        names = ", ".join(sorted(p.stem for p in path("demo", "cases").glob("*.json")))
        console.print(f"[red]unknown case '{args.case}'.[/red] Available: {names}")
        return 2
    case = json.loads(case_file.read_text())
    console.rule(f"[b]harness demo: {args.case}[/b]")
    console.print(f"listing [b]{case['listing']['listing_id']}[/b]: {case['listing']['title']}")
    r = asyncio.run(run_job(case))
    from harness.viewer import render
    render(r, full=args.full)
    console.print(f"\nreceipt written: [b]receipts/{r['job_id']}.json[/b]")
    if r.get("human", {}).get("queued"):
        console.print(f"queued for a human. Resolve with: [b]make approve JOB={r['job_id']}[/b]")
    console.print(f"full trace: [b]make view JOB={r['job_id']}[/b]")
    return 0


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


def cmd_approve(args) -> int:
    try:
        r = receipts.load(args.job)
    except FileNotFoundError as e:
        console.print(f"[red]{e}[/red]")
        return 2
    if args.job in ("", "latest"):
        pend = human.pending()
        if not pend:
            console.print("[yellow]human queue is empty[/yellow]")
            return 1
        r = receipts.load(list(pend)[-1])
    if r["job_id"] not in human.pending():
        h = r.get("human") or {}
        state = f"already {h['decision']} ({h['action']}) by {h['by']}" if h.get("decision") else f"lane={r.get('lane')}"
        console.print(f"[yellow]{r['job_id']} is not pending in human/queue.jsonl[/yellow]: {state}")
        return 1
    d = (r.get("decider") or {}).get("output") or {}
    action = args.action or ("open_case" if r["lane"] == "halt" else d.get("action", "open_case"))
    by = args.by or os.environ.get("REVIEWER", "human_reviewer")
    r = asyncio.run(_approve(r, action, by))
    receipts.write(r)
    human.resolve(r["job_id"], {"decision": "approved", "action": action, "by": by,
                                "result": r["action"].get("status")})
    console.rule(f"[b]human approval: {r['job_id']}[/b]")
    from harness.viewer import outcome_panel
    console.print(outcome_panel(r))
    console.print(r["summary"])
    return 0


def cmd_view(args) -> int:
    try:
        r = receipts.load(args.job)
    except FileNotFoundError as e:
        console.print(f"[red]{e}[/red]")
        return 2
    from harness.viewer import render
    render(r, full=True)
    return 0


def cmd_queue(args) -> int:
    pend = human.pending()
    if not pend:
        console.print("human queue: empty")
    for job_id, e in pend.items():
        console.print(f"{job_id}  lane={e['lane']}  decider={e['decider']}  verifier={e['verifier']}  ({e['reason']})")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="harness")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo")
    d.add_argument("case")
    d.add_argument("--full", action="store_true", help="also show tool calls, context and scoring tables")
    a = sub.add_parser("approve")
    a.add_argument("job", nargs="?", default="latest")
    a.add_argument("--action", choices=["open_case", "takedown", "no_action"])
    a.add_argument("--by")
    v = sub.add_parser("view")
    v.add_argument("job", nargs="?", default="latest")
    sub.add_parser("queue")
    args = p.parse_args(argv)
    try:
        return {"demo": cmd_demo, "approve": cmd_approve, "view": cmd_view, "queue": cmd_queue}[args.cmd](args)
    except ModelUnavailable as e:
        console.print(f"[red]model unavailable:[/red] {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
