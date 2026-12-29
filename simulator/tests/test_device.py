"""Device logic without a broker (MQTT client publish is stubbed)."""
import csv
import json

from simulator import payload as P
from simulator.device import SimDevice
from simulator.scenarios import make


class FakeClient:
    def __init__(self):
        self.pubs = []

    def publish(self, topic, body, qos=0, retain=False):
        self.pubs.append((topic, body, qos, retain))


def dev(tmp_path, scenario="cat_arrives", **cfg):
    d = SimDevice(make(scenario), P.Config(**cfg), tmp_path, host="x", port=1)
    d.c = FakeClient()
    d.connected.set()
    return d


def rows(path):
    with open(path) as f:
        return list(csv.DictReader(f))


def test_step_publishes_seq_and_logs(tmp_path):
    d = dev(tmp_path, mode="verbose", test=True)
    for t in (0, 10, 20):
        d.step(t)
    states = [p for p in d.c.pubs if p[0] == P.T_STATE]
    assert [json.loads(b)["seq"] for _, b, _, _ in states] == [0, 1, 2]
    assert all(q == 1 for _, _, q, _ in states)
    assert set(json.loads(states[-1][1])) == {"seq", "t", "raw", "p", "rssi", "up"}
    d.handle_echo(b'{"seq": 1}', d.pub_ts[1] + 0.05)
    d.handle_config(b'{"mode": "compact", "avg_n": 2}')
    d.step(30)
    assert d.c.pubs[-1][2] == 0 and set(json.loads(d.c.pubs[-1][1])) == {"seq", "t"}
    for f in (d.readings, d.rtt):
        f.close()
    r = rows(tmp_path / "rtt.csv")
    assert r[0]["seq"] == "1" and abs(float(r[0]["rtt_ms"]) - 50) < 1
    rd = rows(tmp_path / "readings.csv")
    assert [x["seq"] for x in rd] == ["0", "1", "2", "3"]
    assert rd[-1]["mode"] == "compact"


def test_led_set_publishes_retained_state(tmp_path):
    d = dev(tmp_path)
    d.handle_led("on", 1.0)
    d.handle_led("BLINK", 2.0)
    assert d.c.pubs == [(P.T_LED_STATE, "ON", 1, True)]
    assert d.led == "ON"


def test_offline_reading_not_published(tmp_path):
    d = dev(tmp_path)
    d.online = False
    d.connected.clear()
    d.sc.online = lambda t: False
    d.step(0)
    assert not d.c.pubs and d.seq == 1  # v1.1: seq counts readings taken
    d.readings.close()
    r = rows(tmp_path / "readings.csv")[0]
    assert r["published"] == "0" and r["seq"] == "0"


def test_offline_readings_leave_seq_gap(tmp_path):
    d = dev(tmp_path)
    online = {"v": True}
    d.sc.online = lambda t: online["v"]
    d.drop = lambda t: setattr(d, "online", False)
    d.restore = lambda t: setattr(d, "online", True)
    for t, up in ((0, True), (10, True), (20, False), (30, False), (40, True)):
        online["v"] = up
        d.step(t)
    sent = [json.loads(b)["seq"] for tp, b, _, _ in d.c.pubs if tp == P.T_STATE]
    assert sent == [0, 1, 4]
    d.readings.close()
    rd = rows(tmp_path / "readings.csv")
    assert [x["seq"] for x in rd] == ["0", "1", "2", "3", "4"]
    assert [x["published"] for x in rd] == ["1", "1", "0", "0", "1"]


def test_empty_config_payload_ignored(tmp_path):
    d = dev(tmp_path)
    d.handle_config(b"")
    assert d.cfg.avg_n == 5
    d.handle_config(b'{"avg_n": 100}')
    assert d.cfg.avg_n == 32 and d.avg.window.maxlen == 32


def test_ground_truth_csv(tmp_path):
    d = dev(tmp_path, scenario="visits")
    d.speed = 10
    d._write_ground_truth(1000.0, 600)
    gt = rows(tmp_path / "ground_truth.csv")
    assert gt and all(float(r["sim_t"]) <= 6000 for r in gt)
    r0 = gt[0]
    assert abs(float(r0["wall_ts"]) - (1000.0 + float(r0["sim_t"]) / 10)) < 1e-3
    assert json.loads((tmp_path / "meta.json").read_text())["scenario"] == "visits"


def test_bed2_topics_and_meta(tmp_path):
    d = SimDevice(make("cat_arrives"), P.Config(), tmp_path, host="x", port=1, device="bed2")
    d.c = FakeClient()
    d.connected.set()
    d.step(0)
    d.handle_led("on", 1.0)
    topics = {p[0] for p in d.c.pubs}
    assert topics == {"kittysense/bed2/state", "kittysense/bed2/led/state"}
    d._write_ground_truth(1000.0, 60)
    meta = json.loads((tmp_path / "meta.json").read_text())
    assert meta["device"] == "bed2" and meta["client_id"] == "kittysense-sim-bed2"


def test_client_id_differs_per_device(tmp_path):
    a = SimDevice(make("empty_bed"), P.Config(), tmp_path / "a", host="x", port=1, device="bed1")
    b = SimDevice(make("empty_bed"), P.Config(), tmp_path / "b", host="x", port=1, device="bed2")
    assert a.client_id == "kittysense-sim-bed1" and b.client_id == "kittysense-sim-bed2"
    assert a.c._client_id != b.c._client_id


def test_unknown_device_rejected(tmp_path):
    import pytest
    with pytest.raises(ValueError):
        SimDevice(make("empty_bed"), P.Config(), tmp_path, host="x", port=1, device="bed3")


def test_sampling_is_independent_of_publish_interval(tmp_path):
    """Like the firmware: several 2 s samples feed one published average."""
    d = dev(tmp_path)
    for t in (0, 2, 4, 6, 8):
        d.sample(t)
    d.publish(8)
    assert len(d.avg.raw()) == 5
    assert d.seq == 1
