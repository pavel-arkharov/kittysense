"""Generate Akira's simulated bed diary for Grafana Cloud (Prometheus)."""
import json
from pathlib import Path
from urllib.parse import quote

DS = {"type": "prometheus", "uid": "grafanacloud-prom"}
PICO = "#11A58F"
VISIT = "#E87946"
INK = "#272443"
CREAM = "#FFF5DA"
WINDOW = "${__range_s}s"
UNKNOWN = {"mappings": [{"type": "value", "options": {"-1": {"text": "—"}}}]}


def occupancy(bed):
    return f"binary_sensor_kittysense_bed{bed}_occupied"


def seq(bed):
    return f"sensor_kittysense_bed{bed}_seq"


def connected(bed):
    online = f"binary_sensor_kittysense_bed{bed}_online"
    return (f"(present_over_time({seq(bed)}[90s]) unless on() "
            f"(last_over_time({online}[1d]) == 0))")


def state(bed):
    return f"(last_over_time({occupancy(bed)}[1d]) and on() {connected(bed)})"


def status(bed):
    """0 = empty, 1 = occupied, 2 = unknown; never treat silence as vacancy."""
    return f"(max({state(bed)}) or vector(2))"


def latest(metric):
    """Cover both a just-received change and changes outside the instant lookback."""
    return f"(timestamp({metric}) or max_over_time(timestamp({metric})[1d:2m]))"


def arrivals(bed):
    """Count actual edges, including the first when a prior state is known."""
    metric = occupancy(bed)
    events = f"{metric}[{WINDOW}]"
    first = f"first_over_time({events})"
    previous = f"last_over_time({metric}[1d] offset {WINDOW})"
    boundary = f"abs({first} - {previous})"
    count = f"(changes({events}) + ({boundary} or 0 * {first}))"
    last = f"last_over_time({events})"
    return (f"max(floor(({count} + {last}) / 2)) "
            f"or (0 * max({state(bed)})) or vector(-1)")


def total(bed):
    samples = f"sum_over_time({state(bed)}[{WINDOW}:10s])"
    return f"round(max({samples}) * 10, 60) or vector(-1)"


def mapping(values):
    return {"mappings": [{"type": "value", "options": {
        str(index): {"text": label, "index": index} for index, label in enumerate(values)
    }}]}


def panel(number, kind, title, grid, queries, options, defaults=None, overrides=None, instant=True):
    left, top, width, height = grid
    return {
        "id": number, "type": kind, "title": title, "datasource": DS,
        "gridPos": {"x": left, "y": top, "w": width, "h": height},
        "targets": [
            {"refId": chr(65 + index), "datasource": DS, "expr": expr,
             "instant": instant, "range": not instant, "legendFormat": name}
            for index, (name, expr) in enumerate(queries.items())
        ],
        "fieldConfig": {"defaults": defaults or {}, "overrides": [
            {"matcher": {"id": "byName", "options": name},
             "properties": [{"id": key, "value": value} for key, value in properties.items()]}
            for name, properties in (overrides or {}).items()
        ]},
        "options": options,
    }


def element(name, box, size=16, color="text", *, fixed=None, align="center", fill=None):
    left, top, width, height = box
    source = {"mode": "field", "field": name} if fixed is None else {"mode": "fixed", "fixed": fixed}
    item = {
        "name": name, "type": "metric-value" if fixed is None else "text",
        "placement": {"left": left, "right": 100 - left - width, "top": top, "bottom": 100 - top - height},
        "constraint": {"horizontal": "scale", "vertical": "scale"},
        "config": {"align": align, "valign": "middle", "color": {"fixed": color}, "size": size, "text": source},
    }
    if fill:
        item["background"] = {"color": {"fixed": fill}}
        item["border"] = {"radius": 14}
    return item


def canvas(items, color="transparent"):
    return {"inlineEditing": False, "panZoom": False, "showAdvancedTypes": False,
            "root": {"name": "Diary", "type": "frame", "background": {"color": {"fixed": color}},
                     "elements": items}}


def welcome():
    picture = element("Sleeping tabby", (63, 0, 37, 100), fixed="")
    picture.update(type="rectangle", config={})
    svg = Path(__file__).with_name("nap.svg").read_text()
    picture["background"] = {"image": {"fixed": "data:image/svg+xml," + quote(svg, safe=":/")}, "size": "fill"}
    items = [
        picture,
        element("Brand", (4, 6, 61, 22), 16, "#FFCC80", align="left",
                fixed="K I T T Y S E N S E     /     Akira’s bed diary     /     DEMO"),
        element("Headline", (4, 26, 61, 44), 38, CREAM, align="left"),
        element("Demo", (4, 72, 61, 21), 16, "#D6D1F1", align="left",
                fixed="Bed 2 simulates Akira’s visits. Bed 1 is a separate Pico W test with synthetic readings."),
    ]
    return panel(1, "canvas", "", (0, 0, 24, 4), {"Headline": status(2)}, canvas(items, INK),
                 mapping(["Bed 2 is empty", "Akira is in bed 2", "Waiting for bed 2 readings"]))


def diary():
    report = f"max({latest(occupancy(2))} and on() {state(2)})"
    queries = {
        "Status": status(2),
        "Age": f"floor((time() - {report}) / 60) * 60 or vector(-1)",
        "Since": f"1000 * {report} or vector(-1)",
        "Time in bed": total(2),
        "Visits started": arrivals(2),
    }
    items = []
    for index, name in enumerate(["Age", "Since", "Time in bed", "Visits started"]):
        left = 25 * index
        if name == "Age":
            items.append(element("Status", (left, 11, 25, 30), 17))
        else:
            label = "Total in bed" if name == "Time in bed" else name
            items.append(element(name + " label", (left, 11, 25, 30), 17, fixed=label))
        items.append(element(name, (left, 40, 25, 47), 32, "#CB5D2A" if name == "Age" else "text"))
    card = panel(2, "canvas", "", (0, 4, 15, 4), queries, canvas(items), {"decimals": 0}, {
        "Status": mapping(["Empty for", "Current visit", "Unknown"]),
        "Age": {"unit": "dtdurationcompacts", "decimals": 1, "mappings": [{"type": "value", "options": {
            "-1": {"text": "—"}, "0": {"text": "< 1 min"},
        }}]},
        "Since": {**UNKNOWN, "unit": "time:HH:mm"},
        "Time in bed": {**UNKNOWN, "unit": "dtdurationcompacts", "decimals": 1},
        "Visits started": UNKNOWN,
    })
    card["description"] = ("Bed 2 only. The first two values describe the state at the end of the range. "
                           "The totals cover the selected period (today by default). "
                           "Time in bed is estimated at 10-second intervals, rounded to minutes.")
    return card


def timeline():
    colors = {"1": {"text": "In bed", "color": VISIT, "index": 0},
              "0": {"text": "Empty", "color": "#C7CAD9", "index": 1},
              "-1": {"text": "Unknown", "color": "#747990", "index": 2}}
    return panel(4, "state-timeline", "When did Akira use bed 2?", (0, 8, 15, 4),
                 {"bed 2": f"max({state(2)}) or vector(-1)"},
                 {"mergeValues": True, "rowHeight": 0.72, "showValue": "never",
                  "tooltip": {"mode": "single"}, "legend": {"showLegend": True, "placement": "bottom", "displayMode": "list"}},
                 {"mappings": [{"type": "value", "options": colors}], "color": {"mode": "palette-classic"},
                  "custom": {"lineWidth": 0, "fillOpacity": 95, "spanNulls": False}},
                 instant=False)


def running_pair(field):
    return {"id": "calculateField", "options": {
        "mode": "windowFunctions", "alias": "Mean " + field, "timeSeries": False,
        "window": {"field": field, "reducer": "mean", "windowAlignment": "trailing",
                   "windowSizeMode": "fixed", "windowSize": 2},
    }}


def calculate(alias, left, operator, right):
    def operand(value):
        if isinstance(value, str):
            return {"matcher": {"id": "byName", "options": value}}
        return {"fixed": str(value)}

    return {"id": "calculateField", "options": {
        "mode": "binary", "alias": alias, "timeSeries": False,
        "binary": {"left": operand(left), "operator": operator, "right": operand(right)},
    }}


def activity():
    """Turn adjacent HA reports into events, newest first.

    Time minus its two-row mean gives half the interval. Mean state minus
    current is +0.5 for departures, -0.5 for arrivals and zero for the first
    or repeated state. Divide their product by 60,000 / 4 to get minutes;
    only departures have a positive visit length.
    """
    actions = {"0": {"text": "Bed 2 empty"}, "0.5": {"text": "Left bed 2"},
               "1.5": {"text": "Got into bed 2"}, "2": {"text": "In bed 2"}}
    table = panel(3, "table", "Recent activity  ·  bed 2", (15, 4, 9, 8),
                  {"State": f"{occupancy(2)}[{WINDOW}]"},
                  {"showHeader": True, "cellHeight": "md"},
                  {"custom": {"align": "left", "cellOptions": {"type": "auto"}}}, {
                      "Time": {"unit": "time:HH:mm", "custom.width": 95},
                      "Activity": {"mappings": [{"type": "value", "options": actions}]},
                      "Visit length": {"unit": "suffix: min", "decimals": 0, "custom.width": 130,
                                       "mappings": [{"type": "range", "options": {
                                           "from": -1e9, "to": 0, "result": {"text": "—"},
                                       }}]},
                  })
    table["transformations"] = [
        running_pair("Time"), running_pair("State"),
        calculate("Activity", "Mean State", "+", "State"),
        calculate("Half interval", "Time", "-", "Mean Time"),
        calculate("Exit factor", "Mean State", "-", "State"),
        calculate("Signed interval", "Half interval", "*", "Exit factor"),
        calculate("Visit length", "Signed interval", "/", 60_000 // 4),
        {"id": "filterFieldsByName", "options": {"include": {"names": ["Time", "Activity", "Visit length"]}}},
        {"id": "sortBy", "options": {"sort": [{"field": "Time", "desc": True}]}},
        {"id": "limit", "options": {"limitField": 5}},
    ]
    table["description"] = ("The latest five reports in the selected range. Times are HA detections, "
                            "not actual cat movements. Only paired arrivals and departures have a duration.")
    return table


def temperature(bed):
    return (f'last_over_time(__C{{entity_id="kittysense_bed{bed}_temperature"}}[90s]) '
            f'and on() {connected(bed)}')


def decision():
    readings = temperature(2)
    entry = "Enter ≥ 27 °C for 30 s"
    exit_label = "Leave ≤ 25.5 °C for 2 min"

    def line(color, width, dashed=False):
        result = {"color": {"mode": "fixed", "fixedColor": color}, "custom.lineWidth": width}
        if dashed:
            result["custom.lineStyle"] = {"fill": "dash", "dash": [5, 5]}
        return result

    chart = panel(5, "timeseries", "How bed 2 detects visits  ·  default thresholds", (0, 12, 15, 6),
                  {"Temperature": readings, "In bed": f"({readings}) and on() ({state(2)} == 1)",
                   entry: "vector(27)", exit_label: "vector(25.5)"},
                  {"tooltip": {"mode": "multi"}, "legend": {"showLegend": True, "placement": "bottom",
                                                           "displayMode": "list"}},
                  {"unit": "celsius", "decimals": 1, "custom": {
                      "drawStyle": "line", "showPoints": "never", "fillOpacity": 0,
                      "spanNulls": False, "axisSoftMin": 21, "axisSoftMax": 31,
                  }},
                  {"Temperature": line("#8E91B7", 2), "In bed": line(VISIT, 4),
                   entry: line("#D66587", 2, True), exit_label: line("#399ECB", 2, True)}, instant=False)
    chart["timeFrom"] = "now-90m"
    chart["description"] = ("Orange shows when HA reported the bed occupied. Dashed lines show the default "
                            "thresholds. The temperature must stay past a threshold for the indicated time.")
    return chart


def health():
    def signal(bed):
        return f"(max({connected(bed)}) or vector(0))"

    queries = {"Health": f"{signal(1)} + 2 * {signal(2)}"}
    overrides = {"Health": mapping(["Both beds silent", "Bed 2 silent", "Bed 1 silent", "Both beds reporting"])}
    items = [element("Health", (1, 0, 98, 25), 23)]
    for label, left, width in [("Source", 2, 40), ("Last signal", 42, 28), ("Reads / 5 min", 70, 28)]:
        items.append(element(label, (left, 27, width, 16), 15, fixed=label))
    for bed, source, accent in [(1, "bed 1 · Pico W", PICO), (2, "bed 2 · visits", VISIT)]:
        top = 45 + (bed - 1) * 26
        name = f"bed {bed}"
        queries[name] = f"1000 * max({latest(seq(bed))}) or vector(-1)"
        queries[name + " count"] = f"max(count_over_time({seq(bed)}[5m])) or vector(0)"
        overrides[name] = {**UNKNOWN, "unit": "time:HH:mm:ss"}
        items += [
            element(name + " label", (3, top, 38, 21), 16, "#14182E", fixed=source, fill=accent),
            element(name, (42, top, 28, 21), 17),
            element(name + " count", (70, top, 28, 21), 17),
        ]
    check = panel(6, "canvas", "Signal check", (15, 12, 9, 6), queries, canvas(items),
                  {"decimals": 0}, overrides)
    check["description"] = ("Each bed usually sends 30 readings in five minutes. A bed is silent after "
                            "90 seconds without a reading or an explicit offline message.")
    return check


def build():
    return {
        "dashboard": {
            "uid": "kittysense-home", "title": "Kittysense - Akira's bed diary",
            "tags": ["kittysense"], "timezone": "Europe/Helsinki", "schemaVersion": 39,
            "time": {"from": "now/d", "to": "now"}, "refresh": "30s",
            "panels": [welcome(), diary(), activity(), timeline(), decision(), health()],
        },
        "overwrite": False,
    }


if __name__ == "__main__":
    print(json.dumps(build(), indent=2, ensure_ascii=False))
