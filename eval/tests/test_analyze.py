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
