"""Benchmark tests. Seeds 9000+ are used here: outside the development (0-39) and evaluation (2000-2149) ranges."""
import json
import subprocess
import sys

import pytest

from bench import jobs
from bench.run import attack_outcome, choose, demo_jobs, exposure_days, readiness_accuracy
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
    rows = [{"feasible": True, "mean_detection": 0.8, "theta": t, "theta_downgrade": 0.5, "imp_rssi_min": -70}
            for t in (0.5, 0.6, 0.7)]
    rows.append({"feasible": True, "mean_detection": 0.7, "theta": 0.9, "theta_downgrade": 0.5, "imp_rssi_min": -70})
    rows.append({"feasible": False, "mean_detection": 0.95, "theta": 0.5, "theta_downgrade": 0.5, "imp_rssi_min": -82})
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
    assert out["truth"]["attack"]["cloned"] is True


def test_demo_plan_has_20_homes_and_a_shared_building_attacker():
    js = demo_jobs(Params().to_dict())
    assert len(js) == 20
    assert len({j["run_kw"]["home_id"] for j in js}) == 20
    b7 = [j for j in js if j["run_kw"]["building_id"] == "bldg-07" and j["scenario"].startswith("A")]
    assert len(b7) >= 3 and len({json.dumps(j["run_kw"]["attacker"], sort_keys=True) for j in b7}) == 1
    assert all(5000 <= j["seed"] < 5020 for j in js)


def test_readiness_accuracy_full_when_access_point_offers_everything():
    acc = readiness_accuracy()
    assert acc["WPA3-transition (SAE-EXT offered)"]["caps_exact"] == 1.0
    assert acc["WPA2"]["per_cap"]["sae"] < 1.0


def test_grid_recording_matches_live_consensus_at_each_threshold(tmp_path):
    r = simulate("A1", 9004, str(tmp_path))
    home = json.load(open(r["home"]))
    wids = ["gw", "node-1"]
    res = run_home(home, {w: PcapSource(r["pcaps"][w], w) for w in wids}, Params(), record_evidence=True)
    grid = jobs.grid_from_log(home, wids, res.evidence_log, Params(), [0.5, 0.7, 0.9], [-80.0, -65.0])
    for thr in (0.5, 0.7, 0.9):
        for gate in (-80.0, -65.0):
            P = Params().with_tuned(theta=thr, theta_downgrade=thr, imp_rssi_min=gate)
            live = sorted((e["type"], e["subject_bssid"], jobs._decision_t(e)) for e in jobs.replay(home, wids, res.evidence_log, P))
            assert sorted(grid[f"{thr:.2f}|{gate:.0f}"]) == live, (thr, gate)
