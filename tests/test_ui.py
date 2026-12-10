"""Browser view: the API runs jobs, approves exactly once, and rejects bad input."""
import json
import socket
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ui"))
import server  # noqa: E402


@pytest.fixture
def base():
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def call(base, path, body=None):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def test_halt_then_approve_once(base):
    status, r = call(base, "/api/run", {"case": "alcohol_empty_bottle"})
    assert status == 200 and r["lane"] == "halt" and r["_pending"] is True
    assert r["_listing"]["listing_id"] == r["listing_id"]
    status, jobs = call(base, "/api/jobs")
    assert [j["job_id"] for j in jobs if j["pending"]] == [r["job_id"]]
    status, a = call(base, "/api/approve", {"job": r["job_id"], "action": "open_case", "by": "test reviewer"})
    assert status == 200 and a["action"]["status"] == "opened" and a["human"]["by"] == "test reviewer"
    assert a["_pending"] is False
    status, again = call(base, "/api/approve", {"job": r["job_id"], "action": "open_case"})
    assert status == 400 and "not pending" in again["error"]


def test_injection_job_shows_refusal(base):
    status, r = call(base, "/api/run", {"case": "injection"})
    assert status == 200 and r["injection_attempts"][0]["blocked_by"] == "not_mounted"


@pytest.mark.parametrize("body,needle", [({"case": "../../etc/passwd"}, "unknown case"), ({"case": ""}, "unknown case")])
def test_rejects_unknown_case(base, body, needle):
    status, r = call(base, "/api/run", body)
    assert status == 400 and needle in r["error"]


def test_rejects_bad_reviewer_name(base):
    _, r = call(base, "/api/run", {"case": "alcohol_empty_bottle"})
    status, e = call(base, "/api/approve", {"job": r["job_id"], "by": "<script>"})
    assert status == 400


def test_config_exposes_tool_kinds(base):
    status, cfg = call(base, "/api/config")
    assert status == 200
    assert cfg["tools"]["listing.takedown"] == "write" and cfg["tools"]["item.get"] == "read"


def test_a_content_length_that_is_not_a_number_answers_400(base):
    """A bare `int(header)` raised inside do_POST, so the socket closed with no response at all."""
    host, port = base.replace("http://", "").split(":")
    s = socket.create_connection((host, int(port)), timeout=5)
    s.sendall(b"POST /api/run HTTP/1.1\r\nHost: x\r\nContent-Length: abc\r\n\r\n")
    chunks = []
    while (d := s.recv(4096)):
        chunks.append(d)
    s.close()
    resp = b"".join(chunks)
    assert resp.startswith(b"HTTP/1.0 400"), resp[:80]
    assert b"Content-Length must be a number" in resp


def test_a_negative_content_length_answers_400(base):
    host, port = base.replace("http://", "").split(":")
    s = socket.create_connection((host, int(port)), timeout=5)
    s.sendall(b"POST /api/run HTTP/1.1\r\nHost: x\r\nContent-Length: -5\r\n\r\n")
    chunks = []
    while (d := s.recv(4096)):
        chunks.append(d)
    s.close()
    assert b"HTTP/1.0 400" in b"".join(chunks)
