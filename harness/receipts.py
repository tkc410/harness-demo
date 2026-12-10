"""Receipts: one JSON file per job in receipts/. The trace is the audit, not the chat log."""
from __future__ import annotations

import json
from pathlib import Path

from harness.config import path

RECEIPT_VERSION = "receipt@1.0.0"


def receipts_dir() -> Path:
    d = path("receipts")
    d.mkdir(exist_ok=True)
    return d


def summary_line(r: dict) -> str:
    d = r.get("decider", {}).get("output") or {}
    act = r.get("action") or {}
    tool_calls = r.get("tool_calls", [])
    denied = sum(1 for c in tool_calls if c["decision"] != "allow")
    parts = [f"{r['job_id']}: {r['listing_id']}",
             f"decider={d.get('subclass', '?')}/{d.get('action', '?')}",
             f"verifier={'agrees' if not r.get('disagreement') else 'DISAGREES'}",
             f"score={r.get('score', {}).get('value')}",
             f"lane={r.get('lane')}",
             f"action={act.get('status', 'none')}",
             f"tools={len(tool_calls)} ({denied} refused)"]
    if r.get("injection_attempts"):
        parts.append(f"injection_attempts={len(r['injection_attempts'])}")
    h = r.get("human") or {}
    if h.get("decision"):
        parts.append(f"human={h['decision']} by {h['by']}")
    elif h.get("queued"):
        parts.append("awaiting human (make approve JOB=" + r["job_id"] + ")")
    return " | ".join(parts)


def write(receipt: dict) -> Path:
    receipt["summary"] = summary_line(receipt)
    p = receipts_dir() / f"{receipt['job_id']}.json"
    p.write_text(json.dumps(receipt, indent=2, default=str) + "\n")
    return p


def resolve(job: str) -> Path:
    """Find a receipt by exact id, unique prefix, or 'latest'."""
    d = receipts_dir()
    files = sorted((f for f in d.glob("*.json") if not f.stem.startswith(("eval-", "replay-"))),
                   key=lambda f: f.stat().st_mtime)
    if not files:
        raise FileNotFoundError("no receipts yet: run `make demo CASE=knife_clear` first")
    if job in ("", "latest"):
        return files[-1]
    exact = d / f"{job}.json"
    if exact.exists():
        return exact
    matches = [f for f in files if f.stem.startswith(job)]
    if len(matches) == 1:
        return matches[0]
    raise FileNotFoundError(f"no unique receipt for '{job}' ({len(matches)} matches)")


def load(job: str) -> dict:
    return json.loads(resolve(job).read_text())
