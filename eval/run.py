"""Scenario runner.

    python -m eval.run --scenario rate|payload --duration 1800 [--device bed1|bed2] [--host H --port P]

For each variant of the scenario: publish config/set (QoS1, retained, per contract),
wait --settle seconds, then record every message on kittysense/<device>/# with the local
receive timestamp for --duration seconds into eval/runs/<id>-<variant>/ (<id> defaults to <ts>-<device>-<scenario>).
Broker credentials (optional) come from env MQTT_USER / MQTT_PASS (MQTT_PASSWORD also
accepted), never args. Afterwards the default config is sent and the retained config/set cleared.
"""
from __future__ import annotations

import argparse
import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path

import paho.mqtt.client as mqtt

from .common import DEFAULT_DEVICE, DEVICES, SCENARIOS, Topics

DEFAULT_CONFIG = {"interval_s": 10, "mode": "compact", "test": False}

RUNS_DIR = Path(__file__).parent / "runs"


class Recorder:
    def __init__(self, host, port, username=None, password=None, device=DEFAULT_DEVICE):
        self.t = Topics(device)
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                                  client_id=f"kittysense-eval-{device}-{os.getpid()}")
        if username:
            self.client.username_pw_set(username, password)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message
        self._lock = threading.Lock()
        self._fh = None
        self.count = 0
        self._last: dict[str, tuple[str, bool]] = {}  # topic -> (payload, retain) seen before start()
        self.connected = threading.Event()
        self.client.connect(host, port, keepalive=30)
        self.client.loop_start()
        if not self.connected.wait(10):
            raise SystemExit(f"could not connect to MQTT broker {host}:{port}")

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        client.subscribe(self.t.prefix + "#", qos=1)
        self.connected.set()

    def _on_message(self, client, userdata, msg):
        rx = time.time()  # stamp first, before any work
        payload = msg.payload.decode("utf-8", "replace")
        with self._lock:
            self._last[msg.topic] = (payload, bool(msg.retain))
            if self._fh is None:
                return
            rec = {"rx": rx, "topic": msg.topic, "qos": msg.qos, "retain": bool(msg.retain),
                   "payload": payload}
            self._fh.write(json.dumps(rec) + "\n")
            self.count += 1

    def start(self, path: Path):
        """Start recording. First writes the last known value of every topic (marked
        "initial": true, stamped with the start time), so the analysis knows e.g. the bed's
        occupancy at the start of the window: retained messages arrive at subscribe time,
        before recording starts."""
        with self._lock:
            self._fh = open(path, "w", buffering=1)
            self.count = 0
            t0 = time.time()
            for topic, (payload, retain) in self._last.items():
                if topic.endswith(("/occupancy", "/availability", "/led/state")):
                    self._fh.write(json.dumps({"rx": t0, "topic": topic, "qos": 1, "retain": retain,
                                               "payload": payload, "initial": True}) + "\n")

    def stop(self):
        with self._lock:
            if self._fh:
                self._fh.close()
            self._fh = None

    def publish_config(self, cfg: dict, retain: bool = True):
        self.client.publish(self.t.config, json.dumps(cfg), qos=1, retain=retain).wait_for_publish(10)

    def clear_retained_config(self):
        """Empty retained payload deletes the retained config/set on the broker (contract v1.1)."""
        self.client.publish(self.t.config, b"", qos=1, retain=True).wait_for_publish(10)

    def close(self):
        self.client.loop_stop()
        self.client.disconnect()


def run_scenario(scenario, duration, host, port, settle=5.0, variants=None, run_id=None,
                 username=None, password=None, runs_dir: Path = RUNS_DIR,
                 device: str = DEFAULT_DEVICE) -> list[Path]:
    run_id = run_id or datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{device}-{scenario}"
    rec = Recorder(host, port, username, password, device)
    out = []
    try:
        for name, cfg in SCENARIOS[scenario]:
            if variants and name not in variants:
                continue
            d = Path(runs_dir) / f"{run_id}-{name}"
            d.mkdir(parents=True, exist_ok=True)
            print(f"[{device}/{name}] config/set {cfg}; settle {settle}s, record {duration}s -> {d}", flush=True)
            rec.publish_config(cfg)
            time.sleep(settle)
            meta = {"device": device, "scenario": scenario, "variant": name, "config": cfg, "broker": f"{host}:{port}",
                    "duration_s": duration, "start": time.time()}
            rec.start(d / "messages.jsonl")
            time.sleep(duration)
            rec.stop()
            meta["end"] = time.time()
            meta["messages"] = rec.count
            (d / "meta.json").write_text(json.dumps(meta, indent=2))
            print(f"[{name}] recorded {rec.count} messages", flush=True)
            out.append(d)
    finally:
        # contract v1.1: put the device back to defaults (live, not retained) and clear the
        # retained config/set so no test config lingers for a later boot. Done even on error.
        try:
            rec.publish_config(DEFAULT_CONFIG, retain=False)
            rec.clear_retained_config()
        finally:
            rec.close()
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", required=True, choices=sorted(SCENARIOS))
    ap.add_argument("--device", choices=DEVICES, default=DEFAULT_DEVICE,
                    help="which bed: topics kittysense/<device>/# (default bed1)")
    ap.add_argument("--duration", type=float, default=1800, help="seconds recorded per variant")
    ap.add_argument("--variant", action="append", help="only run these variant(s)")
    ap.add_argument("--host", default=os.environ.get("MQTT_HOST", "localhost"))
    ap.add_argument("--port", type=int, default=int(os.environ.get("MQTT_PORT", "1883")))
    ap.add_argument("--settle", type=float, default=5.0)
    ap.add_argument("--id", dest="run_id")
    ap.add_argument("--runs-dir", default=str(RUNS_DIR))
    a = ap.parse_args(argv)
    for d in run_scenario(a.scenario, a.duration, a.host, a.port, a.settle, a.variant, a.run_id,
                          os.environ.get("MQTT_USER"),
                          os.environ.get("MQTT_PASS") or os.environ.get("MQTT_PASSWORD"), Path(a.runs_dir),
                          a.device):
        print(d)


if __name__ == "__main__":
    main()
