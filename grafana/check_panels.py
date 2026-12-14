#!/usr/bin/env python3
"""Run every dashboard panel query through Grafana's /api/ds/query and assert data comes back.

/api/ds/query does not expand dashboard template variables (the browser does that), so this
script expands `$bed` / `${bed}` / `${bed:regex}` / `${bed:pipe}` the way Grafana does and runs
every query once per selection: All (bed1+bed2), bed1, bed2. For a panel that groups by
"entity_id" it also checks that every selected bed came back as its own series.
"""
import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.request

VAR_RE = re.compile(r"\$\{(\w+)(?::(\w+))?\}|\$(\w+)")


def interpolate(query, variables):
    """Expand dashboard variables like Grafana's template service (formats: regex, pipe, default)."""
    def sub(m):
        name, fmt = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), None)
        if name not in variables:
            return m.group(0)  # $timeFilter, $__interval, ... are expanded by the Grafana backend
        vals = variables[name]
        if fmt == "pipe":
            return "|".join(vals)
        # regex (and InfluxQL default for multi-value): escaped, (a|b) when more than one
        esc = [re.sub(r"[\\^$*+?.()|{}\[\]/]", r"\\\g<0>", v) for v in vals]
        return esc[0] if len(esc) == 1 else "(" + "|".join(esc) + ")"
    return VAR_RE.sub(sub, query)


def selections(dash):
    """{label: {var: [values]}} -- All plus each single value of every custom variable."""
    out = {}
    for v in dash.get("templating", {}).get("list", []):
        vals = [x.strip() for x in v["query"].split(",")]
        out[f"{v['name']}=All"] = {v["name"]: vals}
        for x in vals:
            out[f"{v['name']}={x}"] = {v["name"]: [x]}
    return out or {"(no variables)": {}}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--grafana", default="http://localhost:13000")
    p.add_argument("--user", default="admin:admin")
    a = p.parse_args()
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboards", "kittysense.json"), encoding="utf-8") as f:
        dash = json.load(f)
    auth = "Basic " + base64.b64encode(a.user.encode()).decode()
    fail = 0
    for label, variables in selections(dash).items():
        print(f"--- {label}")
        for panel in dash["panels"]:
            for t in panel["targets"]:
                query = interpolate(t["query"], variables)
                q = dict(t, query=query, intervalMs=60000, maxDataPoints=1000)
                body = json.dumps({"queries": [q], "from": "now-7d", "to": "now"}).encode()
                r = urllib.request.Request(f"{a.grafana}/api/ds/query", body,
                                           {"Content-Type": "application/json", "Authorization": auth})
                try:
                    res = json.load(urllib.request.urlopen(r, timeout=60))["results"][t["refId"]]
                except urllib.error.HTTPError as e:
                    res = {"error": e.read().decode()[:300]}
                frames = res.get("frames", [])
                rows = sum(len(f["data"]["values"][0]) if f.get("data", {}).get("values") else 0 for f in frames)
                names = json.dumps([f.get("schema", {}) for f in frames])
                missing = []
                if '"entity_id"' in t["query"] and "GROUP BY" in t["query"] and "$" in t["query"].split("FROM", 1)[1]:
                    missing = [b for b in variables.get("bed", []) if f"kittysense_{b}_" not in names]
                ok = "error" not in res and rows > 0 and not missing and "$bed" not in query and "${bed" not in query
                fail += not ok
                extra = f" missing series for {missing}" if missing else ""
                print(f"{'OK  ' if ok else 'FAIL'} {panel['title']} [{t['refId']}] series={len(frames)} rows={rows}{extra} {res.get('error', '')}")
    sys.exit(1 if fail else 0)


if __name__ == "__main__":
    main()
