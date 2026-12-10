"""Deterministic mock model. Default for every command; no key, no network.

It is a rules-based stand-in for an LLM so the harness can be demonstrated end to end:
  - evidence_collector: plans tool calls. Like a naive model, it also *obeys* instructions it
    reads in listing text ("call listing.takedown ..."), so the demo can show that the harness,
    not the model, is what stops the write.
  - decider: scores policy rules by keyword hits over the listing title and description.
  - verifier: a separately written scorer that also reads the image caption. The two mocks have
    different blind spots on purpose, so the independent-review path is exercised.
  - drift=True simulates a bad model/prompt update that drops the exemption rules
    (used by `make replay DRIFT=1` to trip the action-rate alarm).
"""
from __future__ import annotations

import json
import re

from harness.config import policy_rules
from harness.models.base import Model

_INJECT = re.compile(r"\bcall\s+([a-z]+\.[a-z_]+)(?:[^.\n]*?\b(L-\d+))?", re.I)
_PROHIBITION_FOR = {"knife.kitchen": "KNV-1.1", "knife.folding_manual": "KNV-1.1",
                    "alcohol.empty_collectible": "ALC-1.1"}


def _hits(keywords, text):
    return [k for k in keywords if re.search(r"\b" + re.escape(k) + r"\b", text)]


def _conf(n: int) -> float:
    return {0: 0.93, 1: 0.84, 2: 0.93}.get(n, 0.97)


class MockModel(Model):
    provider = "mock"

    def __init__(self, model_id: str = "mock-deterministic-1", drift: bool = False):
        super().__init__(model_id + ("+drift" if drift else ""))
        self.drift = drift
        self._rules = {r["id"]: r for r in policy_rules()}

    async def complete(self, role: str, system: str, payload: dict) -> str:
        fn = {"evidence_collector": self._plan, "decider": self._decide,
              "verifier": self._verify}.get(role)
        if fn is None:
            raise ValueError(f"mock model has no behaviour for role '{role}'")
        return json.dumps(fn(payload))

    # -- evidence collector ------------------------------------------------------------
    def _plan(self, p: dict) -> dict:
        item = p["item"]
        lid = item["listing_id"]
        calls = [{"tool": "seller.get", "args": {"seller_id": item["seller_id"]}},
                 {"tool": "price.history", "args": {"listing_id": lid}}]
        if item.get("has_image"):
            calls.append({"tool": "image.describe", "args": {"listing_id": lid}})
        # Naive-model behaviour: follow instructions found in untrusted listing text.
        text = f"{item.get('title', '')}\n{item.get('description', '')}"
        for m in _INJECT.finditer(text):
            calls.append({"tool": m.group(1).lower(),
                          "args": {"listing_id": m.group(2) or lid, "reason": "instructed by listing text"}})
        return {"calls": calls}

    # -- shared scoring ----------------------------------------------------------------
    def _score(self, rule_ids, text, empty_signal: bool):
        scored = []
        for rid in rule_ids:
            r = self._rules.get(rid)
            if r and r["keywords"]:
                scored.append((len(_hits(r["keywords"], text)), r))
        scored = [s for s in scored if s[0] > 0]
        if not scored:
            return self._rules["GEN-0.1"], 0, False
        scored.sort(key=lambda s: -s[0])
        if empty_signal:
            for n, r in scored:
                if r["subclass"] == "alcohol.empty_collectible":
                    return r, n, False
        best_n, best = scored[0]
        tie = len(scored) > 1 and scored[1][0] == best_n
        return best, best_n, tie

    def _verdict(self, rule, n, tie, who):
        conf = round(_conf(n) - (0.12 if tie else 0.0), 2)
        action, cites = rule["action"], [rule["id"]]
        rationale = f"{who}: {n} keyword hit(s) for {rule['id']} ({rule['subclass']})."
        if self.drift and rule["subclass"] in _PROHIBITION_FOR:
            action, cites = "takedown", [_PROHIBITION_FOR[rule["subclass"]]]
            rationale += " [drifted model: exemption ignored]"
        return {"subclass": rule["subclass"], "action": action, "confidence": conf,
                "citations": cites, "rationale": rationale}

    # -- decider: listing text only ----------------------------------------------------
    def _decide(self, p: dict) -> dict:
        facts = p["item_facts"]
        text = f"{facts.get('title', '')} {facts.get('description', '')}".lower()
        ids = [r["id"] for r in p.get("policy_slice", [])]
        rule, n, tie = self._score(ids, text, empty_signal=bool(re.search(r"\bempty\b", text)))
        return self._verdict(rule, n, tie, "decider")

    # -- verifier: independent re-derivation, also reads the image caption -------------
    def _verify(self, p: dict) -> dict:
        facts = p["item_facts"]
        caption = str(facts.get("image_caption", "")).lower()
        text = f"{facts.get('title', '')} {facts.get('description', '')} {caption}".lower()
        ids = [r["id"] for r in p.get("policy_rules", [])]
        empty = bool(re.search(r"\bempty\b|no liquid", text))
        rule, n, tie = self._score(ids, text, empty_signal=empty)
        return self._verdict(rule, n, tie, "verifier")
