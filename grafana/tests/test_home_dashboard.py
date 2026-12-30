"""Offline checks for the Grafana Cloud bed diary."""
from importlib.util import module_from_spec, spec_from_file_location
import json
import operator
from pathlib import Path
import subprocess
import sys
import unittest
from urllib.parse import unquote
from xml.etree import ElementTree as ET

CLOUD = Path(__file__).resolve().parents[1] / "cloud"


class HomeDashboardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.payload = json.loads((CLOUD / "kittysense_home.json").read_text())
        cls.dashboard = cls.payload["dashboard"]

    def test_create_only_and_up_to_date(self):
        generated = subprocess.check_output([sys.executable, CLOUD / "build_home_dashboard.py"])
        self.assertEqual(self.payload, json.loads(generated))
        self.assertEqual(self.dashboard["uid"], "kittysense-home")
        self.assertNotIn("id", self.dashboard)
        self.assertFalse(self.payload["overwrite"])

    def test_canvas_data_bindings(self):
        for panel in self.dashboard["panels"]:
            if panel["type"] != "canvas":
                continue
            with self.subTest(panel=panel["id"]):
                fields = [target["legendFormat"] for target in panel["targets"]]
                elements = panel["options"]["root"]["elements"]
                bound = [item["config"]["text"]["field"] for item in elements if item["type"] == "metric-value"]
                self.assertCountEqual(bound, fields)
                self.assertEqual(len(set(fields)), len(fields))
                for item in elements:
                    if item["type"] == "text":
                        self.assertTrue(item["config"]["text"]["fixed"].strip())

    def test_diary_switch_controls_queries_and_labels(self):
        spec = spec_from_file_location("home", CLOUD / "build_home_dashboard.py")
        home = module_from_spec(spec)
        spec.loader.exec_module(home)
        for bed, sensor in [(2, "synthetic sensor"), (1, "BMP280")]:
            home.DIARY_BED = bed
            panels = {item["id"]: item for item in home.build()["dashboard"]["panels"]}
            for number in (1, 2, 3, 4, 5):
                queries = " ".join(target["expr"] for target in panels[number]["targets"])
                self.assertIn(f"kittysense_bed{bed}_", queries)
                self.assertNotIn(f"kittysense_bed{3 - bed}_", queries)
            for number in (3, 4, 5):
                self.assertIn(f"bed {bed}", panels[number]["title"])
            headline = panels[1]["fieldConfig"]["defaults"]["mappings"][0]["options"]
            for option in headline.values():
                self.assertIn(f"bed {bed}", option["text"].lower())
            self.assertIn(sensor, panels[7]["title"])
            self.assertIn("bed 1", panels[7]["title"])
        home.DIARY_BED = 3
        with self.assertRaises(ValueError):
            home.build()

    def test_led_is_explicitly_a_bed_1_occupancy_estimate(self):
        panel = next(item for item in self.dashboard["panels"] if item["id"] == 7)
        queries = {target["legendFormat"]: target["expr"] for target in panel["targets"]}
        self.assertIn("kittysense_bed1_temperature", queries["Temperature"])
        self.assertIn("kittysense_bed1_occupied", queries["Home Assistant"])
        self.assertEqual(queries["Expected LED"], queries["Home Assistant"])
        self.assertIn("inferred from occupancy", json.dumps(panel["options"]))

    def test_no_readings_is_not_empty(self):
        banner = self.dashboard["panels"][0]
        labels = banner["fieldConfig"]["defaults"]["mappings"][0]["options"]
        self.assertIn("empty", labels["0"]["text"].lower())
        self.assertIn("Akira", labels["1"]["text"])
        self.assertIn("waiting", labels["2"]["text"].lower())

    def test_artwork_uses_the_same_field_as_the_headline(self):
        banner = self.dashboard["panels"][0]
        picture = banner["options"]["root"]["elements"][0]
        self.assertEqual(picture["background"]["image"], {"mode": "field", "field": "Headline"})
        labels = banner["fieldConfig"]["defaults"]["mappings"][0]["options"]
        for code, layers in {"0": {"cushion"}, "1": {"cushion", "tabby"}, "2": set()}.items():
            url = labels[code]["icon"]
            self.assertTrue(url.startswith("data:image/svg+xml,"))
            scene = ET.fromstring(unquote(url.split(",", 1)[1]))
            self.assertEqual({group.get("id") for group in scene if group.get("id")}, layers)

    def test_visit_pairing(self):
        table = next(panel for panel in self.dashboard["panels"] if panel["type"] == "table")
        self.assertTrue(all(target["instant"] for target in table["targets"]))
        self.assertIn("[1d]", table["targets"][0]["expr"])
        self.assertIn("== bool 1", table["targets"][1]["expr"])
        for marker, expected in [(-2, (-45, 10)), (-1, (0, 0))]:
            reports = [(1, 0), (3, 1), (22, 0), (30, 0), (35, 1), (45, marker)]
            rows = self.transform_visits(table, reports)
            visits = [(row["Time"] / 60_000, row["Left"] / 60_000, row["Duration"]) for row in rows]
            self.assertEqual(visits, [(35, *expected), (3, 22, 19)])
        self.assertEqual(self.transform_visits(table, [(1, 0), (2, -1)]), [])
        self.assertEqual(self.transform_visits(table, [(1, -1)]), [])

    @staticmethod
    def transform_visits(table, reports):
        """Exercise the generated calculations on joined timestamp/value rows."""
        operations = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv}
        matches = {"equal": operator.eq, "notEqual": operator.ne}
        rows = [{"Time": minute * 60_000, "Value": state} for minute, state in reports]

        def value(row, operand):
            if "fixed" in operand:
                return float(operand["fixed"])
            return row[operand["matcher"]["options"]]

        for step in table["transformations"]:
            options = step["options"]
            if step["id"] == "sortBy":
                order = options["sort"][0]
                rows.sort(key=operator.itemgetter(order["field"]), reverse=order["desc"])
            elif step["id"] == "filterByValue":
                for condition in options["filters"]:
                    config = condition["config"]
                    match = matches[config["id"]]
                    rows = [row for row in rows if match(row[condition["fieldName"]], config["options"]["value"])]
            elif step["id"] == "calculateField":
                for index, row in enumerate(rows):
                    if options["mode"] == "windowFunctions":
                        window = options["window"]
                        pair = rows[max(0, index + 1 - window["windowSize"]):index + 1]
                        result = sum(item[window["field"]] for item in pair) / len(pair)
                    else:
                        calc = options["binary"]
                        result = operations[calc["operator"]](value(row, calc["left"]), value(row, calc["right"]))
                    row[options["alias"]] = result
            elif step["id"] == "limit":
                rows = rows[:options["limitField"]]
        return rows
