"""Shared constants and log I/O.

Run directory layout (eval/runs/<id>/):
  meta.json       scenario, variant, config sent, broker, start/end (epoch s)
  messages.jsonl  one line per received MQTT message:
                  {"rx": <epoch s float>, "topic": str, "qos": int, "retain": bool, "payload": str}
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

DEVICE = "bed1"
PREFIX = f"kittysense/{DEVICE}/"
T_STATE = PREFIX + "state"
T_ECHO = PREFIX + "echo"
T_CONFIG = PREFIX + "config/set"
T_OCC = PREFIX + "occupancy"
T_AVAIL = PREFIX + "availability"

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
    """Return (meta, messages DataFrame with columns rx, topic, qos, retain, payload)."""
    run_dir = Path(run_dir)
    meta = json.loads((run_dir / "meta.json").read_text())
    rows = []
    with open(run_dir / "messages.jsonl") as f:
        for line in f:
            line = line.strip()
            if line:
                rows.append(json.loads(line))
    df = pd.DataFrame(rows, columns=["rx", "topic", "qos", "retain", "payload"])
    return meta, df


def parse_json(payload: str) -> dict | None:
    try:
        v = json.loads(payload)
        return v if isinstance(v, dict) else None
    except (ValueError, TypeError):
        return None
