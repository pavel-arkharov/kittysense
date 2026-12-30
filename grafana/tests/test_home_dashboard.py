"""Offline checks for the Grafana Cloud bed diary."""
import json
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

    def test_unknown_beds_are_not_reported_empty(self):
        banner = self.dashboard["panels"][0]
        labels = banner["fieldConfig"]["defaults"]["mappings"][0]["options"]
        for code in (2, 5, 6, 7, 8):
            text = labels[str(code)]["text"].lower()
            self.assertNotIn("both", text)
            self.assertTrue("unknown" in text or "waiting" in text)
        self.assertIn("both", labels["4"]["text"].lower())
        self.assertIn("bed 2", labels["9"]["text"])
        self.assertIn("bed 1", labels["10"]["text"])
