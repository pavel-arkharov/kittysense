#!/usr/bin/env python3
"""Run every dashboard panel query through Grafana's /api/ds/query and assert data comes back."""
import argparse
import base64
import json
import os
import sys
import urllib.request

p = argparse.ArgumentParser()
p.add_argument("--grafana", default="http://localhost:13000")
p.add_argument("--user", default="admin:admin")
a = p.parse_args()
dash = json.load(open(os.path.join(os.path.dirname(__file__), "dashboards", "kittysense.json"), encoding="utf-8"))
auth = "Basic " + base64.b64encode(a.user.encode()).decode()
fail = 0
for panel in dash["panels"]:
    for t in panel["targets"]:
        q = dict(t, intervalMs=60000, maxDataPoints=1000)
        body = json.dumps({"queries": [q], "from": "now-7d", "to": "now"}).encode()
        r = urllib.request.Request(f"{a.grafana}/api/ds/query", body, {"Content-Type": "application/json", "Authorization": auth})
        try:
            res = json.load(urllib.request.urlopen(r, timeout=60))["results"][t["refId"]]
        except urllib.error.HTTPError as e:
            res = {"error": e.read().decode()[:300]}
        rows = sum(len(f["data"]["values"][0]) if f.get("data", {}).get("values") else 0 for f in res.get("frames", []))
        ok = "error" not in res and rows > 0
        fail += not ok
        print(f"{'OK  ' if ok else 'FAIL'} {panel['title']} [{t['refId']}] rows={rows} {res.get('error', '')}")
sys.exit(1 if fail else 0)
