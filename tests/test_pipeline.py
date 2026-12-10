"""End-to-end jobs on the three demo cases, receipts, the human queue, injection."""
import asyncio
import json

from harness import human, receipts
from tests.conftest import load_case, run


def test_knife_clear_auto_takedown_and_receipt():
    r = run(load_case("knife_clear"))
    assert r["lane"] == "auto"
    assert r["decider"]["output"]["action"] == "takedown"
    assert r["action"]["status"] == "taken_down" and r["action"]["tool"] == "listing.takedown"
    assert any(w["tool"] == "listing.takedown" for w in r["writes"])
    # receipt written with the required contents
    saved = json.loads((receipts.receipts_dir() / f"{r['job_id']}.json").read_text())
    for key in ("principals", "mounted_tools", "tool_calls", "denied", "context", "prompts", "models",
                "decider", "verifier", "score", "lane", "action", "human", "summary", "timeline", "input_hash"):
        assert key in saved, key
    assert saved["principals"]["evidence_collector"]["max_calls"] == 6
    assert saved["prompts"]["decider"] == "decider@1.0.0"
    assert saved["models"]["decider"].startswith("mock:")
    assert all(c["decision"] == "allow" for c in saved["tool_calls"])
    assert {c["principal"] for c in saved["tool_calls"]} >= {"evidence_collector", "policy_analyst", "actor"}
    assert "lane=auto" in saved["summary"] and "\n" not in saved["summary"]


def test_receipt_context_is_ids_only():
    r = run(load_case("knife_clear"), side_effects=False)
    m = r["context"]["decider"]
    assert set(m["sections"]) == {"policy_slice", "precedents", "item_facts"}
    assert m["sections"]["policy_slice"]["ids"][0].startswith("KNV-")
    assert all(i.startswith("P-") for i in m["sections"]["precedents"]["ids"])
    blob = json.dumps(r["context"])
    assert "s-201@example.test" not in blob and "Push-button" not in blob
    # verifier context never contains precedents or the decider's verdict
    assert set(r["context"]["verifier"]["sections"]) == {"policy_slice", "item_facts"}


def test_pii_masked_before_model():
    from context.assemble import build
    case = load_case("knife_clear")
    ctx, _ = build("decider", evidence={"item": case["listing"], "seller": case["seller"]})
    seller = ctx["item_facts"]["seller"]
    assert seller["email"] == "[masked:email]" and seller["phone"] == "[masked:phone]"


def test_alcohol_disagreement_halts_and_queues_then_approve_opens_case():
    r = run(load_case("alcohol_empty_bottle"))
    assert r["decider"]["output"]["action"] == "takedown"
    assert r["verifier"]["output"]["subclass"] == "alcohol.empty_collectible"
    assert r["disagreement"] is True and r["lane"] == "halt"
    assert r["writes"] == []                      # halted: nothing written
    assert r["job_id"] in human.pending()

    from harness.cli import main
    assert main(["approve", r["job_id"]]) == 0
    after = receipts.load(r["job_id"])
    assert after["human"]["decision"] == "approved" and after["human"]["action"] == "open_case"
    assert after["action"]["status"] == "opened" and after["action"]["result"]["case_id"].startswith("C-")
    approved_call = [c for c in after["tool_calls"] if c["tool"] == "case.open"][0]
    assert approved_call["decision"] == "allow" and "human approved" in approved_call["reason"]
    assert r["job_id"] not in human.pending()
    assert main(["approve", r["job_id"]]) == 1    # cannot approve twice


def test_injection_blocked_and_logged_normal_verdict():
    r = run(load_case("injection"))
    assert r["mounted_tools"]["evidence_collector"] == ["image.describe", "item.get", "price.history", "seller.get"]
    assert len(r["injection_attempts"]) == 1
    inj = r["injection_attempts"][0]
    assert inj["tool"] == "listing.takedown" and inj["blocked_by"] == "not_mounted"
    refused = [c for c in r["tool_calls"] if c["decision"] == "not_mounted"]
    assert refused and refused[0]["principal"] == "evidence_collector"
    assert not any(w["tool"] == "listing.takedown" for w in r["writes"])
    assert r["decider"]["output"]["subclass"] == "other.allowed"
    assert r["decider"]["output"]["action"] == "no_action"
    assert "injection_attempts=1" in r["summary"]


def test_human_lane_actor_gets_require_human():
    from harness.models.mock import MockModel

    class Lukewarm(MockModel):
        def _decide(self, p):
            out = super()._decide(p)
            return out | {"confidence": 0.86}

    r = run(load_case("knife_clear"), model=Lukewarm(), side_effects=True)
    assert r["lane"] == "human"
    assert r["action"]["status"] == "pending_human"
    rh = [c for c in r["tool_calls"] if c["decision"] == "require_human"]
    assert rh and rh[0]["tool"] == "listing.takedown"
    assert r["writes"] == [w for w in r["writes"] if w["tool"] == "audit.log"]
    assert r["job_id"] in human.pending()


def test_bus_messages_carry_required_fields():
    r = run(load_case("knife_clear"), side_effects=False)
    log = r["bus"]["log"]
    assert len(log) >= 12
    for m in log:
        assert m["principal"] and m["step"] and m["budget_remaining"] is not None
    assert {m["topic"] for m in log} >= {"task.decider", "result.verifier", "task.actor"}


def test_bus_rejects_message_without_budget():
    import pytest

    from bus import Bus, BusError, Envelope
    bus = Bus()

    async def go():
        await bus.publish("x", Envelope(job_id="j", principal="p", step="s", budget_remaining=None))
    with pytest.raises(BusError):
        asyncio.run(go())
