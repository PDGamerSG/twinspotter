"""Benchmark tests. Seeds 9000+ are used here: outside the development (0-39) and evaluation (3000-3149, 4000-4149)
ranges."""
import json
import subprocess
import sys

import pytest

from bench import jobs
from bench.run import (alarms, attack_outcome, choose, demo_jobs, dev_decisions, exposure_days, main, notices,
                       parse_seeds, readiness_accuracy, summarise)
from bench.stats import percentile, poisson_ci, wilson
from twinspotter_edge.capture import PcapSource
from twinspotter_edge.engine import run_home
from twinspotter_edge.events import validate_event
from twinspotter_edge.params import Params
from twinspotter_sim import simulate


def test_wilson_and_poisson_intervals():
    lo, hi = wilson(90, 100)
    assert lo == pytest.approx(0.8256, abs=1e-3) and hi == pytest.approx(0.9448, abs=1e-3)
    assert wilson(0, 10)[0] == 0.0
    lo, hi = poisson_ci(0)
    assert lo == 0.0 and hi == pytest.approx(3.689, abs=1e-2)
    lo, hi = poisson_ci(5)
    assert lo == pytest.approx(1.6235, abs=1e-2) and hi == pytest.approx(11.668, abs=1e-2)
    assert percentile([1, 2, 3, 4], 50) == 2.5


def test_attack_outcome_requires_attacker_bssid_after_start():
    run = {"truth": {"base_time": 1000.0, "attack": {"start_s": 100.0, "bssid": "aa"}}}
    assert attack_outcome(run, [("twin_detected", "bb", 1200.0)]) == (False, None)
    assert attack_outcome(run, [("twin_detected", "aa", 1050.0)]) == (False, None)
    ok, ttd = attack_outcome(run, [("twin_detected", "aa", 1103.0), ("downgrade_attempt", "aa", 1102.0)])
    assert ok and ttd == pytest.approx(2.0)


def test_choose_prefers_detection_then_plateau_centre():
    base = {"theta_alarm": 0.8, "theta_downgrade": 0.5, "imp_rssi_min": -70}
    rows = [dict(base, feasible=True, mean_detection=0.8, theta=t) for t in (0.5, 0.6, 0.7)]
    rows.append(dict(base, feasible=True, mean_detection=0.7, theta=0.9))
    rows.append(dict(base, feasible=False, mean_detection=0.95, theta=0.5, imp_rssi_min=-82))
    assert choose(rows)["theta"] == 0.6


def test_exposure_counts_monitored_time_only():
    runs = [{"truth": {"duration_s": 600.0}}] * 144
    assert exposure_days(runs) == pytest.approx(144 * 480 / 86400)


def test_replay_reproduces_live_decisions(tmp_path):
    r = simulate("A2", 9001, str(tmp_path))
    home = json.load(open(r["home"]))
    P = Params()
    wids = ["gw", "node-1", "node-2"]
    res = run_home(home, {w: PcapSource(r["pcaps"][w], w) for w in wids}, P, record_evidence=True)
    live = [(e["type"], e["subject_bssid"], e["ts"]) for e in res.events if e["type"] in jobs.INCIDENT_TYPES]
    rep = [(e["type"], e["subject_bssid"], e["ts"]) for e in jobs.replay(home, wids, res.evidence_log, P)]
    assert live and live == rep


def test_cli_on_simulator_output_emits_contract_valid_events(tmp_path):
    r = simulate("A5", 9002, str(tmp_path))
    out = tmp_path / "events.jsonl"
    cmd = [sys.executable, "-m", "twinspotter_edge", "run", "--home", r["home"], "--out", str(out)]
    for w, p in r["pcaps"].items():
        cmd += ["--pcap", f"{w}={p}"]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr
    evs = [json.loads(x) for x in out.read_text().splitlines()]
    assert evs and all(validate_event(e) == [] for e in evs)
    assert {"readiness_report", "heartbeat"} <= {e["type"] for e in evs}


def test_run_job_returns_compact_results():
    out = jobs.run_job({"scenario": "A3", "seed": 9003, "params": Params().to_dict(), "ablations": True})
    assert set(out["deployments"]) == {"gw", "gw+1", "gw+2"}
    d = out["deployments"]["gw+2"]
    assert {"incidents", "readiness", "ablations", "frames", "cpu_s"} <= set(d)
    assert all("notice" in e for e in d["incidents"])
    assert out["truth"]["attack"]["cloned"] is True


def test_demo_plan_has_20_homes_and_a_shared_building_attacker():
    js = demo_jobs(Params().to_dict())
    assert len(js) == 20
    assert len({j["run_kw"]["home_id"] for j in js}) == 20
    b7 = [j for j in js if j["run_kw"]["building_id"] == "bldg-07" and j["scenario"].startswith("A")]
    assert len(b7) >= 3 and len({json.dumps(j["run_kw"]["attacker"], sort_keys=True) for j in b7}) == 1
    assert all(5000 <= j["seed"] < 5020 for j in js)
    b3 = [j for j in js if j["run_kw"]["building_id"] == "bldg-03"]
    assert [j["scenario"] for j in b3] == ["A7"] * 3
    assert len({json.dumps(j["run_kw"]["attacker"], sort_keys=True) for j in b3}) == 1


def test_readiness_accuracy_full_when_access_point_offers_everything():
    acc = readiness_accuracy()
    assert acc["WPA3-transition (SAE-EXT offered)"]["caps_exact"] == 1.0
    assert acc["WPA2"]["per_cap"]["sae"] < 1.0


@pytest.mark.parametrize("scenario,seed", [("A1", 9004), ("A7", 9005)])
def test_grid_recording_matches_live_consensus_at_each_threshold(tmp_path, scenario, seed):
    r = simulate(scenario, seed, str(tmp_path))
    home = json.load(open(r["home"]))
    wids = ["gw", "node-1"]
    res = run_home(home, {w: PcapSource(r["pcaps"][w], w) for w in wids}, Params(), record_evidence=True)
    grid = jobs.grid_from_log(home, wids, res.evidence_log, Params(), [0.5, 0.7, 0.9], [-80.0, -65.0])
    for thr in (0.5, 0.7, 0.9):
        for gate in (-80.0, -65.0):
            P = Params().with_tuned(theta=thr, theta_alarm=thr, theta_downgrade=thr, imp_rssi_min=gate)
            live = jobs.decisions(jobs.replay(home, wids, res.evidence_log, P))
            assert sorted(d[:3] for d in grid[f"{thr:.2f}|{gate:.0f}"]) == sorted(alarms(live)), (thr, gate)
            assert sorted(d[:3] for d in grid["notices"]) == sorted(notices(live)), (thr, gate)


def test_notice_definition_matches_the_cloud():
    ev = {"type": "twin_detected", "severity": "warning", "bssid_cloned": False}
    assert jobs.is_notice(ev)
    assert not jobs.is_notice(dict(ev, severity="critical"))
    assert not jobs.is_notice(dict(ev, bssid_cloned=True))          # a cloned-BSSID warning is an alarm
    assert not jobs.is_notice(dict(ev, type="downgrade_attempt"))


def _run(kind, sc, seed, decs, bssid="aa", dur=600.0):
    truth = {"kind": kind, "duration_s": dur, "base_time": 0.0, "benign_events": [],
             "witness_stats": {}, "attack": None}
    if kind == "attack":
        truth["attack"] = {"start_s": 100.0, "bssid": bssid, "inside_home": True, "tx_power_dbm": 10.0,
                           "cloned": False}
    return {"scenario": sc, "seed": seed, "truth": truth,
            "deployments": {d: {"decisions": decs, "checks_seen": []} for d in jobs.DEPLOYMENTS}}


def test_summary_counts_notices_and_alarms_separately():
    runs = [_run("attack", "A7", 1, [("twin_detected", "aa", 120.0, True), ("twin_detected", "aa", 140.0, False)]),
            _run("attack", "A7", 2, [("twin_detected", "aa", 120.0, True)]),
            _run("benign", "B7", 3, [("twin_detected", "bb", 300.0, True)]),
            _run("benign", "B7", 4, [("twin_detected", "bb", 300.0, True), ("downgrade_attempt", "bb", 310.0, False)])]
    s = summarise(runs, lambda r, dep: r["deployments"][dep]["decisions"])
    assert s["detection"]["A7|gw"]["detected"] == 1 and s["notice_rate"]["A7|gw"]["noticed"] == 2
    assert s["false_alarms"]["B7|gw"]["alarms"] == 1
    nt = s["benign_notices"]["B7|gw"]
    assert nt["notices"] == 2 and nt["runs_with_notice"] == 2 and nt["per_day"] > 0


def test_dev_decisions_pick_each_class_at_its_own_threshold():
    grid = {"notices": [("twin_detected", "ff", 5.0, "N")],
            "0.60|-73": [("twin_detected", "home", 1.0, "C"), ("twin_detected", "ff", 2.0, "F")],
            "0.90|-73": [("downgrade_attempt", "ff", 3.0, "D")]}
    r = {"deployments": {"gw": {"grid": grid}}}
    got = dev_decisions(r, "gw", {"theta": 0.6, "theta_alarm": 0.9, "theta_downgrade": 0.9, "imp_rssi_min": -73.0})
    assert got == [("twin_detected", "home", 1.0, False), ("downgrade_attempt", "ff", 3.0, False),
                   ("twin_detected", "ff", 5.0, True)]


def test_evaluation_seed_ranges_are_configurable_and_used_ones_refused():
    assert parse_seeds("4000-4149") == list(range(4000, 4150))
    for used in ("3000-3149", "3100-3200", "2000-2149"):
        with pytest.raises(SystemExit):
            main(["--eval-seeds", used, "--out", "/nonexistent-never-written"])


def test_earlier_published_results_are_kept_in_the_summary():
    from bench.report import _earlier_published
    text = _earlier_published()
    assert "3000-3149" in text and "kept unchanged" in text
    assert "\n### TwinSpotter edge benchmark" in text and "\n#### 1. Evaluation protocol" in text
