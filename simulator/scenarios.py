"""Temperature curve generation for simulated scenarios.

A scenario is a function of simulated time ``t`` (seconds since start)
returning the *raw* sensor temperature and the ground-truth occupancy.
Randomness comes from a seeded ``random.Random`` so runs are reproducible.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

BASELINE_C = 22.0
CAT_C = 30.0
NOISE_SD = 0.05
RISE_TAU_S = 60.0     # ~95% of the rise reached after 3 tau = 3 min
COOL_TAU_S = 180.0    # cooldown slower than warm-up (bed fabric holds heat)
PRESSURE_HPA = 1008.4


@dataclass
class Sample:
    t: float             # raw temperature, deg C
    occupied: bool       # ground truth
    online: bool = True  # False => simulator should be disconnected (dropout)
    p: float = PRESSURE_HPA


def approach(start: float, target: float, dt: float, tau: float) -> float:
    """First-order (exponential) response from ``start`` towards ``target``."""
    if dt <= 0:
        return start
    return target + (start - target) * math.exp(-dt / tau)


@dataclass
class Scenario:
    name: str
    seed: int = 0
    rng: random.Random = field(init=False)

    def __post_init__(self) -> None:
        self.rng = random.Random(self.seed)

    def truth(self, t: float) -> tuple[float, bool]:  # noiseless temp, occupied
        raise NotImplementedError

    def online(self, t: float) -> bool:
        return True

    def noise(self) -> float:
        return self.rng.gauss(0.0, NOISE_SD)

    def sample(self, t: float) -> Sample:
        temp, occ = self.truth(t)
        p = PRESSURE_HPA + self.rng.gauss(0.0, 0.03)
        return Sample(t=temp + self.noise(), occupied=occ, online=self.online(t), p=p)

    def events(self) -> list[tuple[float, str]]:
        """Ground-truth (t, 'arrive'|'leave') transitions."""
        return []


class EmptyBed(Scenario):
    def truth(self, t):
        return BASELINE_C, False


class CatArrives(Scenario):
    arrive_s = 30.0

    def truth(self, t):
        if t < self.arrive_s:
            return BASELINE_C, False
        return approach(BASELINE_C, CAT_C, t - self.arrive_s, RISE_TAU_S), True

    def events(self):
        return [(self.arrive_s, "arrive")]


class CatLeaves(Scenario):
    leave_s = 30.0

    def truth(self, t):
        if t < self.leave_s:
            return CAT_C, True
        return approach(CAT_C, BASELINE_C, t - self.leave_s, COOL_TAU_S), False

    def events(self):
        return [(self.leave_s, "leave")]


class Visits(Scenario):
    """Random arrivals/departures. The schedule is drawn up front from the seed
    so the full ground truth is known (and logged) before the run."""

    horizon_s = 24 * 3600.0
    min_absent_s, max_absent_s = 120.0, 900.0
    min_stay_s, max_stay_s = 240.0, 1800.0

    def __post_init__(self):
        super().__post_init__()
        sched = random.Random(self.seed + 1)
        self._events: list[tuple[float, str]] = []
        t = sched.uniform(60.0, 300.0)
        while t < self.horizon_s:
            self._events.append((t, "arrive"))
            t += sched.uniform(self.min_stay_s, self.max_stay_s)
            self._events.append((t, "leave"))
            t += sched.uniform(self.min_absent_s, self.max_absent_s)

    def events(self):
        return list(self._events)

    def truth(self, t):
        temp, occ, last_t = BASELINE_C, False, 0.0
        for ev_t, ev in self._events:
            if ev_t > t:
                break
            temp = approach(temp, CAT_C if occ else BASELINE_C, ev_t - last_t,
                            RISE_TAU_S if occ else COOL_TAU_S)
            occ, last_t = ev == "arrive", ev_t
        temp = approach(temp, CAT_C if occ else BASELINE_C, t - last_t,
                        RISE_TAU_S if occ else COOL_TAU_S)
        return temp, occ


class Noisy(Visits):
    """Visits plus occasional large single-sample spikes (sensor glitches)."""

    spike_prob = 0.03
    spike_c = 4.0

    def noise(self):
        n = super().noise()
        if self.rng.random() < self.spike_prob:
            n += self.rng.choice((-1, 1)) * self.rng.uniform(1.0, self.spike_c)
        return n


class Dropout(CatArrives):
    """Cat arrives; network drops for ``down_s`` out of every ``period_s``."""

    period_s = 60.0
    down_s = 20.0

    def online(self, t):
        return (t % self.period_s) < (self.period_s - self.down_s)


SCENARIOS = {
    "empty_bed": EmptyBed,
    "cat_arrives": CatArrives,
    "cat_leaves": CatLeaves,
    "visits": Visits,
    "noisy": Noisy,
    "dropout": Dropout,
}


def make(name: str, seed: int = 0) -> Scenario:
    if name not in SCENARIOS:
        raise ValueError(f"unknown scenario {name!r}; choose from {sorted(SCENARIOS)}")
    return SCENARIOS[name](name=name, seed=seed)
