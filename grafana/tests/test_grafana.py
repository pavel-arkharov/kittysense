"""Stdlib unit tests: python3 -m unittest discover -s grafana/tests"""
import json
import os
import re
import sys
import unittest
HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.dirname(HERE))
import seed_influx as s  # noqa: E402

DASH = os.path.join(HERE, "..", "dashboards", "kittysense.json")
LP = re.compile(r"^(\S+),domain=(\w+),entity_id=(\w+) value=(-?[\d.]+) (\d+)$")


class SeedTest(unittest.TestCase):
    def setUp(self):
        self.lines = list(s.generate(days=2, interval_s=10, end_s=1_700_000_000))

    def test_line_protocol_shape(self):
        for ln in self.lines:
            self.assertRegex(ln, LP)

    def test_ha_measurement_naming(self):
        meas = {LP.match(l).group(3): LP.match(l).group(1) for l in self.lines}
        self.assertEqual(meas["kittysense_bed_temperature"], "°C")
        self.assertEqual(meas["kittysense_bed_rssi"], "dBm")
        self.assertEqual(meas["kittysense_bed_occupied"], "binary_sensor.kittysense_bed_occupied")

    def test_occupancy_change_only_and_toggles(self):
        occ = [float(LP.match(l).group(4)) for l in self.lines if "bed_occupied" in l]
        self.assertGreater(occ.count(1.0), 2)
        for a, b in zip(occ, occ[1:]):
            self.assertNotEqual(a, b)

    def test_seq_has_gaps_and_reset(self):
        seq = [int(float(LP.match(l).group(4))) for l in self.lines if "bed_seq" in l]
        d = [b - a for a, b in zip(seq, seq[1:])]
        self.assertTrue(any(x > 1 for x in d))
        self.assertTrue(any(x < 0 for x in d))

    def test_deterministic(self):
        self.assertEqual(self.lines, list(s.generate(days=2, interval_s=10, end_s=1_700_000_000)))


class DashboardTest(unittest.TestCase):
    def setUp(self):
        with open(DASH, encoding="utf-8") as f:
            self.d = json.load(f)

    def test_required_panels(self):
        types = {p["title"]: p["type"] for p in self.d["panels"]}
        for t in ("stat", "timeseries", "state-timeline", "barchart"):
            self.assertIn(t, types.values())
        self.assertGreaterEqual(len(self.d["panels"]), 9)

    def test_queries_use_provisioned_ds_and_known_entities(self):
        for p in self.d["panels"]:
            for t in p["targets"]:
                self.assertEqual(t["datasource"]["uid"], "kittysense-influxql")
                self.assertTrue(t["rawQuery"])
                self.assertIn("entity_id", t["query"])
                self.assertIn("kittysense_", t["query"])

    def test_no_secrets(self):
        root = os.path.join(HERE, "..")
        for dp, _, fs in os.walk(root):
            for f in fs:
                if f.endswith((".json", ".yaml", ".yml", ".py", ".md", ".sh")):
                    txt = open(os.path.join(dp, f), encoding="utf-8").read()
                    self.assertNotRegex(txt, r"[A-Za-z0-9_-]{60,}==", f)


if __name__ == "__main__":
    unittest.main()
