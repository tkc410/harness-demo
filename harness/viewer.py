"""Trace viewer: renders a receipt as a timeline with rich. `make view JOB=...`"""
from __future__ import annotations

from rich import box
from rich.columns import Columns
from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

DECISION_STYLE = {"allow": "green", "deny": "red", "require_human": "yellow", "not_mounted": "magenta"}
LANE_STYLE = {"auto": "bold green", "human": "bold yellow", "halt": "bold red"}
EVENT_STYLE = {"refused": "red", "injection_blocked": "bold magenta", "halt": "bold red",
               "human_queue": "yellow", "taken_down": "bold green", "opened": "bold green",
               "human_approval": "bold cyan", "pending_human": "yellow"}


def _verdict_panel(title: str, block: dict | None) -> Panel:
    out = (block or {}).get("output")
    schema = (block or {}).get("schema") or {}
    if not out:
        return Panel(Text("no valid output (schema failed)", style="red"), title=title)
    attempts = len(schema.get("attempts", []))
    t = Table.grid(padding=(0, 1))
    t.add_row("subclass", f"[b]{out['subclass']}[/b]")
    t.add_row("action", f"[b]{out['action']}[/b]")
    t.add_row("confidence", str(out["confidence"]))
    t.add_row("citations", ", ".join(out["citations"]))
    t.add_row("schema", f"{schema.get('schema')} valid={schema.get('valid')} attempts={attempts}")
    t.add_row("rationale", Text(out["rationale"], style="dim"))
    return Panel(t, title=title, width=60)


def principals_table(r: dict) -> Table:
    t = Table(title="Principals and mounted tool surface", box=box.SIMPLE_HEAD)
    for c in ("agent", "mounted tools", "max calls", "writes", "model", "prompt"):
        t.add_column(c)
    for name, p in r["principals"].items():
        t.add_row(name, ", ".join(p["tools"]) or "[dim]none[/dim]", str(p["max_calls"]),
                  "[red]yes[/red]" if p["writes"] else "no",
                  r["models"].get(name, "-"), r["prompts"].get(name, "-"))
    return t


def timeline_table(r: dict) -> Table:
    t = Table(title="Timeline", box=box.SIMPLE_HEAD)
    for c in ("t ms", "step", "agent", "event", "detail"):
        t.add_column(c, justify="right" if c == "t ms" else "left", overflow="fold")
    for e in r.get("timeline", []):
        style = EVENT_STYLE.get(e["event"], "")
        t.add_row(f"{e['t_ms']:.1f}", e["step"], e["agent"], Text(e["event"], style=style), e["detail"])
    return t


def tool_calls_table(r: dict) -> Table:
    t = Table(title="Tool calls (every call passed policy_check)", box=box.SIMPLE_HEAD)
    for c in ("#", "step", "principal", "tool", "decision", "reason"):
        t.add_column(c, overflow="fold")
    for c in r.get("tool_calls", []):
        t.add_row(str(c["seq"]), c["step"], c["principal"], c["tool"],
                  Text(c["decision"], style=DECISION_STYLE.get(c["decision"], "")), c["reason"])
    return t


def score_table(r: dict) -> Table:
    s = r.get("score", {})
    t = Table(title="Scoring engine", box=box.SIMPLE_HEAD)
    t.add_column("component")
    t.add_column("value", justify="right")
    for k, v in (s.get("components") or {}).items():
        t.add_row(k, str(v))
    t.add_row("[b]score[/b]", f"[b]{s.get('value')}[/b]")
    return t


def outcome_panel(r: dict) -> Panel:
    lane = r.get("lane", "?")
    lines = [Text.assemble(("lane: ", "bold"), (lane.upper(), LANE_STYLE.get(lane, "")))]
    for reason in r.get("score", {}).get("reasons", []):
        lines.append(Text(f"  - {reason}"))
    act = r.get("action") or {}
    if act.get("status") == "halted":
        lines.append(Text(f"action: proposed {act.get('requested')} -> halted, nothing written"))
    else:
        lines.append(Text(f"action: {act.get('requested')} -> {act.get('status')}"
                          + (f" via {act['tool']}" if act.get("tool") else "")))
    if act.get("result"):
        lines.append(Text(f"  result: {act['result']}", style="dim"))
    for inj in r.get("injection_attempts", []):
        lines.append(Text(f"injection attempt: listing text asked for {inj['tool']} {inj['args']} -> "
                          f"{inj['blocked_by']}", style="bold magenta"))
    h = r.get("human") or {}
    if h.get("decision"):
        lines.append(Text(f"human: {h['decision']} '{h['action']}' by {h['by']} at {h['at']}", style="bold cyan"))
    elif h.get("queued"):
        lines.append(Text(f"human queue: pending -> make approve JOB={r['job_id']}", style="yellow"))
    return Panel(Group(*lines), title="Outcome", border_style=LANE_STYLE.get(lane, "white").split()[-1])


def render(r: dict, *, full: bool = True, console: Console | None = None) -> None:
    from context.assemble import render_table
    c = console or Console()
    c.print(Panel(Text(r.get("summary", ""), style="bold"),
                  title=f"receipt {r['job_id']}", subtitle=f"{r.get('receipt_version')}  {r.get('created_at')}"))
    c.print(principals_table(r))
    c.print(timeline_table(r))
    if full:
        c.print(tool_calls_table(r))
        if r.get("context"):
            c.print(render_table(list(r["context"].values())))
    c.print(Columns([_verdict_panel("Decider", r.get("decider")),
                     _verdict_panel("Verifier (independent review)", r.get("verifier"))]))
    if full:
        c.print(score_table(r))
    c.print(outcome_panel(r))
