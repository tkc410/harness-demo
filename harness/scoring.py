"""Scoring engine: score = f(confidence, reversibility, compliance_exposure, blast_radius, novelty)
and lane selection. All numbers come from config/lanes.yaml ("the business owns the dial")."""
from __future__ import annotations

from dataclasses import dataclass, field

from harness.config import lanes as lanes_cfg
from harness.config import policy_family

AUTO, HUMAN, HALT = "auto", "human", "halt"


@dataclass
class Score:
    value: float
    components: dict
    lane: str
    reasons: list[str] = field(default_factory=list)

    def as_receipt(self) -> dict:
        return {"value": self.value, "components": self.components, "lane": self.lane,
                "reasons": self.reasons}


def novelty_from_precedents(hits: list[dict], action: str, saturation: float = 0.6) -> float:
    """1.0 = nothing like this has been decided before; 0.0 = a close precedent took the same action.

    `saturation` is the similarity at which novelty reaches zero; it divides, so zero (or negative)
    is refused instead of raising a bare ZeroDivisionError from inside the score.
    """
    if saturation <= 0:
        raise ValueError(f"saturation must be > 0, got {saturation!r}")
    same = [h["similarity"] for h in hits if h.get("action") == action]
    top = max(same, default=0.0)
    return round(max(0.0, 1.0 - min(1.0, top / saturation)), 3)


def score(*, verdict: dict | None, verifier: dict | None, precedents: list[dict],
          auto_lane_enabled: bool = True, schema_failed: bool = False, cfg: dict | None = None) -> Score:
    cfg = cfg or lanes_cfg()
    th, w = cfg["thresholds"], cfg["weights"]
    if schema_failed or verdict is None:
        return Score(0.0, {}, HALT, ["model output failed schema validation after retries"])

    action = verdict["action"]
    acfg = cfg["actions"].get(action, {"reversible": False, "blast_radius": 1.0})
    confidence = float(verdict["confidence"])
    if verifier is not None:
        confidence = min(confidence, float(verifier["confidence"]))
    comps = {
        "confidence": round(confidence, 3),
        "reversible": bool(acfg["reversible"]),
        "compliance_exposure": cfg["compliance_exposure"].get(policy_family(verdict["subclass"]), 0.5),
        "blast_radius": acfg["blast_radius"],
        "novelty": novelty_from_precedents(precedents, action),
    }
    value = confidence - (w["compliance_exposure"] * comps["compliance_exposure"]
                          + w["blast_radius"] * comps["blast_radius"]
                          + w["novelty"] * comps["novelty"])
    value = round(max(0.0, min(1.0, value)), 3)

    reasons: list[str] = []
    disagree = verifier is not None and (verifier["action"] != action or verifier["subclass"] != verdict["subclass"])
    if disagree:
        reasons.append(f"verifier disagrees: decider={verdict['subclass']}/{action}, "
                       f"verifier={verifier['subclass']}/{verifier['action']}")
    if value < th["halt_below"]:
        reasons.append(f"score {value} < halt_below {th['halt_below']}")
    if reasons:
        return Score(value, comps, HALT, reasons)

    if not comps["reversible"]:
        reasons.append(f"action '{action}' is irreversible")
    if value < th["auto_min"]:
        reasons.append(f"score {value} < auto_min {th['auto_min']}")
    if not auto_lane_enabled:
        reasons.append("auto lane disabled by action-rate alarm")
    if reasons:
        return Score(value, comps, HUMAN, reasons)
    return Score(value, comps, AUTO, [f"score {value} >= auto_min {th['auto_min']} and reversible"])
