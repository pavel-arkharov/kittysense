import pytest

from simulator.__main__ import default_out, parse_args
from simulator.payload import Topics


def test_device_default_and_choice():
    assert parse_args(["--scenario", "visits", "--duration", "1"]).device == "bed1"
    assert parse_args(["--device", "bed2", "--scenario", "visits", "--duration", "1"]).device == "bed2"
    with pytest.raises(SystemExit):
        parse_args(["--device", "bed9", "--scenario", "visits", "--duration", "1"])


def test_default_out_includes_device():
    p = default_out("bed2", "visits", "20261215-120000")
    assert p.name == "bed2-visits-20261215-120000" and p.parent.name == "runs"


@pytest.mark.parametrize("dev", ["bed1", "bed2"])
def test_topics_per_device(dev):
    t = Topics(dev)
    assert t.state == f"kittysense/{dev}/state"
    assert t.avail == f"kittysense/{dev}/availability"
    assert t.led_set == f"kittysense/{dev}/led/set"
    assert t.led_state == f"kittysense/{dev}/led/state"
    assert t.config == f"kittysense/{dev}/config/set"
    assert t.echo == f"kittysense/{dev}/echo"
    assert t.occ == f"kittysense/{dev}/occupancy"
