"""TwinSpotter benchmark.

    python -m bench.run --eval-seeds 4000-4149   full run: development seeds, tuning and freezing, then the
                                                 evaluation seeds, once
    python -m bench.run --dev-only --out DIR    development seeds and tuning only (no evaluation seed is simulated)
    python -m bench.run --quick                 small seed sets, for a fast check of the pipeline

Evaluation seed ranges that earlier published runs used (2000-2149, 3000-3149) are refused.

Steps:
1. Development seeds: simulate, run the engine for three deployments, replay consensus
   over a threshold grid.
2. Tune the consensus thresholds on development seeds only, then freeze them
   (bench/results/frozen_params.json). Alarms count; notices (first sight of a new same-SSID
   BSSID) are reported but never count against the false-alarm budget.
3. Evaluation seeds (never used in tuning) with the frozen thresholds, plus ablations.
4. Sensitivity: lighter wall construction, evaluation seeds, attack scenarios A2-A4.
5. Readiness parsing accuracy on the synthetic device-profile set.
6. Engine resource use in fresh processes (laptop measurements).
7. Demo events for the cloud: 20 simulated homes.

Every number this produces is a simulation result or a laptop measurement.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import platform
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from concurrent.futures.process import BrokenProcessPool
from datetime import datetime, timezone

from twinspotter_edge import events as E
from twinspotter_edge.capture import parse_frame
from twinspotter_edge.params import TUNED, Params
from twinspotter_edge.readiness import parse_assoc, verdict
from twinspotter_sim import ATTACKS, BENIGN, build_run, write_run
from twinspotter_sim import devices as D
from twinspotter_sim.frames import assoc_template, radiotap_header
from twinspotter_sim.simulate import LEARNING_S

from . import jobs
from .jobs import DEPLOYMENTS
from .stats import percentile, poisson_ci, wilson

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results")
THRESHOLDS = [round(0.50 + 0.05 * i, 2) for i in range(10)]          # 0.50 .. 0.95
IMP_GATES = [-82.0, -79.0, -76.0, -73.0, -70.0, -67.0, -64.0, -61.0]  # dBm
FA_TARGET_PER_DAY = 1.0
DEFAULT_EVAL = (4000, 4149)
USED_EVAL = [(2000, 2149), (3000, 3149)]   # earlier published evaluations: never reused
# A second operating point, chosen by the same rule on development seeds with a looser false-alarm budget.
# It is reported next to the main one to show what catching more costs; the main point is the product default.
FA_TARGET_SENSITIVE = 5.0


def _load_earlier(out_dir: str):
    p = os.path.join(out_dir, "earlier_design_results.json")
    if not os.path.exists(p):
        p = os.path.join(RESULTS, "earlier_design_results.json")
    return json.load(open(p)) if os.path.exists(p) else None


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def pool_map(fn, items, workers, retries: int = 2):
    """Map over a spawn-context process pool; jobs lost to a dead worker are retried in a fresh pool."""
    results: dict = {}
    todo = list(range(len(items)))
    for attempt in range(retries + 1):
        if not todo:
            break
        failed = []
        with ProcessPoolExecutor(max_workers=workers, mp_context=mp.get_context("spawn")) as ex:
            futs = {ex.submit(fn, items[i]): i for i in todo}
            for fut in as_completed(futs):
                i = futs[fut]
                try:
                    results[i] = fut.result()
                except BrokenProcessPool:
                    failed.append(i)
                    continue
                if len(results) % 100 == 0 or len(results) == len(items):
                    log(f"  {len(results)}/{len(items)} runs")
        if failed:
            log(f"  {len(failed)} jobs lost to a dead worker; retrying (attempt {attempt + 1})")
        todo = sorted(failed)
    if todo:
        raise RuntimeError(f"{len(todo)} jobs failed after {retries} retries")
    return [results[i] for i in range(len(items))]


# ============================================================================ scoring helpers

def alarms(decisions: list) -> list:
    """(type, subject, t[, notice]) -> alarms only, as (type, subject, t)."""
    return [d[:3] for d in decisions if not (len(d) > 3 and d[3] is True)]


def notices(decisions: list) -> list:
    return [d[:3] for d in decisions if len(d) > 3 and d[3] is True]


def attack_outcome(run: dict, decisions: list) -> tuple[bool, float | None]:
    """decisions: [(type, subject, t)]. Detected if an event names the attacker's BSSID at or after the start.
    Callers pass alarms or notices, never both mixed."""
    a = run["truth"]["attack"]
    start = run["truth"]["base_time"] + a["start_s"]
    hits = [t for typ, subj, t in decisions if subj == a["bssid"] and t >= start - 1.0]
    if not hits:
        return False, None
    return True, min(hits) - start


def other_incidents(run: dict, decisions: list) -> int:
    a = run["truth"]["attack"]
    start = run["truth"]["base_time"] + a["start_s"]
    return sum(1 for typ, subj, t in decisions if not (subj == a["bssid"] and t >= start - 1.0))


def exposure_days(runs: list) -> float:
    """Monitored time after the learning window, in days."""
    return sum(max(0.0, r["truth"]["duration_s"] - LEARNING_S) for r in runs) / 86400.0


def evaluate_grid(dev: list, fa_target: float = FA_TARGET_PER_DAY) -> list[dict]:
    """Every (theta, theta_alarm, theta_downgrade, imp_rssi_min) on development runs. Alarms only: notices are
    not tuned and do not count against the false-alarm budget.

    Twin alarms on home BSSIDs depend only on theta, twin alarms on other BSSIDs only on theta_alarm,
    downgrade alarms only on theta_downgrade (all given the gate), so outcomes are precomputed per class."""
    att = [r for r in dev if r["truth"]["kind"] == "attack"]
    ben = [r for r in dev if r["truth"]["kind"] == "benign"]
    days = exposure_days(ben)
    classes = ("C", "F", "D")
    # hits[(dep, gate, cls, thr)] -> list of bools over attack runs; fa[(dep, gate, cls, thr)] -> count
    hits, fa = {}, {}
    for dep in DEPLOYMENTS:
        for gate in IMP_GATES:
            for thr in THRESHOLDS:
                key = f"{thr:.2f}|{gate:.0f}"
                for cls in classes:
                    hits[(dep, gate, cls, thr)] = [
                        attack_outcome(r, [d[:3] for d in r["deployments"][dep]["grid"][key] if d[3] == cls])[0] for r in att]
                    fa[(dep, gate, cls, thr)] = sum(
                        sum(1 for d in r["deployments"][dep]["grid"][key] if d[3] == cls) for r in ben)
    sc_idx = {sc: [i for i, r in enumerate(att) if r["scenario"] == sc] for sc in ATTACKS}
    sc_idx = {sc: v for sc, v in sc_idx.items() if v}
    rows = []
    for gate in IMP_GATES:
        for thr in THRESHOLDS:
            for thr_f in THRESHOLDS:
                for thr_dg in THRESHOLDS:
                    det, fa_day, fa_n = {}, {}, {}
                    for dep in DEPLOYMENTS:
                        hc, hf, hd = hits[(dep, gate, "C", thr)], hits[(dep, gate, "F", thr_f)], hits[(dep, gate, "D", thr_dg)]
                        for sc, idx in sc_idx.items():
                            det[f"{sc}|{dep}"] = sum(1 for i in idx if hc[i] or hf[i] or hd[i]) / max(1, len(idx))
                        fa_n[dep] = fa[(dep, gate, "C", thr)] + fa[(dep, gate, "F", thr_f)] + fa[(dep, gate, "D", thr_dg)]
                        fa_day[dep] = fa_n[dep] / days
                    rows.append({"theta": thr, "theta_alarm": thr_f, "theta_downgrade": thr_dg, "imp_rssi_min": gate,
                                 "mean_detection": sum(det.values()) / len(det), "detection": det,
                                 "false_alarms": fa_n, "fa_per_day": fa_day,
                                 "feasible": max(fa_day.values()) <= fa_target})
    return rows


def _centre(values: list) -> float:
    v = sorted(set(values))
    return v[(len(v) - 1) // 2]


def choose(rows: list) -> dict:
    """Highest development detection among feasible points. When several points tie, take the centre of
    the tied plateau in each dimension (theta, theta_alarm, theta_downgrade, then the signal gate), which keeps
    the most margin on both sides of the choice."""
    feas = [r for r in rows if r["feasible"]] or rows
    best = max(round(r["mean_detection"], 6) for r in feas)
    tied = [r for r in feas if round(r["mean_detection"], 6) == best]
    th = _centre([r["theta"] for r in tied])
    tied = [r for r in tied if r["theta"] == th]
    tf = _centre([r["theta_alarm"] for r in tied])
    tied = [r for r in tied if r["theta_alarm"] == tf]
    td = _centre([r["theta_downgrade"] for r in tied])
    tied = [r for r in tied if r["theta_downgrade"] == td]
    imp = _centre([r["imp_rssi_min"] for r in tied])
    return next(r for r in tied if r["imp_rssi_min"] == imp)


# ============================================================================ evaluation metrics

def _incident_decisions(r: dict, dep: str) -> list:
    return [(e["type"], e["subject"], e["t"], e["notice"]) for e in r["deployments"][dep]["incidents"]]


def dev_decisions(r: dict, dep: str, tuned: dict) -> list:
    """Decisions of a development run at one tuned point, from its threshold grid: alarms per class, plus notices."""
    g = r["deployments"][dep]["grid"]
    gate = f"{tuned['imp_rssi_min']:.0f}"
    out = [(typ, s, t, True) for typ, s, t, _ in g.get("notices", [])]
    for cls, name in (("C", "theta"), ("F", "theta_alarm"), ("D", "theta_downgrade")):
        out += [(typ, s, t, False) for typ, s, t, c in g[f"{tuned[name]:.2f}|{gate}"] if c == cls]
    return sorted(out, key=lambda d: d[2])


def summarise(runs: list, get, contract_ttd: bool = False) -> dict:
    """Alarms and notices, separately. `get(run, deployment)` -> [(type, subject, t, notice)]."""
    att = [r for r in runs if r["truth"]["kind"] == "attack"]
    ben = [r for r in runs if r["truth"]["kind"] == "benign"]
    out = {"detection": {}, "notice_rate": {}, "ttd": {}, "false_alarms": {}, "benign_notices": {}, "misses": {},
           "other_incidents": {}}
    for sc in sorted({r["scenario"] for r in att}):
        rs = [r for r in att if r["scenario"] == sc]
        for dep in DEPLOYMENTS:
            ok = nt = 0
            ttds, ttd_contract, miss = [], [], []
            others = 0
            for r in rs:
                dec = get(r, dep)
                hit, ttd = attack_outcome(r, alarms(dec))
                nt += attack_outcome(r, notices(dec))[0]
                others += other_incidents(r, alarms(dec))
                if hit:
                    ok += 1
                    ttds.append(ttd)
                    if contract_ttd:
                        a = r["truth"]["attack"]
                        start = r["truth"]["base_time"] + a["start_s"]
                        first = min((e for e in r["deployments"][dep]["incidents"]
                                     if e["subject"] == a["bssid"] and e["t"] >= start - 1 and not e["notice"]),
                                    key=lambda e: e["t"])
                        ttd_contract.append(first["ttd_ms"] / 1000.0)
                else:
                    miss.append(miss_reason(r, dep))
            k = f"{sc}|{dep}"
            lo, hi = wilson(ok, len(rs))
            out["detection"][k] = {"detected": ok, "runs": len(rs), "rate": ok / max(1, len(rs)), "ci95": [lo, hi]}
            lo, hi = wilson(nt, len(rs))
            out["notice_rate"][k] = {"noticed": nt, "runs": len(rs), "rate": nt / max(1, len(rs)), "ci95": [lo, hi]}
            out["ttd"][k] = {"median_s": percentile(ttds, 50), "p95_s": percentile(ttds, 95),
                             "contract_median_s": percentile(ttd_contract, 50),
                             "contract_p95_s": percentile(ttd_contract, 95), "n": len(ttds)}
            out["misses"][k] = miss
            out["other_incidents"][k] = others
    for sc in sorted({r["scenario"] for r in ben}):
        rs = [r for r in ben if r["scenario"] == sc]
        days = exposure_days(rs)
        for dep in DEPLOYMENTS:
            n = m = with_notice = 0
            examples = []
            for r in rs:
                dec = get(r, dep)
                al, no = alarms(dec), notices(dec)
                n += len(al)
                m += len(no)
                with_notice += bool(no)
                if al:
                    ex = {"seed": r["seed"], "events": list(r["truth"]["benign_events"]),
                          "n_genuine_deauth": r["truth"].get("n_genuine_deauth", 0)}
                    if contract_ttd:
                        ex["checks"] = sorted({c for e in r["deployments"][dep]["incidents"] if not e["notice"]
                                               for c in e["checks"]})
                    examples.append(ex)
            lo, hi = poisson_ci(n)
            out["false_alarms"][f"{sc}|{dep}"] = {"alarms": n, "runs": len(rs), "days": days, "per_day": n / days,
                                                  "ci95_per_day": [lo / days, hi / days], "examples": examples[:5]}
            lo, hi = poisson_ci(m)
            out["benign_notices"][f"{sc}|{dep}"] = {"notices": m, "runs": len(rs), "runs_with_notice": with_notice,
                                                    "days": days, "per_day": m / days,
                                                    "ci95_per_day": [lo / days, hi / days]}
    return out


def summarise_eval(runs: list, key: str = "incidents") -> dict:
    if key == "incidents":
        return summarise(runs, _incident_decisions, contract_ttd=True)
    return summarise(runs, lambda r, dep: [tuple(x) for x in r["deployments"][dep]["ablations"][key]])


def miss_reason(run: dict, dep: str) -> dict:
    a = run["truth"]["attack"]
    ws = run["truth"]["witness_stats"]
    active = DEPLOYMENTS[dep]
    heard = {w: ws.get(w, {}).get("twin_frames", 0) for w in active}
    rssi = {w: ws.get(w, {}).get("twin_rssi_median") for w in active}
    checks = run["deployments"][dep]["checks_seen"]
    if max(heard.values()) == 0:
        reason = "not heard by any witness of this deployment"
    elif max(heard.values()) < 20:
        reason = "heard only a few frames (signal near the sensitivity floor)"
    elif not checks:
        reason = "heard, but no check produced evidence"
    else:
        reason = "heard, evidence below the decision threshold"
    return {"seed": run["seed"], "reason": reason, "inside_home": a["inside_home"], "tx_power_dbm": a["tx_power_dbm"],
            "heard_frames": heard, "rssi_median": rssi, "checks_seen": checks, "cloned": a["cloned"],
            "matched_witness": a.get("matched_witness"), "client_captured": a.get("client_captured"),
            "deauth_bursts": len(a.get("deauth_bursts") or []), "elements_copied": a.get("elements_copied"),
            "advertised_mode": a.get("advertised_mode")}


# ============================================================================ readiness accuracy

AP_OFFERS = {
    "WPA3-transition (SAE-EXT offered)": ("WPA3-transition", (2, 8, 24), (4, 9)),
    "WPA3-transition": ("WPA3-transition", (2, 8), (4,)),
    "WPA3 (SAE-EXT offered)": ("WPA3", (8, 24), (4, 9)),
    "WPA2": ("WPA2", (2,), (4,)),
}


def readiness_accuracy() -> dict:
    out = {}
    import random
    rnd = random.Random(42)
    for label, (mode, akms, pw) in AP_OFFERS.items():
        n = caps_ok = verdict_ok = gen_ok = vendor_ok = 0
        per_cap = {k: 0 for k in E.CAP_KEYS}
        wrong = []
        for prof in D.DEVICE_PROFILES:
            if mode == "WPA3" and not prof.caps["sae"]:
                continue  # cannot join a WPA3-only network at all
            for _ in range(3):
                mac = (prof.oui + ":" + ":".join(f"{rnd.randrange(256):02x}" for _ in range(3))) if prof.oui else \
                    ":".join(f"{(rnd.randrange(256) | 2) & 0xFE if i == 0 else rnd.randrange(256):02x}" for i in range(6))
                akm, cipher = D.client_choice(prof, akms, pw)
                body = assoc_template(mac, "a4:91:b1:00:00:01", D.assoc_elements(prof, "Home", akm, cipher)).render(1, 0)
                f = parse_frame(radiotap_header(1, 5180, -50) + body, 0.0, "gw")
                rec = parse_assoc(f)
                n += 1
                caps_ok += rec.caps == prof.caps
                for k in E.CAP_KEYS:
                    per_cap[k] += rec.caps[k] == prof.caps[k]
                verdict_ok += verdict(rec.caps) == prof.verdict
                gen_ok += rec.wifi_gen == prof.wifi_gen
                vendor_ok += rec.vendor == prof.vendor or (prof.wps is not None and rec.vendor == prof.wps[0])
                if rec.caps != prof.caps and prof.key not in wrong:
                    wrong.append(prof.key)
        out[label] = {"devices": n, "caps_exact": caps_ok / n, "verdict": verdict_ok / n, "wifi_gen": gen_ok / n,
                      "vendor": vendor_ok / n, "per_cap": {k: v / n for k, v in per_cap.items()},
                      "profiles_with_wrong_caps": wrong}
    return out


# ============================================================================ demo events

DEMO_BASE = datetime(2026, 12, 11, 10, 0, 0, tzinfo=timezone.utc).timestamp()


def demo_jobs(params: dict) -> list[dict]:
    """20 simulated homes. bldg-07: one cloned-BSSID attacker across six homes. bldg-03: one active twin with its
    own BSSID across three homes (notices, and alarms where it deauthenticates or captures a client). Single homes
    include a passive own-BSSID twin and a genuine new same-name neighbour (notices only, expected)."""
    a2 = {"skew_ppm": -6.2, "mac": "00:c0:ca:5e:71:aa", "seq_lambda": 0.1, "naive_full_power": False}
    a7 = {"skew_ppm": 14.3, "mac": "00:c0:ca:91:0b:3c", "seq_lambda": 0.05, "naive_full_power": False,
          "twin_mode": "WPA3-transition", "twin_copy": True}
    plan = []
    for i in range(6):
        plan.append(("A2", "bldg-07", a2, i * 420.0))
    plan += [("B0", "bldg-07", None, 0.0), ("B5", "bldg-07", None, 600.0)]
    for i in range(3):
        plan.append(("A7", "bldg-03", a7, 3600.0 + i * 300.0))
    plan += [("A4", "bldg-12", None, 1800.0), ("A6", "bldg-12", None, 2400.0)]
    plan += [(s, None, None, 900.0 * k) for k, s in enumerate(["B0", "B1", "B2", "B4", "B7", "A1", "B6"])]
    out = []
    for i, (sc, bldg, hw, offset) in enumerate(plan):
        kw = {"home_id": f"home-{101 + i:04d}", "building_id": bldg, "base_time": DEMO_BASE + offset}
        if hw is not None:
            kw["attacker"] = hw
        if bldg == "bldg-07":
            kw.update(home_model="R1", security_mode="WPA3-transition")
        if bldg == "bldg-03":
            kw.update(home_model="R2", security_mode="WPA3-transition")
        out.append({"scenario": sc, "seed": 5000 + i, "params": params, "run_kw": kw, "keep_events": True,
                    "only": "gw+2"})
    return out


# ============================================================================ main

def write_demo(P: Params, out_dir: str, workers: int) -> tuple[list, list, list]:
    """Simulate the 20 demo homes (seeds 5000-5019) with frozen parameters and write demo_events.jsonl."""
    log("demo events: 20 homes")
    demo = pool_map(jobs.run_job, demo_jobs(P.to_dict()), workers)
    demo_events = []
    for r in demo:
        demo_events.extend(r["deployments"]["gw+2"]["events"])
    demo_events.sort(key=lambda e: (e["ts"], e["home_id"], e["type"]))
    bad = [(e["type"], E.validate_event(e)) for e in demo_events if E.validate_event(e)]
    with open(os.path.join(out_dir, "demo_events.jsonl"), "w") as f:
        for e in demo_events:
            f.write(E.dumps(e) + "\n")
    demo_info = []
    for r in demo:
        evs = r["deployments"]["gw+2"]["events"]
        inc = [e for e in evs if e["type"] in jobs.INCIDENT_TYPES]
        demo_info.append({"home_id": r["home_id"], "scenario": r["scenario"],
                          "building_id": next(e["building_id"] for e in evs),
                          "incidents": [{"type": e["type"], "attacker_fp": e["attacker_fp"], "ts": e["ts"],
                                         "severity": e["severity"], "notice": jobs.is_notice(e),
                                         "checks": sorted({x["check"] for x in e["evidence"]})} for e in inc],
                          "plan": [p["action"] for e in evs if e["type"] == "readiness_report" for p in e["plan"]]})
    return demo_events, demo_info, bad


def parse_seeds(text: str) -> list:
    lo, _, hi = text.partition("-")
    lo, hi = int(lo), int(hi or lo)
    if hi < lo:
        raise ValueError(f"empty seed range {text}")
    return list(range(lo, hi + 1))


def tune(dev: list) -> tuple[list, dict, dict]:
    rows = evaluate_grid(dev)
    best = choose(rows)
    sens = choose([dict(r, feasible=max(r["fa_per_day"].values()) <= FA_TARGET_SENSITIVE) for r in rows])
    return rows, best, sens


def dev_report(dev: list, tuned: dict) -> dict:
    """Development results at one tuned point: alarms and notices, separately (simulation, development seeds)."""
    return summarise(dev, lambda r, dep: dev_decisions(r, dep, tuned))


def print_dev(rep: dict, tuned: dict) -> None:
    print(f"development results at {tuned} (simulation, development seeds)")
    print("attack scenario | alarm detection gw / gw+1 / gw+2 | notice rate gw / gw+1 / gw+2")
    for sc in ATTACKS:
        if f"{sc}|gw" not in rep["detection"]:
            continue
        al = " / ".join(f"{100 * rep['detection'][f'{sc}|{d}']['rate']:.1f}%" for d in DEPLOYMENTS)
        nt = " / ".join(f"{100 * rep['notice_rate'][f'{sc}|{d}']['rate']:.1f}%" for d in DEPLOYMENTS)
        print(f"  {sc}: {al} | {nt}")
    print("benign scenario | false alarms per day gw / gw+1 / gw+2 | notices per day gw / gw+1 / gw+2")
    for sc in BENIGN:
        if f"{sc}|gw" not in rep["false_alarms"]:
            continue
        fa = " / ".join(f"{rep['false_alarms'][f'{sc}|{d}']['per_day']:.2f} ({rep['false_alarms'][f'{sc}|{d}']['alarms']})"
                        for d in DEPLOYMENTS)
        nt = " / ".join(f"{rep['benign_notices'][f'{sc}|{d}']['per_day']:.2f} ({rep['benign_notices'][f'{sc}|{d}']['notices']})"
                        for d in DEPLOYMENTS)
        print(f"  {sc}: {fa} | {nt}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="bench.run")
    ap.add_argument("--quick", action="store_true", help="small seed sets (pipeline check, not for reporting)")
    ap.add_argument("--eval-seeds", default=f"{DEFAULT_EVAL[0]}-{DEFAULT_EVAL[1]}",
                    help="evaluation seed range, e.g. 4000-4149 (ranges used by earlier published runs are refused)")
    ap.add_argument("--dev-only", action="store_true",
                    help="development seeds and tuning only: no evaluation seed is simulated")
    ap.add_argument("--demo-only", action="store_true",
                    help="only rewrite demo_events.jsonl (seeds 5000-5019) with the parameters in OUT/frozen_params.json")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    ap.add_argument("--out", default=RESULTS)
    a = ap.parse_args(argv)
    t_start = time.time()
    if a.demo_only:
        P = Params.load(os.path.join(a.out, "frozen_params.json"))
        evs, info, bad = write_demo(P, a.out, a.workers)
        log(f"demo-only: {len(evs)} events, {len(bad)} contract problems -> {a.out}")
        return 1 if bad else 0
    if a.quick:
        dev_seeds, eval_seeds = list(range(0, 6)), list(range(1000, 1010))
    else:
        dev_seeds, eval_seeds = list(range(0, 40)), parse_seeds(a.eval_seeds)
        for lo, hi in USED_EVAL:
            if set(eval_seeds) & set(range(lo, hi + 1)):
                ap.error(f"evaluation seeds {lo}-{hi} were used by an earlier published run; choose fresh seeds")
    os.makedirs(a.out, exist_ok=True)
    light_seeds = eval_seeds[:60] if not a.quick else eval_seeds[:6]
    assert not set(dev_seeds) & set(eval_seeds)
    scenarios = BENIGN + ATTACKS
    grid = (THRESHOLDS, IMP_GATES)

    # 1. development runs
    log(f"development: {len(scenarios)} scenarios x {len(dev_seeds)} seeds ({dev_seeds[0]}-{dev_seeds[-1]})")
    dev = pool_map(jobs.run_job, [{"scenario": s, "seed": k, "grid": grid} for s in scenarios for k in dev_seeds], a.workers)

    # 2. tuning on development seeds only
    rows, best, sens = tune(dev)
    tuned = {k: best[k] for k in TUNED}
    P = Params().with_tuned(**tuned)
    dev_main = dev_report(dev, tuned)
    frozen = {"frozen_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "dev_seeds": [dev_seeds[0], dev_seeds[-1]],
              "eval_seeds": None if a.dev_only else [eval_seeds[0], eval_seeds[-1]],
              "objective": (f"maximise mean development alarm detection over attack scenarios {ATTACKS[0]}-{ATTACKS[-1]} and "
                            f"the three deployments, subject to at most {FA_TARGET_PER_DAY:g} false alarm per simulated day "
                            f"per deployment on the development benign runs (notices are reported but do not count "
                            f"against the budget); among tied points, the centre of the tied plateau in each dimension"),
              "grid": {"theta": THRESHOLDS, "theta_alarm": THRESHOLDS, "theta_downgrade": THRESHOLDS, "imp_rssi_min": IMP_GATES},
              "tuned": tuned, "dev_result": {k: best[k] for k in ("mean_detection", "detection", "false_alarms", "fa_per_day")},
              "params": P.to_dict()}
    P_sens = Params().with_tuned(**{k: sens[k] for k in TUNED})
    frozen["sensitive_point"] = {"rule": f"same objective with at most {FA_TARGET_SENSITIVE:g} false alarms per simulated "
                                         f"day per deployment on development benign runs",
                                 "tuned": {k: sens[k] for k in TUNED},
                                 "dev_result": {k: sens[k] for k in ("mean_detection", "detection", "false_alarms", "fa_per_day")}}
    with open(os.path.join(a.out, "frozen_params.json"), "w") as f:
        json.dump(frozen, f, indent=2)
    log(f"frozen: {tuned} (dev mean alarm detection {best['mean_detection']:.3f}, dev FA/day {best['fa_per_day']})")
    print_dev(dev_main, tuned)
    if a.dev_only:
        with open(os.path.join(a.out, "dev_results.json"), "w") as f:
            firing = {}
            for r in dev:
                for dep, d in r["deployments"].items():
                    f_ = firing.setdefault(f"{r['scenario']}|{dep}", {"runs": 0})
                    f_["runs"] += 1
                    for c in d["checks_seen"]:
                        f_[c] = f_.get(c, 0) + 1
            json.dump({"label": "Simulation results on development seeds only (used for tuning).", "frozen": frozen,
                       "check_firing": firing,
                       "dev": {k: v for k, v in dev_main.items() if k != "misses"},
                       "tuning_top": sorted([r for r in rows if r["feasible"]], key=lambda r: -r["mean_detection"])[:10]},
                      f, indent=1, default=float)
        log(f"dev-only: done in {time.time() - t_start:.0f} s -> {a.out} (no evaluation seed was simulated)")
        return 0

    # 3. evaluation seeds with the frozen parameters
    log(f"evaluation: {len(scenarios)} scenarios x {len(eval_seeds)} seeds ({eval_seeds[0]}-{eval_seeds[-1]})")
    ev_runs = pool_map(jobs.run_job, [{"scenario": s, "seed": k, "params": P.to_dict(), "ablations": True,
                                       "alt_params": P_sens.to_dict()}
                                      for s in scenarios for k in eval_seeds], a.workers)
    main_eval = summarise_eval(ev_runs)
    ablations = {name: summarise_eval([r for r in ev_runs if r["truth"]["kind"] == "attack"], key=name)
                 for name in jobs.ABLATIONS}
    sensitive_eval = summarise_eval(ev_runs, key="sensitive_point")
    firing = {}
    for r in ev_runs:
        for dep, d in r["deployments"].items():
            f = firing.setdefault(f"{r['scenario']}|{dep}", {"runs": 0})
            f["runs"] += 1
            for c in d["checks_seen"]:
                f[c] = f.get(c, 0) + 1

    # 4. sensitivity: lighter walls
    log(f"sensitivity: light construction, A2-A4 and A7 x {len(light_seeds)} seeds")
    light = pool_map(jobs.run_job, [{"scenario": s, "seed": k, "params": P.to_dict(), "construction": "light"}
                                    for s in ("A2", "A3", "A4", "A7") for k in light_seeds], a.workers)
    light_eval = summarise_eval(light)

    # 5. readiness
    log("readiness parsing accuracy")
    ready = readiness_accuracy()
    ready_runs = {}
    for r in ev_runs:
        rc = r["deployments"]["gw+2"].get("readiness") or {}
        if rc:
            m = ready_runs.setdefault(rc["mode"], {"clients": 0, "reported": 0, "caps_exact": 0, "verdict_ok": 0})
            for k in m:
                m[k] += rc[k]

    # 6. resources (laptop)
    log("resource use (fresh processes)")
    res_jobs = [{"scenario": "B1", "seed": eval_seeds[0], "deployment": "gw+2", "params": P.to_dict()},
                {"scenario": "A4", "seed": eval_seeds[0], "deployment": "gw+2", "params": P.to_dict()},
                {"scenario": "B0", "seed": eval_seeds[0], "deployment": "gw", "params": P.to_dict()}]
    resources = []
    for j in res_jobs:
        with ProcessPoolExecutor(max_workers=1, mp_context=mp.get_context("spawn")) as ex:
            resources.append(ex.submit(jobs.resource_job, j).result())
    agg = {dep: {"frames": sum(r["deployments"][dep]["frames_read"] for r in ev_runs),
                 "cpu_s": sum(r["deployments"][dep]["cpu_s"] for r in ev_runs),
                 "capture_s": sum(r["deployments"][dep]["capture_s"] for r in ev_runs)} for dep in DEPLOYMENTS}
    sizes = {}
    for r in ev_runs:
        for t, b in r["deployments"]["gw+2"]["event_bytes"].items():
            sizes.setdefault(t, []).append(b)
    inc_sizes = sizes.get("twin_detected", []) + sizes.get("downgrade_attempt", [])
    fa_all = sum(v["alarms"] for k, v in main_eval["false_alarms"].items() if k.endswith("|gw+2"))
    nt_all = sum(v["notices"] for k, v in main_eval["benign_notices"].items() if k.endswith("|gw+2"))
    days_all = exposure_days([r for r in ev_runs if r["truth"]["kind"] == "benign"])
    bytes_day = {"heartbeat_bytes": percentile(sizes.get("heartbeat", []), 50),
                 "readiness_bytes": percentile(sizes.get("readiness_report", []), 50),
                 "incident_bytes": percentile(inc_sizes, 50), "fa_per_day_gw2": fa_all / days_all,
                 "notices_per_day_gw2": nt_all / days_all}
    bytes_day["per_home_per_day"] = (24 * bytes_day["heartbeat_bytes"] + bytes_day["readiness_bytes"]
                                     + (bytes_day["fa_per_day_gw2"] + bytes_day["notices_per_day_gw2"])
                                     * bytes_day["incident_bytes"])

    # 7. demo events
    demo_events, demo_info, bad = write_demo(P, a.out, a.workers)

    results = {
        "label": "All detection, false-alarm and timing numbers are simulation results. Resource numbers are laptop measurements.",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "quick": a.quick,
        "machine": {"platform": platform.platform(), "python": sys.version.split()[0], "cpus": os.cpu_count(),
                    "processor": platform.processor()},
        "dev_main": {k: v for k, v in dev_main.items() if k != "misses"},
        "seeds": {"dev": [dev_seeds[0], dev_seeds[-1]], "eval": [eval_seeds[0], eval_seeds[-1]],
                  "light_sensitivity": [light_seeds[0], light_seeds[-1]], "demo": [5000, 5019]},
        "frozen": frozen,
        "tuning_top": sorted([r for r in rows if r["feasible"]], key=lambda r: -r["mean_detection"])[:10],
        "tuning_points": len(rows),
        # the slice of the development grid through the frozen theta and theta_downgrade
        "dev_grid": [{"theta": r["theta"], "theta_alarm": r["theta_alarm"], "theta_downgrade": r["theta_downgrade"],
                      "imp_rssi_min": r["imp_rssi_min"], "mean_detection": r["mean_detection"],
                      "fa_per_day_max": max(r["fa_per_day"].values()),
                      "detection_by_scenario": {sc: sum(r["detection"][f"{sc}|{d}"] for d in DEPLOYMENTS) / 3 for sc in ATTACKS}}
                     for r in rows if r["theta"] == best["theta"] and r["theta_downgrade"] == best["theta_downgrade"]],
        "sensitive_eval": sensitive_eval,
        "check_firing": firing,
        "eval": main_eval,
        "ablations": ablations,
        "light_construction": light_eval,
        "readiness_profiles": ready,
        "readiness_runs": ready_runs,
        "resources": {"fresh_process": resources, "aggregate": agg, "event_bytes": bytes_day},
        "demo": {"homes": demo_info, "events": len(demo_events), "contract_problems": bad},
        "attack_truth": [{"scenario": r["scenario"], "seed": r["seed"], "inside": r["truth"]["attack"]["inside_home"],
                          "cloned": r["truth"]["attack"]["cloned"],
                          "captured": r["truth"]["attack"].get("client_captured"),
                          "power": r["truth"]["attack"]["tx_power_dbm"],
                          "heard": {w: r["truth"]["witness_stats"].get(w, {}).get("twin_frames", 0) for w in ("gw", "node-1", "node-2")}}
                         for r in ev_runs if r["truth"]["kind"] == "attack"],
        "runtime_s": time.time() - t_start,
        "earlier_design": _load_earlier(a.out),
    }
    with open(os.path.join(a.out, "results.json"), "w") as f:
        json.dump(results, f, indent=1, default=float)
    from .report import write_summary
    write_summary(results, os.path.join(a.out, "summary.md"))
    log(f"done in {time.time() - t_start:.0f} s -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
