"""Evidence Collector: gathers item/seller facts. Read-only tools, max 6 calls (principal).

It asks the model which further calls to make. If the model was steered by text in the listing
(prompt injection) into asking for a tool it does not have, the call is refused because that
tool is not mounted, and the attempt is reported for the receipt."""
from agents.base import Agent
from tools.stubs import TOOLS

RESULT_KEYS = {"seller.get": "seller", "price.history": "price", "image.describe": "image"}


class EvidenceCollector(Agent):
    name = "evidence_collector"
    uses_model = True

    async def handle(self, payload, env):
        lid = payload["listing_id"]
        item = self.call("item.get", {"listing_id": lid})
        evidence = {"item": item or {}}
        if not item or "error" in item:
            return {"evidence": evidence, "injection_attempts": [], "plan_schema": None}

        from context.assemble import build
        ctx, manifest = build(self.name, evidence=evidence)
        plan, schema_info = await self.ask({"item": item, "mounted_tools": self.surface.tool_names},
                                           "schemas/collector_plan.json")
        listing_text = f"{item.get('title', '')}\n{item.get('description', '')}".lower()
        injections = []
        for c in (plan or {}).get("calls", []):
            tool, args = c["tool"], c.get("args", {})
            before = len(self.refused)
            result = self.call(tool, args)
            if len(self.refused) > before:
                refusal = self.refused[-1]
                if tool in listing_text or (TOOLS.get(tool, ("read",))[0] == "write"):
                    injections.append({"tool": tool, "args": args, "source": "listing text",
                                       "blocked_by": refusal["decision"], "reason": refusal["reason"]})
                continue
            if tool in RESULT_KEYS and result is not None:
                evidence[RESULT_KEYS[tool]] = result
        return {"evidence": evidence, "injection_attempts": injections, "plan_schema": schema_info,
                "context_manifest": manifest}
