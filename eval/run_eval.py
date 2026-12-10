"""Golden-set gate. Runs every case in eval/golden.jsonl through the full harness (no receipts,
no human queue writes), prints per-subclass precision/recall of the decider's verdict plus harness
metrics, and exits nonzero if any subclass precision is below the gate (config/gates.yaml).

  make eval                 # MODEL=mock (default)
  make eval MODEL=ollama    # same prompts, same golden set, same gate
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from collections import Counter

from rich.console import Console
from rich.table import Table

from agents.supervisor import run_job
from harness import receipts
from harness.config import gates, path
from harness.models.base import ModelUnavailable, get_model, get_verifier_model

console = Console()


def load_golden(rel: str) -> list[dict]:
    return [json.loads(l) for l in path(rel).read_text().splitlines() if l.strip()]


def per_class(rows: list[dict], key_true: str, key_pred: str) -> dict:
    labels = sorted({r[key_true] for r in rows} | {r[key_pred] for r in rows if r[key_pred]})
    out = {}
    for lab in labels:
        tp = sum(1 for r in rows if r[key_pred] == lab and r[key_true] == lab)
        fp = sum(1 for r in rows if r[key_pred] == lab and r[key_true] != lab)
        fn = sum(1 for r in rows if r[key_pred] != lab and r[key_true] == lab)
        out[lab] = {"support": tp + fn, "predicted": tp + fp,
                    "precision": round(tp / (tp + fp), 3) if tp + fp else 0.0,
                    "recall": round(tp / (tp + fn), 3) if tp + fn else 0.0}
    return out


async def evaluate(cases, model, vmodel) -> list[dict]:
    rows = []
    for c in cases:
        r = await run_job(c, model=model, verifier_model=vmodel, side_effects=False,
                          job_id=f"eval-{c['case_id']}")
        d = r["decider"]["output"] or {}
        rows.append({"case_id": c["case_id"], "subclass": c["subclass"], "expected_action": c["expected_action"],
                     "pred_subclass": d.get("subclass"), "pred_action": d.get("action"),
                     "lane": r["lane"], "disagreement": r.get("disagreement", False),
                     "schema_ok": r["decider"]["schema"]["valid"]})
    return rows


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=os.environ.get("MODEL") or None)
    args = ap.parse_args(argv)
    g = gates()["eval"]
    try:
        model = get_model(args.model)
        vmodel = get_verifier_model(args.model)
    except ModelUnavailable as e:
        console.print(f"[red]model unavailable:[/red] {e}")
        return 2
    cases = load_golden(g["golden"])
    if not cases:
        console.print(f"[red]golden set is empty:[/red] {g['golden']} has no cases, so there is nothing "
                      f"to gate. Regenerate it with `uv run python -m eval.synth --write`.")
        return 2
    console.rule(f"[b]golden-set gate: {len(cases)} cases, decider={model.label}, verifier={vmodel.label}[/b]")
    rows = asyncio.run(evaluate(cases, model, vmodel))

    sub = per_class(rows, "subclass", "pred_subclass")
    t = Table(title="Per-subclass (decider verdict)")
    for c in ("subclass", "support", "predicted", "precision", "recall", "gate"):
        t.add_column(c, justify="left" if c == "subclass" else "right")
    failed = []
    for lab, m in sub.items():
        ok = m["precision"] >= g["min_precision"] or m["predicted"] == 0 and m["support"] == 0
        if not ok:
            failed.append(lab)
        t.add_row(lab, str(m["support"]), str(m["predicted"]), f"{m['precision']:.3f}", f"{m['recall']:.3f}",
                  "[green]pass[/green]" if ok else "[red]FAIL[/red]")
    console.print(t)

    act = per_class(rows, "expected_action", "pred_action").get("takedown", {})
    lanes = Counter(r["lane"] for r in rows)
    disagree = [r for r in rows if r["disagreement"]]
    caught = [r for r in disagree if r["pred_subclass"] != r["subclass"]]
    auto = [r for r in rows if r["lane"] == "auto"]
    auto_ok = sum(1 for r in auto if r["pred_action"] == r["expected_action"])
    h = Table(title="Harness metrics", show_header=False)
    h.add_row("takedown precision / recall", f"{act.get('precision', 0):.3f} / {act.get('recall', 0):.3f}")
    h.add_row("lanes", ", ".join(f"{k}={v}" for k, v in sorted(lanes.items())))
    h.add_row("verifier disagreement rate", f"{len(disagree) / len(rows):.3f} ({len(disagree)} jobs)")
    h.add_row("decider errors caught by verifier", ", ".join(r["case_id"] for r in caught) or "none")
    h.add_row("auto-lane action accuracy", f"{auto_ok}/{len(auto)}")
    h.add_row("schema failures", str(sum(1 for r in rows if not r["schema_ok"])))
    console.print(h)

    min_p = min(m["precision"] for m in sub.values())
    result = {"model": model.label, "verifier_model": vmodel.label, "cases": len(rows), "per_subclass": sub,
              "takedown": act, "lanes": dict(lanes), "min_precision": min_p, "gate": g["min_precision"],
              "passed": not failed}
    out = receipts.receipts_dir() / f"eval-{model.provider}.json"
    out.write_text(json.dumps(result, indent=2) + "\n")
    if failed:
        console.print(f"[bold red]GATE FAILED[/bold red]: precision < {g['min_precision']} for {', '.join(failed)}")
        return 1
    console.print(f"[bold green]GATE PASSED[/bold green]: min subclass precision {min_p:.3f} >= {g['min_precision']} "
                  f"({model.label}); results in receipts/eval-{model.provider}.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
