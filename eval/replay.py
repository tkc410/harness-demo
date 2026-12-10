"""Replay 500 synthetic listings through the harness and watch the action-rate alarm.

  make replay            # normal stream: takedown rate stays near baseline, alarm quiet
  make replay DRIFT=1    # from job 200 a simulated model update drops the exemption rules
                         # (decider AND verifier drift together, so independent review
                         # cannot catch it); the takedown rate climbs, the alarm fires and
                         # the auto lane is disabled for every job after that.
  make replay DRIFT=1 NOVELTY=0
                         # same, with the scoring engine's novelty penalty switched off, so
                         # drifted takedowns reach the auto lane and execute until the alarm
                         # fires. Shows the alarm as the last line of defence.
"""
from __future__ import annotations

import argparse
import copy
import asyncio
import json
import os
import sys
from collections import Counter

from rich.console import Console
from rich.table import Table

from agents.supervisor import run_job
from eval.synth import stream
from harness import receipts
from harness.alarm import ActionRateAlarm
from harness.config import lanes as lanes_cfg
from harness.models.base import ModelUnavailable, get_model, get_verifier_model

console = Console()


async def replay(n: int, drift_from: int | None, provider: str | None, novelty: bool = True) -> dict:
    alarm = ActionRateAlarm()
    lanes = None
    if not novelty:
        lanes = copy.deepcopy(lanes_cfg())
        lanes["weights"]["novelty"] = 0.0
        lanes["version"] += "+novelty_off"
    alarm_only = ["auto lane disabled by action-rate alarm"]
    base_m, base_v = get_model(provider), get_verifier_model(provider)
    drift_m = drift_v = None
    if drift_from is not None:
        drift_m = get_model(provider, drift=True)
        drift_v = get_verifier_model(provider, drift=True)
    phases = {"before": Counter(), "after": Counter()}
    wrong_auto_before = wrong_auto_after = held_by_alarm = wrong_held = 0
    drifted_wrong = Counter()
    checkpoints = []
    series = []
    for i, case in enumerate(stream(n), start=1):
        drifting = drift_from is not None and i >= drift_from
        m, v = (drift_m, drift_v) if drifting else (base_m, base_v)
        r = await run_job(case, model=m, verifier_model=v, side_effects=False,
                          auto_lane_enabled=alarm.auto_lane_enabled, job_id=f"replay-{i:04d}",
                          lanes_override=lanes)
        d = r["decider"]["output"] or {}
        phase = "before" if alarm.auto_lane_enabled else "after"
        phases[phase][r["lane"]] += 1
        wrong = d.get("action") != case["expected_action"]
        if r["lane"] == "auto" and wrong:
            if phase == "before":
                wrong_auto_before += 1
            else:
                wrong_auto_after += 1
        if phase == "after" and r["score"]["reasons"] == alarm_only:
            held_by_alarm += 1
            if wrong:
                wrong_held += 1
        if drifting and wrong:
            drifted_wrong[r["lane"] if phase == "before" else "after_alarm"] += 1
        if alarm.observe(d.get("action")):
            console.print(f"[bold red]ALARM[/bold red] job {i}: rolling takedown rate {alarm.fired_rate:.2f} "
                          f"vs baseline {alarm.baseline:.2f} (x{alarm.factor:g} band) -> "
                          f"[bold]auto lane DISABLED[/bold]")
        if i % 5 == 0:
            series.append((i, round(alarm.rate, 3), alarm.auto_lane_enabled, drifting))
        if i % 50 == 0:
            checkpoints.append((i, round(alarm.rate, 3), "on" if alarm.auto_lane_enabled else "OFF",
                                "yes" if drifting else "no"))
    return {"alarm": alarm, "phases": phases, "checkpoints": checkpoints, "series": series,
            "wrong_auto_before": wrong_auto_before, "wrong_auto_after": wrong_auto_after,
            "held_by_alarm": held_by_alarm, "wrong_held": wrong_held, "drifted_wrong": drifted_wrong,
            "model": base_m.label}


def _positive_int(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not an integer: {text!r}") from None
    if value < 1:
        raise argparse.ArgumentTypeError(f"must be >= 1, got {value}")
    return value


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("-n", type=_positive_int, default=500, help="number of listings (>= 1)")
    ap.add_argument("--drift", action="store_true", help="simulate a bad model update mid-stream")
    ap.add_argument("--drift-from", type=_positive_int, default=200)
    ap.add_argument("--no-novelty", action="store_true", help="set the novelty weight to 0 for this run")
    ap.add_argument("--model", default=os.environ.get("MODEL") or None)
    args = ap.parse_args(argv)
    drift_from = args.drift_from if args.drift else None
    if drift_from is not None and drift_from > args.n:
        ap.error(f"--drift-from {drift_from} is past the end of the run (-n {args.n}); "
                 f"the drift would never happen and the summary would record it as if it had")
    console.rule(f"[b]replay {args.n} synthetic listings"
                 + (f", drift injected at job {drift_from}" if drift_from else "")
                 + (", novelty penalty OFF" if args.no_novelty else "") + "[/b]")
    try:
        res = asyncio.run(replay(args.n, drift_from, args.model, novelty=not args.no_novelty))
    except ModelUnavailable as e:
        console.print(f"[red]model unavailable:[/red] {e}")
        return 2
    alarm = res["alarm"]
    t = Table(title=f"Rolling takedown rate (window {alarm.window.maxlen}, baseline {alarm.baseline})")
    for c in ("job", "takedown rate", "auto lane", "drifted model"):
        t.add_column(c, justify="right")
    for row in res["checkpoints"]:
        style = "red" if row[2] == "OFF" else ""
        t.add_row(*[str(x) for x in row], style=style)
    console.print(t)
    s = Table(title="Lanes", show_header=True)
    s.add_column("phase")
    for lane in ("auto", "human", "halt"):
        s.add_column(lane, justify="right")
    for ph in ("before", "after"):
        label = "before alarm" if ph == "before" else "after alarm (auto disabled)"
        s.add_row(label, *[str(res["phases"][ph][l]) for l in ("auto", "human", "halt")])
    console.print(s)
    if drift_from:
        dw = res["drifted_wrong"]
        console.print(f"drifted (wrong) verdicts before the alarm: auto={dw['auto']} (executed), "
                      f"human={dw['human']}, halt={dw['halt']}; after the alarm: {dw['after_alarm']} (none auto)")
    console.print(f"wrong actions executed in the auto lane before the alarm: {res['wrong_auto_before']}")
    console.print(f"wrong actions executed in the auto lane after the alarm:  {res['wrong_auto_after']}")
    if alarm.fired_at:
        console.print(f"[bold red]alarm fired at job {alarm.fired_at}[/bold red]; auto lane disabled. "
                      f"{res['held_by_alarm']} jobs that would have run in the auto lane went to a human instead "
                      f"({res['wrong_held']} of them wrong).")
    else:
        console.print(f"[green]alarm quiet[/green]: final rolling takedown rate {alarm.rate:.3f} "
                      f"within [{alarm.baseline / alarm.factor:.3f}, {alarm.baseline * alarm.factor:.3f}]")
    out = receipts.receipts_dir() / "replay-summary.json"
    out.write_text(json.dumps({"n": args.n, "drift_from": drift_from, "model": res["model"],
                               "alarm_fired_at": alarm.fired_at, "alarm_rate": alarm.fired_rate,
                               "lanes": {k: dict(v) for k, v in res["phases"].items()},
                               "wrong_auto_before": res["wrong_auto_before"],
                               "wrong_auto_after": res["wrong_auto_after"],
                               "held_by_alarm": res["held_by_alarm"], "wrong_held": res["wrong_held"],
                               "novelty": not args.no_novelty,
                               "baseline": alarm.baseline, "factor": alarm.factor,
                               "series": res["series"],
                               "checkpoints": res["checkpoints"]}, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
