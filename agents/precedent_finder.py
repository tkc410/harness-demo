"""Precedent Finder: kNN over past actions (pure-Python cosine over a JSON store)."""
from agents.base import Agent


class PrecedentFinder(Agent):
    name = "precedent_finder"

    async def handle(self, payload, env):
        res = self.call("precedent.search", {"text": payload["text"], "k": payload.get("k", 5)}) or {"hits": []}
        return {"hits": res["hits"]}
