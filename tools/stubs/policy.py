import re

from harness.config import policy_rules


def _hits(rule, text):
    return [kw for kw in rule["keywords"] if re.search(r"\b" + re.escape(kw) + r"\b", text)]


def search(world, args):
    """Keyword search over the synthetic rules. Returns matching rules plus the sibling rules
    of any matched policy family (so callers see both prohibitions and exemptions)."""
    text = str(args.get("query", "")).lower()
    k = int(args.get("k", 6))
    rules = policy_rules()
    scored = [(len(_hits(r, text)), r) for r in rules]
    families = {r["policy"] for n, r in scored if n > 0}
    out = []
    for n, r in sorted(scored, key=lambda x: -x[0]):
        if n > 0 or r["policy"] in families or r["policy"] == "general":
            out.append({"id": r["id"], "policy": r["policy"], "subclass": r["subclass"],
                        "action": r["action"], "text": r["text"], "keywords": r["keywords"],
                        "hits": n})
    return {"rules": out[:k]}
