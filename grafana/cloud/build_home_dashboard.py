"""Generate Akira's bed diary for Grafana Cloud (Prometheus)."""
import json
from pathlib import Path
from urllib.parse import quote
from xml.etree import ElementTree as ET

DIARY_BED = 2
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


def last_visit(bed):
    """Find the last departure and the occupied report just before it.

    Apply timestamp to the raw metric first to retain the HA timestamps.
    Pin the departure to the range end during the search for the arrival.
    """
    metric = occupancy(bed)
    departure = (f"((timestamp({metric} @ end()) and ({metric} @ end() == 0)) or "
                 f"max_over_time((timestamp({metric}) and ({metric} == 0))[1d:15s] @ end()))")
    arrival = (f"max_over_time(((timestamp({metric}) and ({metric} == 1)) "
               f"< {departure})[1d:15s])")
    return f"round(max({departure} - ({arrival} > (time() - 86400))), 60) or vector(-1)"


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


def artwork(occupied):
    """Reuse the original SVG layers for an empty bed, a visit or missing data."""
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    scene = ET.parse(Path(__file__).with_name("nap.svg")).getroot()
    if occupied != 1:
        scene.remove(scene.find("./*[@id='tabby']"))
    if occupied == 2:
        scene.remove(scene.find("./*[@id='cushion']"))
    return "data:image/svg+xml," + quote(ET.tostring(scene, encoding="unicode"), safe=":/")


def welcome():
    bed = DIARY_BED
    demo = bed == 2
    headline = f"Akira is in bed {bed}" if demo else f"Akira may be in bed {bed}"
    vacant = f"Bed {bed} is empty" if demo else f"Bed {bed} appears empty"
    labels = mapping([vacant, headline, f"Waiting for bed {bed} readings"])
    for code, option in labels["mappings"][0]["options"].items():
        option["icon"] = artwork(int(code))
    picture = element("Bed scene", (63, 0, 37, 100), fixed="")
    picture.update(type="rectangle", config={})
    picture["background"] = {"image": {"mode": "field", "field": "Headline"}, "size": "fill"}
    items = [
        picture,
        element("Brand", (4, 6, 61, 22), 16, "#FFCC80", align="left",
                fixed="K I T T Y S E N S E     /     Akira’s bed diary     /     DEMO"),
        element("Headline", (4, 26, 61, 44), 38, CREAM, align="left"),
        element("Demo", (4, 72, 61, 21), 16, "#D6D1F1", align="left",
                fixed=("Bed 2 simulates Akira’s visits. Bed 1 is a separate Pico W test with synthetic readings."
                       if demo else "Bed 1 estimates visits from its BMP280 temperature. Bed 2 runs a separate simulation.")),
    ]
    return panel(1, "canvas", "", (0, 0, 24, 4), {"Headline": status(bed)}, canvas(items, INK), labels)


def diary():
    bed = DIARY_BED
    report = f"max({latest(occupancy(bed))} and on() {state(bed)})"
    queries = {
        "Status": status(bed),
        "Age": f"round(time() - {report}, 60) or vector(-1)",
        "Last visit": last_visit(bed),
        "Visits started": arrivals(bed),
        "Time in bed": total(bed),
        "Of tracked time": f"100 * max(avg_over_time({state(bed)}[{WINDOW}:10s])) or vector(-1)",
    }
    items = []
    for index, name in enumerate(["Age", "Last visit", "Visits started", "Time in bed", "Of tracked time"]):
        left = 20 * index
        if name == "Age":
            items.append(element("Status", (left, 10, 20, 30), 16))
        else:
            items.append(element(name + " label", (left, 10, 20, 30), 16, fixed=name))
        items.append(element(name, (left, 40, 20, 48), 29, "#CB5D2A" if name == "Age" else "text"))
    duration = {**UNKNOWN, "unit": "dtdurationcompacts", "decimals": 1}
    card = panel(2, "canvas", "", (0, 4, 15, 3), queries, canvas(items), {"decimals": 0}, {
        "Status": mapping(["Empty for", "Current visit", "Unknown"]),
        "Age": {"unit": "dtdurationcompacts", "decimals": 1, "mappings": [{"type": "value", "options": {
            "-1": {"text": "—"}, "0": {"text": "< 1 min"},
        }}]},
        "Last visit": duration,
        "Time in bed": duration,
        "Of tracked time": {**UNKNOWN, "unit": "percent"},
        "Visits started": UNKNOWN,
    })
    card["description"] = (f"Bed {bed} only. Current state and last completed visit in the past 24 hours. "
                           "Totals cover the selected period (today by default). Time in bed and its share "
                           "of tracked time use 10-second samples, excluding unknown intervals.")
    return card


def timeline():
    colors = {"1": {"text": "In bed", "color": VISIT, "index": 0},
              "0": {"text": "Empty", "color": "#C7CAD9", "index": 1},
              "-1": {"text": "Unknown", "color": "#747990", "index": 2}}
    title = "When did Akira use bed 2?" if DIARY_BED == 2 else "When did bed 1 detect a visit?"
    return panel(4, "state-timeline", title, (0, 7, 15, 4),
                 {f"bed {DIARY_BED}": f"max({state(DIARY_BED)}) or vector(-1)"},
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
    """Pair each arrival with the following report in reverse time order.

    The synthetic end row is -2 while occupied, -1 otherwise. For an
    arrival, twice the two-row mean state is 1 + the following value.
    This gives +1 for a departure, -1 for an open visit and 0 if stale.
    The sign encodes the departure label. Its square masks unknown lengths.
    """
    bed = DIARY_BED
    table = panel(3, "table", f"Recent visits  ·  bed {bed}  ·  past 24 h", (15, 4, 9, 7),
                  {"State": f"{occupancy(bed)}[1d]", "At end": f"-1 - ({status(bed)} == bool 1)"},
                  {"showHeader": True, "cellHeight": "sm"},
                  {"custom": {"align": "left", "cellOptions": {"type": "auto"}}}, {
                      "Time": {"unit": "time:DD MMM HH:mm", "displayName": "Arrived", "custom.width": 150},
                      "Left": {"unit": "time:HH:mm", "mappings": [
                          {"type": "value", "options": {"0": {"text": "No exit logged"}}},
                          {"type": "range", "options": {
                              "from": -1e15, "to": -1, "result": {"text": "In bed now"},
                          }},
                      ]},
                      "Duration": {"unit": "suffix: min", "decimals": 0, "custom.width": 110,
                                   "mappings": [{"type": "value", "options": {"0": {"text": "—"}}},
                                                {"type": "range", "options": {
                                                    "from": 0, "to": 0.5, "result": {"text": "< 1 min"},
                                                }}]},
                  })
    table["transformations"] = [
        {"id": "seriesToRows", "options": {}},
        {"id": "sortBy", "options": {"sort": [{"field": "Time", "desc": True}]}},
        running_pair("Time"), running_pair("Value"),
        {"id": "filterByValue", "options": {"type": "include", "match": "all", "filters": [
            {"fieldName": "Value", "config": {"id": "equal", "options": {"value": 1}}},
            {"fieldName": "Mean Value", "config": {"id": "notEqual", "options": {"value": 1}}},
        ]}},
        calculate("Factor", "Mean Value", "*", 2),
        calculate("Sum", "Mean Time", "*", 2),
        calculate("End", "Sum", "-", "Time"),
        calculate("Left", "End", "*", "Factor"),
        calculate("Interval", "End", "-", "Time"),
        calculate("Known", "Factor", "*", "Factor"),
        calculate("Elapsed", "Interval", "*", "Known"),
        calculate("Duration", "Elapsed", "/", 60_000),
        {"id": "filterFieldsByName", "options": {"include": {"names": ["Time", "Left", "Duration"]}}},
        {"id": "limit", "options": {"limitField": 5}},
    ]
    table["description"] = ("Latest five visits starting in the 24 hours up to the selected end. "
                            "Times are HA detections. In bed now means occupied at the end of the range. "
                            "A lost signal without a departure leaves the duration unknown.")
    return table


def temperature(bed):
    return (f'last_over_time(__C{{entity_id="kittysense_bed{bed}_temperature"}}[90s]) '
            f'and on() {connected(bed)}')


def decision():
    readings = temperature(DIARY_BED)
    entry = "Enter ≥ 27 °C for 30 s"
    exit_label = "Leave ≤ 25.5 °C for 2 min"

    def line(color, width, dashed=False):
        result = {"color": {"mode": "fixed", "fixedColor": color}, "custom.lineWidth": width}
        if dashed:
            result["custom.lineStyle"] = {"fill": "dash", "dash": [5, 5]}
        return result

    chart = panel(5, "timeseries", f"How bed {DIARY_BED} detects visits  ·  default thresholds", (0, 11, 15, 7),
                  {"Temperature": readings, "In bed": f"({readings}) and on() ({state(DIARY_BED)} == 1)",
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


def hardware():
    sensor = "synthetic sensor" if DIARY_BED == 2 else "BMP280"
    queries = {
        "Temperature": f"max({temperature(1)}) or vector(-100)",
        "Home Assistant": status(1),
        "Expected LED": status(1),
    }
    items = []
    for index, name in enumerate(queries):
        left = index * 33 + 1
        items.append(element(name + " label", (left, 2, 32, 24), 15, fixed=name))
        items.append(element(name, (left, 29, 32, 39), 22))
        if index < 2:
            items.append(element(name + " arrow", (left + 30, 29, 5, 39), 21, PICO, fixed="→"))
    items.append(element("LED note", (1, 73, 98, 22), 14,
                         fixed="LED inferred from occupancy. Actual state unverified."))
    return panel(7, "canvas", f"Hardware demo · bed 1 (Pico W, {sensor})", (15, 11, 9, 4),
                 queries, canvas(items), overrides={
                     "Temperature": {"unit": "celsius", "decimals": 1,
                                     "mappings": [{"type": "value", "options": {"-100": {"text": "—"}}}]},
                     "Home Assistant": mapping(["Empty", "Occupied", "Unknown"]),
                     "Expected LED": mapping(["OFF", "ON", "Unknown"]),
                 })


def health():
    def signal(bed):
        return f"(max({connected(bed)}) or vector(0))"

    queries = {"Health": f"{signal(1)} + 2 * {signal(2)}"}
    overrides = {"Health": mapping(["Both beds silent", "Bed 2 silent", "Bed 1 silent", "Both beds reporting"])}
    items = [element("Health", (1, 1, 98, 24), 19)]
    for label, left, width in [("Source", 2, 40), ("Last signal", 42, 28), ("Reads / 5 min", 70, 28)]:
        items.append(element(label, (left, 26, width, 16), 13, fixed=label))
    for bed, source, accent in [(1, "bed 1 · Pico W", PICO), (2, "bed 2 · simulator", VISIT)]:
        top = 44 + (bed - 1) * 26
        name = f"bed {bed}"
        queries[name] = f"1000 * max({latest(seq(bed))}) or vector(-1)"
        queries[name + " count"] = f"max(count_over_time({seq(bed)}[5m])) or vector(0)"
        overrides[name] = {**UNKNOWN, "unit": "time:HH:mm:ss"}
        items += [
            element(name + " label", (3, top, 38, 21), 15, "#14182E", fixed=source, fill=accent),
            element(name, (42, top, 28, 21), 15),
            element(name + " count", (70, top, 28, 21), 15),
        ]
    check = panel(6, "canvas", "", (15, 15, 9, 3), queries, canvas(items),
                  {"decimals": 0}, overrides)
    check["description"] = ("Each bed usually sends 30 readings in five minutes. A bed is silent after "
                            "90 seconds without a reading or an explicit offline message.")
    return check


def build():
    if DIARY_BED not in (1, 2):
        raise ValueError("DIARY_BED must be 1 or 2")
    return {
        "dashboard": {
            "uid": "kittysense-home", "title": "Kittysense - Akira's bed diary",
            "tags": ["kittysense"], "timezone": "Europe/Helsinki", "schemaVersion": 39,
            "time": {"from": "now/d", "to": "now"}, "refresh": "30s",
            "panels": [welcome(), diary(), activity(), timeline(), decision(), hardware(), health()],
        },
        "overwrite": False,
    }


if __name__ == "__main__":
    print(json.dumps(build(), indent=2, ensure_ascii=False))
