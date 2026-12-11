"""Consensus: fuse evidence from all witnesses of one home into a score and a decision.

* Evidence older than `evidence_window_s` is dropped.
* Evidence about unknown BSSIDs (gated) counts only if the transmitter's median
  signal reaches `imp_rssi_min` (a far neighbour that happens to share the SSID
  stays below it).
* Per check the strongest item counts; checks combine as independent
  indications: score = 1 - prod(1 - w).
* Twin checks and downgrade checks are scored separately and give
  `twin_detected` and `downgrade_attempt` events. A twin that uses one of the home's
  BSSIDs is decided with `theta`.
* A BSSID of its own that advertises the home SSID is handled in two tiers
  (design section 14). From the radio alone it cannot be told from a same-name
  neighbour, so its first sight after learning raises one **notice**: a
  `twin_detected` event with severity `warning` and `bssid_cloned` false, once per
  BSSID per home, ever. An **alarm** (severity `critical`) needs evidence of harm
  (`spoofed_deauth`, `client_capture`, `rsn_downgrade`, `element_copy`) scored
  against `theta_alarm`. A notice that escalates keeps its notice; the alarm is a
  separate event.
* One alarm event per type per incident. An incident ends after `incident_quiet_s`
  without evidence.

The cross-witness form of `rssi_geometry` is computed here: the same frame
(same BSSID, sequence number and beacon timestamp) heard by two or more
witnesses gives a signal vector, compared with each witness's learned level.
"""
from __future__ import annotations

import hashlib
from collections import Counter, deque
from typing import Optional

from . import events as E
from . import features as F
from .params import Params
from .pseudonym import device_id
from .witness import (DOWNGRADE_CHECKS, HARM_CHECKS, NOTICE_CHECKS, NOTICE_CONTEXT, TWIN_CHECKS, Evidence,
                      HomeState, Witness)


class Incident:
    def __init__(self, subject: str, t: float):
        self.subject = subject
        self.start = t
        self.first_t = float("inf")
        self.last_t = t
        self.emitted: set[str] = set()
        self.witnesses: set[str] = set()


def _score(items: list[Evidence]) -> float:
    best: dict[str, float] = {}
    for e in items:
        best[e.check] = max(best.get(e.check, 0.0), e.weight)
    s = 1.0
    for w in best.values():
        s *= (1.0 - w)
    return 1.0 - s


def _mode(xs):
    xs = [x for x in xs if x]
    return Counter(xs).most_common(1)[0][0] if xs else None


def attacker_fingerprint(fp: Optional[str], security: Optional[str], subject: str, cloned: bool) -> str:
    """Stable hash of what the transmitter chose to send: element layout and content, security,
    and its own address when it did not clone one of the home's."""
    key = f"{fp or 'none'}|{security or 'none'}|{'cloned' if cloned else subject}"
    return "fp-" + hashlib.sha1(key.encode()).hexdigest()[:8]


class Consensus:
    def __init__(self, state: HomeState, witnesses: dict[str, Witness], P: Params):
        self.state = state
        self.witnesses = witnesses
        self.P = P
        self.buf: deque = deque()
        self.incidents: dict[str, Incident] = {}
        self.noticed: set[str] = set()        # BSSIDs that already raised their notice (once per home, ever)
        self.decisions: list[dict] = []

    # ------------------------------------------------------------------ evidence
    def add(self, items: list[Evidence]) -> None:
        self.buf.extend(items)

    def _passes(self, e: Evidence) -> bool:
        return not e.gated or (e.value is not None and e.value >= self.P.imp_rssi_min)

    # ------------------------------------------------------------------ cross-witness signal vectors
    def vector_evidence(self, now: float) -> list[Evidence]:
        P = self.P
        since = now - P.window_s
        out = []
        for bssid in self.state.bssids:
            per = {}
            for wid, w in self.witnesses.items():
                obs = w.window_obs(bssid, since)
                prof = w.profile(bssid)
                if obs and prof is not None and prof.rssi_mu is not None:
                    per[wid] = (obs, prof)
            if len(per) < 2:
                continue
            joined: dict = {}
            for wid, (obs, prof) in per.items():
                sig = max(prof.rssi_sigma, P.vec_sigma_floor_db)
                for o in obs:
                    if o.rssi is None or o.tsf is None:
                        continue
                    joined.setdefault((o.seq, o.tsf), []).append((o.t, wid, o.rssi, prof.rssi_mu, sig))
            rows = []
            for key, hits in joined.items():
                if len(hits) < 2:
                    continue
                z2 = sum(((r - mu) / s) ** 2 for _, _, r, mu, s in hits)
                worst = max(hits, key=lambda h: abs(h[2] - h[3]) / h[4])
                dev = (z2 / (P.vec_z2_per_dim * len(hits))) ** 0.5  # 1.0 = threshold
                rows.append((min(h[0] for h in hits), dev > 1.0, worst[1], hits, dev))
            if not rows:
                continue
            rows.sort(key=lambda r: r[0])
            st = F.interleave_stats([r[4] for r in rows], 1.0)
            n_out = st.n_out
            if (n_out < P.vec_min_out or st.n_in < P.vec_min_in or st.alternations < P.vec_min_alt
                    or st.isolated < P.rssi_min_isolated or st.neighbour_in_dev > P.rssi_nb_frac):
                continue
            outs = [r for r in rows if r[1]]
            wid = _mode([r[2] for r in outs])
            wids = sorted(per)
            med = {}
            for w in wids:
                vals = sorted(h[2] for r in outs for h in r[3] if h[1] == w)
                med[w] = vals[len(vals) // 2] if vals else None
            obs_s = "/".join("-" if med[w] is None else f"{med[w]:.0f}" for w in wids)
            exp_s = "/".join(f"{per[w][1].rssi_mu:.0f}" for w in wids)
            tol = max(max(per[w][1].rssi_sigma, P.vec_sigma_floor_db) for w in wids)
            out.append(Evidence("rssi_geometry", wid, bssid, now, F.sustained_start([r[0] for r in outs]), round(P.w_vec * min(1.0, n_out / P.vec_full), 3),
                                observed=f"signal vector {obs_s} dBm at {'/'.join(wids)}",
                                expected=f"{exp_s} dBm +/- {tol:.0f} at {'/'.join(wids)}"))
        return out

    # ------------------------------------------------------------------ decisions
    def classify(self, subject: str, items: list[Evidence]) -> list[tuple]:
        """Alarm candidates for one subject: [(class, event type, score, evidence used)].
        Class "C": twin on a home BSSID (`theta`); "F": twin with a BSSID of its own, evidence of harm only
        (`theta_alarm`); "D": downgrade (`theta_downgrade`)."""
        if subject in self.state.bssids:
            twin = [e for e in items if e.check in TWIN_CHECKS]
            out = [("C", "twin_detected", _score(twin), twin)]
        else:
            harm = [e for e in items if e.check in HARM_CHECKS]
            out = [("F", "twin_detected", _score(harm), harm)]
        dg = [e for e in items if e.check in DOWNGRADE_CHECKS]
        out.append(("D", "downgrade_attempt", _score(dg), dg))
        return out

    def threshold(self, cls: str) -> float:
        return {"C": self.P.theta, "F": self.P.theta_alarm, "D": self.P.theta_downgrade}[cls]

    def notice_items(self, subject: str, items: list[Evidence]) -> list[Evidence]:
        """Evidence for a notice, if this subject is due one (unknown BSSID, first time in this home)."""
        if subject in self.state.bssids or subject in self.noticed:
            return []
        return [e for e in items if e.check in NOTICE_CHECKS]

    def _gather(self, now: float) -> dict[str, list[Evidence]]:
        P = self.P
        while self.buf and self.buf[0].t < now - P.evidence_window_s:
            self.buf.popleft()
        by_subject: dict[str, list[Evidence]] = {}
        for e in self.buf:
            if self._passes(e):
                by_subject.setdefault(e.subject, []).append(e)
        for s in [s for s, inc in self.incidents.items() if now - inc.last_t > P.incident_quiet_s]:
            del self.incidents[s]
        return by_subject

    def _incident(self, subject: str, items: list[Evidence], now: float) -> Incident:
        inc = self.incidents.get(subject)
        if inc is None:
            inc = self.incidents[subject] = Incident(subject, now)
        inc.last_t = max(inc.last_t, max(e.t for e in items))
        inc.first_t = min(inc.first_t, min(e.first_t for e in items))
        inc.witnesses.update(e.witness_id for e in items)
        return inc

    def decide(self, now: float) -> list[dict]:
        out = []
        for subject, items in self._gather(now).items():
            inc = self._incident(subject, items, now)
            notice = self.notice_items(subject, items)
            if notice:
                self.noticed.add(subject)
                ctx = [e for e in items if e.check in NOTICE_CONTEXT]
                out.append(self._event("twin_detected", now, inc, notice + ctx, items, _score(notice),
                                       severity="warning", ttd_from=notice))
            for cls, etype, score, used in self.classify(subject, items):
                if score >= self.threshold(cls) and etype not in inc.emitted:
                    inc.emitted.add(etype)
                    out.append(self._event(etype, now, inc, used, items, score))
        self.decisions.extend(out)
        return out

    def _event(self, etype: str, now: float, inc: Incident, used: list[Evidence], all_items: list[Evidence],
               score: float, severity: Optional[str] = None, ttd_from: Optional[list] = None) -> dict:
        best: dict = {}
        for e in used:
            k = (e.check, e.witness_id)
            if k not in best or e.weight > best[k].weight:
                best[k] = e
        evidence = sorted(best.values(), key=lambda e: (-e.weight, e.check, e.witness_id))[:10]
        subject = inc.subject
        cloned = subject in self.state.bssids
        fp = _mode([e.fp for e in all_items if e.check != "client_downgrade"])
        sec = _mode([e.security for e in used]) or _mode([e.security for e in all_items])
        if severity is None:
            # an alarm on a BSSID that is not the home's is always critical: warning is reserved for notices
            severity = "critical" if (score >= self.P.crit_score or not cloned) else "warning"
        if etype == "downgrade_attempt":
            sec = _mode([e.security for e in used if e.check == "rsn_downgrade"]) or sec
        client = _mode([e.client for e in used if e.client])
        home = self.state.home
        return E.incident_event(
            home, etype, t=now, ssid=self.state.ssid, subject_bssid=subject, bssid_cloned=cloned, score=score,
            witnesses_total=len(self.witnesses), witnesses_heard=sorted(inc.witnesses),
            evidence=[e.as_contract() for e in evidence],
            attacker_fp=attacker_fingerprint(fp, sec, subject, cloned),
            time_to_detect_ms=(now - min(e.first_t for e in (ttd_from or used))) * 1000.0,
            advertised_security=sec or "UNKNOWN",
            client_id=device_id(home, client) if client else None,
            severity=severity,
        )
