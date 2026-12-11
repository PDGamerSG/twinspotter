"""Radio propagation model.

Received power for one frame:

    P_rx = P_tx - PL0(f) - 10 n log10(d) - walls - shadow + slow(t) + body(t) + fast + cal

* PL0(f): free-space loss at 1 m for the channel frequency.
* n: path-loss exponent for the open-space part, drawn per home (walls are explicit).
* walls: interior walls on a room grid that also continues outside the home
  (neighbouring flats), with heavier exterior walls on the home boundary.
* shadow: static log-normal shadowing per link (per transmitter position, receiver
  position and channel; a channel change keeps part of it).
* slow(t): AR(1) process per link on a 1 s grid (people, doors, small movements).
* body(t): body-shadowing events (a person between transmitter and receiver),
  Poisson in time, a few dB deep, a few seconds long.
* fast: independent per-frame fading.
* cal: per-receiver RSSI calibration offset.

A frame is received with probability sigmoid((P_rx - sensitivity) / slope) times
(1 - background loss). These are modelling assumptions, documented in the
benchmark summary; a real radio adds effects this model does not have
(multipath per subcarrier, antenna patterns, AGC steps, interference bursts,
co-channel collisions with real traffic).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

C = 299_792_458.0


@dataclass
class FloorPlan:
    width: float
    height: float
    room_w: float
    room_h: float
    wall_db: float
    ext_wall_db: float
    max_wall_db: float = 45.0

    def inside(self, p) -> bool:
        return 0.0 <= p[0] <= self.width and 0.0 <= p[1] <= self.height

    def _crossings(self, a: float, b: float, step: float, lo: float, hi: float) -> tuple[int, int]:
        """(interior, boundary) grid lines strictly between a and b; boundary lines are lo and hi."""
        x0, x1 = min(a, b), max(a, b)
        k0 = math.floor(x0 / step) + 1
        k1 = math.ceil(x1 / step) - 1
        total = max(0, k1 - k0 + 1)
        boundary = sum(1 for v in (lo, hi) if x0 < v < x1)
        return total - boundary, boundary

    def wall_loss(self, p, q) -> float:
        iv, bv = self._crossings(p[0], q[0], self.room_w, 0.0, self.width)
        ih, bh = self._crossings(p[1], q[1], self.room_h, 0.0, self.height)
        loss = (iv + ih) * self.wall_db + (bv + bh) * self.ext_wall_db
        return min(loss, self.max_wall_db)


def pl0_db(freq_mhz: float) -> float:
    return 20.0 * math.log10(4.0 * math.pi * freq_mhz * 1e6 / C)


class RadioEnv:
    def __init__(self, rng: np.random.Generator, plan: FloorPlan, exponent: float, duration_s: float,
                 shadow_sigma_db: float = 3.5, sensitivity_dbm: float = -91.0, background_loss: float = 0.02,
                 body_rate_per_h: tuple = (10.0, 60.0)):
        self.rng = rng
        self.plan = plan
        self.n = exponent
        self.duration = duration_s
        self.shadow_sigma = shadow_sigma_db
        self.sensitivity = sensitivity_dbm
        self.background_loss = background_loss
        self.body_rate = body_rate_per_h
        self._shadow: dict = {}
        self._shadow_base: dict = {}
        self._slow: dict = {}
        self._body: dict = {}
        self._fast_sigma: dict = {}
        self._cal: dict = {}

    # --------------------------------------------------------------- static part
    def path_loss(self, p, q, freq_mhz: float) -> float:
        d = max(0.5, math.hypot(p[0] - q[0], p[1] - q[1]))
        return pl0_db(freq_mhz) + 10.0 * self.n * math.log10(d) + self.plan.wall_loss(p, q)

    def shadow(self, tx_id: str, tx_pos, rx_id: str, rx_pos, chan: int) -> float:
        key = (tx_id, tuple(tx_pos), rx_id, tuple(rx_pos), chan)
        v = self._shadow.get(key)
        if v is None:
            bkey = key[:4]
            base = self._shadow_base.get(bkey)
            if base is None:
                base = self._shadow_base[bkey] = float(self.rng.normal(0.0, self.shadow_sigma))
            # a different channel keeps half of the shadowing variance
            v = math.sqrt(0.5) * base + math.sqrt(0.5) * float(self.rng.normal(0.0, self.shadow_sigma))
            self._shadow[key] = v
        return v

    def cal(self, rx_id: str) -> float:
        v = self._cal.get(rx_id)
        if v is None:
            v = self._cal[rx_id] = float(self.rng.uniform(-2.0, 2.0))
        return v

    def mean_rssi(self, tx_id, tx_pos, rx_id, rx_pos, chan: int, freq_mhz: float, power_dbm: float) -> float:
        """Mean received power without time-varying terms (what an oracle attacker would know)."""
        return (power_dbm - self.path_loss(tx_pos, rx_pos, freq_mhz) - self.shadow(tx_id, tx_pos, rx_id, rx_pos, chan)
                + self.cal(rx_id))

    # --------------------------------------------------------------- time-varying part
    def _slow_proc(self, tx_id, rx_id) -> np.ndarray:
        key = (tx_id, rx_id)
        v = self._slow.get(key)
        if v is None:
            n = int(self.duration) + 2
            sigma = self.rng.uniform(0.8, 2.0)
            tau = self.rng.uniform(10.0, 60.0)
            rho = math.exp(-1.0 / tau)
            eps = self.rng.normal(0.0, sigma * math.sqrt(1 - rho * rho), n)
            v = np.empty(n)
            v[0] = self.rng.normal(0.0, sigma)
            for i in range(1, n):
                v[i] = rho * v[i - 1] + eps[i]
            self._slow[key] = v
        return v

    def _body_events(self, tx_id, rx_id) -> np.ndarray:
        key = (tx_id, rx_id)
        v = self._body.get(key)
        if v is None:
            rate = self.rng.uniform(*self.body_rate)
            k = self.rng.poisson(rate * self.duration / 3600.0)
            starts = self.rng.uniform(0, self.duration, k)
            durs = self.rng.uniform(1.0, 6.0, k)
            depths = self.rng.uniform(3.0, 12.0, k)
            v = self._body[key] = np.stack([starts, starts + durs, depths], axis=1) if k else np.zeros((0, 3))
        return v

    def fast_sigma(self, tx_id, rx_id) -> float:
        key = (tx_id, rx_id)
        v = self._fast_sigma.get(key)
        if v is None:
            v = self._fast_sigma[key] = float(self.rng.uniform(1.0, 2.5))
        return v

    def varying(self, tx_id, rx_id, t: np.ndarray) -> np.ndarray:
        slow = self._slow_proc(tx_id, rx_id)
        idx = np.clip(t.astype(np.int64), 0, len(slow) - 1)
        out = slow[idx].copy()
        for s, e, depth in self._body_events(tx_id, rx_id):
            out[(t >= s) & (t < e)] -= depth
        out += self.rng.normal(0.0, self.fast_sigma(tx_id, rx_id), len(t))
        return out

    def receive(self, rssi: np.ndarray, extra_loss: float = 0.0) -> np.ndarray:
        p = 1.0 / (1.0 + np.exp(-(rssi - self.sensitivity) / 1.2))
        p *= (1.0 - self.background_loss - extra_loss)
        return self.rng.random(len(rssi)) < p
