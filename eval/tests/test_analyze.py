import json

import pandas as pd
import pytest

from eval import analyze as A
from eval.common import T_ECHO, T_OCC, T_STATE
from eval.synth import make_run


def st(seqs, t0=0.0, dt=1.0):
    return pd.DataFrame({"rx": [t0 + i * dt for i in range(len(seqs))], "seq": seqs,
                         "t": 24.0, "qos": 0, "bytes": 20})


def test_loss_no_gaps():
    L = A.loss_stats(st(list(range(10))))
    assert (L["received"], L["expected"], L["lost"], L["reboots"]) == (10, 10, 0, 0)


def test_loss_gaps_and_duplicates():
    L = A.loss_stats(st([0, 1, 2, 5, 6, 6, 9]))
    assert L["lost"] == 4 and L["expected"] == 10 and L["duplicates"] == 1
    assert L["gaps"] == [{"after_seq": 2, "missing": 2}, {"after_seq": 6, "missing": 2}]
    assert L["max_gap"] == 2
    assert L["loss_pct"] == pytest.approx(40.0)


def test_loss_reboot_starts_new_segment():
    L = A.loss_stats(st([100, 101, 103, 0, 1, 2]))
    assert L["reboots"] == 1 and L["lost"] == 1 and L["expected"] == 7


def test_loss_late_out_of_order_not_reboot():
    L = A.loss_stats(st([0, 1, 2, 3, 2, 4]))
    assert L["reboots"] == 0 and L["duplicates"] == 1 and L["lost"] == 0


def test_rtt_pairs_by_seq_and_window():
    s = st([0, 1, 2])
    e = pd.DataFrame({"rx": [0.05, 1.10, 50.0], "seq": [0, 1, 2]})  # seq 2 echo out of window
    r = A.rtt(s, e)
    assert list(r.seq) == [0, 1]
    assert r.rtt_ms.tolist() == pytest.approx([50.0, 100.0])


def test_rtt_ignores_echo_before_state():
    r = A.rtt(st([0], t0=10.0), pd.DataFrame({"rx": [9.0], "seq": [0]}))
    assert r.empty


def test_occupancy_accuracy():
    truth = [(100, 200), (500, 600), (900, 950)]
    pred = [(130, 320), (520, 700), (2000, 2100)]
    oc = A.occupancy_accuracy(truth, pred, tol_s=60)
    assert oc["detected"] == 2 and oc["missed"] == 1 and oc["false_detections"] == 1
    assert oc["entry_delay"]["mean"] == pytest.approx(25.0)
    assert oc["exit_delay"]["max"] == pytest.approx(120.0)


def test_occupancy_intervals_from_topic():
    df = pd.DataFrame([
        {"rx": 1.0, "topic": T_OCC, "qos": 1, "retain": True, "payload": "vacant"},
        {"rx": 5.0, "topic": T_OCC, "qos": 1, "retain": False, "payload": "occupied"},
        {"rx": 9.0, "topic": T_OCC, "qos": 1, "retain": False, "payload": "vacant"},
        {"rx": 12.0, "topic": T_OCC, "qos": 1, "retain": False, "payload": "occupied"},
    ])
    assert A.occupancy_intervals(df, end=20.0) == [(5.0, 9.0), (12.0, 20.0)]


def test_states_ignores_unknown_fields_and_garbage():
    df = pd.DataFrame([
        {"rx": 1.0, "topic": T_STATE, "qos": 1, "retain": False,
         "payload": json.dumps({"seq": 3, "t": 24.1, "raw": [1], "future": "x"})},
        {"rx": 2.0, "topic": T_STATE, "qos": 0, "retain": False, "payload": "not json"},
        {"rx": 3.0, "topic": T_ECHO, "qos": 0, "retain": False, "payload": '{"seq": 3}'},
    ])
    s = A.states(df)
    assert s.seq.tolist() == [3] and s.t.tolist() == [24.1]
    assert A.echoes(df).seq.tolist() == [3]


def test_influx_latency_join():
    s = st([0, 1, 2], t0=1_765_000_000.0)
    inf = pd.DataFrame({"_time": pd.to_datetime([1_765_000_000.5, 1_765_000_001.25], unit="s", utc=True)
                        .strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "_value": [0.0, 1.0]})
    il = A.influx_latency(s, inf)
    assert il.latency_ms.tolist() == pytest.approx([500.0, 250.0], abs=1)


def test_end_to_end_synthetic(tmp_path):
    a = make_run(tmp_path / "1s", interval=1, duration=600, loss=0.02, seed=3)
    b = make_run(tmp_path / "10s", interval=10, duration=600, loss=0.0, seed=4)
    ra = A.analyze_run(a, ground_truth=a / "ground_truth.csv")
    rb = A.analyze_run(b)
    assert 0 < ra["loss"]["lost"] < 30 and rb["loss"]["lost"] == 0
    assert 20 < ra["rtt"]["p50"] < 70
    assert ra["occupancy"]["detected"] == 1 and ra["occupancy"]["false_detections"] == 0
    assert ra["occupancy"]["entry_delay"]["mean"] > 0
    for f in ("summary.md", "rtt_hist.png", "seq.png", "occupancy.png", "rtt.csv"):
        assert (a / "analysis" / f).exists()
    out = A.compare([ra, rb], tmp_path / "cmp")
    md = (out / "compare.md").read_text()
    assert "| metric | 1s | 10s |" in md and (out / "rtt_cdf.png").exists()


def test_cli(tmp_path, capsys):
    a = make_run(tmp_path / "a", duration=60)
    b = make_run(tmp_path / "b", duration=60, verbose=True)
    A.main([str(a), str(b), "--out", str(tmp_path / "c")])
    assert "compare.md" in capsys.readouterr().out


def test_events_to_intervals():
    ev = [(100.0, "arrive"), (200.0, "leave"), (500.0, "arrive")]
    assert A.events_to_intervals(ev, end=900.0) == [(100.0, 200.0), (500.0, 900.0)]
    assert A.events_to_intervals([(50.0, "leave"), (80.0, "arrive")], start=10.0, end=99.0) == \
        [(10.0, 50.0), (80.0, 99.0)]
    with pytest.raises(ValueError):
        A.events_to_intervals([(1.0, "jump")])


def test_load_simulator_ground_truth(tmp_path):
    (tmp_path / "ground_truth.csv").write_text(
        "wall_ts,sim_t,event\n1000.5,30.000,arrive\n1100.0,1020.000,leave\n1200.0,2000.000,arrive\n")
    assert A.load_ground_truth(tmp_path / "ground_truth.csv", end=1300.0) == \
        [(1000.5, 1100.0), (1200.0, 1300.0)]
    (tmp_path / "meta.json").write_text(json.dumps({"start_ts": 990.0}))
    (tmp_path / "ground_truth.csv").write_text("wall_ts,sim_t,event\n1000.0,30.000,leave\n")
    assert A.load_ground_truth(tmp_path / "ground_truth.csv") == [(990.0, 1000.0)]
    (tmp_path / "bad.csv").write_text("a,b\n1,2\n")
    with pytest.raises(ValueError):
        A.load_ground_truth(tmp_path / "bad.csv")


def test_analyze_with_simulator_ground_truth(tmp_path):
    run = make_run(tmp_path / "r", interval=1, duration=600, seed=3)
    truth = A.load_ground_truth(run / "ground_truth.csv")
    gt = tmp_path / "sim_gt.csv"
    gt.write_text("wall_ts,sim_t,event\n" + "".join(
        f"{a},0,arrive\n{b},0,leave\n" for a, b in truth))
    r = A.analyze_run(run, ground_truth=gt)
    assert r["occupancy"]["detected"] == len(truth) and r["occupancy"]["false_detections"] == 0


def test_influx_latency_ignores_seq_reused_after_reboot():
    s = st([0, 1], t0=1_765_000_000.0)
    late = pd.to_datetime([1_765_000_500.0], unit="s", utc=True).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    assert A.influx_latency(s, pd.DataFrame({"_time": late, "_value": [1.0]})).empty


# ---------------------------------------------------------------- devices (contract v1.2)
def test_synth_bed2_topics_and_meta(tmp_path):
    run = make_run(tmp_path / "b2", duration=60, device="bed2")
    topics = {json.loads(line)["topic"] for line in (run / "messages.jsonl").read_text().splitlines()}
    assert topics and all(t.startswith("kittysense/bed2/") for t in topics)
    assert json.loads((run / "meta.json").read_text())["device"] == "bed2"


def test_analyze_uses_recorded_device_and_filters_topics(tmp_path):
    run = make_run(tmp_path / "b2", duration=120, loss=0.0, device="bed2")
    # inject bed1 traffic into the same log: it must be ignored
    with open(run / "messages.jsonl", "a") as f:
        f.write(json.dumps({"rx": 1_765_000_050.0, "topic": T_STATE, "qos": 0, "retain": False,
                            "payload": '{"seq":999,"t":20}'}) + "\n")
    r = A.analyze_run(run)
    assert r["device"] == "bed2" and r["loss"]["lost"] == 0 and r["loss"]["received"] == 120
    assert "Device **bed2**" in (run / "analysis" / "summary.md").read_text()


def test_analyze_refuses_conflicting_device(tmp_path):
    run = make_run(tmp_path / "b2", duration=30, device="bed2")
    with pytest.raises(ValueError, match="bed2"):
        A.analyze_run(run, device="bed1")
    with pytest.raises(SystemExit):
        A.main([str(run), "--device", "bed1"])


def test_analyze_old_run_without_device_uses_flag(tmp_path):
    run = make_run(tmp_path / "old", duration=30, loss=0.0, device="bed2")
    meta = json.loads((run / "meta.json").read_text())
    del meta["device"]
    (run / "meta.json").write_text(json.dumps(meta))
    assert A.analyze_run(run)["loss"]["received"] == 0  # default bed1 sees nothing
    assert A.analyze_run(run, device="bed2")["loss"]["received"] == 30


def test_ground_truth_from_other_device_warns(tmp_path):
    run = make_run(tmp_path / "r", duration=600, device="bed1")
    sim = tmp_path / "sim-bed2"
    sim.mkdir()
    (sim / "meta.json").write_text(json.dumps({"device": "bed2", "start_ts": 1_765_000_000.0}))
    (sim / "ground_truth.csv").write_text("wall_ts,sim_t,event\n1765000120,120,arrive\n")
    with pytest.warns(UserWarning, match="bed2"):
        A.analyze_run(run, ground_truth=sim / "ground_truth.csv")


def test_influx_query_uses_device_entity(monkeypatch):
    import sys
    import types
    sent = {}

    class Resp:
        text = "_time,_value\n"
        def raise_for_status(self):
            pass

    def post(url, **kw):
        sent["flux"] = kw["data"]
        return Resp()
    monkeypatch.setitem(sys.modules, "requests", types.SimpleNamespace(post=post))
    for k in ("INFLUX_URL", "INFLUX_ORG", "INFLUX_TOKEN"):
        monkeypatch.setenv(k, "x")
    A.influx_query_seq(0, 10, "bed2")
    assert 'r.entity_id == "kittysense_bed2_seq"' in sent["flux"]


def test_describe_run_spells_out_interval():
    from eval.analyze import describe_run
    assert describe_run({"config": {"interval_s": 10, "mode": "compact"}}, "10s") == \
        "sending interval 10 s, compact, QoS 0"
    assert describe_run({"config": {"interval_s": 1, "mode": "verbose"}}, "x") == \
        "sending interval 1 s, verbose, QoS 1"
    assert describe_run({}, "10s") == "10s"


def test_occupancy_intervals_initial_state():
    occ = "kittysense/bed1/occupancy"
    # recorder snapshot says occupied at window start -> interval from start_ts
    df = pd.DataFrame({"rx": [0.0, 5.0, 12.0], "topic": [occ] * 3,
                       "payload": ["occupied", "vacant", "occupied"],
                       "retain": [True, False, False], "initial": [True, False, False]})
    assert A.occupancy_intervals(df, end=20.0, start_ts=0.0) == [(0.0, 5.0), (12.0, 20.0)]
    # a leading live 'vacant' may be a re-assertion: no guessed interval
    df2 = pd.DataFrame({"rx": [5.0, 12.0], "topic": [occ] * 2, "payload": ["vacant", "occupied"],
                        "retain": [False, False]})
    assert A.occupancy_intervals(df2, end=20.0, start_ts=0.0) == [(12.0, 20.0)]


def test_occupancy_accuracy_merges_short_absence():
    # two true visits 50 s apart, HA stays occupied through the gap
    truth = [(100, 200), (250, 400)]
    pred = [(130, 600)]
    oc = A.occupancy_accuracy(truth, pred, tol_s=60)
    assert oc["detected"] == 1 and oc["merged"] == 1 and oc["missed"] == 0
    assert oc["false_detections"] == 0
    assert oc["entry_delay"]["mean"] == pytest.approx(30.0)   # 130 - 100
    assert oc["exit_delay"]["mean"] == pytest.approx(200.0)   # 600 - 400 (last visit of the group)


def test_time_accuracy():
    truth = [(100, 200)]
    pred = [(130, 260)]
    t = A.time_accuracy(truth, pred, 0, 400)
    assert t["cat_present_ha_vacant_s"] == pytest.approx(30)
    assert t["ha_occupied_cat_absent_s"] == pytest.approx(60)
    assert t["correct_pct"] == pytest.approx(100 * (400 - 90) / 400)
    assert t["true_occupied_s"] == pytest.approx(100) and t["ha_occupied_s"] == pytest.approx(130)


def test_occupancy_accuracy_prefers_overlapping_period():
    # previous HA period ends 100 s before the next visit (within tolerance) -> must not steal it
    truth = [(0, 500), (700, 1200)]
    pred = [(90, 600), (790, 1400)]
    oc = A.occupancy_accuracy(truth, pred, tol_s=300)
    assert oc["detected"] == 2 and oc["merged"] == 0 and oc["false_detections"] == 0
    assert oc["entry_delay"]["mean"] == pytest.approx(90.0)
