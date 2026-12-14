#!/usr/bin/env python3
"""Drive a throwaway HA (real generated packages, bed1 + bed2) and assert behaviour.

Run by ha/test/run_test.sh inside a container on the test network.
    occupancy_test.py PHASE BROKER HA_URL STATE_DIR
PHASE:
  fresh    first boot: defaults seeded for both beds, seeding re-runs after an
           automation reload, both beds' occupancy independent, any-bed sensor,
           then sets bed1 T_on = 28.5 (a "UI change") before the restart
  restart  after `docker restart`: bed1 T_on still 28.5, nothing re-seeded
Stdlib + paho only. The HA token is kept in STATE_DIR/token between phases.
"""
import json
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import paho.mqtt.client as mqtt

PHASE, BROKER, HA, STATE = sys.argv[1], sys.argv[2], sys.argv[3].rstrip("/"), Path(sys.argv[4])
BEDS = ("bed1", "bed2")
HOLD = 3          # holds set through the API for the occupancy part
TICK = 1.0        # publish interval (s)
DEFAULTS = {"t_on": 27.0, "t_off": 25.5, "hold_on_s": 30.0, "hold_off_s": 120.0}
fails = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{detail}]" if detail and not cond else ""), flush=True)
    if not cond:
        fails.append(name)


# ------------------------------------------------------------------ HA REST
def req(method, path, token=None, body=None, form=None):
    headers, data = {}, None
    if token:
        headers["Authorization"] = "Bearer " + token
    if body is not None:
        data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    r = urllib.request.Request(HA + path, data=data, headers=headers, method=method)
    with urllib.request.urlopen(r, timeout=30) as resp:
        txt = resp.read().decode()
        return json.loads(txt) if txt else None


def wait_up(timeout=300):
    end = time.time() + timeout
    while time.time() < end:
        try:
            req("GET", "/api/onboarding")
            return
        except Exception:
            time.sleep(2)
    raise SystemExit("HA did not come up")


def onboard():
    cid = HA + "/"
    r = req("POST", "/api/onboarding/users", body={"client_id": cid, "name": "t", "username": "t",
                                                   "password": "kittysense-test-pw", "language": "en"})
    return req("POST", "/auth/token", form={"grant_type": "authorization_code",
                                             "code": r["auth_code"], "client_id": cid})["access_token"]


def state(eid):
    try:
        return req("GET", f"/api/states/{eid}", TOKEN)["state"]
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def call(svc, data):
    d, s = svc.split(".")
    req("POST", f"/api/services/{d}/{s}", TOKEN, data)


def num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def wait_state(eid, want, timeout=60):
    end, cur = time.time() + timeout, None
    while time.time() < end:
        cur = state(eid)
        if cur == want or (num(cur) is not None and num(want) is not None and abs(num(cur) - num(want)) < 1e-6):
            return True, cur
        time.sleep(1)
    return False, cur


def helpers(bed):
    return {k: num(state(f"input_number.kittysense_{bed}_{k}")) for k in DEFAULTS}


# ------------------------------------------------------------------ MQTT
events, lock, seq = [], threading.Lock(), {b: 0 for b in BEDS}


def on_message(c, u, m):
    with lock:
        events.append((time.time(), m.topic, m.payload.decode(), m.retain))


def topic(bed, t):
    return f"kittysense/{bed}/{t}"


def since(ts, bed, t):
    with lock:
        return [e for e in events if e[0] >= ts and e[1] == topic(bed, t)]


def pub(temps):
    for bed, t in temps.items():
        c.publish(topic(bed, "state"), json.dumps({"seq": seq[bed], "t": t}))
        seq[bed] += 1


def feed(temps, seconds):
    end = time.time() + seconds
    while time.time() < end:
        pub(temps)
        time.sleep(TICK)


def retained(bed, t):
    got = []
    c2 = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"kst-late-{bed}-{time.time()}")
    c2.on_message = lambda cl, u, m: got.append((m.payload.decode(), m.retain))
    c2.connect(BROKER)
    c2.subscribe(topic(bed, t), 1)
    c2.loop_start()
    time.sleep(2)
    c2.loop_stop()
    c2.disconnect()
    return got[:1]


c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"kittysense-test-{PHASE}")
c.on_message = on_message
c.connect(BROKER)
c.subscribe([(topic("+", x), 1) for x in ("occupancy", "led/set", "echo", "config/set")])
c.loop_start()
for b in BEDS:
    c.publish(topic(b, "availability"), "online", qos=1, retain=True)

wait_up()
if PHASE == "fresh":
    TOKEN = onboard()
    (STATE / "token").write_text(TOKEN)
else:
    TOKEN = (STATE / "token").read_text().strip()
for _ in range(60):  # REST up != entities loaded
    if state("input_number.kittysense_bed2_t_on") is not None:
        break
    time.sleep(2)

if PHASE == "fresh":
    # ---- 1. first-install seeding (real package: no `initial:` on thresholds/holds)
    for b in BEDS:
        ok = all(wait_state(f"input_number.kittysense_{b}_{k}", v, 90)[0] for k, v in DEFAULTS.items())
        check(f"{b}: defaults seeded on first start (27 / 25.5 / 30 / 120)", ok, helpers(b))
        check(f"{b}: defaults_seeded flag on", state(f"input_boolean.kittysense_{b}_defaults_seeded") == "on")

    # ---- 2. seeding without a restart (the live-HA failure: start event missed).
    # Simulate a never-seeded bed2, then reload automations like "YAML reload" does.
    call("input_number.set_value", {"entity_id": "input_number.kittysense_bed2_t_on", "value": 15})
    call("input_number.set_value", {"entity_id": "input_number.kittysense_bed2_t_off", "value": 15})
    call("input_number.set_value", {"entity_id": "input_number.kittysense_bed2_hold_on_s", "value": 0})
    call("input_boolean.turn_off", {"entity_id": "input_boolean.kittysense_bed2_defaults_seeded"})
    # bed1: flag lost but values are real -> must NOT be overwritten
    call("input_number.set_value", {"entity_id": "input_number.kittysense_bed1_t_on", "value": 29.0})
    call("input_boolean.turn_off", {"entity_id": "input_boolean.kittysense_bed1_defaults_seeded"})
    call("automation.reload", {})
    ok = all(wait_state(f"input_number.kittysense_bed2_{k}", v, 20)[0] for k, v in DEFAULTS.items())
    check("bed2: unseeded helpers re-seeded after automation reload (no restart)", ok, helpers("bed2"))
    ok, cur = wait_state("input_boolean.kittysense_bed1_defaults_seeded", "on", 20)
    check("bed1: flag restored without touching a user value (T_on stays 29)",
          ok and num(state("input_number.kittysense_bed1_t_on")) == 29.0, helpers("bed1"))
    call("input_number.set_value", {"entity_id": "input_number.kittysense_bed1_t_on", "value": 27.0})

    # ---- 3. short holds + test mode through the API (like a user in the UI)
    for b in BEDS:
        call("input_number.set_value", {"entity_id": f"input_number.kittysense_{b}_hold_on_s", "value": HOLD})
        call("input_number.set_value", {"entity_id": f"input_number.kittysense_{b}_hold_off_s", "value": HOLD})
        call("input_boolean.turn_on", {"entity_id": f"input_boolean.kittysense_{b}_test_mode"})
    time.sleep(2)
    for b in BEDS:
        cfg = since(0, b, "config/set")
        check(f"{b}: test mode publishes its own config/set with test=true",
              bool(cfg) and json.loads(cfg[-1][2])["test"] is True, cfg[-1:])

    print("waiting for echo on both beds...", flush=True)
    end = time.time() + 60
    while time.time() < end and not all(since(0, b, "echo") for b in BEDS):
        pub({"bed1": 24.0, "bed2": 24.0})
        time.sleep(1)
    for b in BEDS:
        e = since(0, b, "echo")
        check(f"{b}: echo answered on its own topic", bool(e) and json.loads(e[0][2])["seq"] < seq[b])

    # ---- 4. independent occupancy
    feed({"bed1": 24.0, "bed2": 24.0}, HOLD + 3)
    check("both vacant at 24 C", state("binary_sensor.kittysense_bed1_occupied") == "off"
          and state("binary_sensor.kittysense_bed2_occupied") == "off")
    check("any_bed_occupied off", state("binary_sensor.kittysense_any_bed_occupied") == "off")

    t0 = time.time()
    feed({"bed1": 28.0, "bed2": 24.0}, HOLD - 2)
    feed({"bed1": 24.0, "bed2": 24.0}, 3)
    check("bed1: spike shorter than hold ignored", not since(t0, "bed1", "occupancy"))

    t0 = time.time()
    feed({"bed1": 28.0, "bed2": 24.0}, HOLD + 3)
    check("bed1 occupied after hold (bed1 28 C)", [e[2] for e in since(t0, "bed1", "occupancy")] == ["occupied"])
    check("bed1 led/set ON", [e[2] for e in since(t0, "bed1", "led/set")] == ["ON"])
    check("bed2 stays vacant while bed1 occupied (no occupancy/led msgs on bed2)",
          not since(t0, "bed2", "occupancy") and not since(t0, "bed2", "led/set")
          and state("binary_sensor.kittysense_bed2_occupied") == "off")
    check("any_bed_occupied on (bed1)", wait_state("binary_sensor.kittysense_any_bed_occupied", "on", 5)[0])

    t0 = time.time()
    feed({"bed1": 28.0, "bed2": 28.0}, HOLD + 3)
    check("bed2 occupied (bed2 28 C)", [e[2] for e in since(t0, "bed2", "occupancy")] == ["occupied"])
    check("bed1 unaffected (no new msgs)", not since(t0, "bed1", "occupancy"))

    t0 = time.time()
    feed({"bed1": 25.0, "bed2": 26.0}, HOLD + 3)
    check("bed1 vacant at 25 C", [e[2] for e in since(t0, "bed1", "occupancy")] == ["vacant"])
    check("bed1 led/set OFF", [e[2] for e in since(t0, "bed1", "led/set")] == ["OFF"])
    check("bed2 in band (26 C) stays occupied", not since(t0, "bed2", "occupancy")
          and state("binary_sensor.kittysense_bed2_occupied") == "on")
    check("any_bed_occupied still on (bed2)", state("binary_sensor.kittysense_any_bed_occupied") == "on")

    t0 = time.time()
    feed({"bed1": 25.0, "bed2": 25.0}, HOLD + 3)
    check("bed2 vacant at 25 C", [e[2] for e in since(t0, "bed2", "occupancy")] == ["vacant"])
    check("any_bed_occupied off (both vacant)", wait_state("binary_sensor.kittysense_any_bed_occupied", "off", 5)[0])
    for b in BEDS:
        check(f"{b}: occupancy retained for late subscriber ('vacant')", retained(b, "occupancy") == [("vacant", True)])

    # ---- 5. a UI change that must survive the restart
    call("input_number.set_value", {"entity_id": "input_number.kittysense_bed1_t_on", "value": 28.5})
    check("bed1 T_on set to 28.5", wait_state("input_number.kittysense_bed1_t_on", 28.5, 10)[0])
    time.sleep(3)

else:  # restart
    # bed1 hot, bed2 cool across the restart: start-up evaluation per bed
    stop = threading.Event()

    def keep_feeding():
        while not stop.is_set():
            pub({"bed1": 29.0, "bed2": 24.0})
            time.sleep(TICK)
    threading.Thread(target=keep_feeding, daemon=True).start()
    ok, cur = wait_state("input_number.kittysense_bed1_t_on", 28.5, 60)
    check("bed1 T_on 28.5 kept across restart (not re-seeded)", ok, cur)
    time.sleep(65)   # let the every-minute seeding trigger fire at least once
    check("bed1 T_on still 28.5 after the periodic seeding check", num(state("input_number.kittysense_bed1_t_on")) == 28.5)
    check("bed1 hold_on_s kept (3)", num(state("input_number.kittysense_bed1_hold_on_s")) == HOLD)
    check("bed2 T_on still 27", num(state("input_number.kittysense_bed2_t_on")) == 27.0)
    check("bed1 start-up evaluation: occupied (29 C >= T_on 28.5)",
          wait_state("binary_sensor.kittysense_bed1_occupied", "on", 30)[0])
    check("bed2 start-up evaluation: vacant", state("binary_sensor.kittysense_bed2_occupied") == "off")
    check("bed1 occupancy republished retained", retained("bed1", "occupancy") == [("occupied", True)])
    check("bed2 occupancy republished retained", retained("bed2", "occupancy") == [("vacant", True)])
    stop.set()

print("\nTimeline (occupancy / led/set):")
with lock:
    t_first = events[0][0] if events else 0
    for ts, tp, pl, r in events:
        if not tp.endswith("echo"):
            print(f"  +{ts - t_first:6.1f}s {tp} {pl} retain={r}")
print(f"\n{PHASE}: {len(fails)} failure(s)")
sys.exit(1 if fails else 0)
