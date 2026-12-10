"""Human in the lead: halted and human-lane jobs go to human/queue.jsonl (append-only).
`make approve JOB=...` resolves one: a human picks the action and the Actor performs it under
the human's approval, which policy_check records.

The queue is append-only and is the only record of a halted job, so a single unreadable line
(a crash mid-append, a hand edit) must not take away every other entry: `entries()` skips it and
`unreadable()` names it, and `make queue` prints the count instead of failing.
"""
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


def _append(entry: dict) -> None:
    """Append one JSON line. If the file ends mid-line (a torn append), start a new line first so a
    later entry is never glued onto the broken one and lost with it."""
    body = json.dumps(entry) + "\n"
    with queue_path().open("a+") as f:
        f.seek(0, 2)
        if f.tell():
            f.seek(f.tell() - 1)
            if f.read(1) != "\n":
                body = "\n" + body
        f.write(body)


def enqueue(entry: dict) -> None:
    _append({"status": "pending", "queued_at": now(), **entry})


def _scan() -> tuple[list[dict], list[dict]]:
    """(readable entries, problems). A problem is {line, reason, text} for a line we had to skip."""
    p = queue_path()
    if not p.exists():
        return [], []
    out: list[dict] = []
    problems: list[dict] = []
    for n, line in enumerate(p.read_text().splitlines(), start=1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except json.JSONDecodeError as e:
            problems.append({"line": n, "reason": f"{e.msg} (column {e.colno})", "text": line[:120]})
            continue
        if not isinstance(entry, dict) or not entry.get("job_id") or not entry.get("status"):
            problems.append({"line": n, "reason": "entry without job_id/status", "text": line[:120]})
            continue
        out.append(entry)
    return out, problems


def entries() -> list[dict]:
    return _scan()[0]


def unreadable() -> list[dict]:
    """Lines the queue could not read. Never silently dropped: `make queue` reports the count."""
    return _scan()[1]


def pending() -> dict[str, dict]:
    """Latest state per job; returns only jobs whose latest line is still pending."""
    state: dict[str, dict] = {}
    for e in entries():
        state[e["job_id"]] = e
    return {k: v for k, v in state.items() if v["status"] == "pending"}


def newest_pending() -> str | None:
    """The pending job queued most recently (by queued_at, falling back to queue order)."""
    pend = pending()
    if not pend:
        return None
    return max(pend, key=lambda j: (pend[j].get("queued_at") or "", j))


def resolve(job_id: str, decision: dict) -> None:
    _append({"job_id": job_id, "status": "resolved", "resolved_at": now(), **decision})
