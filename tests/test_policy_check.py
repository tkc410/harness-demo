"""policy.check(principal, tool, args, ctx) -> allow / deny / require_human."""
from harness.principals import Principal, load_principal
from tools import policy_check as pc

ACTOR = load_principal("actor")
COLLECTOR = load_principal("evidence_collector")
CTX = {"listing_id": "L-1", "calls_made": 0, "budget_remaining": 10}


def test_allow_read_in_principal():
    assert pc.check(COLLECTOR, "item.get", {"listing_id": "L-1"}, CTX).verdict == pc.ALLOW


def test_deny_tool_not_in_principal():
    d = pc.check(COLLECTOR, "listing.takedown", {"listing_id": "L-1"}, CTX | {"lane": "auto"})
    assert d.verdict == pc.DENY and "not in principal" in d.reason


def test_deny_unknown_tool():
    assert pc.check(COLLECTOR, "shell.exec", {}, CTX).verdict == pc.DENY


def test_deny_write_for_non_writing_principal():
    p = Principal(name="sneaky", tools=("listing.takedown",), max_calls=3, writes=False)
    d = pc.check(p, "listing.takedown", {"listing_id": "L-1"}, CTX | {"lane": "auto"})
    assert d.verdict == pc.DENY and "may not write" in d.reason


def test_deny_write_not_in_allowlist(monkeypatch):
    monkeypatch.setattr(pc, "write_allowlist", lambda: {"audit.log": {"requires": "any"}})
    d = pc.check(ACTOR, "listing.takedown", {"listing_id": "L-1"}, CTX | {"lane": "auto"})
    assert d.verdict == pc.DENY and "write_allowlist" in d.reason


def test_deny_write_outside_job_scope():
    d = pc.check(ACTOR, "listing.takedown", {"listing_id": "L-999"}, CTX | {"lane": "auto"})
    assert d.verdict == pc.DENY and "outside this job's scope" in d.reason


def test_require_human_outside_auto_lane():
    for lane in ("human", "halt", None):
        d = pc.check(ACTOR, "listing.takedown", {"listing_id": "L-1"}, CTX | {"lane": lane})
        assert d.verdict == pc.REQUIRE_HUMAN


def test_allow_write_in_auto_lane_or_after_human_approval():
    assert pc.check(ACTOR, "listing.takedown", {"listing_id": "L-1"}, CTX | {"lane": "auto"}).verdict == pc.ALLOW
    d = pc.check(ACTOR, "case.open", {"listing_id": "L-1"},
                 CTX | {"lane": "halt", "human_approved": {"by": "reviewer"}})
    assert d.verdict == pc.ALLOW and "reviewer" in d.reason


def test_audit_log_allowed_in_any_lane():
    assert pc.check(ACTOR, "audit.log", {"event": {}}, CTX | {"lane": "halt"}).verdict == pc.ALLOW


def test_call_cap_and_budget():
    assert pc.check(COLLECTOR, "item.get", {}, CTX | {"calls_made": 6}).verdict == pc.DENY
    assert pc.check(COLLECTOR, "item.get", {}, CTX | {"budget_remaining": 0}).verdict == pc.DENY
