"""Command line: demo, audit, approve, view, queue.

  uv run python -m harness.cli demo knife_clear
  uv run python -m harness.cli audit <JOB|latest> [--json] [--case demo/cases/x.json]
  uv run python -m harness.cli approve <JOB|latest> [--action open_case|takedown|no_action] [--by NAME]
  uv run python -m harness.cli view <JOB|latest>
  uv run python -m harness.cli queue
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

import yaml
from rich.console import Console
from rich.table import Table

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


def cmd_approve(args) -> int:
    from harness.approval import ApprovalError, approve
    try:
        r = approve(args.job, args.action, args.by)
    except ApprovalError as e:
        console.print(f"[yellow]{e}[/yellow]")
        return 1
    console.rule(f"[b]human approval: {r['job_id']}[/b]")
    from harness.viewer import outcome_panel
    console.print(outcome_panel(r))
    console.print(r["summary"])
    return 0


def cmd_view(args) -> int:
    try:
        r = receipts.load(args.job)
    except (FileNotFoundError, receipts.ReceiptCorrupt) as e:
        console.print(f"[red]{e}[/red]")
        return 2
    from harness.viewer import render
    render(r, full=True)
    return 0


def cmd_audit(args) -> int:
    """Re-check a receipt: integrity, verdicts, score, lane, writes, surface, caps, ledger."""
    from harness.audit import FAIL, SKIP, audit, summary

    try:
        r = receipts.load(args.job)
    except (FileNotFoundError, receipts.ReceiptCorrupt) as e:
        console.print(f"[red]{e}[/red]")
        return 2
    case = None
    if args.case:
        try:
            case = json.loads(Path(args.case).read_text())
        except (OSError, json.JSONDecodeError) as e:
            console.print(f"[red]cannot read case {args.case}: {e}[/red]")
            return 2
    cfg = None
    if args.lanes:
        try:
            cfg = yaml.safe_load(Path(args.lanes).read_text())
        except (OSError, yaml.YAMLError) as e:
            console.print(f"[red]cannot read lanes config {args.lanes}: {e}[/red]")
            return 2
    checks = audit(r, case=case, cfg=cfg)
    failed = [c for c in checks if c.status == FAIL]
    if args.json:
        print(json.dumps({"job_id": r.get("job_id"), "receipt_version": r.get("receipt_version"),
                          "passed": not failed, "summary": summary(checks),
                          "checks": [c.as_dict() for c in checks]}, indent=2))
        return 1 if failed else 0

    console.rule(f"[b]audit {r.get('job_id')}[/b] ({r.get('receipt_version', 'unversioned')})")
    t = Table(show_header=True)
    for col in ("check", "status", "detail"):
        t.add_column(col)
    style = {FAIL: "red", SKIP: "yellow"}
    for c in checks:
        t.add_row(c.name, f"[{style[c.status]}]{c.status}[/{style[c.status]}]"
                  if c.status in style else "[green]pass[/green]", c.detail)
    console.print(t)
    line = summary(checks)
    console.print(f"[bold red]{line}[/bold red]" if failed else f"[bold green]{line}[/bold green]")
    return 1 if failed else 0


def cmd_queue(args) -> int:
    pend = human.pending()
    if not pend:
        console.print("human queue: empty")
    for job_id, e in pend.items():
        console.print(f"{job_id}  lane={e['lane']}  decider={e['decider']}  verifier={e['verifier']}  ({e['reason']})")
    bad = human.unreadable()
    if bad:
        console.print(f"[yellow]{len(bad)} unreadable line(s) in human/queue.jsonl ignored: "
                      + ", ".join(f"line {b['line']} ({b['reason']})" for b in bad) + "[/yellow]")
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
    a = sub.add_parser("audit", help="re-check a receipt: integrity, score, lane, writes, surface, caps")
    a.add_argument("job", nargs="?", default="latest")
    a.add_argument("--json", action="store_true", help="machine-readable result (exit 1 on a failed check)")
    a.add_argument("--case", help="case file, to re-check the listing hash")
    a.add_argument("--lanes", help="lanes config the job ran with, if not config/lanes.yaml")
    sub.add_parser("queue")
    args = p.parse_args(argv)
    try:
        return {"demo": cmd_demo, "audit": cmd_audit, "approve": cmd_approve,
                "view": cmd_view, "queue": cmd_queue}[args.cmd](args)
    except ModelUnavailable as e:
        console.print(f"[red]model unavailable:[/red] {e}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
