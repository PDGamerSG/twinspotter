"""Learned profile of one home access point as seen by one witness.

During the learning window the witness collects observations of each home BSSID.
The profile holds the signal level (median and robust spread), the clock line
(beacon timestamp minus receive timestamp, as a line in time), the element
fingerprint and the advertised security. After learning it is updated slowly
with observations that fit it, and re-based when a clean shift is seen (all
recent observations moved together, with nothing left at the old value).
"""
from __future__ import annotations

from collections import Counter
from typing import Optional, Sequence

from . import features as F
from .params import Params


class Obs:
    """One beacon or probe response of a tracked BSSID, with its check labels."""

    __slots__ = ("t", "tsft", "tsf", "seq", "rssi", "fp", "sec", "weak", "seq_anom", "clk_out", "rssi_out", "ie_out")

    def __init__(self, t, tsft, tsf, seq, rssi, fp, sec, weak):
        self.t = t
        self.tsft = tsft
        self.tsf = tsf
        self.seq = seq
        self.rssi = rssi
        self.fp = fp
        self.sec = sec
        self.weak = weak
        self.seq_anom = False
        self.clk_out = False
        self.rssi_out = False
        self.ie_out = False

    @property
    def rx_us(self) -> float:
        return float(self.tsft) if self.tsft is not None else self.t * 1e6

    @property
    def suspicious(self) -> bool:
        return self.seq_anom or self.clk_out or self.rssi_out or self.ie_out or self.weak


def _mode(xs):
    return Counter(xs).most_common(1)[0][0] if xs else None


class LinkProfile:
    def __init__(self):
        self.rssi_mu: Optional[float] = None
        self.rssi_sigma: float = 0.0
        self.clk_a = 0.0
        self.clk_b = 0.0
        self.clk_x0 = 0.0
        self.clk_sigma = 0.0
        self.skew_ppm = float("nan")
        self.fp: Optional[str] = None
        self.sec: Optional[str] = None
        self.n = 0

    # ------------------------------------------------------------ learning
    @classmethod
    def learn(cls, obs: Sequence[Obs], P: Params) -> "LinkProfile":
        p = cls()
        p.n = len(obs)
        rs = [o.rssi for o in obs if o.rssi is not None]
        if rs:
            p.rssi_mu = F.median(rs)
            p.rssi_sigma = max(P.rssi_sigma_floor_db, F.robust_sigma(rs))
        p._fit_clock(obs)
        p.fp = _mode([o.fp for o in obs])
        p.sec = _mode([o.sec for o in obs])
        return p

    def _fit_clock(self, obs: Sequence[Obs]) -> tuple[float, list]:
        xs = [o.rx_us for o in obs if o.tsf is not None]
        ys = [float(o.tsf) - o.rx_us for o in obs if o.tsf is not None]
        if len(xs) < 2:
            return float("inf"), []
        x0 = xs[0]
        a, b = F.linfit([x - x0 for x in xs], ys)
        res = [y - (a + b * (x - x0)) for x, y in zip(xs, ys)]
        self.clk_a, self.clk_b, self.clk_x0 = a, b, x0
        self.clk_sigma = F.robust_sigma(res)
        ts = [o.t for o in obs if o.tsf is not None]
        tsf = [float(o.tsf) for o in obs if o.tsf is not None]
        self.skew_ppm = F.clock_skew_ppm(ts, tsf)
        return self.clk_sigma, res

    # ------------------------------------------------------------ clock
    def clk_tau(self, P: Params) -> float:
        return max(P.clk_floor_us, P.clk_k * self.clk_sigma)

    def clk_residual(self, o: Obs) -> float:
        rx = o.rx_us
        return float(o.tsf) - rx - (self.clk_a + self.clk_b * (rx - self.clk_x0))

    def clk_outlier(self, o: Obs, P: Params) -> bool:
        if o.tsf is None:
            return False
        return abs(self.clk_residual(o)) > self.clk_tau(P)

    def update_clock(self, o: Obs, P: Params) -> None:
        self.clk_a += P.clk_alpha * self.clk_residual(o)

    def try_rebaseline_clock(self, obs: Sequence[Obs], P: Params) -> bool:
        """Adopt a new clock line if the recent observations fit one line well."""
        trial = LinkProfile()
        sigma, res = trial._fit_clock(obs)
        if not res:
            return False
        tau = max(P.clk_floor_us, P.clk_k * max(self.clk_sigma, 0.5))
        inside = sum(1 for r in res if abs(r) <= tau) / len(res)
        if inside < 0.9:
            return False
        self.clk_a, self.clk_b, self.clk_x0 = trial.clk_a, trial.clk_b, trial.clk_x0
        self.clk_sigma = max(self.clk_sigma, trial.clk_sigma)
        self.skew_ppm = trial.skew_ppm
        return True

    # ------------------------------------------------------------ signal strength
    def rssi_tau(self, P: Params) -> float:
        return max(P.rssi_delta_db, P.rssi_k * self.rssi_sigma)

    def rssi_outlier(self, r: Optional[float], P: Params) -> bool:
        if r is None or self.rssi_mu is None:
            return False
        return abs(r - self.rssi_mu) > self.rssi_tau(P)

    def update_rssi(self, r: float, P: Params) -> None:
        if r is not None and self.rssi_mu is not None:
            self.rssi_mu += P.rssi_alpha * (r - self.rssi_mu)

    def try_rebaseline_rssi(self, obs: Sequence[Obs], P: Params) -> bool:
        rs = [o.rssi for o in obs if o.rssi is not None]
        if len(rs) < P.shift_min_frames:
            return False
        s = F.robust_sigma(rs)
        if s > max(4.0, 1.5 * self.rssi_sigma):
            return False  # not one consistent level: do not re-base
        self.rssi_mu = F.median(rs)
        self.rssi_sigma = max(self.rssi_sigma, s, P.rssi_sigma_floor_db)
        return True

    # ------------------------------------------------------------ fingerprint
    def try_rebaseline_fp(self, obs: Sequence[Obs]) -> bool:
        fps = {o.fp for o in obs}
        if len(fps) != 1:
            return False
        self.fp = fps.pop()
        return True
