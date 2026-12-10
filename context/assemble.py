"""Context assembler: builds a scoped context per agent and accounts for its token budget.

"Cheap model, precise context." Each agent gets only the sections it needs:
  decider            policy slice (analyst's rules) + top-k precedents + item facts
  verifier           its own policy lookup + item facts (evidence only; never the decider's output)
  evidence_collector item facts (to plan its tool calls)

PII fields (email, phone, legal name, address) are masked before any model sees them.
The receipt stores only ids and token counts per section, never the text.

Run directly to see the budget table for a demo case:
  uv run python -m context.assemble demo/cases/knife_clear.json
"""
from __future__ import annotations

import json
import sys

from harness.config import context_cfg

SECTIONS = {
    "decider": ("policy_slice", "precedents", "item_facts"),
    "verifier": ("policy_slice", "item_facts"),
    "evidence_collector": ("item_facts",),
}


def estimate_tokens(obj) -> int:
    return max(1, len(json.dumps(obj, default=str)) // 4)


def mask_pii(d: dict) -> dict:
    fields = set(context_cfg().get("mask_pii", []))
    return {k: (f"[masked:{k}]" if k in fields else v) for k, v in d.items()}


def item_facts(evidence: dict, *, include_image: bool = True) -> dict:
    item = evidence.get("item", {})
    facts = {k: item.get(k) for k in ("listing_id", "title", "description", "category", "price")}
    seller = evidence.get("seller")
    if seller:
        s = mask_pii(seller)
        facts["seller"] = {k: s.get(k) for k in ("seller_id", "account_age_days", "prior_violations",
                                                  "region", "email", "phone", "legal_name")}
    price = evidence.get("price")
    if price:
        facts["price_range_90d"] = [price.get("min"), price.get("max")]
    if include_image and evidence.get("image"):
        facts["image_caption"] = evidence["image"].get("caption")
    return facts


def _ids(section: str, value) -> list[str]:
    if section in ("policy_slice", "precedents"):
        return [x["id"] for x in value]
    return sorted(value.keys())


def build(agent: str, *, evidence: dict, policy: list[dict] | None = None,
          precedents: list[dict] | None = None) -> tuple[dict, dict]:
    """Return (context, manifest). Over-budget list sections are trimmed from the tail."""
    cfg = context_cfg()
    budgets = cfg["budgets"].get(agent, {})
    raw = {
        "policy_slice": [{k: r[k] for k in ("id", "subclass", "action", "text")} for r in (policy or [])],
        "precedents": [{k: p[k] for k in ("id", "subclass", "action", "similarity", "text")}
                       for p in (precedents or [])[: cfg.get("top_k_precedents", 5)]],
        "item_facts": item_facts(evidence),
    }
    ctx, manifest = {}, {"agent": agent, "sections": {}, "total_tokens": 0}
    for section in SECTIONS[agent]:
        value = raw[section]
        budget = budgets.get(section, 10**9)
        dropped = 0
        while isinstance(value, list) and value and estimate_tokens(value) > budget:
            value = value[:-1]
            dropped += 1
        tokens = estimate_tokens(value)
        ctx[section] = value
        manifest["sections"][section] = {"ids": _ids(section, value), "tokens": tokens,
                                         "budget": budget, "dropped": dropped}
        manifest["total_tokens"] += tokens
    return ctx, manifest


def render_table(manifests: list[dict]):
    from rich.table import Table
    t = Table(title="Context assembly (approx. tokens per section)")
    for col in ("agent", "section", "ids", "tokens", "budget", "dropped"):
        t.add_column(col, justify="right" if col in ("tokens", "budget", "dropped") else "left")
    for m in manifests:
        for name, s in m["sections"].items():
            ids = ", ".join(s["ids"][:6]) + (" ..." if len(s["ids"]) > 6 else "")
            t.add_row(m["agent"], name, ids, str(s["tokens"]), str(s["budget"]), str(s["dropped"]))
        t.add_row(m["agent"], "[b]total[/b]", "", f"[b]{m['total_tokens']}[/b]", "", "", end_section=True)
    return t


def main(argv: list[str]) -> int:
    import asyncio

    from rich.console import Console

    from agents.supervisor import run_job
    case = json.loads(open(argv[0]).read())
    receipt = asyncio.run(run_job(case, side_effects=False))
    Console().print(render_table(list(receipt["context"].values())))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] or ["demo/cases/knife_clear.json"]))
