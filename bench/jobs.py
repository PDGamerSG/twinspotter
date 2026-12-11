"""Benchmark worker jobs. Each job simulates one run into a temporary directory,
runs the engine on the capture files for each deployment, and returns compact results."""
from __future__ import annotations

import json
import shutil
import tempfile
import time
from datetime import datetime, timezone

from twinspotter_edge.capture import PcapSource
from twinspotter_edge.consensus import Consensus
from twinspotter_edge.engine import run_home
from twinspotter_edge.events import hashed_id
from twinspotter_edge.params import Params
from twinspotter_edge.witness import HomeState
from twinspotter_sim import build_run, write_run

DEPLOYMENTS = {"gw": ["gw"], "gw+1": ["gw", "node-1"], "gw+2": ["gw", "node-1", "node-2"]}
INCIDENT_TYPES = ("twin_detected", "downgrade_attempt")


def is_notice(ev: dict) -> bool:
    """The cloud's definition, used everywhere in the benchmark: a `twin_detected` event with severity `warning`
    on a BSSID that is not one of the home's. Every other incident event is an alarm."""
    return ev["type"] == "twin_detected" and ev["severity"] == "warning" and ev["bssid_cloned"] is False
# ablations: what if the attacker could hide some properties perfectly
ABLATIONS = {
    "no_seq_clock": ("seq_interleave", "skew_bimodal"),
    "signal_only": ("seq_interleave", "skew_bimodal", "ie_mismatch"),
}


def replay(home: dict, witnesses: list, log: list, P: Params, drop: tuple = ()) -> list[dict]:
    """Returns contract events (notices and alarms)."""
    """Re-run consensus on a recorded evidence stream with other thresholds or without some checks."""
    state = HomeState(home, P, learning_until=0.0)
    cons = Consensus(state, {w: None for w in witnesses}, P)
    out = []
    for t, evs in log:
        evs = [e for e in evs if e.check not in drop] if drop else evs
        if evs:
            cons.add(evs)
            out.extend(cons.decide(t))
    return out


class _ScoreRecorder(Consensus):
    """Consensus that records each incident's alarm scores per class instead of deciding.

    Incident lifetime depends only on which evidence passes the signal gate, never on the
    decision thresholds, so one recording gives the exact decisions for every threshold.
    Notices depend on neither (fixed witness gate, never tuned) and are recorded as they fall."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.series: list = []    # (subject, incident start, t, [(class, event type, score)])
        self.notices: list = []   # (subject, t)

    def decide(self, now: float) -> list:
        for subject, items in self._gather(now).items():
            inc = self._incident(subject, items, now)
            if self.notice_items(subject, items):
                self.noticed.add(subject)
                self.notices.append((subject, now))
            self.series.append((subject, inc.start, now,
                                [(cls, etype, score) for cls, etype, score, _ in self.classify(subject, items)]))
        return []


def grid_from_log(home: dict, witnesses: list, log: list, base: Params, thresholds: list, gates: list) -> dict:
    """{"thr|gate": [(type, subject, t, class)]} alarms for every threshold and signal gate, from one recording per
    gate, plus "notices": [(type, subject, t, "N")] (independent of both).
    class: "C" twin alarm on a home BSSID (decided by theta), "F" twin alarm on a BSSID of its own (theta_alarm),
    "D" downgrade alarm (theta_downgrade)."""
    out = {}
    for gate in gates:
        P = base.with_tuned(imp_rssi_min=gate)
        rec = _ScoreRecorder(HomeState(home, P, learning_until=0.0), {w: None for w in witnesses}, P)
        for t, evs in log:
            if evs:
                rec.add(evs)
                rec.decide(t)
        out["notices"] = [("twin_detected", s, t, "N") for s, t in rec.notices]
        for thr in thresholds:
            dec, seen = [], set()
            for subject, start, t, scores in rec.series:
                for cls, typ, sc in scores:
                    key = (subject, start, typ)
                    if sc >= thr and key not in seen:
                        seen.add(key)
                        dec.append((typ, subject, t, cls))
            out[f"{thr:.2f}|{gate:.0f}"] = dec
    return out


def decisions(evs: list) -> list:
    """Compact decisions from contract events: (type, subject, t, notice)."""
    return [(e["type"], e["subject_bssid"], _decision_t(e), is_notice(e)) for e in evs]


def _compact(ev: dict) -> dict:
    return {"type": ev["type"], "subject": ev["subject_bssid"], "ts": ev["ts"], "score": ev["score"],
            "heard": ev["witnesses_heard"], "checks": sorted({e["check"] for e in ev["evidence"]}),
            "fp": ev["attacker_fp"], "ttd_ms": ev["time_to_detect_ms"], "cloned": ev["bssid_cloned"],
            "security": ev["advertised_security"], "severity": ev["severity"], "notice": is_notice(ev)}


def _decision_t(ev: dict) -> float:
    return datetime.strptime(ev["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()


def _truth_summary(truth: dict) -> dict:
    keep = ("scenario", "seed", "kind", "duration_s", "base_time", "security_mode", "attack", "benign_events",
            "witness_stats", "construction", "router_model")
    t = {k: truth.get(k) for k in keep}
    t["benign_events"] = [e for e in truth["benign_events"] if e["type"] not in ("client_roam", "genuine_deauth")]
    t["n_roams"] = sum(1 for e in truth["benign_events"] if e["type"] == "client_roam")
    t["n_genuine_deauth"] = sum(1 for e in truth["benign_events"] if e["type"] == "genuine_deauth")
    return t


def _readiness_check(home: dict, truth: dict, events: list) -> dict:
    rep = next((e for e in events if e["type"] == "readiness_report"), None)
    if rep is None:
        return {}
    by_id = {d["device_id"]: d for d in rep["devices"]}
    n = matched = caps_ok = verdict_ok = 0
    for c in truth["clients"]:
        n += 1
        d = by_id.get(hashed_id(home["home_id"], c["mac"]))
        if d is None:
            continue
        matched += 1
        caps_ok += d["caps"] == c["caps"]
        verdict_ok += d["verdict"] == c["verdict"]
    return {"mode": home["security_mode"], "clients": n, "reported": matched, "caps_exact": caps_ok,
            "verdict_ok": verdict_ok}


def run_job(job: dict) -> dict:
    """job: scenario, seed, construction, grid (list of (threshold, imp)) or params, ablations (bool)."""
    t0 = time.perf_counter()
    run = build_run(job["scenario"], job["seed"], construction=job.get("construction", "brick"),
                    **job.get("run_kw", {}))
    tmp = tempfile.mkdtemp(prefix="twinspotter-bench-")
    try:
        paths = write_run(run, tmp)
        sim_s = time.perf_counter() - t0
        home = json.load(open(paths["home"]))
        truth = json.load(open(paths["truth"]))
        base = Params.from_dict(job["params"]) if job.get("params") else Params()
        out = {"scenario": job["scenario"], "seed": job["seed"], "construction": job.get("construction", "brick"),
               "truth": _truth_summary(truth), "home_id": home["home_id"], "sim_s": sim_s, "deployments": {}}
        for dep, wids in DEPLOYMENTS.items():
            if job.get("only") and dep != job["only"]:
                continue
            sources = {w: PcapSource(paths["pcaps"][w], w) for w in wids}
            res = run_home(home, sources, base, record_evidence=True)
            d = {"frames": res.frames, "frames_read": sum(s.frames_read for s in sources.values()),
                 "cpu_s": res.cpu_s, "wall_s": res.wall_s, "capture_s": res.capture_s,
                 "checks_seen": sorted({e.check for _, evs in res.evidence_log for e in evs})}
            if job.get("grid"):
                thresholds, gates = job["grid"]
                d["grid"] = grid_from_log(home, wids, res.evidence_log, base, thresholds, gates)
            else:
                inc = [e for e in res.events if e["type"] in INCIDENT_TYPES]
                d["incidents"] = [dict(_compact(e), t=_decision_t(e)) for e in inc]
                d["readiness"] = _readiness_check(home, truth, res.events)
                d["event_bytes"] = {e["type"]: len(json.dumps(e, separators=(",", ":"))) for e in res.events}
                if job.get("ablations"):
                    d["ablations"] = {}
                    for name, drop in ABLATIONS.items():
                        d["ablations"][name] = decisions(replay(home, wids, res.evidence_log, base, drop))
                if job.get("alt_params"):
                    alt = Params.from_dict(job["alt_params"])
                    d.setdefault("ablations", {})["sensitive_point"] = decisions(replay(home, wids, res.evidence_log, alt))
                if job.get("keep_events"):
                    d["events"] = res.events
            out["deployments"][dep] = d
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def resource_job(job: dict) -> dict:
    """Engine resource use in a fresh process (laptop measurement)."""
    import resource
    import sys
    import tracemalloc

    def rss():
        r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return r / (1024 * 1024) if sys.platform == "darwin" else r / 1024

    run = build_run(job["scenario"], job["seed"])
    tmp = tempfile.mkdtemp(prefix="twinspotter-res-")
    try:
        paths = write_run(run, tmp)
        home = json.load(open(paths["home"]))
        P = Params.from_dict(job["params"])
        wids = DEPLOYMENTS[job["deployment"]]
        rss0 = rss()
        sources = {w: PcapSource(paths["pcaps"][w], w) for w in wids}
        res = run_home(home, sources, P)
        rss1 = rss()
        tracemalloc.start()
        sources = {w: PcapSource(paths["pcaps"][w], w) for w in wids}
        run_home(home, sources, P)
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        return {"scenario": job["scenario"], "seed": job["seed"], "deployment": job["deployment"],
                "frames": res.frames, "capture_s": res.capture_s, "cpu_s": res.cpu_s, "wall_s": res.wall_s,
                "rss_before_mb": rss0, "rss_peak_mb": rss1, "py_alloc_peak_mb": peak / 1e6}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
