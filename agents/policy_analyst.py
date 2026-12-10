"""Policy Analyst: reads policy text, returns applicable subclass rules with citations."""
from agents.base import Agent


class PolicyAnalyst(Agent):
    name = "policy_analyst"

    async def handle(self, payload, env):
        res = self.call("policy.search", {"query": payload["query"], "k": 8}) or {"rules": []}
        rules = res["rules"]
        return {"rules": rules, "citations": [r["id"] for r in rules]}
