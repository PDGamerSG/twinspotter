import math

import numpy as np
import pytest

from twinspotter_sim.radio import FloorPlan, RadioEnv, pl0_db

PLAN = FloorPlan(12.0, 10.0, 4.0, 5.0, wall_db=7.0, ext_wall_db=15.0)


def test_wall_crossings_interior_and_exterior():
    assert PLAN.wall_loss((1, 1), (3, 1)) == 0
    assert PLAN.wall_loss((1, 1), (5, 1)) == 7.0           # one interior wall
    assert PLAN.wall_loss((1, 1), (9, 6)) == 3 * 7.0       # two vertical, one horizontal
    assert PLAN.wall_loss((1, 1), (-2, 1)) == 15.0         # exterior wall
    assert PLAN.wall_loss((1, 1), (-6, 1)) == 15.0 + 7.0   # exterior, then a wall of the next flat


def test_path_loss_increases_with_distance_and_frequency():
    env = RadioEnv(np.random.default_rng(0), PLAN, 2.0, 60)
    assert env.path_loss((1, 1), (2, 1), 5180) < env.path_loss((1, 1), (3.5, 1), 5180)
    assert pl0_db(5180) == pytest.approx(46.7, abs=0.1)


def test_reception_follows_sensitivity():
    env = RadioEnv(np.random.default_rng(1), PLAN, 2.0, 60, background_loss=0.0)
    strong = env.receive(np.full(2000, -60.0)).mean()
    floor = env.receive(np.full(2000, env.sensitivity)).mean()
    weak = env.receive(np.full(2000, -100.0)).mean()
    assert strong > 0.99 and 0.4 < floor < 0.6 and weak < 0.01


def test_time_varying_terms_are_bounded_and_seeded():
    t = np.arange(0, 60, 0.1024)
    a = RadioEnv(np.random.default_rng(5), PLAN, 2.0, 60).varying("x", "y", t)
    b = RadioEnv(np.random.default_rng(5), PLAN, 2.0, 60).varying("x", "y", t)
    assert np.array_equal(a, b)
    assert 0.5 < np.std(a) < 8.0


def test_shadowing_is_static_per_link():
    env = RadioEnv(np.random.default_rng(2), PLAN, 2.0, 60)
    s1 = env.shadow("a", (1, 1), "b", (5, 5), 36)
    assert env.shadow("a", (1, 1), "b", (5, 5), 36) == s1
    s2 = env.shadow("a", (1, 1), "b", (5, 5), 149)
    assert s2 != s1
