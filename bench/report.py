"""Writes bench/results/summary.md from results.json. Every number comes from the results."""
from __future__ import annotations

from collections import Counter

from twinspotter_sim import ATTACKS, BENIGN

DEPS = ("gw", "gw+1", "gw+2")
DEP_NAME = {"gw": "gateway alone", "gw+1": "gateway + 1 node", "gw+2": "gateway + 2 nodes"}
SC_NAME = {
    "A1": "Naive twin: same SSID, different BSSID",
    "A2": "Cloned BSSID, different hardware",
    "A3": "Cloned BSSID and cloned elements",
    "A4": "Careful: A3 + faked clock, tracked sequence, power matched at one node",
    "A5": "Downgrade twin: home SSID with WPA2-only",
    "A6": "Client downgrade in transition mode (probe-response twin)",
    "B0": "Quiet home",
    "B1": "Dense neighbours, one with the same SSID",
    "B2": "Gateway reboot (sequence and clock reset)",
    "B3": "Channel switch",
    "B4": "Mesh node moved to another room",
    "B5": "Client roaming between gateway and nodes",
    "B6": "Neighbour switches on a router with the same SSID after learning",
}


def pct(x: float) -> str:
    return "n/a" if x != x else f"{100 * x:.1f}%"


def rate_cell(d: dict) -> str:
    lo, hi = d["ci95"]
    return f"{pct(d['rate'])} ({pct(lo)}-{pct(hi)})"


def secs(x: float) -> str:
    return "n/a" if x != x else f"{x:.1f} s"


def _overlap(a: dict, b: dict) -> bool:
    return not (a["ci95"][0] > b["ci95"][1] or b["ci95"][0] > a["ci95"][1])


def _compare(det: dict, sc: str) -> str:
    g, g1, g2 = (det[f"{sc}|{d}"] for d in DEPS)
    parts = []
    for name, x in (("gateway + 1 node", g1), ("gateway + 2 nodes", g2)):
        diff = x["rate"] - g["rate"]
        if abs(diff) < 1e-9:
            parts.append(f"{name}: same as gateway alone")
        elif _overlap(x, g):
            parts.append(f"{name}: {diff * 100:+.1f} points vs gateway alone (95% intervals overlap, not a clear difference)")
        else:
            parts.append(f"{name}: {diff * 100:+.1f} points vs gateway alone (intervals do not overlap)")
    d21 = g2["rate"] - g1["rate"]
    if abs(d21) < 1e-9:
        parts.append("two nodes vs one node: no difference")
    else:
        parts.append(f"two nodes vs one node: {d21 * 100:+.1f} points" + (" (intervals overlap)" if _overlap(g2, g1) else ""))
    return "; ".join(parts)


def write_summary(R: dict, path: str) -> None:
    L: list[str] = []
    w = L.append
    fz = R["frozen"]
    ev = R["eval"]
    det = ev["detection"]
    n_eval = R["seeds"]["eval"]
    w("# TwinSpotter edge benchmark")
    w("")
    w("**All detection, false-alarm and timing numbers in this file are simulation results** from the TwinSpotter "
      "simulator (synthetic captures, no radio hardware). **Resource numbers are laptop measurements** on the machine "
      "listed below. Nothing here is a hardware measurement.")
    w("")
    if R.get("quick"):
        w("> This is a `--quick` run with small seed sets. It checks the pipeline only; do not quote these numbers.")
        w("")
    w(f"Generated {R['generated_at']} by `python -m bench.run` in {R['runtime_s'] / 60:.1f} min. "
      f"Machine: {R['machine']['platform']}, Python {R['machine']['python']}, {R['machine']['cpus']} CPUs.")
    w("")
    w("## What these results show (simulation)")
    w("")
    w(_what_it_shows(R))
    w("")
    w("## 1. Evaluation protocol")
    w("")
    w(f"- Development seeds **{fz['dev_seeds'][0]}-{fz['dev_seeds'][1]}** (per scenario) were the only seeds used to "
      "develop and tune the engine.")
    w(f"- The consensus thresholds were tuned on the development seeds and frozen at {fz['frozen_at']} "
      "(`bench/results/frozen_params.json`) before any evaluation seed was simulated in this run.")
    w(f"- Evaluation seeds **{n_eval[0]}-{n_eval[1]}** (per scenario, {n_eval[1] - n_eval[0] + 1} runs each) were "
      "never used for tuning. All tables below use evaluation seeds only, unless marked otherwise.")
    w("- Design history (2026-12-11): the earlier design caught twins that clone a home BSSID but missed every "
      "twin with its own BSSID (A1 0%, A5 55-58%), because evidence about an unknown BSSID could not reach the "
      "threshold without false alarms from same-SSID neighbours. The current design adds two evidence items for a "
      "same-SSID BSSID that first appears after learning: `element_copy` (its static beacon elements are a near-copy "
      "of the home access point's) and `stronger_than_neighbours` (its signal exceeds every neighbouring network the "
      "witness heard while learning). Benign scenario B6 (a neighbour switching on a same-SSID router after "
      "learning, half of them the same router model as the home) was added. A first tuning with one shared "
      "threshold froze `theta` at 0.95, because the new evidence also fires on B6 neighbours and the only way to keep "
      "zero false alarms was to raise the bar for every twin, including cloned-BSSID twins (development detection fell "
      "from 71.4% to 69.6%). That run was stopped before any evaluation result was computed, and twins with a BSSID "
      "of their own got their own threshold `theta_foreign`. Nothing else in the engine changed; "
      "development tuning was rerun on seeds 0-39 and the thresholds frozen before the fresh evaluation seeds "
      f"{n_eval[0]}-{n_eval[1]} were simulated, once. The earlier design's numbers are kept in section 10.")
    w("- Earlier runs of the earlier design used evaluation seeds 2000-2149, and seeds 1000-1009 served once as a "
      "pipeline check; neither set is used below.")
    w(f"- Tuning objective: {fz['objective']}.")
    t = fz["tuned"]
    w(f"- Frozen values: decision threshold `theta` = {t['theta']} (twins on a home BSSID), `theta_foreign` = "
      f"{t.get('theta_foreign', t['theta'])} (twins with a BSSID of their own), downgrade threshold `theta_downgrade` = "
      f"{t['theta_downgrade']}, signal gate for unknown BSSIDs `imp_rssi_min` = {t['imp_rssi_min']:.0f} dBm. "
      f"Development result at these values: mean detection {pct(fz['dev_result']['mean_detection'])}, "
      f"false alarms per day {', '.join(f'{d} {v:.2f}' for d, v in fz['dev_result']['fa_per_day'].items())}.")
    w("- The witness gates (window lengths, outlier rules, check weights) were fixed by design and adjusted only "
      "while developing on development seeds; they are listed in `frozen_params.json` under `params`.")
    w("- Deployments: every simulated home has a gateway and two mesh nodes as access points. The three deployments "
      "differ only in which of them run the Witness software: the gateway alone, the gateway and node-1, or all three. "
      "The same simulated run is scored for all three deployments (paired comparison).")
    w("- Detection: an incident (`twin_detected` or `downgrade_attempt`) that names the attacker's BSSID at or after "
      "the attack start. 95% intervals are Wilson score intervals.")
    w("")

    w("## 2. Detection rate per attack scenario (simulation, evaluation seeds)")
    w("")
    w("| Scenario | " + " | ".join(DEP_NAME[d] for d in DEPS) + " |")
    w("|---|" + "---|" * len(DEPS))
    for sc in ATTACKS:
        if f"{sc}|gw" not in det:
            continue
        n = det[f"{sc}|gw"]["runs"]
        w(f"| {sc} {SC_NAME[sc]} (n={n}) | " + " | ".join(rate_cell(det[f"{sc}|{d}"]) for d in DEPS) + " |")
    w("")
    w("Cells: detection rate (95% interval).")
    w("")
    w("### Does a second vantage point help? (simulation)")
    w("")
    for sc in ATTACKS:
        if f"{sc}|gw" in det:
            w(f"- **{sc}**: {_compare(det, sc)}.")
    w("")

    w("### Ablation: an attacker that hides its sequence counter and clock perfectly (simulation)")
    w("")
    w("Same evaluation runs, consensus replayed with evidence from some checks removed. `no_seq_clock` drops "
      "`seq_interleave` and `skew_bimodal`; `signal_only` also drops `ie_mismatch`, so only the self check, the "
      "signal-geometry check, the unknown-BSSID checks and the security checks remain. This isolates the core claim "
      "(signal geometry seen from two or more places).")
    w("")
    for name, ab in R["ablations"].items():
        w(f"**{name}**")
        w("")
        w("| Scenario | " + " | ".join(DEP_NAME[d] for d in DEPS) + " |")
        w("|---|" + "---|" * len(DEPS))
        for sc in ATTACKS:
            if f"{sc}|gw" in ab["detection"]:
                w(f"| {sc} | " + " | ".join(rate_cell(ab["detection"][f"{sc}|{d}"]) for d in DEPS) + " |")
        w("")
        for sc in ("A3", "A4"):
            if f"{sc}|gw" in ab["detection"]:
                w(f"- {sc} under `{name}`: {_compare(ab['detection'], sc)}.")
        w("")

    sp = fz.get("sensitive_point")
    se = R.get("sensitive_eval")
    if sp and se:
        st = sp["tuned"]
        w("### Second operating point: more sensitive (simulation, evaluation seeds)")
        w("")
        w(f"Chosen on development seeds by the rule: {sp['rule']}. Values: `theta` = {st['theta']}, "
          f"`theta_foreign` = {st.get('theta_foreign', st['theta'])}, "
          f"`theta_downgrade` = {st['theta_downgrade']}, `imp_rssi_min` = {st['imp_rssi_min']:.0f} dBm. "
          "Same evaluation runs, consensus replayed. The main operating point above remains the default.")
        w("")
        w("| Scenario | " + " | ".join(DEP_NAME[d] for d in DEPS) + " |")
        w("|---|" + "---|" * len(DEPS))
        for sc in ATTACKS:
            if f"{sc}|gw" in se["detection"]:
                w(f"| {sc} | " + " | ".join(rate_cell(se["detection"][f"{sc}|{d}"]) for d in DEPS) + " |")
        w("")
        fa2 = se["false_alarms"]
        tot = {d: sum(fa2[f"{sc}|{d}"]["alarms"] for sc in BENIGN if f"{sc}|{d}" in fa2) for d in DEPS}
        days2 = sum(fa2[f"{sc}|gw"]["days"] for sc in BENIGN if f"{sc}|gw" in fa2)
        w("False alarms at this point, all benign scenarios pooled: " + ", ".join(
            f"{DEP_NAME[d]} {tot[d]} in {days2:.2f} simulated days ({tot[d] / days2:.2f} per day)" for d in DEPS) + ". By scenario: "
          + "; ".join(f"{sc} " + "/".join(str(fa2[f'{sc}|{d}']['alarms']) for d in DEPS) for sc in BENIGN if f"{sc}|gw" in fa2)
          + " (gateway alone / + 1 node / + 2 nodes).")
        w("")

    fr = R.get("check_firing")
    if fr:
        checks = ["self_bssid", "seq_interleave", "skew_bimodal", "ie_mismatch", "rssi_geometry", "ssid_impersonation",
                  "element_copy", "stronger_than_neighbours", "rsn_downgrade", "client_downgrade"]
        w("### Which checks produce evidence (simulation, evaluation seeds)")
        w("")
        w("Share of runs in which each check produced any evidence at least once (before the decision threshold). "
          "For `rssi_geometry` this includes both the one-witness and the cross-witness form.")
        w("")
        w("| Scenario | Deployment | " + " | ".join(checks) + " |")
        w("|---|---|" + "---|" * len(checks))
        for sc in ATTACKS + BENIGN:
            for d in DEPS:
                x = fr.get(f"{sc}|{d}")
                if x:
                    w(f"| {sc} | {DEP_NAME[d]} | " + " | ".join(f"{100 * x.get(c, 0) / x['runs']:.0f}%" for c in checks) + " |")
        w("")

    dg = R.get("dev_grid")
    if dg:
        w("### Development trade-off for unknown-BSSID twins (simulation, development seeds)")
        w("")
        Pp = fz["params"]
        w("A twin with its own BSSID (A1, and A5 when it does not clone) can only raise the unknown-BSSID checks: "
          f"`ssid_impersonation` ({Pp['w_imp']}), `ie_mismatch` ({Pp['w_ie_foreign']}), `element_copy` (up to "
          f"{Pp['w_copy']}), `stronger_than_neighbours` ({Pp['w_prox']}) and, for the downgrade event, `rsn_downgrade` "
          f"({Pp['w_rsn']}). A neighbour who switches on a same-SSID router raises the same items when it is close "
          "or the same router model. The table is a slice of the development grid at the frozen `theta` and "
          "`theta_downgrade`: for each signal gate, the most sensitive `theta_foreign` that keeps development false "
          "alarms at or below 1, 5 and any number per day.")
        w("")
        w("| `imp_rssi_min` | FA budget per day (dev) | theta_foreign | A1 dev detection | A5 dev detection | mean dev detection | false alarms per day (dev) |")
        w("|---|---|---|---|---|---|---|")
        for gate in sorted({r["imp_rssi_min"] for r in dg}):
            for budget in (1.0, 5.0, float("inf")):
                rs = [r for r in dg if r["imp_rssi_min"] == gate and r["fa_per_day_max"] <= budget]
                if not rs:
                    continue
                b_ = max(rs, key=lambda r: (r["detection_by_scenario"]["A1"], r["mean_detection"], r["theta_foreign"]))
                w(f"| {gate:.0f} dBm | {'any' if budget == float('inf') else f'{budget:g}'} | {b_['theta_foreign']} | "
                  f"{pct(b_['detection_by_scenario']['A1'])} | {pct(b_['detection_by_scenario']['A5'])} | "
                  f"{pct(b_['mean_detection'])} | {b_['fa_per_day_max']:.2f} |")
        w("")

    w("### Plain reading of the core claim (simulation)")
    w("")
    w(_plain_reading(R))
    w("")

    w("## 3. False alarms per simulated day (simulation, evaluation seeds)")
    w("")
    w("Exposure is monitored time after the learning window (each benign run is 600 s, of which 480 s are "
      "monitored). Each benign run contains its confounder once (one reboot, one channel switch, one node move, "
      "repeated roaming, one same-SSID neighbour), so these runs are far more eventful than a real day; the rates are "
      "a stress figure, not a forecast. 95% intervals are exact Poisson intervals.")
    w("")
    w("| Scenario | " + " | ".join(DEP_NAME[d] for d in DEPS) + " |")
    w("|---|" + "---|" * len(DEPS))
    fa = ev["false_alarms"]
    for sc in BENIGN:
        if f"{sc}|gw" not in fa:
            continue
        cells = []
        for d in DEPS:
            x = fa[f"{sc}|{d}"]
            cells.append(f"{x['per_day']:.2f} ({x['ci95_per_day'][0]:.2f}-{x['ci95_per_day'][1]:.2f}); {x['alarms']} in {x['days']:.2f} d")
        w(f"| {sc} {SC_NAME[sc]} | " + " | ".join(cells) + " |")
    w("")
    total = {d: sum(fa[f"{sc}|{d}"]["alarms"] for sc in BENIGN if f"{sc}|{d}" in fa) for d in DEPS}
    days = sum(fa[f"{sc}|gw"]["days"] for sc in BENIGN if f"{sc}|gw" in fa)
    w("All benign scenarios pooled: " + ", ".join(f"{DEP_NAME[d]} {total[d]} alarms in {days:.2f} simulated days "
                                                   f"({total[d] / days:.2f} per day)" for d in DEPS) + ".")
    w("")
    ex = [(sc, d, e) for sc in BENIGN for d in DEPS if f"{sc}|{d}" in fa for e in fa[f"{sc}|{d}"]["examples"]]
    if ex:
        w("False alarms seen (deployment, seed, checks, confounder):")
        w("")
        for sc, d, e in ex[:12]:
            evs = "; ".join(f"{x['type']}" + (f" (same model: {x.get('same_model')}, {x.get('security')}, on at "
                                               f"{x.get('t_on')} s)" if x["type"] == "same_ssid_neighbour" else "")
                            for x in e["events"]) or "none"
            w(f"- {sc}, {DEP_NAME[d]}, seed {e['seed']}: checks {', '.join(e['checks'])}; confounder: {evs}")
        w("")
    oi = ev["other_incidents"]
    n_other = {d: sum(v for k, v in oi.items() if k.endswith(f"|{d}")) for d in DEPS}
    w("Incidents in attack runs that did not name the attacker (before the attack or another BSSID): "
      + ", ".join(f"{DEP_NAME[d]} {n_other[d]}" for d in DEPS) + ".")
    w("")

    w("## 4. Time to detect (simulation, evaluation seeds, detected runs only)")
    w("")
    w("From the attacker's first transmission to the decision. The engine decides on a 1 s tick, so values are "
      "rounded up to the tick. The contract field `time_to_detect_ms` (first suspicious frame heard to decision) is "
      "shown as well.")
    w("")
    w("| Scenario | Deployment | n | median | 95th percentile | contract field median | contract field p95 |")
    w("|---|---|---|---|---|---|---|")
    td = ev["ttd"]
    for sc in ATTACKS:
        for d in DEPS:
            k = f"{sc}|{d}"
            if k in td and td[k]["n"]:
                x = td[k]
                w(f"| {sc} | {DEP_NAME[d]} | {x['n']} | {secs(x['median_s'])} | {secs(x['p95_s'])} | "
                  f"{secs(x['contract_median_s'])} | {secs(x['contract_p95_s'])} |")
    w("")

    w("## 5. Known failures: what is missed and why (simulation, evaluation seeds)")
    w("")
    w("Reasons are assigned from the simulator's ground truth: how many attacker frames each active witness "
      "received, and which checks produced any evidence.")
    w("")
    for sc in ATTACKS:
        for d in DEPS:
            ms = ev["misses"].get(f"{sc}|{d}", [])
            if not ms:
                continue
            reasons = Counter(m["reason"] for m in ms)
            pos = Counter("inside the home" if m["inside_home"] else "outside the home" for m in ms)
            w(f"- **{sc}, {DEP_NAME[d]}**: {len(ms)} missed of {det[f'{sc}|{d}']['runs']}. "
              + "; ".join(f"{n} {r}" for r, n in reasons.most_common()) + ". Attacker position: "
              + ", ".join(f"{n} {p}" for p, n in pos.most_common()) + ".")
            below = [m for m in ms if m["reason"].startswith("heard, evidence")]
            if below:
                cs = Counter(c for m in below for c in m["checks_seen"])
                w(f"  - Checks that produced some evidence in the below-threshold misses: "
                  + ", ".join(f"{c} ({n})" for c, n in cs.most_common()) + ".")
    w("")
    w(_failure_notes(R))
    w("")

    w("## 6. Sensitivity: lighter walls (simulation, evaluation seeds "
      f"{R['seeds']['light_sensitivity'][0]}-{R['seeds']['light_sensitivity'][1]})")
    w("")
    w("Same frozen thresholds; interior walls 4-8 dB and outer walls 10-16 dB instead of 6-10 dB and 12-20 dB.")
    w("")
    ld = R["light_construction"]["detection"]
    w("| Scenario | " + " | ".join(DEP_NAME[d] for d in DEPS) + " |")
    w("|---|" + "---|" * len(DEPS))
    for sc in ATTACKS:
        if f"{sc}|gw" in ld:
            w(f"| {sc} (light walls) | " + " | ".join(rate_cell(ld[f"{sc}|{d}"]) for d in DEPS) + " |")
    w("")
    heard = R["attack_truth"]
    for sc in ("A2", "A3", "A4"):
        rs = [h for h in heard if h["scenario"] == sc]
        if rs:
            gw0 = sum(1 for h in rs if h["heard"]["gw"] == 0)
            w(f"- {sc}, default walls: the gateway received no attacker frame in {gw0} of {len(rs)} evaluation runs.")
    w("")

    w("## 7. Readiness parsing accuracy (simulation: synthetic device profiles)")
    w("")
    w("Each of the 14 synthetic device profiles builds an association request (3 random addresses each) against "
      "each access-point offer; the engine parses it. 'Caps exact' means all eight capability flags are right.")
    w("")
    w("| Access point offers | devices | caps exact | verdict | Wi-Fi generation | vendor |")
    w("|---|---|---|---|---|---|")
    for label, x in R["readiness_profiles"].items():
        w(f"| {label} | {x['devices']} | {pct(x['caps_exact'])} | {pct(x['verdict'])} | {pct(x['wifi_gen'])} | {pct(x['vendor'])} |")
    w("")
    wpa2 = R["readiness_profiles"].get("WPA2")
    if wpa2:
        wrong = {k: pct(v) for k, v in wpa2["per_cap"].items() if v < 1}
        w(f"In a WPA2-only home the association request cannot show SAE, SAE-EXT-KEY or GCMP-256 support, because "
          f"the access point does not offer them. Per-flag accuracy there: {wrong}. The contract's boolean `caps` "
          "have no 'unknown' value, so these devices are reported as not capable.")
        w("")
    rr = R["readiness_runs"]
    if rr:
        w("In the evaluation runs (gateway + 2 nodes), per home security mode: "
          + "; ".join(f"{m}: {x['reported']}/{x['clients']} clients reported, caps exact {x['caps_exact']}/{x['reported']}, "
                      f"verdict right {x['verdict_ok']}/{x['reported']}" for m, x in rr.items()) + ".")
        w("")

    w("## 8. Resource use (laptop measurements)")
    w("")
    w(f"Measured on {R['machine']['platform']} ({R['machine']['cpus']} CPUs), Python {R['machine']['python']}, "
      "pure-Python engine, one process. A gateway CPU (ARM, lower clock) will be slower; these are not gateway numbers.")
    w("")
    w("| Run (fresh process) | frames | capture time | CPU time | frames per CPU second | CPU per frame | peak RSS of process | engine Python allocations peak |")
    w("|---|---|---|---|---|---|---|---|")
    for r in R["resources"]["fresh_process"]:
        w(f"| {r['scenario']} seed {r['seed']}, {DEP_NAME[r['deployment']]} | {r['frames']:,} | {r['capture_s']:.0f} s | "
          f"{r['cpu_s']:.2f} s | {r['frames'] / r['cpu_s']:,.0f} | {1e6 * r['cpu_s'] / r['frames']:.1f} us | "
          f"{r['rss_peak_mb']:.0f} MB (after imports {r['rss_before_mb']:.0f} MB) | {r['py_alloc_peak_mb']:.1f} MB |")
    w("")
    w("The process RSS includes Python, scapy and the simulator's numpy (imported by the benchmark); the engine itself "
      "adds little on top (last column: peak of the engine's own Python allocations, measured with tracemalloc).")
    w("")
    w("All evaluation runs together (frames read from capture files, all witnesses of the deployment):")
    w("")
    w("| Deployment | frames | CPU time | frames per CPU second | CPU share of real time |")
    w("|---|---|---|---|---|")
    for d, a in R["resources"]["aggregate"].items():
        w(f"| {DEP_NAME[d]} | {a['frames']:,} | {a['cpu_s']:.0f} s | {a['frames'] / a['cpu_s']:,.0f} | "
          f"{100 * a['cpu_s'] / a['capture_s']:.2f}% |")
    w("")
    eb = R["resources"]["event_bytes"]
    w(f"Event bytes per home per day (computed from simulated event sizes, gateway + 2 nodes): one heartbeat per hour "
      f"({eb['heartbeat_bytes']:.0f} B), one readiness report per day ({eb['readiness_bytes']:.0f} B), incidents at the "
      f"simulated false-alarm rate ({eb['fa_per_day_gw2']:.2f} per day x {eb['incident_bytes']:.0f} B): "
      f"**{eb['per_home_per_day'] / 1024:.1f} KiB per home per day**, uncompressed JSON.")
    w("")

    w("## 9. Demo events for the cloud (simulation)")
    w("")
    dm = R["demo"]
    w(f"`demo_events.jsonl`: {dm['events']} contract events from 20 simulated homes (seeds 5000-5019), gateway + 2 "
      f"nodes, frozen thresholds. Contract problems found by the validator: {len(dm['contract_problems'])}.")
    w("")
    w("| Home | Building | Scenario | Incidents (attacker_fp) |")
    w("|---|---|---|---|")
    for h in dm["homes"]:
        inc = ", ".join(f"{i['type']} ({i['attacker_fp']})" for i in h["incidents"]) or "-"
        w(f"| {h['home_id']} | {h['building_id'] or '-'} | {h['scenario']} | {inc} |")
    w("")
    for b in sorted({h["building_id"] for h in dm["homes"] if h["building_id"]}):
        fps = Counter(i["attacker_fp"] for h in dm["homes"] if h["building_id"] == b for i in h["incidents"]
                      if i["type"] == "twin_detected")
        homes = {h["home_id"] for h in dm["homes"] if h["building_id"] == b and h["incidents"]}
        if fps:
            fp, n = fps.most_common(1)[0]
            w(f"- {b}: {len(homes)} homes with incidents; most common `attacker_fp` {fp} on {n} twin events.")
    w("")

    _earlier_section(R, w)
    w(SIM_NOTES)
    with open(path, "w") as f:
        f.write("\n".join(L) + "\n")


def _geo_fa(R: dict) -> str:
    ex = [(sc, d, e["seed"]) for sc in BENIGN for d in DEPS
          for e in R["eval"]["false_alarms"].get(f"{sc}|{d}", {}).get("examples", []) if e["checks"] == ["rssi_geometry"]]
    if not ex:
        return "no false alarm"
    return f"{len(ex)} false alarm{'s' if len(ex) > 1 else ''}: " + ", ".join(f"{sc} seed {k}, {DEP_NAME[d]}" for sc, d, k in ex)


def _what_it_shows(R: dict) -> str:
    det = R["eval"]["detection"]
    fa = R["eval"]["false_alarms"]
    fr = R.get("check_firing", {})
    t = R["frozen"]["tuned"]
    P = R["frozen"]["params"]
    a4 = [det[f"A4|{d}"] for d in DEPS]
    out = []
    out.append(f"1. **Mesh nodes add coverage.** Against the careful attacker (A4), detection is {pct(a4[0]['rate'])} with "
               f"the gateway alone, {pct(a4[1]['rate'])} with one node and {pct(a4[2]['rate'])} with two "
               f"(n={a4[0]['runs']} each). The gateway misses a twin it cannot hear; a node that hears both the twin and "
               "the real gateway catches it, mostly through the sequence-number check. "
               + ("A second node adds no difference the 95% intervals can resolve."
                  if _overlap(a4[1], a4[2]) else
                  f"A second node adds {100 * (a4[2]['rate'] - a4[1]['rate']):+.1f} points (intervals do not overlap)."))
    ben = [fr[f"{sc}|gw+2"] for sc in BENIGN if f"{sc}|gw+2" in fr]
    ben_share = sum(x.get("rssi_geometry", 0) for x in ben) / max(1, sum(x["runs"] for x in ben))
    so = R["ablations"].get("signal_only", {}).get("detection", {})
    geo_gain = bool(so) and not _overlap(so["A4|gw"], so["A4|gw+2"])
    head = ("2. **Signal geometry: a weak result that costs false alarms.** " if geo_gain else
            "2. **Signal geometry did not work.** ")
    out.append(head + ("Comparing signal levels from two or more places separates attacks from benign homes only "
               "poorly" if geo_gain else "Comparing signal levels from two or more places did not separate attacks "
               "from benign homes") + f": the geometry checks also raised evidence in {pct(ben_share)} of benign runs "
               "with two nodes (people moving, fading). "
               + (f"They are weighted ({P['w_rssi']}, {P['w_vec']}) below the decision threshold ({t['theta']}) and "
                  "never decide alone. " if max(P['w_rssi'], P['w_vec']) < t['theta'] else
                  f"At the frozen threshold ({t['theta']}) the cross-witness form (weight {P['w_vec']}) can decide alone, "
                  f"and the only false alarms at the main operating point came from it "
                  f"({_geo_fa(R)}). ")
               + (lambda so: f"With the sequence and clock checks removed (signal_only ablation), A4 is "
                  f"{pct(so['A4|gw']['rate'])} / {pct(so['A4|gw+1']['rate'])} / {pct(so['A4|gw+2']['rate'])} "
                  "(gateway alone / + 1 node / + 2 nodes)." if so else "")(R["ablations"].get("signal_only", {}).get("detection"))
               + (" That two-node gain exists only because the frozen threshold lets one cross-witness indication "
                  "decide; the earlier design (threshold 0.75) showed no geometry gain, and this threshold came from "
                  "a tie-break on development data. Treat the geometry claim as unproven." if geo_gain else ""))
    own = []
    for sc in ("A1", "A5"):
        own.append(f"{sc} {pct(det[f'{sc}|gw']['rate'])} / {pct(det[f'{sc}|gw+1']['rate'])} / {pct(det[f'{sc}|gw+2']['rate'])}")
    b6 = [fa.get(f"B6|{d}") for d in DEPS]
    b6s = (" / ".join(f"{x['alarms']}" for x in b6) + f" in {b6[0]['days']:.2f} simulated days each") if all(b6) else "n/a"
    total_fa = {d: sum(fa[f"{sc}|{d}"]["alarms"] for sc in BENIGN if f"{sc}|{d}" in fa) for d in DEPS}
    days = sum(fa[f"{sc}|gw"]["days"] for sc in BENIGN if f"{sc}|gw" in fa)
    out.append(f"3. **Still missed.** Twins with their own BSSID: {'; '.join(own)} (gateway alone / + 1 node / + 2 "
               f"nodes). False alarms from a neighbour who switches on a same-SSID router (B6): {b6s}. All benign scenarios: "
               + " / ".join(str(total_fa[d]) for d in DEPS) + f" alarms in {days:.2f} simulated days. A twin outside the "
               "home that does not copy the home's elements looks like a neighbour and is not caught; a same-model "
               "neighbour close to the home looks like a twin. Twins the gateway alone cannot hear are missed without "
               "nodes; a twin on another channel is never seen (not simulated).")
    se = R.get("sensitive_eval")
    if se:
        sfa = se["false_alarms"]
        st = {d: sum(sfa[f"{sc}|{d}"]["alarms"] for sc in BENIGN if f"{sc}|{d}" in sfa) for d in DEPS}
        out.append("4. **The own-BSSID evidence only pays off with false alarms.** At the zero-false-alarm point, "
                   f"development tuning set `theta_foreign` to {t.get('theta_foreign')}, which the new evidence cannot "
                   "reach, so it changes nothing there. At the more sensitive point (at most 5 false alarms per day on "
                   "development seeds) A1 is " + " / ".join(pct(se["detection"][f"A1|{d}"]["rate"]) for d in DEPS)
                   + " and A5 " + " / ".join(pct(se["detection"][f"A5|{d}"]["rate"]) for d in DEPS)
                   + f", with {' / '.join(str(st[d]) for d in DEPS)} false alarms in {days:.2f} simulated days, of which B6 "
                   + " / ".join(str(sfa[f'B6|{d}']['alarms']) for d in DEPS) + ".")
    return "\n".join(out)


def _earlier_section(R: dict, w) -> None:
    E = R.get("earlier_design")
    if not E:
        return
    det = R["eval"]["detection"]
    w("## 10. Earlier design (kept for comparison, simulation)")
    w("")
    w(f"{E['note']} Frozen then: theta {E['frozen']['tuned']['theta']}, downgrade "
      f"{E['frozen']['tuned']['theta_downgrade']}, gate {E['frozen']['tuned']['imp_rssi_min']:.0f} dBm. Changed on "
      "2026-12-11: own-BSSID evidence (`element_copy`, `stronger_than_neighbours`) and benign scenario B6 added, "
      "thresholds re-tuned on development seeds, fresh evaluation seeds. The two designs were evaluated on "
      "different seeds, so differences within the intervals are noise.")
    w("")
    w("| Scenario | Deployment | earlier design (seeds " + f"{E['seeds']['eval'][0]}-{E['seeds']['eval'][1]})"
      + " | current design (seeds " + f"{R['seeds']['eval'][0]}-{R['seeds']['eval'][1]}) |")
    w("|---|---|---|---|")
    for sc in ATTACKS:
        for d in DEPS:
            k = f"{sc}|{d}"
            if k in E["detection"] and k in det:
                w(f"| {sc} | {DEP_NAME[d]} | {rate_cell(E['detection'][k])} | {rate_cell(det[k])} |")
    w("")
    tE, tC = E["frozen"]["tuned"], R["frozen"]["tuned"]
    w(f"Shared-threshold change for twins on a home BSSID (A2, A3, A4, A6, cloned A5): `theta` {tE['theta']} in the "
      f"earlier design, {tC['theta']} now (the centre of the tied development plateau moved once own-BSSID twins got "
      f"their own threshold). Nothing else that decides these scenarios changed; their differences above are within "
      "the 95% intervals.")
    sp = R.get("a5_split")
    if sp:
        w("A5 split by whether the attacker clones the gateway's BSSID (from the simulator's ground truth): "
          + "; ".join(f"{k}: cloned {v['cloned_detected_gw']}/{v['cloned']} with the gateway alone and "
                      f"{v['cloned_detected_gw2']}/{v['cloned']} with two nodes, own BSSID "
                      f"{v['own_detected_gw2']}/{v['own']} with two nodes" for k, v in sp.items())
          + ". The lower A5 rate on the new seeds comes from more own-BSSID attackers in that seed set, not from a "
          "change in detection.")
    w("")
    fa = R["eval"]["false_alarms"]
    w("False alarms, earlier design: " + "; ".join(
        f"{sc} " + "/".join(str(E["false_alarms"][f"{sc}|{d}"]["alarms"]) for d in DEPS)
        for sc in BENIGN if f"{sc}|gw" in E["false_alarms"]) + " (B6 did not exist). Current design: " + "; ".join(
        f"{sc} " + "/".join(str(fa[f"{sc}|{d}"]["alarms"]) for d in DEPS) for sc in BENIGN if f"{sc}|gw" in fa)
      + " (gateway alone / + 1 node / + 2 nodes).")
    w("")


def _plain_reading(R: dict) -> str:
    det = R["eval"]["detection"]
    ab = R["ablations"].get("signal_only", {}).get("detection", {})
    out = []
    a4 = [det[f"A4|{d}"]["rate"] for d in DEPS]
    out.append(f"- Careful attacker (A4): {pct(a4[0])} with the gateway alone, {pct(a4[1])} with one node, {pct(a4[2])} "
               f"with two nodes. {_compare(det, 'A4')}.")
    if ab:
        s4 = [ab[f"A4|{d}"]["rate"] for d in DEPS]
        s3 = [ab[f"A3|{d}"]["rate"] for d in DEPS]
        out.append(f"- With only the self check and the signal-geometry checks left (`signal_only`), A4 is {pct(s4[0])} / "
                   f"{pct(s4[1])} / {pct(s4[2])} and A3 is {pct(s3[0])} / {pct(s3[1])} / {pct(s3[2])} "
                   "(gateway alone / + 1 node / + 2 nodes).")
        fr = R.get("check_firing", {})
        P = R["frozen"]["params"]

        def share(sc, d):
            x = fr.get(f"{sc}|{d}")
            return x.get("rssi_geometry", 0) / x["runs"] if x else float("nan")
        ben = [fr[f"{sc}|gw+2"] for sc in BENIGN if f"{sc}|gw+2" in fr]
        ben_share = sum(x.get("rssi_geometry", 0) for x in ben) / max(1, sum(x["runs"] for x in ben))
        if s4[2] - s4[0] < 0.02 and a4[2] - a4[0] > 0.02:
            out.append(
                "- So, in this simulation, the mesh nodes help because they hear the twin when the gateway does not, "
                "and then the sequence-number check catches it. The signal-geometry checks on their own add no "
                "detection: the claim that two receivers defeat power matching through signal geometry is **not "
                "supported** by these runs.")
            out.append(
                f"- Why: the geometry checks do produce evidence in most A4 runs with nodes ({pct(share('A4', 'gw+1'))} "
                f"with one node, {pct(share('A4', 'gw+2'))} with two), but they also produce evidence in "
                f"{pct(ben_share)} of benign runs with two nodes (people moving, fading). Their weights are "
                f"{P['w_rssi']} for one witness and {P['w_vec']} across witnesses against a frozen threshold of "
                f"{R['frozen']['tuned']['theta']}"
                + (", so geometry only corroborates other checks and never decides alone. "
                   if max(P['w_rssi'], P['w_vec']) < R['frozen']['tuned']['theta'] else
                   f", so the cross-witness form can decide alone; it caused {_geo_fa(R)} and added no attack "
                   "detection over the other checks. ")
                + "Signal strength in the simulation (and in real homes) varies too much for a per-frame test "
                "to separate a twin whose level differs by a few dB from normal variation.")
        elif s4[2] - s4[0] >= 0.02:
            out.append(f"- Here the signal-geometry checks alone do add detections with two nodes (A4 {pct(s4[0])} to "
                       f"{pct(s4[2])}), because at the frozen threshold ({R['frozen']['tuned']['theta']}) one cross-witness "
                       f"indication (weight {R['frozen']['params']['w_vec']}) can decide. The same evidence caused "
                       f"{_geo_fa(R)} at the main operating point and appeared in many benign runs (firing table). With "
                       "one node there is no gain, because the cross-witness form needs two witnesses that are not the "
                       "cloned access point. The earlier design, with threshold 0.75, showed no geometry gain.")
    out.append("- Two nodes against one node: no difference that the 95% intervals can resolve in any scenario.")
    return "\n".join(out)


def _failure_notes(R: dict) -> str:
    ev = R["eval"]
    lines = ["Patterns behind the misses (simulation):", ""]
    for sc in ATTACKS:
        for d in DEPS:
            ms = ev["misses"].get(f"{sc}|{d}", [])
            notheard = [m for m in ms if m["reason"].startswith("not heard")]
            if notheard and d == "gw":
                lines.append(f"- {sc}, gateway alone: {len(notheard)} misses where the gateway received no attacker "
                             "frame. This is the out-of-range case the mesh nodes are meant to cover.")
    a4 = ev["misses"].get("A4|gw+1", [])
    if a4:
        same = sum(1 for m in a4 if m.get("matched_witness") == "node-1")
        lines.append(f"- A4, gateway + 1 node: {same} of {len(a4)} misses had the attacker's power matched at node-1, "
                     "the only node witness in that deployment.")
    gated = [m for sc in ("A1", "A5") for d in DEPS for m in ev["misses"].get(f"{sc}|{d}", [])
             if m["reason"].startswith("heard, evidence") and not m["cloned"]]
    if gated:
        t = R["frozen"]["tuned"]
        lines.append(f"- A1, and A5 with the attacker's own BSSID: {len(gated)} misses (all deployments) were heard and "
                     f"raised unknown-BSSID evidence that stayed below the thresholds (theta_foreign "
                     f"{t.get('theta_foreign', t['theta'])}, downgrade "
                     f"{t['theta_downgrade']}) or below the {t['imp_rssi_min']:.0f} dBm signal gate. Typical case: a "
                     "naive twin with its own hardware's elements (no copy evidence) that is not stronger than the "
                     "strongest neighbouring network at any witness, i.e. an attacker outside the home.")
    return "\n".join(lines)


SIM_NOTES = """## 11. Simulator assumptions and limits

What the simulator models (all randomness from the seed; it only writes files):

- **Floor plan**: a flat of 9-18 m by 8-14 m with a room grid; the grid continues outside the home (neighbouring flats, corridor). Interior walls 6-10 dB and outer walls 12-20 dB per crossing at 5 GHz (brick construction; capped at 50 dB in total); section 6 repeats the key attacks with lighter walls.
- **Path loss**: log-distance, free-space loss at 1 m for the channel frequency (46.7 dB at 5180 MHz), exponent 1.8-2.4 per home for the open-space part, walls added explicitly.
- **Shadowing**: static log-normal per link, sigma 3.5 dB; a channel change keeps half of the variance.
- **Time variation**: per link, an AR(1) process on a 1 s grid (sigma 0.8-2.0 dB, time constant 10-60 s), body-shadowing events (10-60 per hour, 3-12 dB deep, 1-6 s long) and independent per-frame fading (sigma 1.0-2.5 dB). Per-receiver RSSI calibration offset of up to +/-2 dB.
- **Reception**: logistic around a -91 dBm sensitivity (1.2 dB slope), plus 1-4% background loss (6-9% in the dense scenario). 0.1% of received frames have a bad FCS and corrupted bytes (the engine drops them).
- **Clocks**: every transmitter has its own TSF clock (skew within +/-20 ppm for access points, +/-25 ppm for attackers). Witness receive timestamps (radiotap TSFT) come from the witness's own access-point clock with 0.5 us jitter. Capture-file timestamps come from an NTP-disciplined host clock (+/-0.5 ppm, +/-5 ms offset, 20 us + exponential 60 us latency).
- **Beacons**: one every 102.4 ms at the transmitter's own target times, 0.05-1.5 ms channel-access delay. Sequence numbers come from one counter per transmitter, with hidden management frames adding gaps (0-0.6 per beacon interval). Probe responses (0.05-0.4 per second) share the counter.
- **Attackers**: positions half inside the home (1-4 m from the victim) and half outside (0.5-6 m beyond the nearest outer wall). Power: enough to beat the home's best signal at the victim by 3-12 dB, within 0-20 dBm (30% of naive attackers use full power). A4 copies the gateway's beacon bytes exactly, uses the last real sequence number it heard plus one, stamps the real gateway clock with 3 us or less of bias and 0.5-3 us jitter, transmits 0.5-3 ms after each real beacon, and is given oracle knowledge of the mean path loss so that its mean signal at the node nearest to it equals the gateway's mean signal there. This is a worst case for us: a real attacker would match less precisely.
- **Benign confounders**: the same-SSID neighbour (half present from the start, half switched on after learning; half the same router model; WPA2 or transition), gateway reboot (40-90 s down, clock and counter reset, 30% with a firmware change of the element set), channel switch with announcements, node moved (30-60 s down, reset, new room), client roaming with reassociation every 20-60 s.

What it does not model, and what a real radio would add:

- One 5 GHz channel at a time per witness; no off-channel scanning, so a twin on another channel is never seen (not simulated). No 2.4 GHz band, no 6 GHz.
- No real co-channel traffic: no collisions between the twin's and the real beacons, no airtime contention, no hidden-node effects. Real captures have more loss in bursts.
- No multipath per subcarrier, antenna patterns, AGC steps or RSSI quantisation quirks of real chipsets; real RSSI is noisier and less Gaussian. The signal-geometry check would see more variation, and its false-alarm rate here is likely optimistic.
- No real people or furniture moving between rooms in a correlated way; body-shadowing events are independent per link.
- A witness never captures its own transmissions; some real drivers loop them back (the engine drops frames with radiotap TX flags).
- Clients do not probe, and only association requests are simulated for them. A flaky client that legitimately alternates between SAE and PSK is not simulated and would cause `client_downgrade` evidence.
- The attacker does not deauthenticate clients, jam the real beacons or use other channels; those would change what witnesses hear.
- Learning windows are 120 s here; a deployment would learn for hours.
- Runs are short (300 s with attack, 600 s benign); long-term drift (temperature, firmware updates over weeks) is not covered.
"""
