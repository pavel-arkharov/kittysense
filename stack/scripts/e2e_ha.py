#!/usr/bin/env python3
"""Small HA REST helper for stack/scripts/e2e.sh (stdlib only).

    e2e_ha.py onboard URL                      -> prints access token (creates the owner user)
    e2e_ha.py influx-flow URL TOKEN INFLUX_URL ORG BUCKET INFLUX_TOKEN
    e2e_ha.py call URL TOKEN domain.service JSON
    e2e_ha.py state URL TOKEN entity_id         -> prints state
    e2e_ha.py wait URL TOKEN entity_id VALUE [TIMEOUT]  -> exit 0 when reached
    e2e_ha.py history URL TOKEN entity_id SINCE_EPOCH -> prints distinct states in order
"""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone


def req(method, url, token=None, body=None, form=None, timeout=30):
    headers = {}
    data = None
    if token:
        headers["Authorization"] = "Bearer " + token
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    if form is not None:
        data = urllib.parse.urlencode(form).encode()
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    r = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        txt = resp.read().decode()
        return json.loads(txt) if txt else None


def onboard(base):
    client_id = base.rstrip("/") + "/"
    r = req("POST", base + "/api/onboarding/users",
            body={"client_id": client_id, "name": "e2e", "username": "e2e",
                  "password": "e2e-not-secret-pw", "language": "en"})
    tok = req("POST", base + "/auth/token",
              form={"grant_type": "authorization_code", "code": r["auth_code"], "client_id": client_id})
    return tok["access_token"]


def influx_flow(base, token, url, org, bucket, itoken):
    f = req("POST", base + "/api/config/config_entries/flow", token,
            {"handler": "influxdb", "show_advanced_options": False})
    if f.get("type") == "menu":
        f = req("POST", f"{base}/api/config/config_entries/flow/{f['flow_id']}", token,
                {"next_step_id": "configure_v2"})
    f = req("POST", f"{base}/api/config/config_entries/flow/{f['flow_id']}", token,
            {"url": url, "verify_ssl": False, "organization": org, "bucket": bucket, "token": itoken})
    if f.get("type") != "create_entry":
        raise SystemExit(f"influxdb config flow did not create an entry: {f}")
    return f["result"]["entry_id"] if isinstance(f.get("result"), dict) else f.get("result")


def state(base, token, eid):
    try:
        return req("GET", f"{base}/api/states/{eid}", token)["state"]
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def wait(base, token, eid, value, timeout=60.0):
    end = time.time() + timeout
    cur = None
    while time.time() < end:
        cur = state(base, token, eid)
        if cur is not None and (cur == value or _num_eq(cur, value)):
            return cur
        time.sleep(1)
    raise SystemExit(f"timeout: {eid} = {cur!r}, wanted {value!r}")


def _num_eq(a, b):
    try:
        return abs(float(a) - float(b)) < 1e-6
    except ValueError:
        return False


def history(base, token, eid, since):
    ts = datetime.fromtimestamp(float(since), timezone.utc).isoformat()
    r = req("GET", f"{base}/api/history/period/{urllib.parse.quote(ts)}?filter_entity_id={eid}"
            "&minimal_response&no_attributes", token)
    out = []
    for s in (r[0] if r else []):
        if not out or out[-1] != s["state"]:
            out.append(s["state"])
    return out


def main(a):
    cmd, base = a[0], a[1].rstrip("/")
    if cmd == "onboard":
        print(onboard(base))
    elif cmd == "influx-flow":
        print(influx_flow(base, *a[2:7]))
    elif cmd == "call":
        domain, service = a[3].split(".", 1)
        req("POST", f"{base}/api/services/{domain}/{service}", a[2], json.loads(a[4]))
    elif cmd == "state":
        print(state(base, a[2], a[3]))
    elif cmd == "wait":
        wait(base, a[2], a[3], a[4], float(a[5]) if len(a) > 5 else 60.0)
    elif cmd == "history":
        print(" ".join(history(base, a[2], a[3], a[4])))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
