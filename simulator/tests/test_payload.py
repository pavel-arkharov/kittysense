import json

from simulator import payload as P


def test_topics_match_contract():
    assert P.T_STATE == "kittysense/bed1/state"
    assert P.T_AVAIL == "kittysense/bed1/availability"
    assert P.T_LED_SET == "kittysense/bed1/led/set"
    assert P.T_LED_STATE == "kittysense/bed1/led/state"
    assert P.T_CONFIG == "kittysense/bed1/config/set"
    assert P.T_ECHO == "kittysense/bed1/echo"


def test_compact_payload():
    d = json.loads(P.build_state(1234, 24.3749, "compact", raw=[1.0], p=1000, rssi=-60, up_ms=5))
    assert d == {"seq": 1234, "t": 24.37}


def test_verbose_payload():
    d = json.loads(P.build_state(7, 24.371, "verbose", raw=[24.311, 24.4], p=1008.421, rssi=-61, up_ms=3605123))
    assert d == {"seq": 7, "t": 24.37, "raw": [24.31, 24.4], "p": 1008.42, "rssi": -61, "up": 3605123}


def test_seq_wraps_uint32():
    assert json.loads(P.build_state(2**32 + 5, 1, "compact"))["seq"] == 5


def test_moving_average():
    m = P.MovingAverage(3)
    assert m.add(1) == 1
    assert m.add(2) == 1.5
    assert m.add(3) == 2
    assert m.add(4) == 3
    assert m.raw() == [2, 3, 4]
    m.resize(2)
    assert m.raw() == [3, 4]


def test_config_merge_and_validation():
    c = P.Config()
    assert c.qos == 0
    assert c.apply('{"mode": "verbose", "interval_s": 1}') == ["interval_s", "mode"]
    assert (c.mode, c.interval_s, c.test, c.avg_n, c.qos) == ("verbose", 1, False, 5, 1)
    assert c.apply('{"test": true}') == ["test"] and c.interval_s == 1  # missing keys kept
    assert c.apply('{"interval_s": 0, "mode": "x", "test": "yes", "avg_n": true}') == []
    assert c.apply('{"interval_s": 3600}') == ["interval_s"]
    assert c.apply('{"unknown": 1}') == []


def test_avg_n_clamped_1_32():
    c = P.Config(avg_n=50)
    assert c.avg_n == 32
    assert c.apply('{"avg_n": 0}') == ["avg_n"] and c.avg_n == 1
    assert c.apply('{"avg_n": 1000}') == ["avg_n"] and c.avg_n == 32
    assert c.apply("") == [] and c.apply(b"  ") == []
    assert P.MovingAverage(100).window.maxlen == 32
