"""Shared constants and log I/O.

Run directory layout (eval/runs/<id>/):
  meta.json       device, scenario, variant, config sent, broker, start/end (epoch s)
  messages.jsonl  one line per received MQTT message:
                  {"rx": <epoch s float>, "topic": str, "qos": int, "retain": bool, "payload": str}
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

DEVICES = ("bed1", "bed2")
DEFAULT_DEVICE = "bed1"


class Topics:
    """MQTT topics and HA/Influx names of one device (docs/CONTRACT.md v1.2)."""

    def __init__(self, device: str = DEFAULT_DEVICE):
        if device not in DEVICES:
            raise ValueError(f"unknown device {device!r}; choose from {DEVICES}")
        self.device = device
        self.prefix = f"kittysense/{device}/"
        self.state = self.prefix + "state"
        self.echo = self.prefix + "echo"
        self.config = self.prefix + "config/set"
        self.occ = self.prefix + "occupancy"
        self.avail = self.prefix + "availability"
        # Influx tag entity_id of HA's seq diagnostic sensor (sensor.kittysense_<device>_seq)
        self.seq_entity = f"kittysense_{device}_seq"


# Default-device (bed1) constants for convenience.
_D = Topics(DEFAULT_DEVICE)
DEVICE, PREFIX = _D.device, _D.prefix
T_STATE, T_ECHO, T_CONFIG, T_OCC, T_AVAIL = _D.state, _D.echo, _D.config, _D.occ, _D.avail

# Scenario presets -> list of (variant name, config/set payload). Contract v1 config keys.
SCENARIOS: dict[str, list[tuple[str, dict]]] = {
    "rate": [
        ("1s", {"interval_s": 1, "mode": "compact", "test": True}),
        ("10s", {"interval_s": 10, "mode": "compact", "test": True}),
    ],
    "payload": [
        ("compact-qos0", {"interval_s": 1, "mode": "compact", "test": True}),
        ("verbose-qos1", {"interval_s": 1, "mode": "verbose", "test": True}),
    ],
}


def load_run(run_dir: str | Path) -> tuple[dict, pd.DataFrame]:
    """Return (meta, messages DataFrame with columns rx, topic, qos, retain, payload, initial).

    `initial` marks the recorder's snapshot of each topic's last known value at the start of
    the window (False for older recordings that have no snapshot)."""
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "meta.json").read_text())
    rows = []
    with open(run_dir / "messages.jsonl") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    df = pd.DataFrame(rows, columns=["rx", "topic", "qos", "retain", "payload", "initial"])
    df["initial"] = df["initial"].map(lambda v: v is True)
    return meta, df


def parse_json(payload: str) -> dict | None:
    try:
        v = json.loads(payload)
        return v if isinstance(v, dict) else None
    except (ValueError, TypeError):
        return None
