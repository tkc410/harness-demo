"""Verifier (independent review): re-derives the verdict from evidence only.

It never receives the decider's output. It does its own policy lookup (its query includes the
image caption), uses a separate prompt, and can run on a separate model (VERIFIER_MODEL)."""
from agents.base import Agent
from context.assemble import build


class Verifier(Agent):
    name = "verifier"
    uses_model = True

    async def handle(self, payload, env):
        evidence = payload["evidence"]
        item = evidence.get("item", {})
        caption = (evidence.get("image") or {}).get("caption", "")
        query = f"{item.get('title', '')} {item.get('description', '')} {caption} {item.get('category', '')}"
        rules = (self.call("policy.search", {"query": query, "k": 8}) or {"rules": []})["rules"]
        ctx, manifest = build(self.name, evidence=evidence, policy=rules)
        verdict, schema_info = await self.ask(
            {"policy_rules": ctx["policy_slice"], "item_facts": ctx["item_facts"]}, "schemas/verdict.json")
        return {"output": verdict, "schema": schema_info, "context_manifest": manifest}
