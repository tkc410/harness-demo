#!/usr/bin/env python3
"""Browser view for the harness demo.

  make ui      -> http://127.0.0.1:8766

Run a case, watch the job as a timeline (agents, mounted tools, every tool call and its policy
check, decider vs verifier, the scoring engine, the lane), approve halted jobs as the human in the
lead, and run the golden-set gate and the drift replay. Standard library server; the harness runs
in-process on the mock model, exactly as the CLI does. Binds to 127.0.0.1.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

ROOT = Path(__file__).resolve().parents[1]
UI = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
os.environ["MODEL"] = "mock"   # the browser view always uses the deterministic mock model

from harness import human, receipts  # noqa: E402
from harness.approval import ApprovalError, approve  # noqa: E402
from harness.config import load_yaml  # noqa: E402

CASES = ROOT / "demo" / "cases"
_lock = threading.Lock()   # one job at a time: receipts and the human queue are plain files
REVIEWER = re.compile(r"^[A-Za-z0-9_.@ -]{1,40}$")


def list_cases() -> list[dict]:
    out = []
    for p in sorted(CASES.glob("*.json")):
        c = json.loads(p.read_text())
        out.append({"id": p.stem, "title": c["listing"]["title"], "listing_id": c["listing"]["listing_id"],
                    "category": c["listing"].get("category"), "expected_action": c.get("expected_action")})
    return out


def case_listing(case_id: str) -> dict | None:
    p = CASES / f"{case_id}.json"
    return json.loads(p.read_text())["listing"] if p.exists() else None


def list_jobs() -> list[dict]:
    pend = human.pending()
    rows = []
    for f in receipts.receipts_dir().glob("*.json"):
        if f.stem.startswith(("eval-", "replay-")):
            continue
        try:
            r = json.loads(f.read_text())
        except json.JSONDecodeError:
            continue
        h = r.get("human") or {}
        rows.append({"job_id": r["job_id"], "case_id": r.get("case_id"), "lane": r.get("lane"),
                     "action": (r.get("action") or {}).get("status"), "created_at": r.get("created_at"),
                     "pending": r["job_id"] in pend, "human": h.get("decision"),
                     "refused": sum(1 for c in r.get("tool_calls", []) if c["decision"] != "allow"),
                     "injections": len(r.get("injection_attempts") or [])})
    return sorted(rows, key=lambda r: r["created_at"] or "", reverse=True)


def with_extras(r: dict) -> dict:
    r = dict(r)
    r["_listing"] = case_listing(r.get("case_id", ""))
    r["_pending"] = r["job_id"] in human.pending()
    return r


def run_case(case_id: str) -> dict:
    from agents.supervisor import run_job
    p = CASES / f"{Path(case_id).name}.json"
    if not p.exists():
        raise LookupError(f"unknown case {case_id!r}")
    with _lock:
        r = asyncio.run(run_job(json.loads(p.read_text())))
    return with_extras(receipts.load(r["job_id"]))


def run_module(args: list[str], result_file: str) -> dict:
    with _lock:
        proc = subprocess.run([sys.executable, "-m", *args], cwd=ROOT, capture_output=True, text=True,
                              timeout=300, env={**os.environ, "MODEL": "mock", "COLUMNS": "120"})
    out = receipts.receipts_dir() / result_file
    if not out.exists():
        raise RuntimeError((proc.stderr or proc.stdout).strip()[-400:] or "no result written")
    data = json.loads(out.read_text())
    data["_exit_code"] = proc.returncode
    return data


class Handler(BaseHTTPRequestHandler):
    server_version = "harness-ui"

    def log_message(self, fmt, *args):
        pass

    def _send(self, status: int, body: bytes, ctype: str):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, obj) -> None:
        self._send(status, json.dumps(obj, default=str).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        url = urlparse(self.path)
        q = parse_qs(url.query)
        try:
            if url.path in ("/", "/index.html"):
                return self._send(200, (UI / "index.html").read_bytes(), "text/html; charset=utf-8")
            if url.path == "/app.js":
                return self._send(200, (UI / "app.js").read_bytes(), "text/javascript; charset=utf-8")
            if url.path == "/api/cases":
                return self._json(200, list_cases())
            if url.path == "/api/jobs":
                return self._json(200, list_jobs())
            if url.path == "/api/job":
                job = re.sub(r"[^\w-]", "", q.get("id", [""])[0])
                return self._json(200, with_extras(receipts.load(job))) if job else self._json(400, {"error": "id required"})
            if url.path == "/api/config":
                from tools.registry import TOOLS
                return self._json(200, {"lanes": load_yaml("config/lanes.yaml"), "alarms": load_yaml("config/alarms.yaml"),
                                        "tools": {name: spec[0] for name, spec in TOOLS.items()}})
            if url.path == "/api/last":
                d = receipts.receipts_dir()
                pick = lambda n: json.loads((d / n).read_text()) if (d / n).exists() else None  # noqa: E731
                return self._json(200, {"eval": pick("eval-mock.json"), "replay": pick("replay-summary.json")})
        except FileNotFoundError as e:
            return self._json(404, {"error": str(e)})
        except receipts.ReceiptCorrupt as e:
            return self._json(422, {"error": str(e)})
        self._json(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        raw_len = self.headers.get("Content-Length") or "0"
        try:
            length = int(raw_len)
        except ValueError:
            return self._json(400, {"error": f"Content-Length must be a number, got {raw_len!r}"})
        if length < 0:
            return self._json(400, {"error": f"Content-Length must be >= 0, got {length}"})
        if length > 4096:
            return self._json(413, {"error": "request too large"})
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._json(400, {"error": "invalid JSON"})
        try:
            if path == "/api/run":
                return self._json(200, run_case(str(body.get("case", ""))))
            if path == "/api/approve":
                by = str(body.get("by") or "human_reviewer").strip()
                if not REVIEWER.match(by):
                    return self._json(400, {"error": "reviewer name: letters, digits, spaces, . _ - @ (max 40)"})
                job = re.sub(r"[^\w-]", "", str(body.get("job", "")))
                with _lock:
                    r = approve(job, body.get("action") or None, by)
                return self._json(200, with_extras(r))
            if path == "/api/eval":
                return self._json(200, run_module(["eval.run_eval", "--model", "mock"], "eval-mock.json"))
            if path == "/api/replay":
                args = ["eval.replay"] + (["--drift"] if body.get("drift") else []) + ([] if body.get("novelty", True) else ["--no-novelty"])
                return self._json(200, run_module(args, "replay-summary.json"))
        except (LookupError, ApprovalError) as e:
            return self._json(400, {"error": str(e)})
        except Exception as e:  # noqa: BLE001
            return self._json(500, {"error": f"{type(e).__name__}: {e}"})
        self._json(404, {"error": "not found"})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8766)
    args = ap.parse_args()
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"harness view: http://127.0.0.1:{args.port}  (Ctrl-C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
