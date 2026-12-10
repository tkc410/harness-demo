"""Decider: extracts a structured verdict (schemas/verdict.json). No tools mounted."""
from agents.base import Agent


class Decider(Agent):
    name = "decider"
    uses_model = True

    async def handle(self, payload, env):
        verdict, schema_info = await self.ask(payload["context"], "schemas/verdict.json")
        return {"output": verdict, "schema": schema_info}
