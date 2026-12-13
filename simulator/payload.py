"""Contract v1.1 payload helpers (docs/CONTRACT.md)."""
from __future__ import annotations

import json
from collections import deque
from dataclasses import dataclass

DEVICE = "bed1"
PREFIX = f"kittysense/{DEVICE}/"
T_STATE = PREFIX + "state"
T_AVAIL = PREFIX + "availability"
T_LED_SET = PREFIX + "led/set"
T_LED_STATE = PREFIX + "led/state"
T_CONFIG = PREFIX + "config/set"
T_ECHO = PREFIX + "echo"
T_OCC = PREFIX + "occupancy"

SEQ_MAX = 2**32
AVG_N_MIN, AVG_N_MAX = 1, 32


def clamp_avg_n(n) -> int:
    """Contract v1.1: avg_n is clamped to 1..32."""
    return max(AVG_N_MIN, min(AVG_N_MAX, int(n)))


class MovingAverage:
    def __init__(self, n: int = 5):
        self.window: deque[float] = deque(maxlen=clamp_avg_n(n))

    def resize(self, n: int) -> None:
        self.window = deque(self.window, maxlen=clamp_avg_n(n))

    def add(self, x: float) -> float:
        self.window.append(x)
        return sum(self.window) / len(self.window)

    def raw(self) -> list[float]:
        return list(self.window)


def _int_in(v, lo, hi):
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


@dataclass
class Config:
    interval_s: int = 10
    mode: str = "compact"
    test: bool = False
    avg_n: int = 5

    def __post_init__(self) -> None:
        self.avg_n = clamp_avg_n(self.avg_n)

    def apply(self, payload) -> list[str]:
        """Merge a config/set JSON payload; missing keys keep current value.
        Invalid values are ignored, avg_n is clamped to 1..32. An empty payload
        (retained message being cleared) is ignored. Returns names of changed keys."""
        if not payload or not payload.strip():
            return []
        data = json.loads(payload)
        if not isinstance(data, dict):
            raise ValueError("config payload must be a JSON object")
        new = {}
        if _int_in(data.get("interval_s"), 1, 3600):
            new["interval_s"] = data["interval_s"]
        if data.get("mode") in ("compact", "verbose"):
            new["mode"] = data["mode"]
        if isinstance(data.get("test"), bool):
            new["test"] = data["test"]
        v = data.get("avg_n")
        if isinstance(v, int) and not isinstance(v, bool):
            new["avg_n"] = clamp_avg_n(v)
        changed = [k for k, v in new.items() if getattr(self, k) != v]
        for k in changed:
            setattr(self, k, new[k])
        return changed

    @property
    def qos(self) -> int:
        return 1 if self.mode == "verbose" else 0


def build_state(seq: int, avg: float, mode: str, raw=None, p=None, rssi=None, up_ms=None) -> str:
    d = {"seq": seq % SEQ_MAX, "t": round(avg, 2)}
    if mode == "verbose":
        d["raw"] = [round(x, 2) for x in (raw or [])]
        d["p"] = round(p, 2) if p is not None else None
        d["rssi"] = rssi
        d["up"] = up_ms
    return json.dumps(d, separators=(",", ":"))
