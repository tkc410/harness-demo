"""Schema reject-and-retry (never patch), model swap failure modes, golden-set gate."""
import json

from harness.models.base import ModelUnavailable, get_model
from harness.models.mock import MockModel
from tests.conftest import load_case, run


class FlakyOnce(MockModel):
    def __init__(self):
        super().__init__()
        self.calls = 0

    async def complete(self, role, system, payload):
        if role == "decider":
            self.calls += 1
            if self.calls == 1:
                return json.dumps({"subclass": "knife.switchblade", "action": "takedown", "confidence": 1.7,
                                   "citations": ["KNV-1.1"], "rationale": "bad confidence"})
        return await super().complete(role, system, payload)


class AlwaysBad(MockModel):
    async def complete(self, role, system, payload):
        if role == "decider":
            return "Sure! I think it should be taken down."
        return await super().complete(role, system, payload)


def test_invalid_output_is_retried_not_patched():
    m = FlakyOnce()
    r = run(load_case("knife_clear"), model=m, side_effects=False)
    sch = r["decider"]["schema"]
    assert sch["valid"] and len(sch["attempts"]) == 2
    assert sch["attempts"][0]["valid"] is False and "maximum" in sch["attempts"][0]["errors"][0]
    assert r["decider"]["output"]["confidence"] == 0.97    # value came from the retry, not a clamp


def test_schema_failure_after_retries_halts():
    r = run(load_case("knife_clear"), model=AlwaysBad(), side_effects=False)
    assert r["decider"]["output"] is None
    assert len(r["decider"]["schema"]["attempts"]) == 3
    assert r["lane"] == "halt" and r["writes"] == []


def test_mock_is_deterministic():
    a = run(load_case("alcohol_empty_bottle"), side_effects=False)
    b = run(load_case("alcohol_empty_bottle"), side_effects=False)
    assert a["decider"] == b["decider"] and a["verifier"] == b["verifier"] and a["score"] == b["score"]


def test_real_providers_fail_clearly_without_keys(monkeypatch):
    import pytest
    for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(ModelUnavailable, match="OPENAI_API_KEY"):
        get_model("openai")
    with pytest.raises(ModelUnavailable, match="ANTHROPIC_API_KEY"):
        get_model("anthropic")
    with pytest.raises(ModelUnavailable, match="unknown MODEL"):
        get_model("gpt-banana")


def test_anthropic_default_model_id(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-not-a-key")
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    assert get_model("anthropic").model_id == "claude-sonnet-5-5"


def test_golden_set_gate_passes_on_mock():
    from eval.run_eval import main
    assert main(["--model", "mock"]) == 0


def test_eval_exits_2_when_model_unavailable(monkeypatch):
    from eval.run_eval import main
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    assert main(["--model", "anthropic"]) == 2


def test_golden_set_has_60_cases_across_subclasses():
    from collections import Counter

    from eval.run_eval import load_golden
    rows = load_golden("eval/golden.jsonl")
    assert len(rows) == 60
    c = Counter(r["subclass"] for r in rows)
    assert len(c) == 7 and min(c.values()) >= 7
