import asyncio
import json

import pytest

from harness import human, receipts
from harness.config import path


@pytest.fixture(autouse=True)
def isolated_runtime(tmp_path, monkeypatch):
    """Receipts and the human queue go to a temp dir during tests."""
    rdir = tmp_path / "receipts"
    rdir.mkdir()
    monkeypatch.setattr(receipts, "receipts_dir", lambda: rdir)
    monkeypatch.setattr(human, "queue_path", lambda: tmp_path / "queue.jsonl")
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.delenv("VERIFIER_MODEL", raising=False)
    return tmp_path


def load_case(name):
    return json.loads(path("demo", "cases", f"{name}.json").read_text())


def run(case, **kw):
    from agents.supervisor import run_job
    return asyncio.run(run_job(case, **kw))
