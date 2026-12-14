#!/usr/bin/env python3
"""Write synthetic Home-Assistant-shaped kittysense data to InfluxDB.

Mimics what the HA InfluxDB integration (api_version 2) writes:
  measurement = unit_of_measurement (e.g. "°C", "dBm", "hPa"),
                or the full entity_id when the entity has no unit
                (HA default when `default_measurement` is not set)
  devices     = bed1, bed2 (contract v1.2) + binary_sensor.kittysense_any_bed_occupied
  tags        = entity_id (object id, WITHOUT domain), domain
  field       = value (float; binary on/off -> 1/0)
HA only writes on state change, so the occupancy series is change-only.

Stdlib only. Works against InfluxDB 2.x OSS and InfluxDB Cloud (v2 write API).

  python3 grafana/seed_influx.py --url http://localhost:18086 --org kittysense \
      --bucket kittysense --token "$INFLUX_TOKEN" --days 7 --ensure-dbrp

Token is read from --token or env INFLUX_TOKEN. Never commit tokens.
"""
from __future__ import annotations

import argparse
import heapq
import json
import math
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

DEVICES = ("bed1", "bed2")
ANY_BED = "kittysense_any_bed_occupied"

# suffix: (domain, measurement template); "{oid}" = full object id (unit-less entities)
_PER_DEVICE = {
    "temperature": ("sensor", "°C"),
    "occupied": ("binary_sensor", "binary_sensor.{oid}"),
    "rssi": ("sensor", "dBm"),
    "pressure": ("sensor", "hPa"),
    "seq": ("sensor", "sensor.{oid}"),
    "t_on": ("input_number", "°C"),
    "t_off": ("input_number", "°C"),
}


def entity(object_id: str):
    """(domain, measurement) for a kittysense object id, as HA (api_version 2) names it."""
    if object_id == ANY_BED:
        return "binary_sensor", f"binary_sensor.{ANY_BED}"
    m = re.fullmatch(r"kittysense_(bed\d+)_(\w+)", object_id)
    if not m or m.group(2) not in _PER_DEVICE:
        raise KeyError(object_id)
    domain, meas = _PER_DEVICE[m.group(2)]
    return domain, meas.format(oid=object_id)


T_ON, T_OFF, HOLD_ON_S, HOLD_OFF_S = 27.0, 25.5, 30, 120
AMBIENT = 22.0


def _esc_key(s: str) -> str:
    return s.replace("\\", "\\\\").replace(",", "\\,").replace(" ", "\\ ").replace("=", "\\=")


def line(object_id: str, value: float, ts_s: int) -> str:
    domain, meas = entity(object_id)
    m = meas.replace(",", "\\,").replace(" ", "\\ ")
    return f"{m},domain={_esc_key(domain)},entity_id={_esc_key(object_id)} value={float(value)} {ts_s}"


def _device(dev: str, start_s: int, end_s: int, interval_s: int, rng: random.Random, offline_at: int):
    """Yield (ts, line, occupied_or_None) for one bed. Independent visits / losses / offline window."""
    oid = f"kittysense_{dev}_"
    # Thresholds as HA input_number states (written once at start, like HA on boot).
    yield start_s, line(oid + "t_on", T_ON, start_s), None
    yield start_s, line(oid + "t_off", T_OFF, start_s), None

    # Plan cat visits: 3-6 per day, 20-180 min each.
    visits = []
    day = start_s
    while day < end_s:
        for _ in range(rng.randint(3, 6)):
            s = day + rng.randint(0, 86400 - 3 * 3600)
            visits.append((s, s + rng.randint(20, 180) * 60))
        day += 86400
    visits.sort()

    def cat_present(ts):
        return any(a <= ts < b for a, b in visits)

    temp = AMBIENT
    occupied = None
    above_since = below_since = None
    seq = 0
    ts = start_s
    while ts <= end_s:
        # Offline window (device unplugged ~15 min once a day) -> no data at all.
        if (ts - start_s) % 86400 in range(offline_at, offline_at + 900):
            ts += interval_s
            continue
        # Reboot right after offline window -> seq resets.
        if (ts - start_s) % 86400 in range(offline_at + 900, offline_at + 900 + interval_s):
            seq = 0
        diurnal = 1.0 * math.sin(2 * math.pi * ((ts % 86400) / 86400.0))
        target = (31.5 if cat_present(ts) else AMBIENT + diurnal)
        tau = 600.0
        temp += (target - temp) * (1 - math.exp(-interval_s / tau)) + rng.gauss(0, 0.05)
        t = round(temp, 2)

        # ~1% message loss: seq advances but nothing arrives.
        lost = rng.random() < 0.01
        if not lost:
            yield ts, line(oid + "temperature", t, ts), None
            yield ts, line(oid + "seq", seq, ts), None
            if (ts // interval_s) % max(1, 60 // interval_s) == 0:
                yield ts, line(oid + "rssi", rng.randint(-72, -55), ts), None
                yield ts, line(oid + "pressure", round(1008 + rng.gauss(0, 0.3), 2), ts), None

            # Hysteresis + hold (contract reference behaviour), change-only writes.
            above_since = (above_since or ts) if t >= T_ON else None
            below_since = (below_since or ts) if t <= T_OFF else None
            new = occupied
            if above_since is not None and ts - above_since >= HOLD_ON_S:
                new = True
            elif below_since is not None and ts - below_since >= HOLD_OFF_S:
                new = False
            if occupied is None:
                new = bool(new)
            if new != occupied:
                occupied = new
                yield ts, line(oid + "occupied", 1 if occupied else 0, ts), occupied
        seq += 1
        ts += interval_s


def generate(days: float, interval_s: int, end_s: int | None = None, seed: int = 42, devices=DEVICES):
    """Yield line-protocol strings (second precision), time-ordered, for every bed plus the
    any-bed aggregate (on while at least one bed is occupied; change-only, like HA)."""
    end_s = int(end_s if end_s is not None else time.time())
    start_s = end_s - int(days * 86400)
    streams = [_device(d, start_s, end_s, interval_s, random.Random(f"{seed}-{d}"), 40000 + 7000 * i)
               for i, d in enumerate(devices)]
    occ = {}
    any_on = None
    for ts, ln, o in heapq.merge(*streams, key=lambda x: x[0]):
        yield ln
        if o is None:
            continue
        occ[ln.split(",", 1)[0]] = o
        if len(occ) == len(devices) and any(occ.values()) != any_on:
            any_on = any(occ.values())
            yield line(ANY_BED, 1 if any_on else 0, ts)


def _req(url, token, data=None, method="GET", ctype="application/json"):
    r = urllib.request.Request(url, data=data, method=method)
    r.add_header("Authorization", f"Token {token}")
    if data is not None:
        r.add_header("Content-Type", ctype)
    with urllib.request.urlopen(r, timeout=30) as resp:
        body = resp.read()
        return json.loads(body) if body and resp.headers.get_content_type() == "application/json" else None


def ensure_dbrp(url, token, org, bucket, db):
    q = urllib.parse.urlencode({"name": bucket, "org": org})
    b = _req(f"{url}/api/v2/buckets?{q}", token)["buckets"]
    if not b:
        sys.exit(f"bucket {bucket!r} not found")
    bid, oid = b[0]["id"], b[0]["orgID"]
    existing = _req(f"{url}/api/v2/dbrps?orgID={oid}&db={urllib.parse.quote(db)}", token)
    if existing and existing.get("content"):
        print(f"DBRP {db}/autogen already mapped")
        return
    body = json.dumps({"bucketID": bid, "orgID": oid, "database": db,
                       "retention_policy": "autogen", "default": True}).encode()
    _req(f"{url}/api/v2/dbrps", token, body, "POST")
    print(f"DBRP {db}/autogen -> bucket {bucket} created")


def write(url, token, org, bucket, lines, batch=5000, pause_s=0.0):
    q = urllib.parse.urlencode({"org": org, "bucket": bucket, "precision": "s"})
    n = 0
    buf = []
    for ln in lines:
        buf.append(ln)
        if len(buf) >= batch:
            _req(f"{url}/api/v2/write?{q}", token, "\n".join(buf).encode(), "POST", "text/plain; charset=utf-8")
            n += len(buf)
            buf.clear()
            if pause_s:
                time.sleep(pause_s)
    if buf:
        _req(f"{url}/api/v2/write?{q}", token, "\n".join(buf).encode(), "POST", "text/plain; charset=utf-8")
        n += len(buf)
    return n


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default=os.environ.get("INFLUX_URL", "http://localhost:18086"))
    p.add_argument("--org", default=os.environ.get("INFLUX_ORG", "kittysense"))
    p.add_argument("--bucket", default=os.environ.get("INFLUX_BUCKET", "kittysense"))
    p.add_argument("--token", default=os.environ.get("INFLUX_TOKEN"))
    p.add_argument("--days", type=float, default=7)
    p.add_argument("--interval", type=int, default=10, help="reading interval seconds (contract: 1 or 10)")
    p.add_argument("--ensure-dbrp", action="store_true", help="create v1 DBRP mapping db=<bucket> rp=autogen")
    p.add_argument("--pause", type=float, default=0.0,
                   help="sleep between 5000-line batches (Cloud free tier: ~60 s keeps under 5 MB/5 min)")
    p.add_argument("--dry-run", action="store_true", help="print line protocol to stdout")
    a = p.parse_args(argv)
    lines = generate(a.days, a.interval)
    if a.dry_run:
        for ln in lines:
            print(ln)
        return 0
    if not a.token:
        p.error("--token or INFLUX_TOKEN required")
    url = a.url.rstrip("/")
    try:
        if a.ensure_dbrp:
            ensure_dbrp(url, a.token, a.org, a.bucket, a.bucket)
        n = write(url, a.token, a.org, a.bucket, lines, pause_s=a.pause)
    except urllib.error.HTTPError as e:
        sys.exit(f"HTTP {e.code}: {e.read().decode(errors='replace')}")
    print(f"wrote {n} points to {a.bucket}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
