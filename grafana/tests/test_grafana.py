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

    def _vals(self, oid):
        return [float(LP.match(l).group(4)) for l in self.lines if LP.match(l).group(3) == oid]

    def test_ha_measurement_naming(self):
        meas = {LP.match(l).group(3): LP.match(l).group(1) for l in self.lines}
        for b in ("bed1", "bed2"):
            self.assertEqual(meas[f"kittysense_{b}_temperature"], "°C")
            self.assertEqual(meas[f"kittysense_{b}_rssi"], "dBm")
            self.assertEqual(meas[f"kittysense_{b}_pressure"], "hPa")
            self.assertEqual(meas[f"kittysense_{b}_occupied"], f"binary_sensor.kittysense_{b}_occupied")
            self.assertEqual(meas[f"kittysense_{b}_seq"], f"sensor.kittysense_{b}_seq")
            self.assertEqual(meas[f"kittysense_{b}_t_on"], "°C")
        self.assertEqual(meas["kittysense_any_bed_occupied"], "binary_sensor.kittysense_any_bed_occupied")
        self.assertFalse([k for k in meas if k.startswith("kittysense_bed_")], "pre-v1.2 names")

    def test_occupancy_change_only_and_toggles(self):
        for oid in ("kittysense_bed1_occupied", "kittysense_bed2_occupied", "kittysense_any_bed_occupied"):
            occ = self._vals(oid)
            self.assertGreater(occ.count(1.0), 2, oid)
            for a, b in zip(occ, occ[1:]):
                self.assertNotEqual(a, b, oid)

    def test_beds_independent(self):
        self.assertNotEqual(self._vals("kittysense_bed1_temperature")[:500],
                            self._vals("kittysense_bed2_temperature")[:500])
        on = {b: [int(LP.match(l).group(5)) for l in self.lines
                  if LP.match(l).group(3) == f"kittysense_{b}_occupied" and l.split()[-2] == "value=1.0"]
              for b in ("bed1", "bed2")}
        self.assertNotEqual(on["bed1"], on["bed2"])

    def test_any_bed_consistent(self):
        state, any_state = {}, None
        for l in self.lines:
            m = LP.match(l)
            oid, v = m.group(3), float(m.group(4)) == 1.0
            if oid in ("kittysense_bed1_occupied", "kittysense_bed2_occupied"):
                state[oid] = v
            elif oid == "kittysense_any_bed_occupied":
                self.assertNotEqual(v, any_state)
                any_state = v
                self.assertEqual(v, any(state.values()), l)
        self.assertEqual(any_state, any(state.values()))

    def test_time_ordered(self):
        ts = [int(LP.match(l).group(5)) for l in self.lines]
        self.assertEqual(ts, sorted(ts))

    def test_seq_has_gaps_and_reset(self):
        for b in ("bed1", "bed2"):
            seq = [int(v) for v in self._vals(f"kittysense_{b}_seq")]
            d = [y - x for x, y in zip(seq, seq[1:])]
            self.assertTrue(any(x > 1 for x in d), b)
            self.assertTrue(any(x < 0 for x in d), b)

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

    def test_bed_variable(self):
        v = {x["name"]: x for x in self.d["templating"]["list"]}["bed"]
        self.assertEqual(v["type"], "custom")
        self.assertEqual([x.strip() for x in v["query"].split(",")], ["bed1", "bed2"])
        self.assertTrue(v["multi"])
        self.assertTrue(v["includeAll"])
        self.assertFalse(v.get("allValue"))  # All = the listed values, not a catch-all regex

    def test_panels_filter_by_bed_and_group_per_bed(self):
        fixed = 0
        for p in self.d["panels"]:
            for t in p["targets"]:
                q = t["query"]
                self.assertNotIn("kittysense_bed_", q)
                self.assertRegex(q, r'GROUP BY .*"entity_id"', p["title"])
                if "${bed:pipe}" in q:
                    self.assertEqual(t["alias"].split()[0], "$tag_entity_id")
                else:
                    fixed += 1
                    self.assertIn("(bed1|bed2|any_bed)", q)
        self.assertEqual(fixed, 1)  # only the all-beds overview ignores the variable

    def test_check_panels_interpolation(self):
        import check_panels as c
        q = 'FROM /^binary_sensor\\.kittysense_(${bed:pipe})_occupied$/ WHERE $timeFilter'
        self.assertEqual(c.interpolate(q, {"bed": ["bed1", "bed2"]}),
                         'FROM /^binary_sensor\\.kittysense_(bed1|bed2)_occupied$/ WHERE $timeFilter')
        self.assertEqual(c.interpolate("${bed:regex}", {"bed": ["a.b", "c"]}), "(a\\.b|c)")
        self.assertEqual(c.interpolate("$bed", {"bed": ["bed2"]}), "bed2")
        self.assertEqual(list(c.selections(self.d)), ["bed=All", "bed=bed1", "bed=bed2"])

    def test_no_secrets(self):
        root = os.path.join(HERE, "..")
        for dp, _, fs in os.walk(root):
            for f in fs:
                if f.endswith((".json", ".yaml", ".yml", ".py", ".md", ".sh")):
                    txt = open(os.path.join(dp, f), encoding="utf-8").read()
                    self.assertNotRegex(txt, r"[A-Za-z0-9_-]{60,}==", f)


if __name__ == "__main__":
    unittest.main()
