"""Engine parameters.

Two groups:

* Witness gates (`window_s` .. `w_client`): fixed by design from the physics of
  the checks (frame rates, timestamp resolution, signal variation). They were
  set before tuning and checked on development seeds only.
* Consensus thresholds (`theta`, `theta_alarm`, `theta_downgrade`, `imp_rssi_min`): tuned on
  development seeds by `bench.run`, then frozen. The defaults below are the
  frozen values; `bench/results/frozen_params.json` records the tuning run.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields

TUNED = ("theta", "theta_alarm", "theta_downgrade", "imp_rssi_min")


@dataclass
class Params:
    # time base
    tick_s: float = 1.0
    window_s: float = 20.0
    gap_reset_s: float = 2.0
    shift_window_s: float = 15.0
    shift_min_frames: int = 10
    shift_max_inlier_frac: float = 0.05
    late_learn_frames: int = 50
    # self check
    self_min_frames: int = 2
    w_self: float = 0.95
    # sequence numbers
    seq_slack: int = 16
    seq_min_anomalies: int = 2
    seq_full: int = 6
    w_seq: float = 0.5
    # clock
    clk_floor_us: float = 8.0
    clk_k: float = 6.0
    clk_alpha: float = 0.05
    clk_min_out: int = 3
    clk_min_in: int = 3
    clk_min_alt: int = 3
    clk_full: int = 8
    w_skew: float = 0.5
    # information elements
    ie_min_out: int = 2
    ie_min_in: int = 2
    ie_min_alt: int = 2
    w_ie: float = 0.4
    # signal strength, one witness
    rssi_delta_db: float = 6.0
    rssi_k: float = 3.5
    rssi_sigma_floor_db: float = 1.5
    rssi_alpha: float = 0.01
    rssi_min_out: int = 4
    rssi_min_in: int = 4
    rssi_min_alt: int = 6
    rssi_side_frac: float = 0.8
    rssi_min_isolated: float = 0.5
    rssi_nb_frac: float = 0.5
    rssi_full: int = 10
    w_rssi: float = 0.5
    # signal strength, vector across witnesses (same frame heard by two or more)
    vec_sigma_floor_db: float = 2.0
    vec_z2_per_dim: float = 8.0
    vec_min_out: int = 4
    vec_min_in: int = 4
    vec_min_alt: int = 4
    vec_full: int = 10
    w_vec: float = 0.6
    # unknown BSSID with the home SSID
    imp_min_frames: int = 5
    imp_floor_dbm: float = -88.0
    # own-BSSID twins (added 2026-12-11): copy of the home's elements, stronger than every learned neighbour
    copy_min: float = 0.6
    w_copy: float = 0.5
    nb_min_frames: int = 10
    prox_margin_db: float = 3.0
    w_prox: float = 0.4
    # two tiers for twins with their own BSSID (added 2026-12-11, design section 14)
    notice_rssi_min: float = -80.0   # notice gate: fixed by design, not tuned (notices are not tuned away)
    w_new: float = 0.6               # score of a notice (never counts towards an alarm)
    # deauthentication in a home access point's name that it did not send: a neighbour cannot produce it, so it has
    # the weight of the strongest single item (0.8 in the first development tuning, which left it below theta_alarm)
    w_deauth: float = 0.9
    deauth_min_frames: int = 1
    w_capture: float = 0.6           # a home client joins the unknown BSSID and stays
    w_capture_deauth: float = 0.9    # ... within `deauth_link_s` after a spoofed deauthentication
    capture_confirm_s: float = 15.0  # a client that comes back within this time tried and returned
    deauth_link_s: float = 10.0
    foreign_active_s: float = 60.0   # spoofed deauthentication is attributed to an unknown BSSID heard this recently
    # security
    rsn_min_frames: int = 2
    w_rsn: float = 0.7
    w_client: float = 0.5
    # consensus (tuned on development seeds, then frozen)
    theta: float = 0.6
    theta_alarm: float = 0.75     # alarm on a twin with its own BSSID (evidence of harm)
    theta_downgrade: float = 0.8
    imp_rssi_min: float = -73.0
    crit_score: float = 0.9
    evidence_window_s: float = 30.0
    incident_quiet_s: float = 300.0
    heartbeat_s: float = 3600.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "Params":
        names = {f.name for f in fields(cls)}
        unknown = set(d) - names
        if unknown:
            raise ValueError(f"unknown parameters: {sorted(unknown)}")
        return cls(**d)

    @classmethod
    def load(cls, path: str) -> "Params":
        with open(path) as f:
            d = json.load(f)
        return cls.from_dict(d.get("params", d))

    def with_tuned(self, **kw) -> "Params":
        d = self.to_dict()
        d.update(kw)
        return Params(**d)
