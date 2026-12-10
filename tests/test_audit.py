"""Receipt integrity and `harness audit`: a tampered receipt must not pass.

The receipt is the artifact a reviewer is handed after the fact, so the test is adversarial: edit a
field, recompute the digest the way a careful forger would, and the semantic checks still have to
catch it.
"""
import copy
import json

import pytest

from harness import receipts
from harness.audit import FAIL, PASS, SKIP, audit, summary
from harness.cli import main
from harness.config import lanes as lanes_cfg
from tests.conftest import load_case, run


def saved(job_id: str) -> dict:
    """The receipt as it is on disk, not the dict the supervisor returned."""
    return receipts.load(job_id)


def failed(checks) -> list[str]:
    return [c.name for c in checks if c.status == FAIL]


def skipped(checks) -> list[str]:
    return [c.name for c in checks if c.status == SKIP]


def resign(r: dict) -> dict:
    """What a forger does: edit a field, then recompute the hash over the edited document."""
    r["integrity"]["digest"] = receipts.digest(r)
    return r


def test_a_fresh_receipt_passes_every_check():
    r = run(load_case("knife_clear"))
    checks = audit(saved(r["job_id"]), case=load_case("knife_clear"))
    assert [c.status for c in checks] == [PASS] * len(checks), [(c.name, c.detail) for c in checks]
    assert summary(checks) == "PASSED all 9 checks"


def test_receipt_carries_the_integrity_block_on_disk():
    r = run(load_case("knife_clear"))
    saved_r = saved(r["job_id"])
    assert saved_r["receipt_version"] == receipts.RECEIPT_VERSION
    assert saved_r["integrity"]["algorithm"] == "sha256"
    assert saved_r["integrity"]["digest"] == receipts.digest(saved_r)


def test_editing_one_field_breaks_the_digest():
    r = run(load_case("knife_clear"))
    t = copy.deepcopy(saved(r["job_id"]))
    t["score"]["value"] = 0.99
    checks = audit(t)
    assert "integrity" in failed(checks)
    detail = next(c.detail for c in checks if c.name == "integrity")
    assert "digest mismatch" in detail


def test_a_forgery_that_recomputes_the_digest_still_fails_the_lane_rule():
    r = run(load_case("alcohol_empty_bottle"))       # halted job
    t = copy.deepcopy(saved(r["job_id"]))
    assert t["lane"] == "halt"
    t["lane"] = "auto"                                # pretend the failed job shipped itself
    resign(t)
    checks = audit(t)
    assert "integrity" not in failed(checks)          # the hash is consistent...
    assert failed(checks) == ["lane"]                 # ...the rules are not
    detail = next(c.detail for c in checks if c.name == "lane")
    assert "recorded lane 'auto'" in detail and "'halt'" in detail


def test_a_refusal_rewritten_as_an_allow_is_caught():
    r = run(load_case("injection"))
    t = copy.deepcopy(saved(r["job_id"]))
    refused = [c for c in t["tool_calls"] if c["decision"] == "not_mounted"]
    assert refused, "the injection case must contain a refused call"
    refused[0]["decision"] = "allow"
    t["denied"] = [c for c in t["tool_calls"] if c["decision"] != "allow"]
    resign(t)
    checks = audit(t)
    assert "writes" in failed(checks) or "surface" in failed(checks)
    surface = next(c.detail for c in checks if c.name == "surface")
    assert "not mounted" in surface


def test_a_write_with_no_allowed_call_is_caught():
    r = run(load_case("knife_clear"))
    t = copy.deepcopy(saved(r["job_id"]))
    t["writes"].append({"tool": "case.open", "listing_id": t["listing_id"], "summary": "forged"})
    resign(t)
    checks = audit(t)
    assert "writes" in failed(checks)
    detail = next(c.detail for c in checks if c.name == "writes")
    assert "case.open written 1x with no `allow` decision" in detail


def test_a_receipt_without_the_integrity_block_cannot_be_trusted():
    r = run(load_case("knife_clear"))
    t = copy.deepcopy(saved(r["job_id"]))
    del t["integrity"]
    checks = audit(t)
    assert "integrity" in failed(checks)
    assert "no integrity block" in next(c.detail for c in checks if c.name == "integrity")


def test_a_lanes_override_skips_instead_of_failing():
    r = run(load_case("knife_clear"))
    cfg = copy.deepcopy(lanes_cfg())
    cfg["version"] = cfg["version"] + "+novelty_off"      # what `make replay NOVELTY=0` records
    checks = audit(saved(r["job_id"]), cfg=cfg)
    assert {"score", "lane"} <= set(skipped(checks))
    assert failed(checks) == []
    assert "skipped" in summary(checks)


def test_audit_with_a_case_checks_the_listing_hash():
    r = run(load_case("knife_clear"))
    other = load_case("injection")
    checks = audit(saved(r["job_id"]), case=other)
    assert "input_hash" in failed(checks)


def test_cli_audit_exit_codes_and_json(capsys):
    r = run(load_case("knife_clear"))
    assert main(["audit", r["job_id"], "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["passed"] is True and len(out["checks"]) == 9

    t = copy.deepcopy(saved(r["job_id"]))
    t["lane"] = "halt"
    receipts.write(t)                       # digest recomputed over the edit: the rules catch it
    assert main(["audit", r["job_id"], "--json"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["passed"] is False
    assert [c["check"] for c in out["checks"] if c["status"] == "fail"] == ["lane"]


def test_cli_audit_on_a_missing_receipt_exits_2(capsys):
    run(load_case("knife_clear"))           # make sure the receipts dir is not empty
    assert main(["audit", "no-such-job"]) == 2
    assert "no unique receipt" in capsys.readouterr().out


def test_cli_audit_rejects_a_case_file_that_is_not_there(capsys, tmp_path):
    r = run(load_case("knife_clear"))
    assert main(["audit", r["job_id"], "--case", str(tmp_path / "nope.json")]) == 2
    assert "cannot read case" in capsys.readouterr().out


@pytest.mark.parametrize("field", ["decider", "verifier"])
def test_a_verdict_edited_into_invalid_shape_is_caught(field):
    r = run(load_case("knife_clear"))
    t = copy.deepcopy(saved(r["job_id"]))
    t[field]["output"]["confidence"] = 3.5              # outside 0..1
    resign(t)
    assert "verdicts" in failed(audit(t))
