"""Action-rate alarm. Watches the rolling takedown rate; if it moves more than `factor`x from
baseline (either direction), it fires and the auto lane is disabled."""
from __future__ import annotations

from collections import deque

from harness.config import alarms as alarms_cfg


def _validate(baseline: float, factor: float, window: int | None, min_samples: int) -> None:
    """Refuse a band that cannot work. A monitoring alarm that silently never fires is worse than none."""
    if baseline < 0:
        raise ValueError(f"alarms.yaml takedown_rate.baseline must be >= 0, got {baseline!r}")
    if factor <= 0:
        raise ValueError(f"alarms.yaml takedown_rate.factor must be > 0, got {factor!r} "
                         f"(it scales the band and divides the baseline)")
    if not window or window < 1:
        raise ValueError(f"alarms.yaml takedown_rate.window must be >= 1, got {window!r}")
    if min_samples < 1:
        raise ValueError(f"alarms.yaml takedown_rate.min_samples must be >= 1, got {min_samples!r}")
    if min_samples > window:
        raise ValueError(f"alarms.yaml takedown_rate.min_samples ({min_samples}) is larger than the "
                         f"window ({window}): the window can never fill, so this alarm can never fire")


class ActionRateAlarm:
    def __init__(self, cfg: dict | None = None):
        c = (cfg or alarms_cfg())["takedown_rate"]
        self.baseline = float(c["baseline"])
        self.factor = float(c["factor"])
        self.window = deque(maxlen=int(c["window"]))
        self.min_samples = int(c["min_samples"])
        _validate(self.baseline, self.factor, self.window.maxlen, self.min_samples)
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
