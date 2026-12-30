"""Generate Akira's two-bed diary for Grafana Cloud (Prometheus)."""
import json
from pathlib import Path
from urllib.parse import quote

DS = {"type": "prometheus", "uid": "grafanacloud-prom"}
BEDS = {1: "#11A58F", 2: "#E87946"}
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


def last_report(bed):
    """Cover both a just-received change and changes outside the instant lookback."""
    metric = occupancy(bed)
    latest = f"(timestamp({metric}) or max_over_time(timestamp({metric})[1d:1m]))"
    return f"max({latest} and on() {state(bed)})"


def last_exit(bed):
    return (f"({last_report(bed)} and on() ({state(bed)} == 0) "
            f"and on() (changes({occupancy(bed)}[1d]) > 0))")


def transitions(bed, arrival):
    """Count actual edges, including the first when a prior state is known."""
    metric = occupancy(bed)
    events = f"{metric}[{WINDOW}]"
    first = f"first_over_time({events})"
    previous = f"last_over_time({metric}[1d] offset {WINDOW})"
    boundary = f"abs({first} - {previous})"
    count = f"(changes({events}) + ({boundary} or 0 * {first}))"
    last = f"last_over_time({events})"
    adjustment = last if arrival else f"(1 - {last})"
    return (f"max(floor(({count} + {adjustment}) / 2)) "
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
    """Encode the pair as 3 × bed 1 + bed 2; 9 and 10 add last-exit detail."""
    headlines = [
        "Both beds are empty", "Akira is in bed 2", "Bed 1 empty · bed 2 unknown",
        "Akira is in bed 1", "Both beds are warm", "Bed 1 warm · bed 2 unknown",
        "Bed 2 empty · bed 1 unknown", "Bed 2 warm · bed 1 unknown", "Waiting for bed readings",
        "Both empty · last in bed 2", "Both empty · last in bed 1",
    ]
    picture = element("Sleeping tabby", (63, 0, 37, 100), fixed="")
    picture.update(type="rectangle", config={})
    svg = Path(__file__).with_name("nap.svg").read_text()
    picture["background"] = {"image": {"fixed": "data:image/svg+xml," + quote(svg, safe=":/")}, "size": "fill"}
    items = [
        picture,
        element("Brand", (4, 10, 61, 20), 16, "#FFCC80", fixed="K I T T Y S E N S E     /     Akira’s bed diary", align="left"),
        element("Headline", (4, 29, 61, 40), 40, CREAM, align="left"),
        element("Demo", (4, 71, 61, 19), 15, "#D6D1F1", align="left",
                fixed="Independent demos   ·   bed 1: Pico W with synthetic readings   ·   bed 2: simulated visits"),
    ]
    headline = (f"(9 + ({last_exit(1)} > bool {last_exit(2)})) "
                f"or (3 * {status(1)} + {status(2)})")
    return panel(1, "canvas", "", (0, 0, 24, 5), {"Headline": headline},
                 canvas(items, INK), mapping(headlines))


def bed_card(bed):
    accent = BEDS[bed]
    queries = {
        "Status": status(bed),
        "Age": f"floor((time() - {last_report(bed)}) / 60) * 60 or vector(-1)",
        "Since": f"1000 * {last_report(bed)} or vector(-1)",
        "Time in bed": total(bed),
        "Arrivals": transitions(bed, True), "Departures": transitions(bed, False),
    }
    items = [
        element("Bed", (5, 9, 22, 23), 21, "#14182E", fixed=f"bed {bed}", fill=accent),
        element("Status", (29, 9, 28, 23), 18, align="right"),
        element("Age", (58, 9, 18, 23), 18, align="left"),
        element("Since", (76, 9, 20, 23), 16, align="right"),
    ]
    for name, left, width in [("Time in bed", 1, 38), ("Arrivals", 39, 29), ("Departures", 68, 30)]:
        items.extend([
            element(name + " label", (left, 44, width, 16), 15, fixed=name),
            element(name, (left, 61, width, 30), 31),
        ])
    card = panel(1 + bed, "canvas", "", ((bed - 1) * 12, 5, 12, 5), queries, canvas(items),
                 {"decimals": 0}, {
                     "Status": mapping(["Empty for", "Occupied for", "Unknown"]),
                     "Age": {"unit": "dtdurationcompacts", "decimals": 1, "mappings": [{"type": "value", "options": {
                         "-1": {"text": "—"}, "0": {"text": "< 1 min"},
                     }}]},
                     "Since": {**UNKNOWN, "unit": "time:[since ]HH:mm"},
                     "Time in bed": {**UNKNOWN, "unit": "dtdurationcompacts", "decimals": 1},
                     "Arrivals": UNKNOWN, "Departures": UNKNOWN,
                 })
    card["description"] = ("State at the end of the range and time since its last report. "
                           "Totals cover the selected period (today by default). "
                           "Time in bed is estimated from readings every 10 seconds, rounded to minutes.")
    return card


def timeline():
    colors = {str(bed): {"text": f"bed {bed} in use", "color": accent, "index": bed - 1}
              for bed, accent in BEDS.items()}
    colors["0"] = {"text": "Empty", "color": "#C7CAD9", "index": 2}
    colors["-1"] = {"text": "Unknown", "color": "#747990", "index": 3}
    return panel(4, "state-timeline", "When were the beds in use?", (0, 10, 24, 5),
                 {f"bed {bed}": f"{bed} * max({state(bed)}) or vector(-1)" for bed in BEDS},
                 {"mergeValues": True, "rowHeight": 0.72, "showValue": "never",
                  "tooltip": {"mode": "single"}, "legend": {"showLegend": True, "placement": "bottom", "displayMode": "list"}},
                 {"mappings": [{"type": "value", "options": colors}], "color": {"mode": "palette-classic"},
                  "custom": {"lineWidth": 0, "fillOpacity": 95, "spanNulls": False}},
                 instant=False)


def temperatures():
    return panel(5, "timeseries", "Warmth in each bed", (0, 15, 16, 8),
                 {f"bed {bed}": (f'last_over_time(__C{{entity_id="kittysense_bed{bed}_temperature"}}[90s]) '
                                 f'and on() {connected(bed)}') for bed in BEDS},
                 {"tooltip": {"mode": "multi"}, "legend": {"showLegend": True, "placement": "bottom",
                                                        "displayMode": "list", "calcs": ["last"]}},
                 {"unit": "celsius", "decimals": 1, "custom": {
                     "drawStyle": "line", "showPoints": "never", "lineWidth": 2, "fillOpacity": 10,
                     "gradientMode": "opacity", "spanNulls": False, "axisSoftMin": 20, "axisSoftMax": 32,
                 }},
                 {f"bed {bed}": {"color": {"mode": "fixed", "fixedColor": accent}}
                  for bed, accent in BEDS.items()}, instant=False)


def health():
    items = []
    queries = {}
    overrides = {}
    for heading, left, width in [("Connection", 27, 35), ("Readings / 5 min", 62, 37)]:
        items.append(element(heading, (left, 6, width, 15), 14, fixed=heading))
    for bed, accent in BEDS.items():
        top = 23 + (bed - 1) * 26
        name = f"bed {bed}"
        queries[name] = f"max({connected(bed)}) or vector(0)"
        queries[name + " count"] = f"max(count_over_time({seq(bed)}[5m])) or vector(0)"
        overrides[name] = mapping(["No signal", "Online"])
        items += [
            element(name + " label", (4, top, 22, 18), 17, "#14182E", fixed=name, fill=accent),
            element(name, (27, top, 35, 18), 20),
            element(name + " count", (62, top, 37, 18), 22),
        ]
    items.append(element("Cadence", (3, 76, 94, 18), 14, fixed="Usually 30 readings per bed every 5 minutes."))
    return panel(6, "canvas", "Sensor check", (16, 15, 8, 8), queries, canvas(items),
                 {"decimals": 0}, overrides)


def build():
    return {
        "dashboard": {
            "uid": "kittysense-home", "title": "Kittysense - Akira's bed diary",
            "tags": ["kittysense"], "timezone": "Europe/Helsinki", "schemaVersion": 39,
            "time": {"from": "now/d", "to": "now"}, "refresh": "30s",
            "panels": [welcome(), bed_card(1), bed_card(2), timeline(), temperatures(), health()],
        },
        "overwrite": False,
    }


if __name__ == "__main__":
    print(json.dumps(build(), indent=2, ensure_ascii=False))
