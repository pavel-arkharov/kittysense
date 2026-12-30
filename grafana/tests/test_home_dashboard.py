"""Offline checks for the Grafana Cloud bed diary."""
import json
import operator
from pathlib import Path
import subprocess
import sys
import unittest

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

    def test_pico_cycles_do_not_count_as_visits(self):
        for panel in self.dashboard["panels"]:
            queries = " ".join(target["expr"] for target in panel["targets"])
            if panel["title"] == "Signal check":
                self.assertIn("kittysense_bed1_seq", queries)
            else:
                self.assertNotIn("kittysense_bed1", queries)
                self.assertIn("kittysense_bed2", queries)

    def test_no_readings_is_not_empty(self):
        banner = self.dashboard["panels"][0]
        labels = banner["fieldConfig"]["defaults"]["mappings"][0]["options"]
        self.assertIn("empty", labels["0"]["text"].lower())
        self.assertIn("Akira", labels["1"]["text"])
        self.assertIn("waiting", labels["2"]["text"].lower())

    def test_visit_length_only_for_paired_departure(self):
        table = next(panel for panel in self.dashboard["panels"] if panel["type"] == "table")
        self.assertTrue(table["targets"][0]["instant"])
        operations = {"+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.truediv}
        rows = []
        for minute, state in [(1, 0), (3, 1), (22, 0), (30, 0)]:
            row = {"Time": minute * 60_000, "State": state}
            rows.append(row)

            def value(operand):
                if "fixed" in operand:
                    return float(operand["fixed"])
                return row[operand["matcher"]["options"]]

            for step in table["transformations"]:
                if step["id"] != "calculateField":
                    break
                options = step["options"]
                if options["mode"] == "windowFunctions":
                    window = options["window"]
                    pair = rows[-window["windowSize"]:]
                    result = sum(item[window["field"]] for item in pair) / len(pair)
                else:
                    calc = options["binary"]
                    result = operations[calc["operator"]](value(calc["left"]), value(calc["right"]))
                row[options["alias"]] = result

        self.assertEqual([row["Activity"] for row in rows], [0, 1.5, 0.5, 0])
        self.assertEqual([row["Visit length"] for row in rows if row["Visit length"] > 0], [19])
