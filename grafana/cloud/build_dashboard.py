"""Build the kittysense dashboard for Grafana Cloud metrics (PromQL).

HA's InfluxDB integration writes to Grafana Cloud's Influx line-protocol endpoint;
series are found by the `entity_id` label. Occupancy is written only on change,
so queries carry the last value forward with last_over_time(...[1d]).
Usage: python build_dashboard.py > kittysense_cloud.json
"""
import json

DS = {"type": "prometheus", "uid": "grafanacloud-prom"}
B = "${bed:pipe}"
TEMP = f'{{entity_id=~"kittysense_({B})_temperature", __name__="__C"}}'
OCC = f'last_over_time({{__name__=~"binary_sensor_kittysense_({B})_occupied"}}[1d])'
SEQ = f'{{__name__=~"sensor_kittysense_({B})_seq"}}'
pid = 0


def panel(title, kind, exprs, x, y, w, h, legend="{{entity_id}}", **extra):
    global pid
    pid += 1
    p = {"id": pid, "type": kind, "title": title, "datasource": DS,
         "gridPos": {"x": x, "y": y, "w": w, "h": h},
         "targets": [{"refId": chr(65 + i), "datasource": DS,
                      "expr": f'label_replace({e}, "bed", "$1", "entity_id", "kittysense_(bed1|bed2|any_bed)_.*")',
                      "legendFormat": "{{bed}}", **({"instant": True} if kind in ("stat",) else {})}
                     for i, e in enumerate(exprs)],
         "fieldConfig": {"defaults": {}, "overrides": []}, "options": {}}
    for k, v in extra.items():
        p[k] = v
    if kind == "stat":
        p["options"] = {"text": {"titleSize": 14, "valueSize": 34}, "colorMode": "value",
                        "graphMode": "none", "reduceOptions": {"calcs": ["lastNotNull"]}}
    if kind == "state-timeline":
        p["options"] = {"showValue": "never", "legend": {"showLegend": False}, "mergeValues": True}
    return p


occ_map = [{"type": "range", "options": {"from": -0.5, "to": 0.5, "result": {"text": "vacant", "color": "blue", "index": 0}}},
           {"type": "range", "options": {"from": 0.5, "to": 1.5, "result": {"text": "occupied", "color": "orange", "index": 1}}}]
panels = [
    panel("Temperature now", "stat", [TEMP], 0, 0, 6, 5,
          fieldConfig={"defaults": {"unit": "celsius", "decimals": 1}, "overrides": []}),
    panel("Occupancy now", "stat", [OCC], 6, 0, 6, 5,
          fieldConfig={"defaults": {"mappings": occ_map, "color": {"mode": "thresholds"},
                                    "thresholds": {"mode": "absolute", "steps": [
                                        {"color": "blue", "value": None}, {"color": "orange", "value": 1}]}},
                       "overrides": []}),
    panel("Hours in bed (last 24 h)", "stat",
          [f'sum_over_time({OCC}[24h:1m]) / 60'], 12, 0, 6, 5,
          fieldConfig={"defaults": {"unit": "h", "decimals": 1}, "overrides": []}),
    panel("Sensor online", "stat",
          [f'last_over_time({{__name__=~"binary_sensor_kittysense_({B})_online"}}[1d])'], 18, 0, 6, 5,
          fieldConfig={"defaults": {"mappings": [{"type": "value", "options": {
              "0": {"text": "offline", "color": "red", "index": 0}, "1": {"text": "online", "color": "green", "index": 1}}}],
              "color": {"mode": "thresholds"}, "thresholds": {"mode": "absolute", "steps": [
                  {"color": "red", "value": None}, {"color": "green", "value": 1}]}}, "overrides": []}),
    panel("Bed temperature", "timeseries", [TEMP], 0, 5, 24, 9,
          fieldConfig={"defaults": {"unit": "celsius", "custom": {
              "thresholdsStyle": {"mode": "dashed"}},
              "thresholds": {"mode": "absolute", "steps": [
                  {"color": "transparent", "value": None},
                  {"color": "blue", "value": 25.5}, {"color": "red", "value": 27.0}]}},
              "overrides": []}),
    panel("Occupancy timeline (all beds)", "state-timeline",
          ['last_over_time({__name__=~"binary_sensor_kittysense_(bed1|bed2|any_bed)_occupied"}[1d])'],
          0, 14, 24, 6, fieldConfig={"defaults": {"mappings": occ_map, "color": {"mode": "thresholds"},
                                                  "thresholds": {"mode": "absolute", "steps": [
                                                      {"color": "blue", "value": None},
                                                      {"color": "orange", "value": 1}]}},
                                     "overrides": []}),
    panel("Readings per 5 min", "timeseries", [f'count_over_time({SEQ}[5m])'], 0, 20, 12, 7),
    panel("Visits (last 24 h)", "stat",
          [f'ceil(changes(({OCC})[24h:1m]) / 2)'], 12, 20, 12, 7,
          fieldConfig={"defaults": {"decimals": 0}, "overrides": []}),
]
dash = {
    "uid": "kittysense-cloud", "title": "kittysense", "tags": ["kittysense"],
    "timezone": "browser", "refresh": "10s", "schemaVersion": 39,
    "time": {"from": "now-3h", "to": "now"},
    "templating": {"list": [{
        "name": "bed", "label": "Bed", "type": "custom", "query": "bed1,bed2",
        "multi": True, "includeAll": True,
        "current": {"text": ["All"], "value": ["$__all"]},
        "options": [{"text": "All", "value": "$__all", "selected": True},
                    {"text": "bed1", "value": "bed1", "selected": False},
                    {"text": "bed2", "value": "bed2", "selected": False}]}]},
    "panels": panels,
}
print(json.dumps({"dashboard": dash, "overwrite": True}, indent=1))
