"""Write the parity fixture for the explorer's TypeScript radio model (dashboard/src/lib/radio.ts).

Samples random geometries the way the simulator builds homes (simulate.py build_run: flat size, room grid,
wall losses, exponent, background loss, channel) and random transmitter and receiver positions in and around
the home. For each case it records what the simulator's own code returns:

* path loss and wall loss from `RadioEnv.path_loss` and `FloorPlan.wall_loss`;
* mean received power, transmit power minus that path loss (`RadioEnv.mean_rssi` without its random shadowing
  and calibration terms);
* reception probability from `RadioEnv.receive`. That function draws a random number per frame and compares it
  with the probability, so the probability is recovered by bisection with a stub generator that returns a
  fixed number.

The simulator is imported read-only; nothing in sim/ is changed. Run from the repository root:

    .venv/bin/python dashboard/scripts/make_radio_fixture.py
"""
from __future__ import annotations

import json
import math
import os
import sys

import numpy as np

from twinspotter_sim import devices as D
from twinspotter_sim.radio import FloorPlan, RadioEnv, pl0_db
from twinspotter_sim.simulate import CONSTRUCTION

SEED = 20261211
N_RANDOM = 200
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests", "fixtures", "radio-parity.json")


class _FixedDraw:
    """Stands in for numpy's generator inside RadioEnv.receive: every draw returns `u`."""

    def __init__(self, u: float):
        self.u = u

    def random(self, n: int) -> np.ndarray:
        return np.full(n, self.u)


def receive_probability(env: RadioEnv, rssi: float) -> float:
    """The probability RadioEnv.receive compares against, found by bisection on its own output."""
    saved = env.rng
    lo, hi = 0.0, 1.0
    try:
        for _ in range(64):
            mid = (lo + hi) / 2
            env.rng = _FixedDraw(mid)
            if bool(env.receive(np.array([rssi]))[0]):
                lo = mid  # received when draw < p, so p > mid
            else:
                hi = mid
    finally:
        env.rng = saved
    return (lo + hi) / 2


def make_plan(rng: np.random.Generator) -> tuple[FloorPlan, str]:
    """A floor plan drawn as simulate.build_run draws one (simulate.py:181-185)."""
    construction = str(rng.choice(list(CONSTRUCTION)))
    W, H = rng.uniform(9, 18), rng.uniform(8, 14)
    nx, ny = max(2, round(W / 4.5)), max(2, round(H / 4.5))
    lo, hi, elo, ehi = CONSTRUCTION[construction]
    plan = FloorPlan(W, H, W / nx, H / ny, wall_db=rng.uniform(lo, hi), ext_wall_db=rng.uniform(elo, ehi),
                     max_wall_db=50.0)
    return plan, construction


def point(rng: np.random.Generator, plan: FloorPlan) -> tuple[float, float]:
    """Inside the home most of the time, otherwise up to 8 m outside it (corridor, neighbouring flats, street)."""
    if rng.random() < 0.6:
        return float(rng.uniform(0, plan.width)), float(rng.uniform(0, plan.height))
    return float(rng.uniform(-8, plan.width + 8)), float(rng.uniform(-8, plan.height + 8))


def case(env: RadioEnv, plan: FloorPlan, construction: str, tx, rx, chan: int, power: float, kind: str) -> dict:
    f = D.CH_FREQ[chan]
    pl = env.path_loss(tx, rx, f)
    rx_dbm = power - pl
    p = receive_probability(env, rx_dbm)
    # cross-check the bisection against the closed form in radio.py:162-163
    closed = (1.0 / (1.0 + math.exp(-(rx_dbm - env.sensitivity) / 1.2))) * (1.0 - env.background_loss)
    assert abs(p - closed) < 1e-12, (p, closed)
    return {
        "kind": kind,
        "construction": construction,
        "plan": {"width": plan.width, "height": plan.height, "room_w": plan.room_w, "room_h": plan.room_h,
                 "wall_db": plan.wall_db, "ext_wall_db": plan.ext_wall_db, "max_wall_db": plan.max_wall_db},
        "exponent": env.n,
        "background_loss": env.background_loss,
        "channel": chan,
        "freq_mhz": f,
        "power_dbm": power,
        "tx": list(tx),
        "rx": list(rx),
        "pl0_db": pl0_db(f),
        "wall_loss_db": plan.wall_loss(tx, rx),
        "path_loss_db": pl,
        "rx_dbm": rx_dbm,
        "p_receive": p,
    }


def main() -> int:
    rng = np.random.default_rng(SEED)
    cases = []
    for _ in range(N_RANDOM):
        plan, construction = make_plan(rng)
        env = RadioEnv(np.random.default_rng(0), plan, float(rng.uniform(1.8, 2.4)), 300.0,
                       background_loss=float(rng.uniform(0.01, 0.04)))
        chan = int(rng.choice(list(D.CH_FREQ)))
        power = float(rng.uniform(0, 20))
        cases.append(case(env, plan, construction, point(rng, plan), point(rng, plan), chan, power, "random"))

    # edge cases: points on grid lines and on the outer wall, very close points (0.5 m floor), long links (cap)
    plan, construction = make_plan(rng)
    env = RadioEnv(np.random.default_rng(0), plan, 2.1, 300.0, background_loss=0.025)
    W, H, rw, rh = plan.width, plan.height, plan.room_w, plan.room_h
    edges = [
        ((0.0, 1.0), (W, 1.0)), ((rw, 2.0), (2 * rw, 2.0)), ((rw, rh), (W - 0.1, H - 0.1)),
        ((-0.2, 0.5), (0.2, 0.5)), ((W, H), (W + 3, H + 3)), ((1.0, 1.0), (1.1, 1.2)),
        ((2.0, 2.0), (2.0, 2.0)), ((-8.0, -8.0), (W + 8, H + 8)), ((0.0, 0.0), (0.0, H)),
        ((rw * 0.5, -1.0), (rw * 0.5, H + 1.0)),
    ]
    for tx, rx in edges:
        cases.append(case(env, plan, construction, tx, rx, 36, 20.0, "edge"))
    # levels around the sensitivity, so the probability is tested where it changes fastest
    for k in range(10):
        tx, rx = (1.0, 1.0), (1.0 + 0.9 * k, 1.5)
        pl = env.path_loss(tx, rx, D.CH_FREQ[149])
        cases.append(case(env, plan, construction, tx, rx, 149, -91.0 + pl + (k - 5) * 0.8, "threshold"))

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w") as fh:
        json.dump({
            "source": "sim/twinspotter_sim/radio.py: FloorPlan.wall_loss, RadioEnv.path_loss, RadioEnv.receive",
            "generator": "dashboard/scripts/make_radio_fixture.py",
            "seed": SEED,
            "sensitivity_dbm": -91.0,
            "cases": cases,
        }, fh, indent=1)
        fh.write("\n")
    print(f"wrote {len(cases)} cases to {os.path.relpath(OUT)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
