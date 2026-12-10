"""Receipts: one JSON file per job in receipts/. The trace is the audit, not the chat log.

A receipt carries an `integrity` block: a SHA-256 over every other field of the document. That is
what makes a receipt checkable by someone who did not run the job: edit one verdict, one tool
decision or one score, and the digest no longer matches (`harness audit` recomputes it).

Writes are atomic (temp file in the same directory + os.replace), so a job that dies mid-write
leaves the previous receipt intact instead of a truncated JSON file.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

from harness.config import path

RECEIPT_VERSION = "receipt@1.1.0"
INTEGRITY_ALGORITHM = "sha256"


class ReceiptCorrupt(ValueError):
    """The receipt file exists but is not readable as a receipt."""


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


def canonical_bytes(receipt: dict) -> bytes:
    """Deterministic encoding of everything the digest covers (i.e. every field but `integrity`)."""
    body = {k: v for k, v in receipt.items() if k != "integrity"}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), default=str).encode()


def digest(receipt: dict) -> str:
    return f"{INTEGRITY_ALGORITHM}:" + hashlib.sha256(canonical_bytes(receipt)).hexdigest()


def write(receipt: dict) -> Path:
    receipt.pop("integrity", None)
    receipt["summary"] = summary_line(receipt)
    receipt["integrity"] = {"algorithm": INTEGRITY_ALGORITHM, "digest": digest(receipt),
                            "covers": "every field of this receipt except this block"}
    p = receipts_dir() / f"{receipt['job_id']}.json"
    body = json.dumps(receipt, indent=2, default=str) + "\n"
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=f".{p.stem}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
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
    p = resolve(job)
    try:
        return json.loads(p.read_text())
    except json.JSONDecodeError as e:
        raise ReceiptCorrupt(f"{p.name} is not valid JSON ({e.msg} at line {e.lineno}); "
                             f"{p.stat().st_size} bytes on disk. A receipt is only written "
                             f"atomically, so this file was edited or truncated outside the harness.") from e
