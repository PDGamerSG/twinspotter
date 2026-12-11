"""Witness: the checks one gateway or mesh node runs on what it hears.

Frames are routed to tracks:

* one track per home BSSID (the home's own access points), with a learned profile;
* one track per unknown BSSID that advertises the home SSID (twins with a BSSID of
  their own, and same-name neighbours): a notice on first sight after learning,
  and evidence of harm for an alarm;
* association requests to home BSSIDs go to Ready and to the client-downgrade check;
  a home client associating with an unknown same-SSID BSSID and staying there is
  a client capture;
* deauthentication and disassociation frames that carry a home BSSID as sender are
  checked against what the access point sends: the access point's own witness
  never receives its own frames, and other witnesses know its sequence counter.

Each observation of a home BSSID is labelled against the profile when it
arrives (sequence continuity, clock residual, signal level, element fingerprint,
advertised security). Every tick the witness looks at the recent window and
emits evidence when the labels show two interleaved populations. A shift (old
population gone, a new consistent one in its place) re-bases the profile and
raises nothing.
"""
from __future__ import annotations

import math
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Optional

from . import features as F
from .capture import Frame
from .params import Params
from .profile import LinkProfile, Obs
from .readiness import ReadinessCollector

# twins that use one of the home's BSSIDs (decided with `theta`)
TWIN_CHECKS = ("self_bssid", "seq_interleave", "skew_bimodal", "ie_mismatch", "rssi_geometry", "spoofed_deauth")
# twins with a BSSID of their own: one notice on first sight, an alarm only on evidence of harm (`theta_alarm`)
NOTICE_CHECKS = ("new_same_ssid_bssid",)
NOTICE_CONTEXT = ("stronger_than_neighbours", "element_copy", "rsn_downgrade")
HARM_CHECKS = ("spoofed_deauth", "client_capture", "rsn_downgrade", "element_copy")
DOWNGRADE_CHECKS = ("rsn_downgrade", "client_downgrade")
BROADCAST = "ff:ff:ff:ff:ff:ff"


@dataclass
class Evidence:
    check: str
    witness_id: str
    subject: str            # BSSID the suspicious frames carry
    t: float                # time the evidence was produced
    first_t: float          # first suspicious frame in the window
    weight: float
    observed: str
    expected: str
    value: Optional[float] = None   # numeric metric (median dBm for unknown-BSSID checks)
    gated: bool = False             # consensus applies the tuned signal gate (unknown BSSIDs)
    fp: Optional[str] = None        # element fingerprint of the suspicious frames
    security: Optional[str] = None  # security label of the suspicious frames
    client: Optional[str] = None    # client address, for client_downgrade and client_capture
    cloned: bool = True             # subject is one of the home's own BSSIDs

    def as_contract(self) -> dict:
        return {"check": self.check, "witness_id": self.witness_id, "observed": self.observed,
                "expected": self.expected, "weight": self.weight}


class HomeState:
    """State shared by all witnesses of one home (held by the gateway in a deployment)."""

    def __init__(self, home: dict, P: Params, learning_until: Optional[float] = None):
        self.home = home
        self.P = P
        self.ssid = home["ssid"]
        self.mode = home["security_mode"]
        self.bssids = {ap["bssid"].lower(): ap["witness_id"] for ap in home["aps"]}
        self.own = {ap["witness_id"]: ap["bssid"].lower() for ap in home["aps"]}
        self.learning_until = learning_until
        self.known_foreign: set[str] = set()      # same-SSID BSSIDs heard while learning
        self.known_neighbours = {b.lower() for b in home.get("known_neighbours") or []}
        self.foreign_seen: dict[str, float] = {}  # unknown same-SSID BSSID -> last time any witness heard it
        self.home_clients: set[str] = set()       # clients that associated with a home BSSID while learning
        self.spoofed_deauth_t: dict[str, float] = {}   # client (or broadcast) -> last spoofed deauthentication
        self.captures: dict[str, dict] = {}       # client -> pending association with an unknown same-SSID BSSID
        self.home_fps: set[str] = set()
        self.home_elements: dict[str, dict] = {}   # home BSSID -> static elements learned
        self.client_akms: dict[str, set] = {}
        self.readiness = ReadinessCollector(home)

    def learning(self, t: float) -> bool:
        return self.learning_until is None or t < self.learning_until

    def active_foreign(self, now: float) -> Optional[str]:
        """The unknown same-SSID BSSID heard most recently within `foreign_active_s`, if any."""
        live = [(t, b) for b, t in self.foreign_seen.items() if now - t <= self.P.foreign_active_s]
        return max(live)[1] if live else None


class Track:
    __slots__ = ("bssid", "obs", "learn", "profile", "last_seq", "last_seq_t", "is_self", "last_mgmt_seq")

    def __init__(self, bssid: str, is_self: bool):
        self.bssid = bssid
        self.obs: deque = deque()
        self.learn: list = []
        self.profile: Optional[LinkProfile] = None
        self.last_seq = None
        self.last_seq_t = -1e18
        self.is_self = is_self
        self.last_mgmt_seq = None   # sequence number of the last genuine deauthentication / disassociation


_SEC_CACHE: dict = {}


def _security(summary: F.IeSummary, privacy: bool, mode: str) -> tuple[str, str, bool, bool]:
    key = (summary.fp, privacy, mode)
    v = _SEC_CACHE.get(key)
    if v is None:
        v = (F.security_label(summary.rsn, privacy), F.describe_security(summary.rsn, privacy),
             F.is_weaker(summary.rsn, privacy, mode), F.is_harmful_downgrade(summary.rsn, privacy, mode))
        _SEC_CACHE[key] = v
    return v


def _mode(xs):
    return Counter(xs).most_common(1)[0][0] if xs else None


class Witness:
    def __init__(self, witness_id: str, state: HomeState, P: Params):
        self.wid = witness_id
        self.state = state
        self.P = P
        self.own_bssid = state.own.get(witness_id)
        self.home_tracks: dict[str, Track] = {}
        self.foreign: dict[str, deque] = {}
        self.foreign_first: dict[str, float] = {}
        self.pending: list[Evidence] = []
        self.learned = False
        self.shifts: list[tuple] = []
        self.frames = 0
        self.last_frame_t = None
        self.secd: dict[str, str] = {}
        self.home_blob: dict[str, bytes] = {}
        self.foreign_blob: dict[str, bytes] = {}
        self.nb_rssi: dict[str, list] = {}           # learning only: every other network's signal
        self.neighbour_ceiling: Optional[float] = None
        self.deauths: list[tuple] = []               # spoofed deauthentications since the last tick

    # ------------------------------------------------------------------ input
    def feed(self, f: Frame) -> None:
        self.frames += 1
        self.last_frame_t = f.t
        k = f.kind
        if k == "beacon" or k == "probe_resp":
            bssid = f.addr3 or f.addr2
            if bssid in self.state.bssids:
                self._feed_home(f, bssid)
            else:
                if f.rssi is not None and self.state.learning(f.t):
                    xs = self.nb_rssi.setdefault(bssid, [])
                    if len(xs) < 200:
                        xs.append(f.rssi)
                if f.ssid == self.state.ssid:
                    self._feed_foreign(f, bssid)
        elif k == "assoc_req" or k == "reassoc_req":
            if f.addr1 in self.state.bssids:
                self._feed_client(f)
            else:
                self._feed_foreign_assoc(f)
        elif k == "deauth" or k == "disassoc":
            if f.addr2 in self.state.bssids:
                self._feed_deauth(f)

    def _obs(self, f: Frame, harmful: bool = False) -> Obs:
        s = F.ie_summary(f.ie_blob)
        label, desc, weak, harm = _security(s, f.privacy, self.state.mode)
        self.secd[label] = desc
        # unknown BSSIDs: only security weak enough to harm a home device counts (design section 14)
        return Obs(f.t, f.tsft, f.beacon_ts, f.seq, f.rssi, s.fp, label, harm if harmful else weak)

    def _feed_home(self, f: Frame, bssid: str) -> None:
        tr = self.home_tracks.get(bssid)
        if tr is None:
            tr = self.home_tracks[bssid] = Track(bssid, bssid == self.own_bssid)
        o = self._obs(f)
        P = self.P
        if not tr.is_self and self.state.learning(f.t):
            self.home_blob[bssid] = f.ie_blob
        if not tr.is_self:
            if tr.profile is None:
                if self.state.learning(f.t) or len(tr.learn) < P.late_learn_frames:
                    tr.learn.append(o)
                    if not self.state.learning(f.t) and len(tr.learn) >= P.late_learn_frames:
                        self._finish_learning(tr)
            else:
                self._label(tr, o)
        tr.obs.append(o)

    def _label(self, tr: Track, o: Obs) -> None:
        P, p = self.P, tr.profile
        # sequence continuity: one counter, forward steps bounded by elapsed time
        if o.seq is not None:
            if tr.last_seq is None or o.t - tr.last_seq_t > P.gap_reset_s:
                tr.last_seq, tr.last_seq_t = o.seq, o.t
            else:
                d = F.seq_step(tr.last_seq, o.seq)
                allowed = P.seq_slack + math.ceil((o.t - tr.last_seq_t) / 0.1024 * 4)
                if 1 <= d <= allowed:
                    tr.last_seq, tr.last_seq_t = o.seq, o.t
                else:
                    o.seq_anom = True
        o.clk_out = p.clk_outlier(o, P)
        o.rssi_out = p.rssi_outlier(o.rssi, P)
        o.ie_out = o.fp != p.fp
        if not (o.seq_anom or o.clk_out or o.ie_out or o.weak):
            if not o.rssi_out:
                p.update_rssi(o.rssi, P)
            if o.tsf is not None:
                p.update_clock(o, P)

    def _feed_foreign(self, f: Frame, bssid: str) -> None:
        if bssid in self.state.known_neighbours:
            return
        if self.state.learning(f.t):
            self.state.known_foreign.add(bssid)
            return
        if bssid in self.state.known_foreign:
            return
        dq = self.foreign.get(bssid)
        if dq is None:
            dq = self.foreign[bssid] = deque()
            self.foreign_first[bssid] = f.t
        dq.append(self._obs(f, harmful=True))
        self.foreign_blob[bssid] = f.ie_blob
        self.state.foreign_seen[bssid] = f.t

    def _foreign_target(self, bssid: str) -> bool:
        s = self.state
        return bssid not in s.bssids and bssid not in s.known_neighbours and bssid not in s.known_foreign

    def _feed_foreign_assoc(self, f: Frame) -> None:
        """A home client asks to join an unknown BSSID with the home SSID: a capture unless it comes back."""
        s = self.state
        client, bssid = f.addr2, f.addr1
        if (s.learning(f.t) or client not in s.home_clients or f.ssid != s.ssid or not bssid
                or not self._foreign_target(bssid)):
            return
        c = s.captures.get(client)
        if c is not None and c["bssid"] == bssid:
            return                      # already pending (heard by another witness, or a retry)
        d = max(s.spoofed_deauth_t.get(client, -1e18), s.spoofed_deauth_t.get(BROADCAST, -1e18))
        s.captures[client] = {"t": f.t, "bssid": bssid, "wid": self.wid,
                              "deauth_dt": f.t - d if 0 <= f.t - d <= self.P.deauth_link_s else None}

    def _feed_deauth(self, f: Frame) -> None:
        """Deauthentication or disassociation in a home access point's name: did that access point send it?"""
        if self.state.learning(f.t):
            return
        sender = f.addr2
        if sender == self.own_bssid:
            # this witness is the access point: it never receives its own transmissions
            self.deauths.append((f.t, sender, f.addr1, None))
        else:
            tr = self.home_tracks.get(sender)
            if tr is None or tr.profile is None or tr.last_seq is None or f.seq is None:
                return                  # no counter to compare with: no judgement
            if f.t - tr.last_seq_t > self.P.gap_reset_s:
                return
            d = F.seq_step(tr.last_seq, f.seq)
            allowed = self.P.seq_slack + math.ceil((f.t - tr.last_seq_t) / 0.1024 * 4)
            if 1 <= d <= allowed:
                tr.last_seq, tr.last_seq_t = f.seq, f.t   # the access point's own next frame
                tr.last_mgmt_seq = f.seq
                return
            if f.retry and (d == 0 or 4096 - d <= 2 or f.seq == tr.last_mgmt_seq):
                return                  # a retransmission keeps its original's number, even after a beacon
            self.deauths.append((f.t, sender, f.addr1, min(d, 4096 - d)))
        key = f.addr1 if f.addr1 else BROADCAST
        self.state.spoofed_deauth_t[key] = f.t

    def _feed_client(self, f: Frame) -> None:
        s = self.state
        if s.learning(f.t):
            s.home_clients.add(f.addr2)
        else:
            c = s.captures.get(f.addr2)
            if c is not None and f.t >= c["t"]:
                del s.captures[f.addr2]     # back on the home network: it tried and returned
        rec = self.state.readiness.observe(f)
        hist = self.state.client_akms.setdefault(rec.mac, set())
        if rec.akm is None:
            return
        sae_before = bool(hist & F.AKM_SAE)
        now_psk = rec.akm in F.AKM_PSK
        if sae_before and now_psk and not self.state.learning(f.t):
            self.pending.append(Evidence(
                "client_downgrade", self.wid, f.addr1, f.t, f.t, self.P.w_client,
                observed=f"client associated with {F.security_label(F.RsnInfo(1, 4, (4,), (rec.akm,), False, False), True)}",
                expected="client used WPA3-SAE before", client=rec.mac, security="WPA2-PSK"))
        hist.add(rec.akm)

    # ------------------------------------------------------------------ learning
    def _finish_learning(self, tr: Track) -> None:
        if tr.learn:
            tr.profile = LinkProfile.learn(tr.learn, self.P)
            if tr.profile.fp:
                self.state.home_fps.add(tr.profile.fp)
            blob = self.home_blob.get(tr.bssid)
            if blob is not None and tr.bssid not in self.state.home_elements:
                self.state.home_elements[tr.bssid] = F.static_elements(blob)
            for o in tr.obs:
                if o.t > tr.learn[-1].t:
                    self._label(tr, o)
        tr.learn = []

    # ------------------------------------------------------------------ evaluation
    def tick(self, now: float) -> list[Evidence]:
        P = self.P
        out, self.pending = self.pending, []
        if not self.learned and not self.state.learning(now):
            self.learned = True
            for tr in self.home_tracks.values():
                if not tr.is_self and tr.profile is None and len(tr.learn) >= 5:
                    self._finish_learning(tr)
            meds = [F.median(xs) for xs in self.nb_rssi.values() if len(xs) >= P.nb_min_frames]
            self.neighbour_ceiling = max(meds) if meds else None
            self.nb_rssi = {}
        keep_from = now - max(P.window_s, P.shift_window_s) - 1.0
        w_from = now - P.window_s
        for tr in self.home_tracks.values():
            dq = tr.obs
            while dq and dq[0].t < keep_from:
                dq.popleft()
            if not dq:
                continue
            if tr.is_self:
                win = [o for o in dq if o.t >= w_from]
                if len(win) >= P.self_min_frames:
                    out.append(self._self_evidence(tr, win, now))
                continue
            if tr.profile is None:
                continue
            self._rebaseline(tr, now)
            win = [o for o in dq if o.t >= w_from]
            if not any(o.suspicious for o in win):
                continue
            out.extend(self._home_evidence(tr, win, now))
        for bssid, dq in self.foreign.items():
            while dq and dq[0].t < keep_from:
                dq.popleft()
            win = [o for o in dq if o.t >= w_from]
            if len(win) >= P.imp_min_frames:
                out.extend(self._foreign_evidence(bssid, win, now))
        if self.deauths:
            out.extend(self._deauth_evidence(now))
        out.extend(self._capture_evidence(now))
        return out

    def _deauth_evidence(self, now: float) -> list[Evidence]:
        """One evidence item per impersonated access point, naming the unknown same-SSID BSSID active at the
        time when there is one (the twin that profits), otherwise the impersonated home BSSID."""
        P = self.P
        by_sender: dict[str, list] = {}
        for d in self.deauths:
            by_sender.setdefault(d[1], []).append(d)
        self.deauths = []
        out = []
        foreign = self.state.active_foreign(now)
        for sender, ds in by_sender.items():
            if len(ds) < P.deauth_min_frames:
                continue
            subject = foreign or sender
            gaps = [g for *_, g in ds if g is not None]
            if gaps:
                observed = (f"{len(ds)} deauthentication frames in the name of {sender} with sequence numbers off its "
                            f"counter (gap {int(F.median(gaps))})")
            else:
                observed = f"{len(ds)} deauthentication frames in this access point's own name that it did not send"
            if foreign:
                observed += f", while {foreign} advertises the home SSID"
            clients = [c for _, _, c, _ in ds if c and c != BROADCAST]
            out.append(Evidence("spoofed_deauth", self.wid, subject, now, ds[0][0], P.w_deauth, observed,
                                "deauthentication only from the access point itself, next in its sequence counter",
                                client=_mode(clients), cloned=subject in self.state.bssids))
        return out

    def _capture_evidence(self, now: float) -> list[Evidence]:
        P = self.P
        out = []
        for client, c in list(self.state.captures.items()):
            if c["wid"] != self.wid or now - c["t"] < P.capture_confirm_s:
                continue
            del self.state.captures[client]
            linked = c["deauth_dt"] is not None
            observed = (f"home client associated with this BSSID and did not return within {P.capture_confirm_s:.0f} s"
                        + (f", {c['deauth_dt']:.1f} s after a spoofed deauthentication" if linked else ""))
            out.append(Evidence("client_capture", self.wid, c["bssid"], now, c["t"],
                                P.w_capture_deauth if linked else P.w_capture, observed,
                                "home clients stay on the home access points", client=client, cloned=False))
        return out

    def _self_evidence(self, tr: Track, win: list, now: float) -> Evidence:
        med = F.median([o.rssi for o in win if o.rssi is not None])
        return Evidence("self_bssid", self.wid, tr.bssid, now, F.sustained_start([o.t for o in win]), self.P.w_self,
                        observed=f"{len(win)} frames with this witness's own BSSID at {med:.0f} dBm",
                        expected="none: a witness does not receive its own transmissions",
                        fp=_mode([o.fp for o in win]), security=_mode([o.sec for o in win]))

    def _rebaseline(self, tr: Track, now: float) -> None:
        P, p = self.P, tr.profile
        recent = [o for o in tr.obs if o.t >= now - P.shift_window_s]
        if len(recent) < P.shift_min_frames:
            return
        n = len(recent)
        lim = P.shift_max_inlier_frac
        if sum(1 for o in recent if not o.clk_out) / n <= lim and p.try_rebaseline_clock(recent, P):
            for o in tr.obs:
                o.clk_out = p.clk_outlier(o, P)
            self.shifts.append((now, tr.bssid, "clock"))
        if sum(1 for o in recent if not o.rssi_out) / n <= lim and p.try_rebaseline_rssi(recent, P):
            for o in tr.obs:
                o.rssi_out = p.rssi_outlier(o.rssi, P)
            self.shifts.append((now, tr.bssid, "rssi"))
        if sum(1 for o in recent if not o.ie_out) / n <= lim and p.try_rebaseline_fp(recent):
            self.state.home_fps.add(p.fp)
            for o in tr.obs:
                o.ie_out = o.fp != p.fp
            self.shifts.append((now, tr.bssid, "fingerprint"))

    def _home_evidence(self, tr: Track, win: list, now: float) -> list[Evidence]:
        P, p = self.P, tr.profile
        out = []
        susp = [o for o in win if o.suspicious]
        fp = _mode([o.fp for o in susp])
        sec = _mode([o.sec for o in susp])

        def ev(check, weight, first_t, observed, expected):
            out.append(Evidence(check, self.wid, tr.bssid, now, first_t, round(weight, 3), observed, expected,
                                fp=fp, security=sec))

        # sequence numbers
        anom = [o for o in win if o.seq_anom]
        if len(anom) >= P.seq_min_anomalies:
            normal = [o for o in win if not o.seq_anom]
            steps = [F.seq_step(a.seq, b.seq) for a, b in zip(normal, normal[1:]) if b.t - a.t < 1.0]
            max_step = max([s for s in steps if s < 2048] or [1])
            ref = [o.seq for o in normal]
            gaps = []
            for o in anom:
                if ref:
                    g = min(min(F.seq_step(r, o.seq), F.seq_step(o.seq, r)) for r in ref[-20:])
                    gaps.append(g)
            g = int(F.median(gaps)) if gaps else 0
            observed = (f"repeated or backward sequence numbers ({len(anom)} in {P.window_s:.0f} s)" if g <= 2
                        else f"two counters, gap {g}")
            ev("seq_interleave", P.w_seq * min(1.0, len(anom) / P.seq_full), F.sustained_start([o.t for o in anom]), observed,
               f"one counter, gap <= {max_step}")
        # clock
        clk = [o for o in win if o.tsf is not None]
        labels = [o.clk_out for o in clk]
        n_out = sum(labels)
        n_in = len(labels) - n_out
        if n_out >= P.clk_min_out and n_in >= P.clk_min_in and F.alternations(labels) >= P.clk_min_alt:
            outs = [o for o in clk if o.clk_out]
            ins = [o for o in clk if not o.clk_out]
            s_in = F.clock_skew_ppm([o.t for o in ins], [o.tsf for o in ins])
            s_out = F.clock_skew_ppm([o.t for o in outs], [o.tsf for o in outs]) if outs[-1].t - outs[0].t > 2.0 else float("nan")
            if math.isnan(s_out):
                off = F.median([p.clk_residual(o) for o in outs])
                observed = f"second clock, offset {off:+.0f} us from the learned clock"
            else:
                observed = f"{s_in:+.1f} ppm and {s_out:+.1f} ppm"
            ev("skew_bimodal", P.w_skew * min(1.0, n_out / P.clk_full), F.sustained_start([o.t for o in outs]), observed,
               f"{p.skew_ppm:+.1f} ppm, offset within {p.clk_tau(P):.0f} us")
        # element fingerprint
        labels = [o.ie_out for o in win]
        n_out = sum(labels)
        if n_out >= P.ie_min_out and len(labels) - n_out >= P.ie_min_in and F.alternations(labels) >= P.ie_min_alt:
            outs = [o for o in win if o.ie_out]
            ev("ie_mismatch", P.w_ie, F.sustained_start([o.t for o in outs]), f"fingerprint {_mode([o.fp for o in outs])[:4]}",
               f"fingerprint {p.fp[:4]}")
        # signal strength: two interleaved levels
        rs = [o for o in win if o.rssi is not None]
        tau = p.rssi_tau(P)
        st = F.interleave_stats([o.rssi - p.rssi_mu for o in rs], tau)
        if (st.n_out >= P.rssi_min_out and st.n_in >= P.rssi_min_in and st.alternations >= P.rssi_min_alt
                and st.isolated >= P.rssi_min_isolated and st.neighbour_in_dev <= P.rssi_nb_frac * tau):
            outs = [o for o in rs if abs(o.rssi - p.rssi_mu) > tau]
            n_out = len(outs)
            above = sum(1 for o in outs if o.rssi > p.rssi_mu)
            if max(above, len(outs) - above) / len(outs) >= P.rssi_side_frac:
                m_in = F.median([o.rssi for o in rs if abs(o.rssi - p.rssi_mu) <= tau])
                m_out = F.median([o.rssi for o in outs])
                ev("rssi_geometry", P.w_rssi * min(1.0, n_out / P.rssi_full), F.sustained_start([o.t for o in outs]),
                   f"{m_out:.0f} dBm and {m_in:.0f} dBm interleaved", f"{p.rssi_mu:.0f} dBm +/- {p.rssi_tau(P):.0f}")
        # advertised security weaker than the home's configuration
        weak = [o for o in win if o.weak]
        if len(weak) >= P.rsn_min_frames:
            sec_w = _mode([o.sec for o in weak])
            out.append(Evidence("rsn_downgrade", self.wid, tr.bssid, now, F.sustained_start([o.t for o in weak]), P.w_rsn,
                                observed=self.secd.get(sec_w, sec_w), expected=F.expected_security(self.state.mode),
                                fp=_mode([o.fp for o in weak]), security=sec_w))
        return out

    def _foreign_evidence(self, bssid: str, win: list, now: float) -> list[Evidence]:
        P = self.P
        med = F.median([o.rssi for o in win if o.rssi is not None])
        if not med >= P.imp_floor_dbm:
            return []
        out = []
        fp = _mode([o.fp for o in win])
        sec = _mode([o.sec for o in win])
        first = max(self.foreign_first[bssid], win[0].t)
        common = dict(value=med, gated=True, fp=fp, security=sec, cloned=False)
        if med >= P.notice_rssi_min:
            # tier one: a notice, gated by a fixed signal level only (never tuned away)
            out.append(Evidence("new_same_ssid_bssid", self.wid, bssid, now, first, P.w_new,
                                f"home SSID from a new BSSID at {med:.0f} dBm, first seen after learning",
                                "home SSID only from the home's access points and known neighbours",
                                value=med, fp=fp, security=sec, cloned=False))
        # a near-copy of the home access point's elements from a BSSID that is not the home's
        blob = self.foreign_blob.get(bssid)
        if blob is not None and self.state.home_elements:
            mine = F.static_elements(blob)
            same, total = max((F.copy_fraction(h, mine) for h in self.state.home_elements.values()),
                              key=lambda x: x[0] / x[1] if x[1] else 0.0)
            frac = same / total if total else 0.0
            if frac >= P.copy_min:
                out.append(Evidence("element_copy", self.wid, bssid, now, first, round(P.w_copy * frac, 3),
                                    f"{same} of {total} static beacon elements identical to the home access point",
                                    "a neighbour's router sends its own elements", **common))
        # stronger than every neighbouring network heard while learning
        if self.neighbour_ceiling is not None and med > self.neighbour_ceiling + P.prox_margin_db:
            out.append(Evidence("stronger_than_neighbours", self.wid, bssid, now, first, P.w_prox,
                                f"new transmitter at {med:.0f} dBm, stronger than every neighbouring network",
                                f"neighbouring networks at most {self.neighbour_ceiling:.0f} dBm", **common))
        weak = [o for o in win if o.weak]
        if len(weak) >= P.rsn_min_frames:
            sec_w = _mode([o.sec for o in weak])
            out.append(Evidence("rsn_downgrade", self.wid, bssid, now, first, P.w_rsn,
                                self.secd.get(sec_w, sec_w), F.expected_security(self.state.mode),
                                value=med, gated=True, fp=fp, security=sec_w, cloned=False))
        return out

    # ------------------------------------------------------------------ for the vector check
    def window_obs(self, bssid: str, since: float) -> list:
        tr = self.home_tracks.get(bssid)
        if tr is None or tr.is_self or tr.profile is None:
            return []
        return [o for o in tr.obs if o.t >= since]

    def profile(self, bssid: str) -> Optional[LinkProfile]:
        tr = self.home_tracks.get(bssid)
        return None if tr is None else tr.profile
