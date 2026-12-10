"""Actor: performs the write (take down / open case / log), only when the lane permits or a
human approved. Whether it may is decided by policy_check, not by the Actor."""
from agents.base import Agent

WRITE_FOR = {"takedown": "listing.takedown", "open_case": "case.open"}


class Actor(Agent):
    name = "actor"

    async def handle(self, payload, env):
        action, lid = payload["action"], payload["listing_id"]
        out = {"requested": action, "status": "logged_only", "result": None}
        tool = WRITE_FOR.get(action)
        if tool:
            args = {"listing_id": lid}
            if tool == "listing.takedown":
                args |= {"reason": payload.get("reason", ""), "citations": payload.get("citations", [])}
            else:
                args |= {"summary": payload.get("reason", "")}
            result = self.call(tool, args)
            if result is None:
                decision = self.refused[-1]["decision"]
                out["status"] = "pending_human" if decision == "require_human" else "refused"
            else:
                out["status"] = result.get("status", "done")
                out["result"] = result
                out["tool"] = tool
        self.call("audit.log", {"event": {"job_id": env.job_id, "action": action,
                                          "status": out["status"], "lane": payload.get("lane")}})
        return out
