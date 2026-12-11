"""Writes bench/results/summary.md from results.json. Every number comes from the results.

The file has the current run first (two tiers: notices and alarms, reported separately), then the earlier
published results (evaluation seeds 3000-3149), copied unchanged from
`earlier_published_summary_seeds_3000-3149.md`.
"""
from __future__ import annotations

import os
import re
from collections import Counter

from twinspotter_sim import ATTACKS, BENIGN

DEPS = ("gw", "gw+1", "gw+2")
DEP_NAME = {"gw": "gateway alone", "gw+1": "gateway + 1 node", "gw+2": "gateway + 2 nodes"}
SC_NAME = {
    "A1": "Passive twin: own BSSID, home SSID, beacons only",
    "A2": "Cloned BSSID, different hardware",
    "A3": "Cloned BSSID and cloned elements",
    "A4": "Careful: A3 + faked clock, tracked sequence, power matched at one node",
    "A5": "Downgrade twin: home SSID with WPA2-only",
    "A6": "Client downgrade in transition mode (probe-response twin)",
    "A7": "Active twin: own BSSID, spoofed deauthentication, then client capture",
    "A8": "Lure twin: own BSSID, client capture without deauthentication",
    "B0": "Quiet home",
    "B1": "Dense neighbours, one with the same SSID",
    "B2": "Gateway reboot (sequence and clock reset)",
    "B3": "Channel switch",
    "B4": "Mesh node moved to another room",
    "B5": "Client roaming between gateway and nodes",
    "B6": "Neighbour switches on a router with the same SSID after learning",
    "B7": "Strong new same-name neighbour that home clients try and fail to join",
}
HERE = os.path.dirname(os.path.abspath(__file__))
EARLIER_MD = "earlier_published_summary_seeds_3000-3149.md"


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


def _three(d: dict, sc: str, key: str = "rate") -> str:
    return " / ".join(pct(d[f"{sc}|{x}"][key]) for x in DEPS)


def _table(w, d: dict, scenarios, label: str = "") -> None:
    w("| Scenario | " + " | ".join(DEP_NAME[x] for x in DEPS) + " |")
    w("|---|" + "---|" * len(DEPS))
    for sc in scenarios:
        if f"{sc}|gw" in d:
            n = d[f"{sc}|gw"]["runs"]
            w(f"| {sc} {SC_NAME[sc]}{label} (n={n}) | " + " | ".join(rate_cell(d[f"{sc}|{x}"]) for x in DEPS) + " |")
    w("")


def _benign_table(w, fa: dict, nt: dict) -> None:
    w("| Scenario | Deployment | false alarms per day (95% interval); count | notices per day (95% interval); count; runs with a notice |")
    w("|---|---|---|---|")
    for sc in BENIGN:
        for d in DEPS:
            k = f"{sc}|{d}"
            if k not in fa:
                continue
            x, y = fa[k], nt[k]
            w(f"| {sc} {SC_NAME[sc]} | {DEP_NAME[d]} | {x['per_day']:.2f} ({x['ci95_per_day'][0]:.2f}-"
              f"{x['ci95_per_day'][1]:.2f}); {x['alarms']} in {x['days']:.2f} d | {y['per_day']:.2f} "
              f"({y['ci95_per_day'][0]:.2f}-{y['ci95_per_day'][1]:.2f}); {y['notices']}; "
              f"{y['runs_with_notice']} of {y['runs']} |")
    w("")


def _pooled(fa: dict, key: str) -> tuple[dict, float]:
    tot = {d: sum(fa[f"{sc}|{d}"][key] for sc in BENIGN if f"{sc}|{d}" in fa) for d in DEPS}
    days = sum(fa[f"{sc}|gw"]["days"] for sc in BENIGN if f"{sc}|gw" in fa)
    return tot, days


def write_summary(R: dict, path: str) -> None:
    L: list[str] = []
    w = L.append
    fz = R["frozen"]
    ev = R["eval"]
    det, ntr = ev["detection"], ev["notice_rate"]
    n_eval = R["seeds"]["eval"]
    t = fz["tuned"]
    w("# TwinSpotter edge benchmark")
    w("")
    w("**All detection, notice, false-alarm and timing numbers in this file are simulation results** from the "
      "TwinSpotter simulator (synthetic captures, no radio hardware). **Resource numbers are laptop measurements** on "
      "the machine listed below. Nothing here is a hardware measurement.")
    w("")
    if R.get("quick"):
        w("> This is a `--quick` run with small seed sets. It checks the pipeline only; do not quote these numbers.")
        w("")
    w(f"Generated {R['generated_at']} by `python -m bench.run --eval-seeds {n_eval[0]}-{n_eval[1]}` in "
      f"{R['runtime_s'] / 60:.1f} min. Machine: {R['machine']['platform']}, Python {R['machine']['python']}, "
      f"{R['machine']['cpus']} CPUs. The results published before this run (evaluation seeds 3000-3149, design "
      "without the two tiers) are kept unchanged at the end of this file (section 13).")
    w("")
    w("## What these results show (simulation, evaluation seeds "
      f"{n_eval[0]}-{n_eval[1]})")
    w("")
    w(_what_it_shows(R))
    w("")

    # ---------------------------------------------------------------- 1
    w("## 1. Evaluation protocol")
    w("")
    w(f"- Development seeds **{fz['dev_seeds'][0]}-{fz['dev_seeds'][1]}** (per scenario) were the only seeds used to "
      "develop and tune the engine and the new evidence.")
    w(f"- The consensus thresholds were tuned on the development seeds and frozen at {fz['frozen_at']} "
      "(`bench/results/frozen_params.json`) before any evaluation seed was simulated in this run.")
    w(f"- Evaluation seeds **{n_eval[0]}-{n_eval[1]}** (per scenario, {n_eval[1] - n_eval[0] + 1} runs each) were "
      "simulated once, after freezing. Seeds 2000-2149 and 3000-3149 (earlier published runs) were not reused.")
    w("- What changed since the earlier published run (design section 14): a BSSID that is not the home's, was not "
      "heard while learning, is not a configured known neighbour and advertises the home SSID above a fixed signal "
      "level raises **one notice** (`twin_detected`, severity `warning`, `bssid_cloned` false; evidence "
      "`new_same_ssid_bssid`), once per BSSID per home. An **alarm** on such a BSSID needs evidence of harm: "
      "`spoofed_deauth` (deauthentication or disassociation in a home access point's name that it did not send), "
      "`client_capture` (a home client joins it and does not come back), `rsn_downgrade` (open or TKIP, or no SAE in "
      "a WPA3-only home; a WPA2 advert in a transition-mode home no longer counts) and `element_copy`. Alarms on such "
      "a BSSID are always `critical`. Checks on twins that clone a home BSSID are unchanged, plus `spoofed_deauth`.")
    w("- The simulator gained deauthentication and client capture: new attacks A7 (active twin) and A8 (lure twin), "
      "new benign scenario B7, and genuine deauthentication/disassociation from the home's own access points in every "
      "benign scenario and in A7/A8. **A1-A6 are byte-for-byte the same simulation as before** (checked by a test), "
      "so their numbers are comparable with the earlier run; B0-B6 now also contain genuine deauthentication frames.")
    w("- **A notice is not a detection.** It is a prompt for the operator or the household to confirm a new "
      "same-name network, and it is expected to fire for a genuine new neighbour. Notices never count against the "
      "false-alarm budget and are reported separately everywhere below. Notice definition (identical to the cloud's): "
      "`twin_detected` with severity `warning` and `bssid_cloned` false. An **alarm** is every other `twin_detected` "
      "or `downgrade_attempt` event.")
    w(f"- Tuning objective: {fz['objective']}.")
    w(f"- Frozen values: `theta` = {t['theta']} (twins on a home BSSID), `theta_alarm` = {t['theta_alarm']} (alarm on "
      f"a BSSID of its own), `theta_downgrade` = {t['theta_downgrade']}, signal gate for gated evidence on unknown "
      f"BSSIDs `imp_rssi_min` = {t['imp_rssi_min']:.0f} dBm. Notice gate (fixed by design, not tuned): "
      f"`notice_rssi_min` = {fz['params']['notice_rssi_min']:.0f} dBm. Development result at these values: mean alarm "
      f"detection {pct(fz['dev_result']['mean_detection'])}, false alarms per day "
      f"{', '.join(f'{d} {v:.2f}' for d, v in fz['dev_result']['fa_per_day'].items())}.")
    P = fz["params"]
    w("- Development history of this run (development seeds only; no evaluation seed had been simulated): the first "
      "development tuning, with `spoofed_deauth` weighted 0.8, froze `theta_alarm` at 0.9, because a genuine "
      "same-name neighbour of the home's router model in a WPA3-only home reaches 0.85 from passive evidence alone "
      "(`rsn_downgrade` + `element_copy`). At that bar a spoofed deauthentication on its own could not raise an alarm "
      "(A7 development alarm detection 62.5% / 75.0% / 75.0%). A neighbour cannot send frames in the home access "
      "point's name, and on the development benign runs (about 2.5 genuine deauthentication frames per run) the check "
      "never fired, so its weight was raised to 0.9, the weight of the strongest single item, and development tuning "
      "was rerun. No other weight was changed; `client_capture` without a spoofed deauthentication stays at its "
      "design weight.")
    w(f"- Evidence weights (fixed by design, not part of the threshold grid): `spoofed_deauth` {P['w_deauth']}, `client_capture` "
      f"{P['w_capture']} ({P['w_capture_deauth']} within {P['deauth_link_s']:.0f} s after a spoofed deauthentication; a "
      f"client that comes back within {P['capture_confirm_s']:.0f} s is not captured), `rsn_downgrade` {P['w_rsn']}, "
      f"`element_copy` up to {P['w_copy']}, notice {P['w_new']}. All parameters are in `frozen_params.json` under "
      "`params`.")
    w("- Deployments: every simulated home has a gateway and two mesh nodes as access points. The three deployments "
      "differ only in which of them run the Witness software. The same simulated run is scored for all three "
      "(paired comparison).")
    w("- Alarm detection: an alarm that names the attacker's BSSID at or after the attack start. Notice rate: a notice "
      "that names the attacker's BSSID at or after the start. 95% intervals are Wilson score intervals for rates and "
      "exact Poisson intervals for counts per day.")
    w("")

    # ---------------------------------------------------------------- 2
    w(f"## 2. Alarms per attack scenario (simulation, evaluation seeds)")
    w("")
    _table(w, det, ATTACKS)
    w("Cells: alarm detection rate (95% interval). A1 is a twin that only beacons. By design it raises a notice; it "
      "can alarm only on passive evidence (open security, which about half of the A1 runs advertise), and only if "
      f"that evidence reaches `theta_alarm` ({t['theta_alarm']}).")
    w("")
    w("### Does a second vantage point help? (alarms, simulation)")
    w("")
    for sc in ATTACKS:
        if f"{sc}|gw" in det:
            w(f"- **{sc}**: {_compare(det, sc)}.")
    w("")

    # ---------------------------------------------------------------- 3
    w("## 3. Notices per attack scenario (simulation, evaluation seeds)")
    w("")
    w("Share of attack runs with a notice on the attacker's BSSID (twins that clone a home BSSID never raise a "
      "notice; their cells are 0% by design).")
    w("")
    _table(w, ntr, ATTACKS)
    either = []
    for sc in ("A1", "A5", "A7", "A8"):
        if f"{sc}|gw" in det:
            either.append(f"{sc} alarm {_three(det, sc)}, notice {_three(ntr, sc)}")
    w("Own-BSSID scenarios side by side (gateway alone / + 1 node / + 2 nodes): " + "; ".join(either) + ".")
    w("")

    # ---------------------------------------------------------------- 4
    w("## 4. Benign scenarios: false alarms and notices per simulated day (simulation, evaluation seeds)")
    w("")
    w("Exposure is monitored time after the learning window (each benign run is 600 s, of which 480 s are monitored). "
      "Each run contains its confounder once (and B0-B7 contain genuine deauthentication from the home's access "
      "points), so these runs are far more eventful than a real day; the rates are a stress figure, not a forecast. "
      "A genuine new same-name neighbour (B6, B7, and B1 when it switches on after learning) is expected to raise one "
      "notice per run; that is the design, and the count is shown, not hidden.")
    w("")
    fa, nt = ev["false_alarms"], ev["benign_notices"]
    _benign_table(w, fa, nt)
    tot, days = _pooled(fa, "alarms")
    ntot, _ = _pooled(nt, "notices")
    w("All benign scenarios pooled: false alarms " + ", ".join(
        f"{DEP_NAME[d]} {tot[d]} in {days:.2f} simulated days ({tot[d] / days:.2f} per day)" for d in DEPS)
      + "; notices " + ", ".join(f"{DEP_NAME[d]} {ntot[d]} ({ntot[d] / days:.2f} per day)" for d in DEPS) + ".")
    w("")
    ex = [(sc, d, e) for sc in BENIGN for d in DEPS if f"{sc}|{d}" in fa for e in fa[f"{sc}|{d}"]["examples"]]
    if ex:
        w("False alarms seen (deployment, seed, checks, confounder):")
        w("")
        for sc, d, e in ex[:16]:
            evs = "; ".join(f"{x['type']}" + (f" (same model: {x.get('same_model')}, {x.get('security')}, on at "
                                               f"{x.get('t_on')} s)" if x["type"] == "same_ssid_neighbour" else "")
                            for x in e["events"]) or "none"
            w(f"- {sc}, {DEP_NAME[d]}, seed {e['seed']}: checks {', '.join(e.get('checks', []))}; confounder: {evs}; "
              f"genuine deauthentications in the run: {e.get('n_genuine_deauth', 0)}")
        w("")
    oi = ev["other_incidents"]
    n_other = {d: sum(v for k, v in oi.items() if k.endswith(f"|{d}")) for d in DEPS}
    w("Alarms in attack runs that did not name the attacker (before the attack, or another BSSID): "
      + ", ".join(f"{DEP_NAME[d]} {n_other[d]}" for d in DEPS) + ".")
    w("")

    # ---------------------------------------------------------------- 5
    w("## 5. Time to alarm (simulation, evaluation seeds, runs with an alarm only)")
    w("")
    w("From the attacker's first transmission to the alarm. The engine decides on a 1 s tick. The contract field "
      "`time_to_detect_ms` (first suspicious frame heard to decision) is shown as well. For A7 and A8 the alarm can "
      "only come after the attacker acts (deauthentication 5-20 s after its first beacon, capture confirmed after "
      f"{P['capture_confirm_s']:.0f} s), so their times include that wait.")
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

    # ---------------------------------------------------------------- 6
    w("## 6. Known failures: alarms missed and why (simulation, evaluation seeds)")
    w("")
    w("Reasons come from the simulator's ground truth: how many attacker frames each active witness received, and "
      "which checks produced any evidence.")
    w("")
    for sc in ATTACKS:
        for d in DEPS:
            ms = ev["misses"].get(f"{sc}|{d}", [])
            if not ms:
                continue
            reasons = Counter(m["reason"] for m in ms)
            pos = Counter("inside the home" if m["inside_home"] else "outside the home" for m in ms)
            line = (f"- **{sc}, {DEP_NAME[d]}**: {len(ms)} without an alarm of {det[f'{sc}|{d}']['runs']}. "
                    + "; ".join(f"{n} {r}" for r, n in reasons.most_common()) + ". Attacker position: "
                    + ", ".join(f"{n} {p}" for p, n in pos.most_common()) + ".")
            if sc in ("A7", "A8"):
                cap = sum(1 for m in ms if m.get("client_captured"))
                line += f" Client captured in {cap} of these runs (in the others the client stayed or came back)."
            w(line)
            below = [m for m in ms if m["reason"].startswith("heard, evidence")]
            if below:
                cs = Counter(c for m in below for c in m["checks_seen"])
                w(f"  - Checks that produced some evidence in the below-threshold runs: "
                  + ", ".join(f"{c} ({n})" for c, n in cs.most_common()) + ".")
    w("")

    # ---------------------------------------------------------------- 7
    w("## 7. Ablations, second operating point and evidence firing (simulation, evaluation seeds)")
    w("")
    w("Same evaluation runs, consensus replayed with evidence from some checks removed. `no_seq_clock` drops "
      "`seq_interleave` and `skew_bimodal`; `signal_only` also drops `ie_mismatch`. Alarm detection:")
    w("")
    for name, ab in R["ablations"].items():
        w(f"**{name}**")
        w("")
        _table(w, ab["detection"], ATTACKS)
    sp = fz.get("sensitive_point")
    se = R.get("sensitive_eval")
    if sp and se:
        st = sp["tuned"]
        w("**Second operating point (more sensitive)**")
        w("")
        w(f"Chosen on development seeds by the rule: {sp['rule']}. Values: `theta` = {st['theta']}, `theta_alarm` = "
          f"{st['theta_alarm']}, `theta_downgrade` = {st['theta_downgrade']}, `imp_rssi_min` = {st['imp_rssi_min']:.0f} "
          "dBm. The main operating point remains the default.")
        w("")
        _table(w, se["detection"], ATTACKS)
        fa2 = se["false_alarms"]
        tot2, days2 = _pooled(fa2, "alarms")
        w("False alarms at this point, all benign scenarios pooled: " + ", ".join(
            f"{DEP_NAME[d]} {tot2[d]} in {days2:.2f} simulated days ({tot2[d] / days2:.2f} per day)" for d in DEPS)
          + ". By scenario: " + "; ".join(f"{sc} " + "/".join(str(fa2[f'{sc}|{d}']['alarms']) for d in DEPS)
                                         for sc in BENIGN if f"{sc}|gw" in fa2)
          + " (gateway alone / + 1 node / + 2 nodes).")
        w("")
    fr = R.get("check_firing")
    if fr:
        checks = ["self_bssid", "seq_interleave", "skew_bimodal", "ie_mismatch", "rssi_geometry", "new_same_ssid_bssid",
                  "spoofed_deauth", "client_capture", "element_copy", "stronger_than_neighbours", "rsn_downgrade",
                  "client_downgrade"]
        w("**Which checks produce evidence** (share of runs with any evidence from the check, before any threshold; "
          "gateway + 2 nodes):")
        w("")
        w("| Scenario | " + " | ".join(checks) + " |")
        w("|---|" + "---|" * len(checks))
        for sc in ATTACKS + BENIGN:
            x = fr.get(f"{sc}|gw+2")
            if x:
                w(f"| {sc} | " + " | ".join(f"{100 * x.get(c, 0) / x['runs']:.0f}%" for c in checks) + " |")
        w("")

    # ---------------------------------------------------------------- 8
    ls = R["seeds"]["light_sensitivity"]
    w(f"## 8. Sensitivity: lighter walls (simulation, evaluation seeds {ls[0]}-{ls[1]})")
    w("")
    w("Same frozen thresholds; interior walls 4-8 dB and outer walls 10-16 dB instead of 6-10 dB and 12-20 dB.")
    w("")
    ld = R["light_construction"]
    _table(w, ld["detection"], ATTACKS, " (light walls)")
    heard = R["attack_truth"]
    for sc in ("A2", "A3", "A4", "A7"):
        rs = [h for h in heard if h["scenario"] == sc]
        if rs:
            gw0 = sum(1 for h in rs if h["heard"]["gw"] == 0)
            w(f"- {sc}, default walls: the gateway received no attacker frame in {gw0} of {len(rs)} evaluation runs.")
    a7 = [h for h in heard if h["scenario"] == "A7"]
    if a7:
        cap = sum(1 for h in a7 if h.get("captured"))
        ins = sum(1 for h in a7 if h["inside"])
        w(f"- A7: attacker inside the home in {ins} of {len(a7)} runs; the victim client was captured in {cap} of "
          f"{len(a7)} (the twin was stronger than the home at the client). An attacker outside the outer wall rarely "
          "out-shouts the home at the client in this model; it still deauthenticates.")
    w("")

    # ---------------------------------------------------------------- 9
    w("## 9. Readiness parsing accuracy (simulation: synthetic device profiles)")
    w("")
    w("Each of the 14 synthetic device profiles builds an association request (3 random addresses each) against "
      "each access-point offer; the engine parses it. 'Caps exact' means all eight capability flags are right.")
    w("")
    w("| Access point offers | devices | caps exact | verdict | Wi-Fi generation | vendor |")
    w("|---|---|---|---|---|---|")
    for label, x in R["readiness_profiles"].items():
        w(f"| {label} | {x['devices']} | {pct(x['caps_exact'])} | {pct(x['verdict'])} | {pct(x['wifi_gen'])} | {pct(x['vendor'])} |")
    w("")
    rr = R["readiness_runs"]
    if rr:
        w("In the evaluation runs (gateway + 2 nodes), per home security mode: "
          + "; ".join(f"{m}: {x['reported']}/{x['clients']} clients reported, caps exact {x['caps_exact']}/{x['reported']}, "
                      f"verdict right {x['verdict_ok']}/{x['reported']}" for m, x in rr.items()) + ".")
        w("")
    w("Every migration plan now ends with `enable_transition_disable` (Transition Disable, WPA3 specification v3.0 "
      "onwards), after every device is confirmed to support it.")
    w("")

    # ---------------------------------------------------------------- 10
    w("## 10. Resource use (laptop measurements)")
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
      f"simulated benign rate ({eb['fa_per_day_gw2']:.2f} false alarms and {eb['notices_per_day_gw2']:.2f} notices per "
      f"day x {eb['incident_bytes']:.0f} B): **{eb['per_home_per_day'] / 1024:.1f} KiB per home per day**, "
      "uncompressed JSON.")
    w("")

    # ---------------------------------------------------------------- 11
    w("## 11. Demo events for the cloud (simulation)")
    w("")
    dm = R["demo"]
    w(f"`demo_events.jsonl`: {dm['events']} contract events from 20 simulated homes (seeds 5000-5019), gateway + 2 "
      f"nodes, frozen thresholds. Contract problems found by the validator: {len(dm['contract_problems'])}.")
    w("")
    w("| Home | Building | Scenario | Notices | Alarms (attacker_fp) | last plan step |")
    w("|---|---|---|---|---|---|")
    for h in dm["homes"]:
        notices = [i for i in h["incidents"] if i["notice"]]
        alarms = [i for i in h["incidents"] if not i["notice"]]
        al = ", ".join(f"{i['type']} {i['severity']} ({i['attacker_fp']})" for i in alarms) or "-"
        w(f"| {h['home_id']} | {h['building_id'] or '-'} | {h['scenario']} | {len(notices)} | {al} | "
          f"{(h.get('plan') or ['-'])[-1]} |")
    w("")
    esc = [h["home_id"] for h in dm["homes"]
           if any(i["notice"] for i in h["incidents"])
           and any(not i["notice"] and i["attacker_fp"] in {j["attacker_fp"] for j in h["incidents"] if j["notice"]}
                   for i in h["incidents"])]
    w(f"Homes where a notice later escalated to an alarm on the same transmitter: {', '.join(esc) or 'none'}.")
    w("")

    # ---------------------------------------------------------------- 12, 13
    w(SIM_NOTES)
    w("")
    w(_earlier_published())
    with open(path, "w") as f:
        f.write("\n".join(L) + "\n")


def _what_it_shows(R: dict) -> str:
    ev = R["eval"]
    det, ntr = ev["detection"], ev["notice_rate"]
    fa, nt = ev["false_alarms"], ev["benign_notices"]
    out = []
    has = lambda sc: f"{sc}|gw" in det  # noqa: E731
    if has("A7"):
        out.append(f"1. **Active twins with their own BSSID now raise alarms.** A7 (spoofed deauthentication, then "
                   f"capture when the twin is the stronger signal at the client): alarm {_three(det, 'A7')} "
                   f"(gateway alone / + 1 node / + 2 nodes, n={det['A7|gw']['runs']} each)."
                   + (f" A8 (lure, no deauthentication): alarm {_three(det, 'A8')}." if has("A8") else ""))
    if has("A1"):
        out.append(f"2. **A passive twin raises a notice, not an alarm, as designed.** A1 (beacons only): notice "
                   f"{_three(ntr, 'A1')}, alarm {_three(det, 'A1')}. From the radio alone it is the same as a "
                   "same-name neighbour; the notice asks someone to confirm it. Earlier published A1 detection was "
                   "0.0% in all deployments.")
    tot, days = _pooled(fa, "alarms")
    ntot, _ = _pooled(nt, "notices")
    nb = [sc for sc in ("B6", "B7") if f"{sc}|gw" in nt]
    out.append(f"3. **False alarms and notices on benign homes, separately.** False alarms, all benign scenarios pooled: "
               + " / ".join(str(tot[d]) for d in DEPS) + f" in {days:.2f} simulated days. Notices: "
               + " / ".join(str(ntot[d]) for d in DEPS) + " (gateway alone / + 1 node / + 2 nodes)"
               + ("; of these, new same-name neighbours " + ", ".join(
                   f"{sc} " + " / ".join(str(nt[f'{sc}|{d}']['notices']) for d in DEPS) + f" in {nt[f'{sc}|gw']['runs']} runs"
                   for sc in nb) if nb else "")
               + ". Every genuine new same-name neighbour is expected to cost one notice.")
    if has("A4"):
        a4 = [det[f"A4|{d}"] for d in DEPS]
        out.append(f"4. **Twins that clone a home BSSID (unchanged checks).** A4 careful attacker {_three(det, 'A4')}; "
                   f"A2 {_three(det, 'A2')}; A3 {_three(det, 'A3')}; A6 {_three(det, 'A6')}. Mesh nodes add coverage: "
                   + ("the gain from one node is outside the 95% intervals for A4."
                      if not _overlap(a4[0], a4[1]) else "the 95% intervals for A4 overlap between gateway alone and one node."))
    if has("A5"):
        out.append(f"5. **Downgrade twin (A5)**: alarm {_three(det, 'A5')}, notice {_three(ntr, 'A5')}. A WPA2 copy "
                   "in a transition-mode home is what a same-name neighbour advertises, so with its own BSSID it now "
                   "raises a notice; it alarms when it clones the home BSSID, in a WPA3-only home, or with copied "
                   "elements and other harm evidence.")
    out.append("6. **Limits.** Simulation only. A7 assumes an attacker whose spoofed frames use its own radio's "
               "sequence counter; one that tracks the access point's counter would defeat the sequence part of "
               "`spoofed_deauth` at witnesses other than the impersonated access point (the access point itself would "
               "still know). Client returns are seen only through association requests heard by the deployed "
               "witnesses. See sections 6 and 12.")
    return "\n".join(out)


def _earlier_published() -> str:
    """The summary published before this run, unchanged except that its headings move down two levels."""
    p = os.path.join(HERE, "results", EARLIER_MD)
    if not os.path.exists(p):
        return ""
    body = open(p).read()
    body = re.sub(r"^(#{1,4}) ", lambda m: "#" * min(6, len(m.group(1)) + 2) + " ", body, flags=re.M)
    return ("## 13. Earlier published results (evaluation seeds 3000-3149, design before the two tiers, kept "
            "unchanged)\n\n"
            "Everything below this heading is the summary published before this run, copied unchanged from "
            f"`bench/results/{EARLIER_MD}` (only its headings are moved down two levels). Its numbers come from "
            "evaluation seeds 3000-3149 and the earlier design; they are simulation results. The compact numbers are "
            "in `earlier_published_results_seeds_3000-3149.json`.\n\n" + body)


SIM_NOTES = """## 12. Simulator assumptions and limits

What the simulator models (all randomness from the seed; it only writes files):

- **Floor plan**: a flat of 9-18 m by 8-14 m with a room grid; the grid continues outside the home (neighbouring flats, corridor). Interior walls 6-10 dB and outer walls 12-20 dB per crossing at 5 GHz (brick construction; capped at 50 dB in total); section 8 repeats key attacks with lighter walls.
- **Path loss**: log-distance, free-space loss at 1 m for the channel frequency (46.7 dB at 5180 MHz), exponent 1.8-2.4 per home for the open-space part, walls added explicitly.
- **Shadowing**: static log-normal per link, sigma 3.5 dB; a channel change keeps half of the variance.
- **Time variation**: per link, an AR(1) process on a 1 s grid (sigma 0.8-2.0 dB, time constant 10-60 s), body-shadowing events (10-60 per hour, 3-12 dB deep, 1-6 s long) and independent per-frame fading (sigma 1.0-2.5 dB). Per-receiver RSSI calibration offset of up to +/-2 dB.
- **Reception**: logistic around a -91 dBm sensitivity (1.2 dB slope), plus 1-4% background loss (6-9% in the dense scenario). 0.1% of received frames have a bad FCS and corrupted bytes (the engine drops them).
- **Clocks**: every transmitter has its own TSF clock (skew within +/-20 ppm for access points, +/-25 ppm for attackers). Capture-file timestamps come from an NTP-disciplined host clock.
- **Beacons and counters**: one beacon every 102.4 ms; sequence numbers from one counter per transmitter, with hidden management frames adding gaps (0-0.6 per beacon interval). Probe responses and the access point's own deauthentication/disassociation frames share the counter; 30% of those are retransmitted with the retry bit and the same number.
- **Genuine deauthentication** (B0-B7, A7, A8; not A1-A6): per run about 2.5 deauthentication or disassociation frames from the home access point a client is nearest to (band steering, idle clients), at random times; 85% of those clients reassociate to the home within 0.5-5 s.
- **Clients**: 3-7 per home, each sends an association request in the first 2-100 s (inside the 120 s learning window), so the engine learns them as home clients. Only association and reassociation requests are simulated for clients (no data frames, no probes).
- **A7 active twin**: own BSSID (the attacker radio's address), home SSID, the home's security mode (80%) or open (20%), half of them with the home router's beacon elements. 5-20 s after its first beacon it sends a burst of 3-8 deauthentication frames in the name of the home access point the victim is nearest to, to the victim (70%) or broadcast (30%), with its own radio's sequence counter. If the twin is the stronger signal at the victim (mean path loss, oracle), the victim joins the twin 0.5-3 s later and stays. Otherwise the victim comes back to the home (30% after trying the twin), and the attacker tries again after 20-40 s, up to three bursts. **A8 lure twin**: the same twin without deauthentication; the victim moves to it 10-60 s after it appears if it is stronger, otherwise half the victims try it and come back.
- **B7**: a genuine neighbour switches on a router with the home's (ISP default) SSID after learning, 0.5-4 m outside the home at 17-20 dBm, half of them the same router model as the home. One to three times, a home client tries to join it (sometimes twice in a row), fails (wrong password) and reassociates to the home 1-8 s later.
- **Attackers A1-A6**: unchanged from the earlier run. Positions half inside the home (1-4 m from the victim) and half outside (0.5-6 m beyond the nearest outer wall); power enough to beat the home's best signal at the victim by 3-12 dB, within 0-20 dBm. A4 copies the gateway's beacon bytes, tracks its sequence counter, fakes its clock and matches power at one node with oracle knowledge.
- **Other benign confounders**: the same-SSID neighbour in B1 (half from the start, half switched on after learning), B6 (switched on after learning, half the same router model), gateway reboot, channel switch, node moved, client roaming.

What it does not model, and what a real radio would add:

- One 5 GHz channel at a time per witness; a twin on another channel is never seen (not simulated). No 2.4 GHz or 6 GHz band.
- No real co-channel traffic: no collisions, airtime contention or hidden nodes. Real captures have more, burstier loss; a missed reassociation request can make a client that came back look captured.
- No association table: the engine sees a client come back only through an association request heard by a deployed witness, although a real access point knows which clients are associated with it.
- An attacker that tracks the impersonated access point's sequence counter for its spoofed frames, or that jams instead of deauthenticating, is not simulated. Protected management frames (802.11w), which make spoofed deauthentication ineffective against clients that use them, are not modelled: every simulated client obeys a deauthentication.
- A client's real reason to stay on a twin (it knows the password, or the twin is open and the client auto-joins) is not modelled; the client stays whenever the twin is stronger.
- Learning windows are 120 s here; a deployment would learn for hours. Runs are short (300 s with attack, 600 s benign).
"""
