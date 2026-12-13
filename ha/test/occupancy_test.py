#!/usr/bin/env python3
"""Drive a throwaway HA with fake kittysense readings and assert occupancy toggles.

Minimal paho publisher (stand-in for simulator/). Expects the test copy of the
package with hold_on_s = hold_off_s = HOLD seconds and test mode on.
Usage: occupancy_test.py <broker-host> [port]
"""
import json
import sys
import threading
import time
import paho.mqtt.client as mqtt

HOST = sys.argv[1] if len(sys.argv) > 1 else "localhost"
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 1883
P = "kittysense/bed1/"
HOLD = 3          # must match the sed'ed hold in run_test.sh
TICK = 1.0        # publish interval (s)

events, lock, seq = [], threading.Lock(), 0

def on_message(c, u, m):
    with lock:
        events.append((time.time(), m.topic, m.payload.decode(), m.retain))

c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="kittysense-test")
c.on_message = on_message
c.connect(HOST, PORT)
c.subscribe([(P + "occupancy", 1), (P + "led/set", 1), (P + "echo", 0), (P + "config/set", 1)])
c.loop_start()
c.publish(P + "availability", "online", qos=1, retain=True)

def pub(t):
    global seq
    c.publish(P + "state", json.dumps({"seq": seq, "t": t}))
    seq += 1

def feed(t, seconds):
    end = time.time() + seconds
    while time.time() < end:
        pub(t); time.sleep(TICK)

def since(ts, topic):
    with lock:
        return [e for e in events if e[0] >= ts and e[1] == P + topic]

fails = []
def check(name, cond):
    print(("PASS " if cond else "FAIL ") + name, flush=True)
    if not cond: fails.append(name)

# 1. wait until HA is up: echo of our seq comes back (test mode on)
print("waiting for HA (echo)...", flush=True)
deadline = time.time() + 300
while time.time() < deadline and not since(0, "echo"):
    pub(24.0); time.sleep(2)
echo = since(0, "echo")
check("echo answered with same seq", bool(echo) and json.loads(echo[0][2])["seq"] < seq)

# 2. settle vacant (start at 24 < T_off)
feed(24.0, HOLD + 3)
check("initial: not occupied", all(e[2] == "vacant" for e in since(0, "occupancy")))

# 3. short spike above T_on shorter than hold -> no change
t0 = time.time(); feed(28.0, HOLD - 2); feed(24.0, 3)
check("spike < hold_on_s ignored", not [e for e in since(t0, "occupancy") if e[2] == "occupied"])

# 4. sustained above T_on -> occupied, LED ON, retained
t0 = time.time(); feed(28.0, HOLD + 3)
occ = since(t0, "occupancy"); led = since(t0, "led/set")
check("occupied after hold_on_s", [e[2] for e in occ] == ["occupied"])
check("led/set ON", [e[2] for e in led] == ["ON"])

# 5. in hysteresis band (T_off < t < T_on) -> stays occupied
t0 = time.time(); feed(26.0, HOLD + 3)
check("band 26.0 keeps occupied", not since(t0, "occupancy"))

# 6. sustained below T_off -> vacant, LED OFF
t0 = time.time(); feed(25.0, HOLD + 3)
check("vacant after hold_off_s", [e[2] for e in since(t0, "occupancy")] == ["vacant"])
check("led/set OFF", [e[2] for e in since(t0, "led/set")] == ["OFF"])

# 7. retained occupancy visible to a late subscriber
got = []
c2 = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="kittysense-late")
c2.on_message = lambda cl, u, m: got.append((m.payload.decode(), m.retain))
c2.connect(HOST, PORT); c2.subscribe(P + "occupancy", 1); c2.loop_start(); time.sleep(2)
check("occupancy retained (late subscriber sees 'vacant')", got[:1] == [("vacant", True)])

print("\nTimeline (occupancy / led/set):")
with lock:
    t_first = events[0][0] if events else 0
    for ts, tp, pl, r in events:
        if not tp.endswith("echo"):
            print(f"  +{ts - t_first:6.1f}s {tp} {pl} retain={r}")
print(f"\n{len(fails)} failure(s)")
sys.exit(1 if fails else 0)
