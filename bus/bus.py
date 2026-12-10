"""In-process async event bus. Agents talk to agents only through here.

bus.publish(topic, msg)      fan out to every subscriber, returns their replies
bus.subscribe(topic, fn)     fn is `async def fn(envelope) -> dict | None`
bus.request(topic, msg)      publish to exactly one subscriber and return its reply envelope

Every message carries job_id, principal, step and budget_remaining; publish() refuses
messages missing any of them. The bus keeps a metadata log (no payloads) for the receipt.
"""
from __future__ import annotations

import itertools
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

REQUIRED = ("job_id", "principal", "step", "budget_remaining")
_ids = itertools.count(1)


@dataclass
class Envelope:
    job_id: str
    principal: str
    step: str
    budget_remaining: int
    payload: dict = field(default_factory=dict)
    sender: str = ""
    msg_id: int = 0
    reply_to: int | None = None


Handler = Callable[[Envelope], Awaitable[Any]]


class BusError(Exception):
    pass


class Bus:
    def __init__(self, budget_source: Callable[[], int] | None = None) -> None:
        self._budget_source = budget_source
        self._subs: dict[str, list[Handler]] = defaultdict(list)
        self.log: list[dict] = []
        self._t0 = time.perf_counter()

    def subscribe(self, topic: str, handler: Handler) -> None:
        self._subs[topic].append(handler)

    def _record(self, topic: str, env: Envelope) -> None:
        self.log.append({
            "msg_id": env.msg_id, "topic": topic, "sender": env.sender, "principal": env.principal,
            "step": env.step, "budget_remaining": env.budget_remaining, "reply_to": env.reply_to,
            "t_ms": round((time.perf_counter() - self._t0) * 1000, 2),
        })

    async def publish(self, topic: str, msg: Envelope) -> list[Any]:
        for f in REQUIRED:
            if getattr(msg, f, None) in (None, ""):
                raise BusError(f"message on '{topic}' is missing '{f}'")
        msg.msg_id = msg.msg_id or next(_ids)
        self._record(topic, msg)
        return [await h(msg) for h in list(self._subs.get(topic, []))]

    async def request(self, topic: str, msg: Envelope) -> Envelope:
        subs = self._subs.get(topic, [])
        if len(subs) != 1:
            raise BusError(f"request on '{topic}' needs exactly one subscriber, found {len(subs)}")
        (reply_payload,) = await self.publish(topic, msg)
        agent = topic.split(".", 1)[-1]
        budget = self._budget_source() if self._budget_source else msg.budget_remaining
        reply = Envelope(job_id=msg.job_id, principal=agent, step=msg.step,
                         budget_remaining=budget, payload=reply_payload or {},
                         sender=agent, msg_id=next(_ids), reply_to=msg.msg_id)
        self._record(topic.replace("task.", "result.", 1), reply)
        return reply
