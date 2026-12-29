"""Synthetic run generator (tests + demo plots without hardware).

    python -m eval.synth OUT_DIR [--interval 1] [--duration 600] [--loss 0.01] [--verbose] [--seed 1] [--device bed1]
Writes OUT_DIR/{meta.json,messages.jsonl} and OUT_DIR/ground_truth.csv.
"""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from .common import DEFAULT_DEVICE, DEVICES, Topics


def make_run(out, interval=1.0, duration=600.0, loss=0.01, verbose=False, seed=1,
             t_start=1_765_000_000.0, presence=((120, 300),), rtt_ms=(40, 15), hold_on=30, hold_off=120, device=DEFAULT_DEVICE):
    T = Topics(device)
    rng = random.Random(seed)
    out = Path(out); out.mkdir(parents=True, exist_ok=True)
    msgs, seq, t, occ, cond = [], 0, 23.0, False, None
    n = int(duration / interval)
    for i in range(n):
        ts = t_start + i * interval
        rel = i * interval
        present = any(a <= rel < b for a, b in presence)
        target = 29.0 if present else 23.0
        t += (target - t) * min(1.0, interval / 40) + rng.gauss(0, .05)
        payload = {"seq": seq, "t": round(t, 2)}
        if verbose:
            payload |= {"raw": [round(t + rng.gauss(0, .05), 2) for _ in range(5)], "p": 1008.4,
                        "rssi": -61, "up": int(rel * 1000)}
        seq += 1
        # simple hysteresis (contract defaults) driving the occupancy topic
        want = True if t >= 27.0 else False if t <= 25.5 else occ
        if want != occ:
            cond = cond or ts
            if ts - cond >= (hold_on if want else hold_off):
                occ, cond = want, None
                # live delivery to an existing subscriber: retain flag is not set
                msgs.append({"rx": ts + .05, "topic": T.occ, "qos": 1, "retain": False,
                             "payload": "occupied" if occ else "vacant"})
        else:
            cond = None
        if rng.random() < loss:
            continue
        rx = ts + abs(rng.gauss(.02, .005))
        msgs.append({"rx": rx, "topic": T.state, "qos": 1 if verbose else 0, "retain": False,
                     "payload": json.dumps(payload, separators=(",", ":"))})
        if rng.random() > loss:
            msgs.append({"rx": rx + max(1, rng.gauss(*rtt_ms)) / 1000, "topic": T.echo, "qos": 0,
                         "retain": False, "payload": json.dumps({"seq": payload["seq"]})})
    msgs.sort(key=lambda m: m["rx"])
    with open(out / "messages.jsonl", "w") as f:
        for m in msgs:
            f.write(json.dumps(m) + "\n")
    meta = {"device": device, "scenario": "synthetic", "variant": out.name,
            "config": {"interval_s": interval, "mode": "verbose" if verbose else "compact", "test": True},
            "broker": "synthetic", "duration_s": duration, "start": t_start, "end": t_start + duration}
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    (out / "ground_truth.csv").write_text("start,end\n" + "".join(
        f"{t_start + a},{t_start + b}\n" for a, b in presence))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--interval", type=float, default=1.0)
    ap.add_argument("--duration", type=float, default=600.0)
    ap.add_argument("--loss", type=float, default=0.01)
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--device", choices=DEVICES, default=DEFAULT_DEVICE)
    a = ap.parse_args(argv)
    print(make_run(a.out, a.interval, a.duration, a.loss, a.verbose, a.seed, device=a.device))


if __name__ == "__main__":
    main()
