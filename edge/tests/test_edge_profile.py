import random

import pytest

from twinspotter_edge.params import Params
from twinspotter_edge.profile import LinkProfile, Obs


def make_obs(n=600, rssi=-62.0, sd=2.0, skew_ppm=12.0, off=5e11, fp="aaaa0000", seed=1, t0=0.0, seq0=100):
    rnd = random.Random(seed)
    out = []
    for i in range(n):
        t = t0 + i * 0.1024
        tsft = int(1e9 + t * 1e6)
        tsf = int(off + t * 1e6 * (1 + skew_ppm * 1e-6) + rnd.gauss(0, 0.5))
        out.append(Obs(t, tsft, tsf, (seq0 + i) % 4096, round(rnd.gauss(rssi, sd)), fp, "WPA2-PSK", False))
    return out


def test_learn_rssi_clock_and_fingerprint():
    p = LinkProfile.learn(make_obs(), Params())
    assert p.rssi_mu == pytest.approx(-62, abs=0.6)
    assert 1.5 <= p.rssi_sigma <= 3.0
    assert p.fp == "aaaa0000"
    assert p.clk_sigma < 2.0
    assert p.skew_ppm == pytest.approx(12.0, abs=0.2)


def test_clock_residual_and_rssi_outlier_labels():
    P = Params()
    p = LinkProfile.learn(make_obs(), P)
    good = make_obs(n=1, t0=70.0, seed=2)[0]
    assert abs(p.clk_residual(good)) < 3
    assert not p.rssi_outlier(good.rssi, P)
    assert p.rssi_outlier(-40, P)
    twin = Obs(70.0, good.tsft, good.tsf + 50_000, 5, -40, "aaaa0000", "WPA2-PSK", False)
    assert p.clk_outlier(twin, P)


def test_slow_update_follows_drift():
    P = Params()
    p = LinkProfile.learn(make_obs(), P)
    for i in range(2000):
        p.update_rssi(-58, P)
    assert p.rssi_mu == pytest.approx(-58, abs=0.5)


def test_rebaseline_clock_after_reset():
    P = Params()
    p = LinkProfile.learn(make_obs(), P)
    after = make_obs(n=150, off=1000.0, t0=200.0, seed=3)
    assert all(p.clk_outlier(o, P) for o in after)
    assert p.try_rebaseline_clock(after, P)
    assert not any(p.clk_outlier(o, P) for o in make_obs(n=20, off=1000.0, t0=216.0, seed=4))


def test_rebaseline_refuses_two_populations():
    P = Params()
    p = LinkProfile.learn(make_obs(), P)
    a = make_obs(n=60, off=1000.0, t0=200.0, seed=3)
    b = make_obs(n=60, off=9e9, t0=200.05, seed=5)
    mixed = sorted(a + b, key=lambda o: o.t)
    assert not p.try_rebaseline_clock(mixed, P)


def test_rebaseline_rssi():
    P = Params()
    p = LinkProfile.learn(make_obs(), P)
    moved = make_obs(n=150, rssi=-75, t0=300.0, seed=6)
    assert p.try_rebaseline_rssi(moved, P)
    assert p.rssi_mu == pytest.approx(-75, abs=1)
