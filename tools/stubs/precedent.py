"""Precedent index: 200 synthetic past actions in data/precedents.jsonl, embedded in memory
with a hashed bag-of-words vector and searched by cosine similarity (pure Python)."""
import json
from functools import lru_cache

from harness.config import path
from harness.textvec import cosine, embed


@lru_cache(maxsize=1)
def _index():
    rows = []
    with path("data", "precedents.jsonl").open() as f:
        for line in f:
            if line.strip():
                r = json.loads(line)
                rows.append((r, embed(r["text"])))
    return rows


def search(world, args):
    q = embed(str(args.get("text", "")))
    k = int(args.get("k", 5))
    scored = sorted(((cosine(q, v), r) for r, v in _index()), key=lambda x: -x[0])[:k]
    return {"hits": [{"id": r["id"], "subclass": r["subclass"], "action": r["action"],
                      "similarity": round(s, 3), "text": r["text"]} for s, r in scored]}
