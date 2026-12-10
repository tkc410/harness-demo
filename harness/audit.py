"""Receipt audit: re-check a receipt against the rules it claims to have followed.

A receipt is the record a reviewer, an auditor or a regulator is handed after the fact. This module
re-derives what can be re-derived from the document itself and says plainly where it cannot:

  integrity   the SHA-256 in the `integrity` block still matches every other field
  verdicts    both model verdicts still validate against schemas/verdict.json
  score       the score recomputed from its own components and the lane weights
  lane        the lane that rule produces, compared with the lane recorded
  writes      every world write is backed by an `allow` decision for the same tool, in scope
  surface     no `allow` names a tool that was not mounted for that principal
  caps        no principal exceeded its own max_calls
  ledger      `denied` matches the refused calls and the sequence numbers are contiguous
  input_hash  (only with the case file) the listing hash still matches the case

Checks report pass / fail / skip. `skip` is not a pass: it means the receipt does not carry what
the check needs (a lanes override, or a case the caller did not supply), and the detail names why.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from dataclasses import dataclass

from harness import receipts
from harness.config import JOB_BUDGET, load_json
from harness.config import lanes as lanes_cfg
from harness.schema import validate
from harness.scoring import AUTO, HALT, HUMAN

PASS, FAIL, SKIP = "pass", "fail", "skip"


@dataclass(frozen=True)
class Check:
    name: str
    status: str
    detail: str

    @property
    def ok(self) -> bool:
        return self.status != FAIL

    def as_dict(self) -> dict:
        return {"check": self.name, "status": self.status, "detail": self.detail}


def _pass(name: str, detail: str) -> Check:
    return Check(name, PASS, detail)


def _fail(name: str, detail: str) -> Check:
    return Check(name, FAIL, detail)


def _skip(name: str, detail: str) -> Check:
    return Check(name, SKIP, detail)


def score_from_components(components: dict, cfg: dict) -> float:
    """The same arithmetic as harness.scoring.score(), from the components the receipt recorded."""
    w = cfg["weights"]
    value = (float(components["confidence"])
             - (w["compliance_exposure"] * float(components["compliance_exposure"])
                + w["blast_radius"] * float(components["blast_radius"])
                + w["novelty"] * float(components["novelty"])))
    return round(max(0.0, min(1.0, value)), 3)


def expected_lane(value: float, components: dict, r: dict, cfg: dict) -> str:
    th = cfg["thresholds"]
    schema_failed = not ((r.get("decider") or {}).get("schema") or {}).get("valid", True) \
        or not ((r.get("verifier") or {}).get("schema") or {}).get("valid", True)
    if r.get("disagreement") or schema_failed or value < th["halt_below"]:
        return HALT
    if not components.get("reversible") or value < th["auto_min"] or not r.get("auto_lane_enabled", True):
        return HUMAN
    return AUTO


def _check_integrity(r: dict) -> Check:
    block = r.get("integrity")
    if not isinstance(block, dict) or "digest" not in block:
        return _fail("integrity", "no integrity block: this receipt was not written by receipt@1.1.0 "
                                  "or later, so nothing about it can be checked for tampering")
    recorded = block["digest"]
    recomputed = receipts.digest(r)
    if recorded != recomputed:
        return _fail("integrity", f"digest mismatch: recorded {recorded[:20]}..., "
                                  f"recomputed {recomputed[:20]}... (the document changed after it was written)")
    return _pass("integrity", f"{recomputed[:20]}... over every field but the integrity block")


def _check_verdicts(r: dict) -> Check:
    try:
        schema = load_json("schemas/verdict.json")
    except FileNotFoundError:
        return _skip("verdicts", "schemas/verdict.json is not available")
    bad = []
    for role in ("decider", "verifier"):
        block = r.get(role) or {}
        out, recorded = block.get("output"), bool((block.get("schema") or {}).get("valid"))
        if out is None:
            if recorded:
                bad.append(f"{role}: recorded as schema-valid but carries no output")
            continue
        errors = validate(out, schema)
        if errors:
            bad.append(f"{role}: {errors[0]}")
        elif not recorded:
            bad.append(f"{role}: validates now but was recorded as invalid")
    if bad:
        return _fail("verdicts", "; ".join(bad))
    return _pass("verdicts", "both verdicts validate against verdict@1.0.0")


def _check_score(r: dict, cfg: dict) -> Check:
    comps = (r.get("score") or {}).get("components") or {}
    if not comps:
        return _fail("score", "no score components recorded, so the score cannot be re-derived")
    recorded = (r.get("score") or {}).get("value")
    recomputed = score_from_components(comps, cfg)
    if recorded is None or abs(float(recorded) - recomputed) > 5e-4:
        return _fail("score", f"recorded {recorded}, recomputed {recomputed} from its components")
    return _pass("score", f"{recomputed} matches confidence - w.exposure - w.blast_radius - w.novelty")


def _check_lane(r: dict, cfg: dict) -> Check:
    comps = (r.get("score") or {}).get("components") or {}
    value = (r.get("score") or {}).get("value")
    if not comps or value is None:
        return _skip("lane", "no score to derive the lane from")
    want = expected_lane(float(value), comps, r, cfg)
    got = r.get("lane")
    if want != got:
        return _fail("lane", f"recorded lane '{got}' but the rules give '{want}' "
                             f"(score {value}, reversible={comps.get('reversible')}, "
                             f"disagreement={bool(r.get('disagreement'))}, "
                             f"auto_lane_enabled={r.get('auto_lane_enabled')})")
    return _pass("lane", f"'{got}' follows from score {value} and the lane rules")


def _check_writes(r: dict) -> Check:
    from harness.config import write_allowlist
    from tools.stubs import TOOL_KINDS

    calls = r.get("tool_calls") or []
    writes = r.get("writes") or []
    listing_id = r.get("listing_id")
    allowed = [c for c in calls if c.get("decision") == "allow"]
    allowed_by_tool = Counter(c.get("tool") for c in allowed)
    problems = []
    for tool, n in Counter(w.get("tool") for w in writes).items():
        if not allowed_by_tool[tool]:
            problems.append(f"{tool} written {n}x with no `allow` decision in the ledger")
        elif allowed_by_tool[tool] < n:
            problems.append(f"{n} {tool} write(s) but only {allowed_by_tool[tool]} allowed call(s)")
    allow_rules = write_allowlist()
    for c in allowed:
        rule = allow_rules.get(c.get("tool")) or {}
        if TOOL_KINDS.get(c.get("tool")) != "write":
            continue
        if rule.get("scope") == "job_listing" and (c.get("args") or {}).get("listing_id") != listing_id:
            problems.append(f"{c['tool']} allowed for listing "
                            f"{(c.get('args') or {}).get('listing_id')!r}, outside job scope {listing_id!r}")
    if problems:
        return _fail("writes", "; ".join(problems))
    return _pass("writes", f"{len(writes)} write(s), each backed by an in-scope `allow`")


def _check_surface(r: dict) -> Check:
    principals = r.get("principals") or {}
    mounted = r.get("mounted_tools") or {}
    calls = r.get("tool_calls") or []
    problems = []
    for c in calls:
        p, tool = c.get("principal"), c.get("tool")
        if p not in principals:
            problems.append(f"call by unknown principal {p!r}")
            continue
        have = mounted.get(p, [])
        if c.get("decision") == "allow" and tool not in have:
            problems.append(f"{p} was allowed {tool}, which was not mounted for it ({have})")
        if c.get("decision") == "not_mounted" and tool in have:
            problems.append(f"{p} was refused {tool} as not_mounted, but it was mounted")
    if problems:
        return _fail("surface", "; ".join(problems))
    return _pass("surface", f"{len(calls)} call(s), none outside the mounted surface")


def _check_caps(r: dict) -> Check:
    principals = r.get("principals") or {}
    calls = r.get("tool_calls") or []
    problems = []
    for p, spec in principals.items():
        allowed = sum(1 for c in calls if c.get("principal") == p and c.get("decision") == "allow")
        cap = int(spec.get("max_calls") or 0)
        if cap and allowed > cap:
            problems.append(f"{p}: {allowed} allowed calls over max_calls {cap}")
        elif not cap and allowed:
            problems.append(f"{p}: {allowed} allowed call(s) but its principal has max_calls 0")
    total = sum(1 for c in calls if c.get("decision") == "allow")
    if total > JOB_BUDGET:
        problems.append(f"{total} allowed calls over the job budget of {JOB_BUDGET}")
    if problems:
        return _fail("caps", "; ".join(problems))
    return _pass("caps", f"{total} allowed call(s) within every principal's cap and the job budget")


def _check_ledger(r: dict) -> Check:
    calls = r.get("tool_calls") or []
    seqs = [c.get("seq") for c in calls]
    if seqs != list(range(1, len(calls) + 1)):
        return _fail("ledger", f"sequence numbers are not 1..{len(calls)}: {seqs}")
    denied = [c for c in calls if c.get("decision") != "allow"]
    recorded = r.get("denied")
    if recorded is None:
        return _fail("ledger", "no `denied` list recorded next to the tool calls")
    if len(recorded) != len(denied):
        return _fail("ledger", f"`denied` lists {len(recorded)} call(s) but {len(denied)} were refused")
    return _pass("ledger", f"{len(calls)} call(s), {len(denied)} refused, seq 1..{len(calls)}")


def _check_input_hash(r: dict, case: dict | None) -> Check:
    if case is None:
        return _skip("input_hash", "no case file supplied (use --case <demo/cases/...json>)")
    want = "sha256:" + hashlib.sha256(
        json.dumps(case["listing"], sort_keys=True).encode()).hexdigest()[:16]
    if want != r.get("input_hash"):
        return _fail("input_hash", f"receipt has {r.get('input_hash')}, the case hashes to {want}")
    return _pass("input_hash", f"{want} matches the case's listing")


def audit(receipt: dict, *, case: dict | None = None, cfg: dict | None = None) -> list[Check]:
    """Every check, in order. Never raises on a malformed receipt: a broken document is a finding."""
    cfg = cfg or lanes_cfg()
    checks = [_check_integrity(receipt), _check_verdicts(receipt)]
    lane_version = str(receipt.get("lanes_config") or "")
    cfg_version = str(cfg.get("version") or "")
    if lane_version and cfg_version and lane_version != cfg_version:
        why = (f"the job ran with lanes '{lane_version}' but the audit used '{cfg_version}'; pass the "
               f"same lanes config with --lanes")
        checks += [_skip("score", why), _skip("lane", why)]
    else:
        checks += [_check_score(receipt, cfg), _check_lane(receipt, cfg)]
    checks += [_check_writes(receipt), _check_surface(receipt), _check_caps(receipt),
               _check_ledger(receipt), _check_input_hash(receipt, case)]
    return checks


def summary(checks: list[Check]) -> str:
    fails = [c for c in checks if c.status == FAIL]
    skips = [c for c in checks if c.status == SKIP]
    passed = len(checks) - len(fails) - len(skips)
    if fails:
        return f"FAILED: {len(fails)} of {len(checks)} checks ({', '.join(c.name for c in fails)})"
    if skips:
        return (f"PASSED {passed} of {len(checks)} checks; {len(skips)} skipped "
                f"({', '.join(c.name for c in skips)})")
    return f"PASSED all {len(checks)} checks"
