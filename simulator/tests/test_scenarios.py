import pytest

from simulator import scenarios as S


def test_empty_bed_baseline_with_noise():
    sc = S.make("empty_bed", seed=1)
    xs = [sc.sample(t).t for t in range(0, 600, 10)]
    assert abs(sum(xs) / len(xs) - S.BASELINE_C) < 0.05
    assert max(xs) - min(xs) > 0  # noise present
    assert not any(sc.sample(t).occupied for t in range(0, 600, 10))


def test_cat_arrives_rises_to_30_in_about_3_min():
    sc = S.make("cat_arrives")
    assert sc.truth(0) == (S.BASELINE_C, False)
    t_arr = sc.events()[0][0]
    temp, occ = sc.truth(t_arr + 180)
    assert occ
    assert temp > S.BASELINE_C + 0.95 * (S.CAT_C - S.BASELINE_C)
    assert sc.truth(t_arr + 3600)[0] == pytest.approx(S.CAT_C, abs=1e-6)
    temps = [sc.truth(t_arr + d)[0] for d in range(0, 600, 5)]
    assert temps == sorted(temps)  # monotonic rise


def test_cat_leaves_exponential_cooldown():
    sc = S.make("cat_leaves")
    t_l = sc.events()[0][0]
    assert sc.truth(0) == (S.CAT_C, True)
    tau = S.COOL_TAU_S
    temp, occ = sc.truth(t_l + tau)
    assert not occ
    # after one tau, 1/e of the excess remains
    assert temp - S.BASELINE_C == pytest.approx((S.CAT_C - S.BASELINE_C) / 2.718281828, rel=1e-3)


def test_visits_schedule_alternates_and_is_reproducible():
    a, b = S.make("visits", seed=3), S.make("visits", seed=3)
    assert a.events() == b.events()
    evs = a.events()
    assert [e for _, e in evs[:4]] == ["arrive", "leave", "arrive", "leave"]
    times = [t for t, _ in evs]
    assert times == sorted(times)
    for (t1, e1), (t2, _) in zip(evs, evs[1:]):
        mid = (t1 + t2) / 2
        assert a.truth(mid)[1] == (e1 == "arrive")
    assert S.make("visits", seed=4).events() != evs


def test_visits_temperature_continuous_across_events():
    sc = S.make("visits", seed=2)
    for t, _ in sc.events()[:6]:
        assert abs(sc.truth(t - 1e-6)[0] - sc.truth(t + 1e-6)[0]) < 1e-3


def test_noisy_has_spikes():
    sc = S.make("noisy", seed=5)
    devs = [abs(sc.sample(t).t - sc.truth(t)[0]) for t in range(2000)]
    assert max(devs) > 1.0
    assert sum(d > 1.0 for d in devs) < 0.1 * len(devs)


def test_dropout_online_pattern():
    sc = S.make("dropout")
    assert sc.sample(0).online
    assert not sc.sample(sc.period_s - 1).online
    assert sc.sample(sc.period_s + 1).online


def test_unknown_scenario():
    with pytest.raises(ValueError):
        S.make("nope")
