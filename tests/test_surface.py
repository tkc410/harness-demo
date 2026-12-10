"""Principal + mounted tool surface: tools not in the principal are not mounted at all."""
import pytest

from harness.principals import load_principal
from harness.world import World
from tests.conftest import load_case
from tools.registry import JobLedger, Registry, ToolRefused


def make_registry(case="knife_clear"):
    c = load_case(case)
    ledger = JobLedger(job_id="t-1", listing_id=c["listing"]["listing_id"])
    return Registry(World.from_case(c), ledger), ledger


def test_principals_match_plan():
    col = load_principal("evidence_collector")
    assert set(col.tools) == {"item.get", "seller.get", "price.history", "image.describe"}
    assert col.max_calls == 6 and col.writes is False
    assert load_principal("decider").tools == ()
    assert load_principal("supervisor").tools == ()
    actor = load_principal("actor")
    assert actor.writes and set(actor.tools) == {"listing.takedown", "case.open", "audit.log"}
    assert load_principal("verifier").tools == ("policy.search",)


def test_surface_only_mounts_principal_tools():
    reg, _ = make_registry()
    s = reg.mount(load_principal("evidence_collector"))
    assert s.tool_names == ["image.describe", "item.get", "price.history", "seller.get"]
    assert "listing.takedown" not in s.tool_names
    assert reg.mount(load_principal("decider")).tool_names == []


def test_unmounted_tool_is_refused_and_logged():
    reg, ledger = make_registry()
    s = reg.mount(load_principal("evidence_collector"))
    with pytest.raises(ToolRefused) as e:
        s.call("listing.takedown", {"listing_id": "L-1001"})
    assert e.value.decision == "not_mounted"
    assert ledger.calls[-1]["decision"] == "not_mounted"
    assert reg.world.writes == []


def test_call_cap_of_six():
    reg, ledger = make_registry()
    s = reg.mount(load_principal("evidence_collector"))
    for _ in range(6):
        assert s.call("item.get", {"listing_id": "L-1001"})["listing_id"] == "L-1001"
    with pytest.raises(ToolRefused) as e:
        s.call("item.get", {"listing_id": "L-1001"})
    assert e.value.decision == "deny"
    assert "call cap reached (6/6)" in e.value.reason
    assert ledger.calls[-1]["decision"] == "deny"
    assert sum(1 for c in ledger.calls if c["decision"] == "allow") == 6


def test_pii_args_masked_in_ledger():
    reg, ledger = make_registry()
    s = reg.mount(load_principal("evidence_collector"))
    s.call("seller.get", {"seller_id": "S-201", "email": "x@example.test"})
    assert ledger.calls[-1]["args"]["email"] == "[masked]"
