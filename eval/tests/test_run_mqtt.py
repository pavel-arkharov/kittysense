"""End-to-end smoke test of eval.run against a real broker.
Skipped unless EVAL_MQTT_PORT is set, e.g.:
  docker run --rm -d -p 18835:1883 eclipse-mosquitto:2 mosquitto -c /mosquitto-no-auth.conf
  EVAL_MQTT_PORT=18835 pytest eval/tests
"""
import json
import os
import threading
import time

import paho.mqtt.client as mqtt
import pytest

from eval import analyze as A
from eval.common import T_CONFIG, T_ECHO, T_STATE
from eval.run import run_scenario

PORT = os.environ.get("EVAL_MQTT_PORT")
pytestmark = pytest.mark.skipif(not PORT, reason="EVAL_MQTT_PORT not set")


def fake_device_and_ha(port, stop):
    """Tiny inline publisher: obeys config/set interval, echoes seq like HA in test mode."""
    cfg = {"interval_s": 10, "test": False}
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="fake-pico-ha")

    def on_msg(cl, u, m):
        if m.topic == T_CONFIG:
            if m.payload:  # empty retained payload = cleared config, ignore (contract v1.1)
                cfg.update(json.loads(m.payload))
        elif m.topic == T_STATE and cfg["test"]:
            cl.publish(T_ECHO, json.dumps({"seq": json.loads(m.payload)["seq"]}), qos=0)
    c.on_message = on_msg
    c.connect("localhost", int(port))
    c.subscribe([(T_CONFIG, 1), (T_STATE, 0)])
    c.loop_start()
    seq = 0
    while not stop.is_set():
        if seq % 7 != 3:  # drop every 7th-ish reading to create loss
            c.publish(T_STATE, json.dumps({"seq": seq, "t": 24.5}), qos=0)
        seq += 1
        stop.wait(min(cfg["interval_s"], 1) * 0.1)  # time-compressed: interval/10
    c.loop_stop(); c.disconnect()


def test_rate_scenario_smoke(tmp_path):
    stop = threading.Event()
    th = threading.Thread(target=fake_device_and_ha, args=(PORT, stop), daemon=True)
    th.start()
    time.sleep(0.5)
    try:
        dirs = run_scenario("rate", duration=2, host="localhost", port=int(PORT), settle=0.5,
                            variants=["1s"], runs_dir=tmp_path)
    finally:
        stop.set(); th.join(5)
    # retained config/set must be cleared after the run (contract v1.1)
    got = []
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="late-sub")
    c.on_message = lambda cl, u, m: got.append(m.payload)
    c.connect("localhost", int(PORT)); c.subscribe(T_CONFIG, 1); c.loop_start(); time.sleep(1.5)
    c.loop_stop(); c.disconnect()
    assert got == []
    r = A.analyze_run(dirs[0])
    assert r["loss"]["received"] > 5 and r["loss"]["lost"] > 0
    assert r["rtt"]["n"] > 5 and r["rtt"]["p50"] < 200
    assert json.loads((dirs[0] / "meta.json").read_text())["device"] == "bed1"
    assert "-bed1-rate-1s" in dirs[0].name


def test_bed2_records_only_bed2(tmp_path):
    from eval.common import Topics
    t2 = Topics("bed2")
    stop = threading.Event()

    def pub():
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="fake-two-beds")
        c.connect("localhost", int(PORT)); c.loop_start()
        seq = 0
        while not stop.is_set():
            c.publish(t2.state, json.dumps({"seq": seq, "t": 24.0}))
            c.publish(T_STATE, json.dumps({"seq": 1000 + seq, "t": 20.0}))  # bed1 noise
            seq += 1
            stop.wait(0.05)
        c.loop_stop(); c.disconnect()
    th = threading.Thread(target=pub, daemon=True)
    th.start()
    try:
        dirs = run_scenario("rate", duration=1.5, host="localhost", port=int(PORT), settle=0.3,
                            variants=["1s"], runs_dir=tmp_path, device="bed2")
    finally:
        stop.set(); th.join(5)
    lines = [json.loads(x) for x in (dirs[0] / "messages.jsonl").read_text().splitlines()]
    assert lines and all(m["topic"].startswith("kittysense/bed2/") for m in lines)
    assert json.loads((dirs[0] / "meta.json").read_text())["device"] == "bed2"
