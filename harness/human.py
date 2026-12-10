"""Human in the lead: halted and human-lane jobs go to human/queue.jsonl (append-only).
`make approve JOB=...` resolves one: a human picks the action and the Actor performs it under
the human's approval, which policy_check records."""
from __future__ import annotations

import datetime as dt
import json

from harness.config import path


def queue_path():
    p = path("human", "queue.jsonl")
    p.parent.mkdir(exist_ok=True)
    return p


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def enqueue(entry: dict) -> None:
    with queue_path().open("a") as f:
        f.write(json.dumps({"status": "pending", "queued_at": now(), **entry}) + "\n")


def entries() -> list[dict]:
    p = queue_path()
    if not p.exists():
        return []
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()]


def pending() -> dict[str, dict]:
    """Latest state per job; returns only jobs whose latest line is still pending."""
    state: dict[str, dict] = {}
    for e in entries():
        state[e["job_id"]] = e
    return {k: v for k, v in state.items() if v["status"] == "pending"}


def resolve(job_id: str, decision: dict) -> None:
    with queue_path().open("a") as f:
        f.write(json.dumps({"job_id": job_id, "status": "resolved", "resolved_at": now(), **decision}) + "\n")
