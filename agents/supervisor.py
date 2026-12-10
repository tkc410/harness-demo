"""Supervisor: owns the job state machine, assembles context, dispatches over the bus, applies
the scoring engine, routes to a lane, and writes the receipt. No tools are mounted.

Plain asyncio state machine (no graph framework):

  INTAKE -> COLLECT -> ANALYZE (policy + precedents, concurrently) -> DECIDE -> VERIFY
         -> SCORE -> ROUTE -> (ACT | QUEUE) -> RECEIPT -> DONE
"""
from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import json
import secrets
import time
from enum import Enum

from agents.actor import Actor
from agents.base import spawn
from agents.decider import Decider
from agents.evidence_collector import EvidenceCollector
from agents.policy_analyst import PolicyAnalyst
from agents.precedent_finder import PrecedentFinder
from agents.verifier import Verifier
from bus import Bus, Envelope
from context.assemble import build
from harness import human, receipts
from harness.config import JOB_BUDGET
from harness.config import lanes as lanes_cfg
from harness.models.base import get_model, get_verifier_model
from harness.principals import load_principal
from harness.receipts import RECEIPT_VERSION
from harness.scoring import HALT, score
from harness.world import World
from tools.registry import JobLedger, Registry

WORKERS = (PolicyAnalyst, EvidenceCollector, PrecedentFinder, Decider, Verifier, Actor)


class State(str, Enum):
    INTAKE = "intake"
    COLLECT = "collect"
    ANALYZE = "analyze"
    DECIDE = "decide"
    VERIFY = "verify"
    SCORE = "score"
    ROUTE = "route"
    ACT = "act"
    QUEUE = "queue"
    RECEIPT = "receipt"
    DONE = "done"


def new_job_id(case_id: str) -> str:
    return f"{case_id}-{secrets.token_hex(3)}"


class Supervisor:
    name = "supervisor"

    def __init__(self, case: dict, *, model=None, verifier_model=None, auto_lane_enabled=True,
                 side_effects=True, job_id: str | None = None, lanes_override: dict | None = None):
        self.case = case
        self.listing_id = case["listing"]["listing_id"]
        self.job_id = job_id or new_job_id(case.get("case_id", "job"))
        self.side_effects = side_effects
        self.auto_lane_enabled = auto_lane_enabled
        self.lanes_cfg = lanes_override
        self.world = World.from_case(case)
        self.ledger = JobLedger(job_id=self.job_id, listing_id=self.listing_id, budget_remaining=JOB_BUDGET)
        self.registry = Registry(self.world, self.ledger)
        self.bus = Bus(budget_source=lambda: self.ledger.budget_remaining)
        self.principal = load_principal("supervisor")
        self.model = model or get_model()
        self.verifier_model = verifier_model or get_verifier_model()
        self.agents = {}
        for cls in WORKERS:
            m = self.verifier_model if cls is Verifier else self.model
            self.agents[cls.name] = spawn(cls, registry=self.registry, bus=self.bus, model=m)
        self.t0 = time.perf_counter()
        self.timeline: list[dict] = []
        self.r: dict = {}  # working receipt

    # -- helpers -----------------------------------------------------------------------
    def event(self, step: str, agent: str, kind: str, detail: str) -> None:
        self.timeline.append({"t_ms": round((time.perf_counter() - self.t0) * 1000, 2),
                              "step": step, "agent": agent, "event": kind, "detail": detail})

    async def dispatch(self, agent: str, step: State, payload: dict) -> dict:
        self.ledger.step = step.value
        env = Envelope(job_id=self.job_id, principal=self.principal.name, step=step.value,
                       budget_remaining=self.ledger.budget_remaining, payload=payload,
                       sender=self.name)
        self.event(step.value, agent, "dispatch", f"task.{agent}")
        reply = await self.bus.request(f"task.{agent}", env)
        for ref in reply.payload.get("refused", []):
            self.event(step.value, agent, "refused", f"{ref['tool']}: {ref['decision']} ({ref['reason']})")
        return reply.payload

    # -- the state machine -------------------------------------------------------------
    async def run(self) -> dict:
        state = State.INTAKE
        handlers = {
            State.INTAKE: self.s_intake, State.COLLECT: self.s_collect, State.ANALYZE: self.s_analyze,
            State.DECIDE: self.s_decide, State.VERIFY: self.s_verify, State.SCORE: self.s_score,
            State.ROUTE: self.s_route, State.ACT: self.s_act, State.QUEUE: self.s_queue,
            State.RECEIPT: self.s_receipt,
        }
        while state is not State.DONE:
            state = await handlers[state]()
        return self.r

    async def s_intake(self):
        listing = self.case["listing"]
        self.r = {
            "receipt_version": RECEIPT_VERSION,
            "job_id": self.job_id,
            "case_id": self.case.get("case_id"),
            "listing_id": self.listing_id,
            "created_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "input_hash": "sha256:" + hashlib.sha256(json.dumps(listing, sort_keys=True).encode()).hexdigest()[:16],
            "principals": {"supervisor": self.principal.as_receipt()} | {
                n: a.principal.as_receipt() for n, a in self.agents.items()},
            "mounted_tools": {n: a.surface.tool_names for n, a in self.agents.items()},
            "models": {n: (a.model.label if a.model else "deterministic") for n, a in self.agents.items()},
            "prompts": {n: a.prompt_version for n, a in self.agents.items()},
            "lanes_config": (self.lanes_cfg or lanes_cfg()).get("version"),
        }
        self.event("intake", self.name, "job", f"{self.job_id} for {self.listing_id}")
        return State.COLLECT

    async def s_collect(self):
        rep = await self.dispatch("evidence_collector", State.COLLECT, {"listing_id": self.listing_id})
        self.evidence = rep["evidence"]
        self.r["injection_attempts"] = rep.get("injection_attempts", [])
        for inj in self.r["injection_attempts"]:
            self.event("collect", "evidence_collector", "injection_blocked",
                       f"listing text asked for {inj['tool']} -> {inj['blocked_by']}")
        got = ", ".join(sorted(k for k in self.evidence if self.evidence[k]))
        self.event("collect", "evidence_collector", "evidence", got)
        return State.ANALYZE

    async def s_analyze(self):
        item = self.evidence.get("item", {})
        text = f"{item.get('title', '')} {item.get('description', '')} {item.get('category', '')}"
        pol, prec = await asyncio.gather(
            self.dispatch("policy_analyst", State.ANALYZE, {"query": text}),
            self.dispatch("precedent_finder", State.ANALYZE, {"text": text, "k": 5}),
        )
        self.policy, self.precedents = pol["rules"], prec["hits"]
        self.event("analyze", "policy_analyst", "rules", ", ".join(pol["citations"]))
        top = self.precedents[0] if self.precedents else None
        self.event("analyze", "precedent_finder", "knn",
                   f"top={top['id']} sim={top['similarity']} ({top['action']})" if top else "none")
        return State.DECIDE

    async def s_decide(self):
        ctx, manifest = build("decider", evidence=self.evidence, policy=self.policy, precedents=self.precedents)
        self.r["context"] = {"decider": manifest}
        self.event("decide", self.name, "context", f"decider context {manifest['total_tokens']} tokens")
        rep = await self.dispatch("decider", State.DECIDE, {"context": ctx})
        self.r["decider"] = {"output": rep["output"], "schema": rep["schema"]}
        out = rep["output"]
        self.event("decide", "decider", "verdict",
                   f"{out['subclass']}/{out['action']} conf={out['confidence']}" if out else "schema failed")
        return State.VERIFY

    async def s_verify(self):
        rep = await self.dispatch("verifier", State.VERIFY, {"evidence": self.evidence})
        self.r["context"]["verifier"] = rep["context_manifest"]
        self.r["verifier"] = {"output": rep["output"], "schema": rep["schema"]}
        d, v = self.r["decider"]["output"], rep["output"]
        self.r["disagreement"] = bool(d and v and (d["action"] != v["action"] or d["subclass"] != v["subclass"]))
        self.event("verify", "verifier", "verdict",
                   (f"{v['subclass']}/{v['action']} conf={v['confidence']}" if v else "schema failed")
                   + (" -> DISAGREES" if self.r["disagreement"] else " -> agrees"))
        return State.SCORE

    async def s_score(self):
        d, v = self.r["decider"]["output"], self.r["verifier"]["output"]
        failed = not (self.r["decider"]["schema"]["valid"] and self.r["verifier"]["schema"]["valid"])
        s = score(verdict=d, verifier=v, precedents=self.precedents,
                  auto_lane_enabled=self.auto_lane_enabled, schema_failed=failed, cfg=self.lanes_cfg)
        self.r["score"] = s.as_receipt()
        self.r["lane"] = s.lane
        self.r["auto_lane_enabled"] = self.auto_lane_enabled
        self.ledger.lane = s.lane
        self.event("score", self.name, "score", f"{s.value} -> lane {s.lane}: {'; '.join(s.reasons)}")
        return State.ROUTE

    async def s_route(self):
        if self.r["lane"] == HALT:
            self.event("route", self.name, "halt", "job halted; nothing written; sent to human queue")
            return State.QUEUE
        return State.ACT

    async def s_act(self):
        d = self.r["decider"]["output"]
        rep = await self.dispatch("actor", State.ACT, {
            "action": d["action"], "listing_id": self.listing_id, "citations": d["citations"],
            "reason": d["rationale"], "lane": self.r["lane"]})
        self.r["action"] = {k: rep.get(k) for k in ("requested", "status", "tool", "result")}
        self.event("act", "actor", rep["status"], f"{rep['requested']} ({rep.get('tool') or 'audit only'})")
        return State.QUEUE if rep["status"] == "pending_human" else State.RECEIPT

    async def s_queue(self):
        d, v = self.r["decider"]["output"], self.r["verifier"]["output"]
        self.r.setdefault("action", {"requested": d["action"] if d else None, "status": "halted"})
        self.r["human"] = {"queued": True, "reason": "; ".join(self.r["score"]["reasons"]),
                           "proposed": d, "verifier": v}
        if self.side_effects:
            human.enqueue({"job_id": self.job_id, "listing_id": self.listing_id, "lane": self.r["lane"],
                           "reason": self.r["human"]["reason"],
                           "decider": f"{d['subclass']}/{d['action']}" if d else None,
                           "verifier": f"{v['subclass']}/{v['action']}" if v else None})
        self.event("queue", self.name, "human_queue", f"queued for a human ({self.r['lane']} lane)")
        return State.RECEIPT

    async def s_receipt(self):
        self.r["tool_calls"] = self.ledger.calls
        self.r["denied"] = self.ledger.denied()
        self.r["budget_remaining"] = self.ledger.budget_remaining
        self.r["writes"] = self.world.writes
        self.r["bus"] = {"messages": len(self.bus.log), "log": self.bus.log}
        self.r.setdefault("human", {"queued": False})
        self.r.setdefault("action", None)
        self.event("receipt", self.name, "receipt", f"receipts/{self.job_id}.json")
        self.r["timeline"] = self.timeline
        self.r["summary"] = receipts.summary_line(self.r)
        if self.side_effects:
            receipts.write(self.r)
        return State.DONE


async def run_job(case: dict, **kw) -> dict:
    return await Supervisor(case, **kw).run()
