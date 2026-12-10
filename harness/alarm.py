"""Action-rate alarm. Watches the rolling takedown rate; if it moves more than `factor`x from
baseline (either direction), it fires and the auto lane is disabled."""
from __future__ import annotations

from collections import deque

from harness.config import alarms as alarms_cfg


class ActionRateAlarm:
    def __init__(self, cfg: dict | None = None):
        c = (cfg or alarms_cfg())["takedown_rate"]
        self.baseline = float(c["baseline"])
        self.factor = float(c["factor"])
        self.window = deque(maxlen=int(c["window"]))
        self.min_samples = int(c["min_samples"])
        self.fired_at: int | None = None
        self.fired_rate: float | None = None
        self.seen = 0

    @property
    def auto_lane_enabled(self) -> bool:
        return self.fired_at is None

    @property
    def rate(self) -> float:
        return sum(self.window) / len(self.window) if self.window else 0.0

    def observe(self, action: str | None) -> bool:
        """Record one decided job. Returns True on the observation that fires the alarm."""
        self.seen += 1
        self.window.append(1 if action == "takedown" else 0)
        if self.fired_at is not None or len(self.window) < self.min_samples:
            return False
        r = self.rate
        if r > self.baseline * self.factor or r < self.baseline / self.factor:
            self.fired_at, self.fired_rate = self.seen, round(r, 3)
            return True
        return False
