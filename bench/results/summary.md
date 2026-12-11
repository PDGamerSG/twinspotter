# TwinSpotter edge benchmark

**All detection, notice, false-alarm and timing numbers in this file are simulation results** from the TwinSpotter simulator (synthetic captures, no radio hardware). **Resource numbers are laptop measurements** on the machine listed below. Nothing here is a hardware measurement.

Generated 2026-12-11T09:56:50Z by `python -m bench.run --eval-seeds 4000-4149` in 11.8 min. Machine: macOS-27.2.1-arm64-arm-64bit-Mach-O, Python 3.13.15, 10 CPUs. The results published before this run (evaluation seeds 3000-3149, design without the two tiers) are kept unchanged at the end of this file (section 13).

## What these results show (simulation, evaluation seeds 4000-4149)

1. **Active twins with their own BSSID now raise alarms.** A7 (spoofed deauthentication, then capture when the twin is the stronger signal at the client): alarm 92.0% / 99.3% / 100.0% (gateway alone / + 1 node / + 2 nodes, n=150 each). A8 (lure, no deauthentication): alarm 2.0% / 3.3% / 3.3%.
2. **A passive twin raises a notice, not an alarm, as designed.** A1 (beacons only): notice 75.3% / 92.0% / 95.3%, alarm 0.0% / 0.0% / 0.0%. From the radio alone it is the same as a same-name neighbour; the notice asks someone to confirm it. Earlier published A1 detection was 0.0% in all deployments.
3. **False alarms and notices on benign homes, separately.** False alarms, all benign scenarios pooled: 0 / 3 / 4 in 6.67 simulated days. Notices: 134 / 232 / 264 (gateway alone / + 1 node / + 2 nodes); of these, new same-name neighbours B6 43 / 78 / 92 in 150 runs, B7 72 / 116 / 131 in 150 runs. Every genuine new same-name neighbour is expected to cost one notice.
4. **Twins that clone a home BSSID (unchanged checks).** A4 careful attacker 85.3% / 96.7% / 98.7%; A2 96.0% / 99.3% / 100.0%; A3 92.7% / 99.3% / 99.3%; A6 89.3% / 98.7% / 99.3%. Mesh nodes add coverage: the gain from one node is outside the 95% intervals for A4.
5. **Downgrade twin (A5)**: alarm 48.0% / 49.3% / 49.3%, notice 35.3% / 44.7% / 46.7%. A WPA2 copy in a transition-mode home is what a same-name neighbour advertises, so with its own BSSID it now raises a notice; it alarms when it clones the home BSSID, in a WPA3-only home, or with copied elements and other harm evidence.
6. **Limits.** Simulation only. A7 assumes an attacker whose spoofed frames use its own radio's sequence counter; one that tracks the access point's counter would defeat the sequence part of `spoofed_deauth` at witnesses other than the impersonated access point (the access point itself would still know). Client returns are seen only through association requests heard by the deployed witnesses. See sections 6 and 12.

## 1. Evaluation protocol

- Development seeds **0-39** (per scenario) were the only seeds used to develop and tune the engine and the new evidence.
- The consensus thresholds were tuned on the development seeds and frozen at 2026-12-11T09:47:25Z (`bench/results/frozen_params.json`) before any evaluation seed was simulated in this run.
- Evaluation seeds **4000-4149** (per scenario, 150 runs each) were simulated once, after freezing. Seeds 2000-2149 and 3000-3149 (earlier published runs) were not reused.
- What changed since the earlier published run (design section 14): a BSSID that is not the home's, was not heard while learning, is not a configured known neighbour and advertises the home SSID above a fixed signal level raises **one notice** (`twin_detected`, severity `warning`, `bssid_cloned` false; evidence `new_same_ssid_bssid`), once per BSSID per home. An **alarm** on such a BSSID needs evidence of harm: `spoofed_deauth` (deauthentication or disassociation in a home access point's name that it did not send), `client_capture` (a home client joins it and does not come back), `rsn_downgrade` (open or TKIP, or no SAE in a WPA3-only home; a WPA2 advert in a transition-mode home no longer counts) and `element_copy`. Alarms on such a BSSID are always `critical`. Checks on twins that clone a home BSSID are unchanged, plus `spoofed_deauth`.
- The simulator gained deauthentication and client capture: new attacks A7 (active twin) and A8 (lure twin), new benign scenario B7, and genuine deauthentication/disassociation from the home's own access points in every benign scenario and in A7/A8. **A1-A6 are byte-for-byte the same simulation as before** (checked by a test), so their numbers are comparable with the earlier run; B0-B6 now also contain genuine deauthentication frames.
- **A notice is not a detection.** It is a prompt for the operator or the household to confirm a new same-name network, and it is expected to fire for a genuine new neighbour. Notices never count against the false-alarm budget and are reported separately everywhere below. Notice definition (identical to the cloud's): `twin_detected` with severity `warning` and `bssid_cloned` false. An **alarm** is every other `twin_detected` or `downgrade_attempt` event.
- Tuning objective: maximise mean development alarm detection over attack scenarios A1-A8 and the three deployments, subject to at most 1 false alarm per simulated day per deployment on the development benign runs (notices are reported but do not count against the budget); among tied points, the centre of the tied plateau in each dimension.
- Frozen values: `theta` = 0.6 (twins on a home BSSID), `theta_alarm` = 0.9 (alarm on a BSSID of its own), `theta_downgrade` = 0.8, signal gate for gated evidence on unknown BSSIDs `imp_rssi_min` = -73 dBm. Notice gate (fixed by design, not tuned): `notice_rssi_min` = -80 dBm. Development result at these values: mean alarm detection 65.9%, false alarms per day gw 0.00, gw+1 0.00, gw+2 0.56.
- Development history of this run (development seeds only; no evaluation seed had been simulated): the first development tuning, with `spoofed_deauth` weighted 0.8, froze `theta_alarm` at 0.9, because a genuine same-name neighbour of the home's router model in a WPA3-only home reaches 0.85 from passive evidence alone (`rsn_downgrade` + `element_copy`). At that bar a spoofed deauthentication on its own could not raise an alarm (A7 development alarm detection 62.5% / 75.0% / 75.0%). A neighbour cannot send frames in the home access point's name, and on the development benign runs (about 2.5 genuine deauthentication frames per run) the check never fired, so its weight was raised to 0.9, the weight of the strongest single item, and development tuning was rerun. No other weight was changed; `client_capture` without a spoofed deauthentication stays at its design weight.
- Evidence weights (fixed by design, not part of the threshold grid): `spoofed_deauth` 0.9, `client_capture` 0.6 (0.9 within 10 s after a spoofed deauthentication; a client that comes back within 15 s is not captured), `rsn_downgrade` 0.7, `element_copy` up to 0.5, notice 0.6. All parameters are in `frozen_params.json` under `params`.
- Deployments: every simulated home has a gateway and two mesh nodes as access points. The three deployments differ only in which of them run the Witness software. The same simulated run is scored for all three (paired comparison).
- Alarm detection: an alarm that names the attacker's BSSID at or after the attack start. Notice rate: a notice that names the attacker's BSSID at or after the start. 95% intervals are Wilson score intervals for rates and exact Poisson intervals for counts per day.

## 2. Alarms per attack scenario (simulation, evaluation seeds)

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A1 Passive twin: own BSSID, home SSID, beacons only (n=150) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A2 Cloned BSSID, different hardware (n=150) | 96.0% (91.5%-98.2%) | 99.3% (96.3%-99.9%) | 100.0% (97.5%-100.0%) |
| A3 Cloned BSSID and cloned elements (n=150) | 92.7% (87.3%-95.9%) | 99.3% (96.3%-99.9%) | 99.3% (96.3%-99.9%) |
| A4 Careful: A3 + faked clock, tracked sequence, power matched at one node (n=150) | 85.3% (78.8%-90.1%) | 96.7% (92.4%-98.6%) | 98.7% (95.3%-99.6%) |
| A5 Downgrade twin: home SSID with WPA2-only (n=150) | 48.0% (40.2%-55.9%) | 49.3% (41.4%-57.3%) | 49.3% (41.4%-57.3%) |
| A6 Client downgrade in transition mode (probe-response twin) (n=150) | 89.3% (83.4%-93.3%) | 98.7% (95.3%-99.6%) | 99.3% (96.3%-99.9%) |
| A7 Active twin: own BSSID, spoofed deauthentication, then client capture (n=150) | 92.0% (86.5%-95.4%) | 99.3% (96.3%-99.9%) | 100.0% (97.5%-100.0%) |
| A8 Lure twin: own BSSID, client capture without deauthentication (n=150) | 2.0% (0.7%-5.7%) | 3.3% (1.4%-7.6%) | 3.3% (1.4%-7.6%) |

Cells: alarm detection rate (95% interval). A1 is a twin that only beacons. By design it raises a notice; it can alarm only on passive evidence (open security, which about half of the A1 runs advertise), and only if that evidence reaches `theta_alarm` (0.9).

### Does a second vantage point help? (alarms, simulation)

- **A1**: gateway + 1 node: same as gateway alone; gateway + 2 nodes: same as gateway alone; two nodes vs one node: no difference.
- **A2**: gateway + 1 node: +3.3 points vs gateway alone (95% intervals overlap, not a clear difference); gateway + 2 nodes: +4.0 points vs gateway alone (95% intervals overlap, not a clear difference); two nodes vs one node: +0.7 points (intervals overlap).
- **A3**: gateway + 1 node: +6.7 points vs gateway alone (intervals do not overlap); gateway + 2 nodes: +6.7 points vs gateway alone (intervals do not overlap); two nodes vs one node: no difference.
- **A4**: gateway + 1 node: +11.3 points vs gateway alone (intervals do not overlap); gateway + 2 nodes: +13.3 points vs gateway alone (intervals do not overlap); two nodes vs one node: +2.0 points (intervals overlap).
- **A5**: gateway + 1 node: +1.3 points vs gateway alone (95% intervals overlap, not a clear difference); gateway + 2 nodes: +1.3 points vs gateway alone (95% intervals overlap, not a clear difference); two nodes vs one node: no difference.
- **A6**: gateway + 1 node: +9.3 points vs gateway alone (intervals do not overlap); gateway + 2 nodes: +10.0 points vs gateway alone (intervals do not overlap); two nodes vs one node: +0.7 points (intervals overlap).
- **A7**: gateway + 1 node: +7.3 points vs gateway alone (intervals do not overlap); gateway + 2 nodes: +8.0 points vs gateway alone (intervals do not overlap); two nodes vs one node: +0.7 points (intervals overlap).
- **A8**: gateway + 1 node: +1.3 points vs gateway alone (95% intervals overlap, not a clear difference); gateway + 2 nodes: +1.3 points vs gateway alone (95% intervals overlap, not a clear difference); two nodes vs one node: no difference.

## 3. Notices per attack scenario (simulation, evaluation seeds)

Share of attack runs with a notice on the attacker's BSSID (twins that clone a home BSSID never raise a notice; their cells are 0% by design).

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A1 Passive twin: own BSSID, home SSID, beacons only (n=150) | 75.3% (67.9%-81.5%) | 92.0% (86.5%-95.4%) | 95.3% (90.7%-97.7%) |
| A2 Cloned BSSID, different hardware (n=150) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A3 Cloned BSSID and cloned elements (n=150) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A4 Careful: A3 + faked clock, tracked sequence, power matched at one node (n=150) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A5 Downgrade twin: home SSID with WPA2-only (n=150) | 35.3% (28.1%-43.3%) | 44.7% (36.9%-52.7%) | 46.7% (38.9%-54.6%) |
| A6 Client downgrade in transition mode (probe-response twin) (n=150) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A7 Active twin: own BSSID, spoofed deauthentication, then client capture (n=150) | 72.0% (64.3%-78.6%) | 93.3% (88.2%-96.3%) | 95.3% (90.7%-97.7%) |
| A8 Lure twin: own BSSID, client capture without deauthentication (n=150) | 73.3% (65.7%-79.8%) | 92.7% (87.3%-95.9%) | 95.3% (90.7%-97.7%) |

Own-BSSID scenarios side by side (gateway alone / + 1 node / + 2 nodes): A1 alarm 0.0% / 0.0% / 0.0%, notice 75.3% / 92.0% / 95.3%; A5 alarm 48.0% / 49.3% / 49.3%, notice 35.3% / 44.7% / 46.7%; A7 alarm 92.0% / 99.3% / 100.0%, notice 72.0% / 93.3% / 95.3%; A8 alarm 2.0% / 3.3% / 3.3%, notice 73.3% / 92.7% / 95.3%.

## 4. Benign scenarios: false alarms and notices per simulated day (simulation, evaluation seeds)

Exposure is monitored time after the learning window (each benign run is 600 s, of which 480 s are monitored). Each run contains its confounder once (and B0-B7 contain genuine deauthentication from the home's access points), so these runs are far more eventful than a real day; the rates are a stress figure, not a forecast. A genuine new same-name neighbour (B6, B7, and B1 when it switches on after learning) is expected to raise one notice per run; that is the design, and the count is shown, not hidden.

| Scenario | Deployment | false alarms per day (95% interval); count | notices per day (95% interval); count; runs with a notice |
|---|---|---|---|
| B0 Quiet home | gateway alone | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B0 Quiet home | gateway + 1 node | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B0 Quiet home | gateway + 2 nodes | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B1 Dense neighbours, one with the same SSID | gateway alone | 0.00 (0.00-4.43); 0 in 0.83 d | 22.80 (13.73-35.61); 19; 19 of 150 |
| B1 Dense neighbours, one with the same SSID | gateway + 1 node | 0.00 (0.00-4.43); 0 in 0.83 d | 45.60 (32.27-62.59); 38; 38 of 150 |
| B1 Dense neighbours, one with the same SSID | gateway + 2 nodes | 0.00 (0.00-4.43); 0 in 0.83 d | 49.20 (35.31-66.75); 41; 41 of 150 |
| B2 Gateway reboot (sequence and clock reset) | gateway alone | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B2 Gateway reboot (sequence and clock reset) | gateway + 1 node | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B2 Gateway reboot (sequence and clock reset) | gateway + 2 nodes | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B3 Channel switch | gateway alone | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B3 Channel switch | gateway + 1 node | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B3 Channel switch | gateway + 2 nodes | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B4 Mesh node moved to another room | gateway alone | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B4 Mesh node moved to another room | gateway + 1 node | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B4 Mesh node moved to another room | gateway + 2 nodes | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B5 Client roaming between gateway and nodes | gateway alone | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B5 Client roaming between gateway and nodes | gateway + 1 node | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B5 Client roaming between gateway and nodes | gateway + 2 nodes | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0; 0 of 150 |
| B6 Neighbour switches on a router with the same SSID after learning | gateway alone | 0.00 (0.00-4.43); 0 in 0.83 d | 51.60 (37.34-69.50); 43; 43 of 150 |
| B6 Neighbour switches on a router with the same SSID after learning | gateway + 1 node | 2.40 (0.29-8.67); 2 in 0.83 d | 93.60 (73.99-116.82); 78; 78 of 150 |
| B6 Neighbour switches on a router with the same SSID after learning | gateway + 2 nodes | 2.40 (0.29-8.67); 2 in 0.83 d | 110.40 (89.00-135.40); 92; 92 of 150 |
| B7 Strong new same-name neighbour that home clients try and fail to join | gateway alone | 0.00 (0.00-4.43); 0 in 0.83 d | 86.40 (67.60-108.81); 72; 72 of 150 |
| B7 Strong new same-name neighbour that home clients try and fail to join | gateway + 1 node | 1.20 (0.03-6.69); 1 in 0.83 d | 139.20 (115.02-166.96); 116; 116 of 150 |
| B7 Strong new same-name neighbour that home clients try and fail to join | gateway + 2 nodes | 2.40 (0.29-8.67); 2 in 0.83 d | 157.20 (131.43-186.54); 131; 131 of 150 |

All benign scenarios pooled: false alarms gateway alone 0 in 6.67 simulated days (0.00 per day), gateway + 1 node 3 in 6.67 simulated days (0.45 per day), gateway + 2 nodes 4 in 6.67 simulated days (0.60 per day); notices gateway alone 134 (20.10 per day), gateway + 1 node 232 (34.80 per day), gateway + 2 nodes 264 (39.60 per day).

False alarms seen (deployment, seed, checks, confounder):

- B6, gateway + 1 node, seed 4049: checks rssi_geometry; confounder: same_ssid_neighbour (same model: True, WPA2, on at 248.049 s); genuine deauthentications in the run: 1
- B6, gateway + 1 node, seed 4117: checks spoofed_deauth; confounder: same_ssid_neighbour (same model: False, WPA2, on at 206.282 s); genuine deauthentications in the run: 4
- B6, gateway + 2 nodes, seed 4049: checks rssi_geometry; confounder: same_ssid_neighbour (same model: True, WPA2, on at 248.049 s); genuine deauthentications in the run: 1
- B6, gateway + 2 nodes, seed 4117: checks spoofed_deauth; confounder: same_ssid_neighbour (same model: False, WPA2, on at 206.282 s); genuine deauthentications in the run: 4
- B7, gateway + 1 node, seed 4129: checks spoofed_deauth; confounder: same_ssid_neighbour (same model: True, WPA3-transition, on at 300.684 s); client_tries_neighbour; genuine deauthentications in the run: 1
- B7, gateway + 2 nodes, seed 4129: checks spoofed_deauth; confounder: same_ssid_neighbour (same model: True, WPA3-transition, on at 300.684 s); client_tries_neighbour; genuine deauthentications in the run: 1
- B7, gateway + 2 nodes, seed 4139: checks rssi_geometry; confounder: same_ssid_neighbour (same model: False, WPA2-PMF, on at 164.236 s); client_tries_neighbour; client_tries_neighbour; client_tries_neighbour; genuine deauthentications in the run: 2

Alarms in attack runs that did not name the attacker (before the attack, or another BSSID): gateway alone 0, gateway + 1 node 0, gateway + 2 nodes 0.

## 5. Time to alarm (simulation, evaluation seeds, runs with an alarm only)

From the attacker's first transmission to the alarm. The engine decides on a 1 s tick. The contract field `time_to_detect_ms` (first suspicious frame heard to decision) is shown as well. For A7 and A8 the alarm can only come after the attacker acts (deauthentication 5-20 s after its first beacon, capture confirmed after 15 s), so their times include that wait.

| Scenario | Deployment | n | median | 95th percentile | contract field median | contract field p95 |
|---|---|---|---|---|---|---|
| A2 | gateway alone | 144 | 0.7 s | 1.2 s | 0.6 s | 1.1 s |
| A2 | gateway + 1 node | 149 | 0.7 s | 1.1 s | 0.6 s | 1.1 s |
| A2 | gateway + 2 nodes | 150 | 0.7 s | 1.1 s | 0.6 s | 1.1 s |
| A3 | gateway alone | 139 | 0.7 s | 1.6 s | 0.6 s | 1.1 s |
| A3 | gateway + 1 node | 149 | 0.7 s | 1.2 s | 0.7 s | 1.2 s |
| A3 | gateway + 2 nodes | 149 | 0.7 s | 1.2 s | 0.7 s | 1.3 s |
| A4 | gateway alone | 128 | 0.8 s | 10.0 s | 0.7 s | 1.6 s |
| A4 | gateway + 1 node | 145 | 0.8 s | 13.4 s | 0.8 s | 10.4 s |
| A4 | gateway + 2 nodes | 148 | 0.8 s | 8.3 s | 0.8 s | 14.4 s |
| A5 | gateway alone | 72 | 0.8 s | 5.7 s | 0.7 s | 1.1 s |
| A5 | gateway + 1 node | 74 | 0.7 s | 1.2 s | 0.7 s | 1.1 s |
| A5 | gateway + 2 nodes | 74 | 0.7 s | 1.2 s | 0.7 s | 1.2 s |
| A6 | gateway alone | 134 | 6.1 s | 19.2 s | 1.0 s | 3.1 s |
| A6 | gateway + 1 node | 148 | 5.8 s | 18.5 s | 1.2 s | 5.8 s |
| A6 | gateway + 2 nodes | 149 | 5.8 s | 18.4 s | 1.3 s | 6.6 s |
| A7 | gateway alone | 138 | 13.5 s | 20.3 s | 0.7 s | 17.5 s |
| A7 | gateway + 1 node | 149 | 13.0 s | 19.9 s | 0.8 s | 17.9 s |
| A7 | gateway + 2 nodes | 150 | 13.0 s | 19.9 s | 0.8 s | 17.9 s |
| A8 | gateway alone | 3 | 58.3 s | 61.4 s | 49.9 s | 50.0 s |
| A8 | gateway + 1 node | 5 | 49.1 s | 61.1 s | 49.1 s | 50.0 s |
| A8 | gateway + 2 nodes | 5 | 49.1 s | 61.1 s | 49.1 s | 50.0 s |

## 6. Known failures: alarms missed and why (simulation, evaluation seeds)

Reasons come from the simulator's ground truth: how many attacker frames each active witness received, and which checks produced any evidence.

- **A1, gateway alone**: 150 without an alarm of 150. 122 heard, evidence below the decision threshold; 22 heard, but no check produced evidence; 3 not heard by any witness of this deployment; 3 heard only a few frames (signal near the sensitivity floor). Attacker position: 77 outside the home, 73 inside the home.
  - Checks that produced some evidence in the below-threshold runs: new_same_ssid_bssid (113), stronger_than_neighbours (78), rsn_downgrade (60), rssi_geometry (10).
- **A1, gateway + 1 node**: 150 without an alarm of 150. 145 heard, evidence below the decision threshold; 4 heard, but no check produced evidence; 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 77 outside the home, 73 inside the home.
  - Checks that produced some evidence in the below-threshold runs: new_same_ssid_bssid (138), stronger_than_neighbours (118), rsn_downgrade (68), rssi_geometry (23).
- **A1, gateway + 2 nodes**: 150 without an alarm of 150. 147 heard, evidence below the decision threshold; 3 heard, but no check produced evidence. Attacker position: 77 outside the home, 73 inside the home.
  - Checks that produced some evidence in the below-threshold runs: new_same_ssid_bssid (143), stronger_than_neighbours (130), rsn_downgrade (69), rssi_geometry (38).
- **A2, gateway alone**: 6 without an alarm of 150. 6 not heard by any witness of this deployment. Attacker position: 6 outside the home.
- **A2, gateway + 1 node**: 1 without an alarm of 150. 1 not heard by any witness of this deployment. Attacker position: 1 outside the home.
- **A3, gateway alone**: 11 without an alarm of 150. 8 not heard by any witness of this deployment; 3 heard only a few frames (signal near the sensitivity floor). Attacker position: 11 outside the home.
- **A3, gateway + 1 node**: 1 without an alarm of 150. 1 not heard by any witness of this deployment. Attacker position: 1 outside the home.
- **A3, gateway + 2 nodes**: 1 without an alarm of 150. 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 1 outside the home.
- **A4, gateway alone**: 22 without an alarm of 150. 17 not heard by any witness of this deployment; 5 heard only a few frames (signal near the sensitivity floor). Attacker position: 13 inside the home, 9 outside the home.
- **A4, gateway + 1 node**: 5 without an alarm of 150. 2 heard only a few frames (signal near the sensitivity floor); 2 heard, evidence below the decision threshold; 1 not heard by any witness of this deployment. Attacker position: 5 outside the home.
  - Checks that produced some evidence in the below-threshold runs: seq_interleave (2).
- **A4, gateway + 2 nodes**: 2 without an alarm of 150. 1 heard, evidence below the decision threshold; 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 2 outside the home.
  - Checks that produced some evidence in the below-threshold runs: seq_interleave (1).
- **A5, gateway alone**: 78 without an alarm of 150. 66 heard, evidence below the decision threshold; 7 heard, but no check produced evidence; 3 not heard by any witness of this deployment; 2 heard only a few frames (signal near the sensitivity floor). Attacker position: 42 outside the home, 36 inside the home.
  - Checks that produced some evidence in the below-threshold runs: element_copy (66), new_same_ssid_bssid (53), stronger_than_neighbours (37), rsn_downgrade (13), rssi_geometry (6).
- **A5, gateway + 1 node**: 76 without an alarm of 150. 74 heard, evidence below the decision threshold; 1 heard only a few frames (signal near the sensitivity floor); 1 heard, but no check produced evidence. Attacker position: 40 outside the home, 36 inside the home.
  - Checks that produced some evidence in the below-threshold runs: element_copy (73), new_same_ssid_bssid (67), stronger_than_neighbours (58), rssi_geometry (16), rsn_downgrade (14).
- **A5, gateway + 2 nodes**: 76 without an alarm of 150. 74 heard, evidence below the decision threshold; 2 heard, but no check produced evidence. Attacker position: 40 outside the home, 36 inside the home.
  - Checks that produced some evidence in the below-threshold runs: element_copy (74), new_same_ssid_bssid (70), stronger_than_neighbours (61), rssi_geometry (20), rsn_downgrade (14).
- **A6, gateway alone**: 16 without an alarm of 150. 11 not heard by any witness of this deployment; 5 heard only a few frames (signal near the sensitivity floor). Attacker position: 15 outside the home, 1 inside the home.
- **A6, gateway + 1 node**: 2 without an alarm of 150. 1 not heard by any witness of this deployment; 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 2 outside the home.
- **A6, gateway + 2 nodes**: 1 without an alarm of 150. 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 1 outside the home.
- **A7, gateway alone**: 12 without an alarm of 150. 7 not heard by any witness of this deployment; 3 heard only a few frames (signal near the sensitivity floor); 1 heard, but no check produced evidence; 1 heard, evidence below the decision threshold. Attacker position: 11 outside the home, 1 inside the home. Client captured in 1 of these runs (in the others the client stayed or came back).
  - Checks that produced some evidence in the below-threshold runs: client_capture (1).
- **A7, gateway + 1 node**: 1 without an alarm of 150. 1 not heard by any witness of this deployment. Attacker position: 1 outside the home. Client captured in 0 of these runs (in the others the client stayed or came back).
- **A8, gateway alone**: 147 without an alarm of 150. 132 heard, evidence below the decision threshold; 7 heard, but no check produced evidence; 6 heard only a few frames (signal near the sensitivity floor); 2 not heard by any witness of this deployment. Attacker position: 76 outside the home, 71 inside the home. Client captured in 55 of these runs (in the others the client stayed or came back).
  - Checks that produced some evidence in the below-threshold runs: new_same_ssid_bssid (107), stronger_than_neighbours (81), element_copy (59), client_capture (53), rsn_downgrade (30), rssi_geometry (14).
- **A8, gateway + 1 node**: 145 without an alarm of 150. 142 heard, evidence below the decision threshold; 2 heard, but no check produced evidence; 1 not heard by any witness of this deployment. Attacker position: 76 outside the home, 69 inside the home. Client captured in 53 of these runs (in the others the client stayed or came back).
  - Checks that produced some evidence in the below-threshold runs: new_same_ssid_bssid (134), stronger_than_neighbours (100), element_copy (64), client_capture (53), rsn_downgrade (30), rssi_geometry (24).
- **A8, gateway + 2 nodes**: 145 without an alarm of 150. 144 heard, evidence below the decision threshold; 1 heard, but no check produced evidence. Attacker position: 76 outside the home, 69 inside the home. Client captured in 53 of these runs (in the others the client stayed or came back).
  - Checks that produced some evidence in the below-threshold runs: new_same_ssid_bssid (138), stronger_than_neighbours (119), element_copy (66), client_capture (53), rssi_geometry (40), rsn_downgrade (31).

## 7. Ablations, second operating point and evidence firing (simulation, evaluation seeds)

Same evaluation runs, consensus replayed with evidence from some checks removed. `no_seq_clock` drops `seq_interleave` and `skew_bimodal`; `signal_only` also drops `ie_mismatch`. Alarm detection:

**no_seq_clock**

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A1 Passive twin: own BSSID, home SSID, beacons only (n=150) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A2 Cloned BSSID, different hardware (n=150) | 96.0% (91.5%-98.2%) | 98.0% (94.3%-99.3%) | 99.3% (96.3%-99.9%) |
| A3 Cloned BSSID and cloned elements (n=150) | 92.7% (87.3%-95.9%) | 92.7% (87.3%-95.9%) | 98.0% (94.3%-99.3%) |
| A4 Careful: A3 + faked clock, tracked sequence, power matched at one node (n=150) | 85.3% (78.8%-90.1%) | 85.3% (78.8%-90.1%) | 94.7% (89.8%-97.3%) |
| A5 Downgrade twin: home SSID with WPA2-only (n=150) | 48.0% (40.2%-55.9%) | 49.3% (41.4%-57.3%) | 49.3% (41.4%-57.3%) |
| A6 Client downgrade in transition mode (probe-response twin) (n=150) | 89.3% (83.4%-93.3%) | 98.7% (95.3%-99.6%) | 99.3% (96.3%-99.9%) |
| A7 Active twin: own BSSID, spoofed deauthentication, then client capture (n=150) | 92.0% (86.5%-95.4%) | 99.3% (96.3%-99.9%) | 100.0% (97.5%-100.0%) |
| A8 Lure twin: own BSSID, client capture without deauthentication (n=150) | 2.0% (0.7%-5.7%) | 3.3% (1.4%-7.6%) | 3.3% (1.4%-7.6%) |

**signal_only**

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A1 Passive twin: own BSSID, home SSID, beacons only (n=150) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A2 Cloned BSSID, different hardware (n=150) | 96.0% (91.5%-98.2%) | 96.0% (91.5%-98.2%) | 96.7% (92.4%-98.6%) |
| A3 Cloned BSSID and cloned elements (n=150) | 92.7% (87.3%-95.9%) | 92.7% (87.3%-95.9%) | 98.0% (94.3%-99.3%) |
| A4 Careful: A3 + faked clock, tracked sequence, power matched at one node (n=150) | 85.3% (78.8%-90.1%) | 85.3% (78.8%-90.1%) | 94.7% (89.8%-97.3%) |
| A5 Downgrade twin: home SSID with WPA2-only (n=150) | 48.0% (40.2%-55.9%) | 48.0% (40.2%-55.9%) | 48.0% (40.2%-55.9%) |
| A6 Client downgrade in transition mode (probe-response twin) (n=150) | 89.3% (83.4%-93.3%) | 98.7% (95.3%-99.6%) | 99.3% (96.3%-99.9%) |
| A7 Active twin: own BSSID, spoofed deauthentication, then client capture (n=150) | 92.0% (86.5%-95.4%) | 99.3% (96.3%-99.9%) | 100.0% (97.5%-100.0%) |
| A8 Lure twin: own BSSID, client capture without deauthentication (n=150) | 2.0% (0.7%-5.7%) | 3.3% (1.4%-7.6%) | 3.3% (1.4%-7.6%) |

**Second operating point (more sensitive)**

Chosen on development seeds by the rule: same objective with at most 5 false alarms per simulated day per deployment on development benign runs. Values: `theta` = 0.6, `theta_alarm` = 0.55, `theta_downgrade` = 0.8, `imp_rssi_min` = -82 dBm. The main operating point remains the default.

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A1 Passive twin: own BSSID, home SSID, beacons only (n=150) | 36.0% (28.8%-43.9%) | 44.0% (36.3%-52.0%) | 44.7% (36.9%-52.7%) |
| A2 Cloned BSSID, different hardware (n=150) | 96.0% (91.5%-98.2%) | 99.3% (96.3%-99.9%) | 100.0% (97.5%-100.0%) |
| A3 Cloned BSSID and cloned elements (n=150) | 92.7% (87.3%-95.9%) | 99.3% (96.3%-99.9%) | 99.3% (96.3%-99.9%) |
| A4 Careful: A3 + faked clock, tracked sequence, power matched at one node (n=150) | 85.3% (78.8%-90.1%) | 96.7% (92.4%-98.6%) | 98.7% (95.3%-99.6%) |
| A5 Downgrade twin: home SSID with WPA2-only (n=150) | 55.3% (47.3%-63.1%) | 58.7% (50.7%-66.2%) | 58.7% (50.7%-66.2%) |
| A6 Client downgrade in transition mode (probe-response twin) (n=150) | 89.3% (83.4%-93.3%) | 98.7% (95.3%-99.6%) | 99.3% (96.3%-99.9%) |
| A7 Active twin: own BSSID, spoofed deauthentication, then client capture (n=150) | 93.3% (88.2%-96.3%) | 99.3% (96.3%-99.9%) | 100.0% (97.5%-100.0%) |
| A8 Lure twin: own BSSID, client capture without deauthentication (n=150) | 49.3% (41.4%-57.3%) | 54.0% (46.0%-61.8%) | 54.7% (46.7%-62.4%) |

False alarms at this point, all benign scenarios pooled: gateway alone 21 in 6.67 simulated days (3.15 per day), gateway + 1 node 25 in 6.67 simulated days (3.75 per day), gateway + 2 nodes 28 in 6.67 simulated days (4.20 per day). By scenario: B0 0/0/0; B1 2/3/3; B2 0/0/0; B3 0/0/0; B4 0/0/0; B5 0/0/0; B6 4/8/8; B7 15/14/17 (gateway alone / + 1 node / + 2 nodes).

**Which checks produce evidence** (share of runs with any evidence from the check, before any threshold; gateway + 2 nodes):

| Scenario | self_bssid | seq_interleave | skew_bimodal | ie_mismatch | rssi_geometry | new_same_ssid_bssid | spoofed_deauth | client_capture | element_copy | stronger_than_neighbours | rsn_downgrade | client_downgrade |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| A1 | 0% | 0% | 0% | 0% | 25% | 95% | 0% | 0% | 0% | 87% | 46% | 0% |
| A2 | 96% | 100% | 100% | 100% | 99% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| A3 | 93% | 99% | 99% | 0% | 98% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| A4 | 85% | 99% | 15% | 0% | 97% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| A5 | 48% | 49% | 49% | 49% | 62% | 47% | 0% | 0% | 49% | 41% | 59% | 0% |
| A6 | 89% | 97% | 95% | 97% | 89% | 0% | 0% | 0% | 0% | 0% | 97% | 100% |
| A7 | 0% | 1% | 0% | 0% | 27% | 95% | 100% | 33% | 39% | 83% | 11% | 0% |
| A8 | 0% | 0% | 0% | 0% | 28% | 95% | 0% | 39% | 47% | 83% | 24% | 0% |
| B0 | 0% | 1% | 0% | 0% | 51% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| B1 | 0% | 0% | 0% | 0% | 47% | 27% | 0% | 0% | 18% | 13% | 2% | 0% |
| B2 | 0% | 0% | 1% | 0% | 55% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| B3 | 0% | 0% | 0% | 0% | 65% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| B4 | 0% | 0% | 0% | 0% | 58% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| B5 | 0% | 0% | 0% | 0% | 49% | 0% | 0% | 0% | 0% | 0% | 0% | 0% |
| B6 | 0% | 0% | 0% | 0% | 49% | 61% | 1% | 0% | 41% | 45% | 5% | 0% |
| B7 | 0% | 0% | 0% | 0% | 51% | 87% | 1% | 0% | 45% | 73% | 11% | 0% |

## 8. Sensitivity: lighter walls (simulation, evaluation seeds 4000-4059)

Same frozen thresholds; interior walls 4-8 dB and outer walls 10-16 dB instead of 6-10 dB and 12-20 dB.

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A2 Cloned BSSID, different hardware (light walls) (n=60) | 100.0% (94.0%-100.0%) | 100.0% (94.0%-100.0%) | 100.0% (94.0%-100.0%) |
| A3 Cloned BSSID and cloned elements (light walls) (n=60) | 100.0% (94.0%-100.0%) | 100.0% (94.0%-100.0%) | 100.0% (94.0%-100.0%) |
| A4 Careful: A3 + faked clock, tracked sequence, power matched at one node (light walls) (n=60) | 93.3% (84.1%-97.4%) | 100.0% (94.0%-100.0%) | 100.0% (94.0%-100.0%) |
| A7 Active twin: own BSSID, spoofed deauthentication, then client capture (light walls) (n=60) | 95.0% (86.3%-98.3%) | 98.3% (91.1%-99.7%) | 100.0% (94.0%-100.0%) |

- A2, default walls: the gateway received no attacker frame in 6 of 150 evaluation runs.
- A3, default walls: the gateway received no attacker frame in 8 of 150 evaluation runs.
- A4, default walls: the gateway received no attacker frame in 17 of 150 evaluation runs.
- A7, default walls: the gateway received no attacker frame in 7 of 150 evaluation runs.
- A7: attacker inside the home in 75 of 150 runs; the victim client was captured in 54 of 150 (the twin was stronger than the home at the client). An attacker outside the outer wall rarely out-shouts the home at the client in this model; it still deauthenticates.

## 9. Readiness parsing accuracy (simulation: synthetic device profiles)

Each of the 14 synthetic device profiles builds an association request (3 random addresses each) against each access-point offer; the engine parses it. 'Caps exact' means all eight capability flags are right.

| Access point offers | devices | caps exact | verdict | Wi-Fi generation | vendor |
|---|---|---|---|---|---|
| WPA3-transition (SAE-EXT offered) | 42 | 100.0% | 100.0% | 100.0% | 100.0% |
| WPA3-transition | 42 | 85.7% | 100.0% | 100.0% | 100.0% |
| WPA3 (SAE-EXT offered) | 21 | 100.0% | 100.0% | 100.0% | 100.0% |
| WPA2 | 42 | 50.0% | 50.0% | 100.0% | 100.0% |

In the evaluation runs (gateway + 2 nodes), per home security mode: WPA3: 1570/1571 clients reported, caps exact 1281/1570, verdict right 1570/1570; WPA2: 2775/2775 clients reported, caps exact 1347/2775, verdict right 1347/2775; WPA3-transition: 7765/7766 clients reported, caps exact 7099/7765, verdict right 7765/7765.

Every migration plan now ends with `enable_transition_disable` (Transition Disable, WPA3 specification v3.0 onwards), after every device is confirmed to support it.

## 10. Resource use (laptop measurements)

Measured on macOS-27.2.1-arm64-arm-64bit-Mach-O (10 CPUs), Python 3.13.15, pure-Python engine, one process. A gateway CPU (ARM, lower clock) will be slower; these are not gateway numbers.

| Run (fresh process) | frames | capture time | CPU time | frames per CPU second | CPU per frame | peak RSS of process | engine Python allocations peak |
|---|---|---|---|---|---|---|---|
| B1 seed 4000, gateway + 2 nodes | 78,386 | 600 s | 1.05 s | 74,471 | 13.4 us | 94 MB (after imports 94 MB) | 2.3 MB |
| A4 seed 4000, gateway + 2 nodes | 27,318 | 300 s | 0.48 s | 56,681 | 17.6 us | 87 MB (after imports 87 MB) | 2.4 MB |
| B0 seed 4000, gateway alone | 34,023 | 600 s | 0.28 s | 123,371 | 8.1 us | 97 MB (after imports 97 MB) | 1.0 MB |

All evaluation runs together (frames read from capture files, all witnesses of the deployment):

| Deployment | frames | CPU time | frames per CPU second | CPU share of real time |
|---|---|---|---|---|
| gateway alone | 37,729,480 | 369 s | 102,157 | 0.03% |
| gateway + 1 node | 76,175,662 | 1039 s | 73,286 | 0.10% |
| gateway + 2 nodes | 114,951,127 | 1947 s | 59,039 | 0.18% |

Event bytes per home per day (computed from simulated event sizes, gateway + 2 nodes): one heartbeat per hour (244 B), one readiness report per day (2036 B), incidents at the simulated benign rate (0.60 false alarms and 39.60 notices per day x 1185 B): **54.2 KiB per home per day**, uncompressed JSON.

## 11. Demo events for the cloud (simulation)

`demo_events.jsonl`: 57 contract events from 20 simulated homes (seeds 5000-5019), gateway + 2 nodes, frozen thresholds. Contract problems found by the validator: 0.

| Home | Building | Scenario | Notices | Alarms (attacker_fp) | last plan step |
|---|---|---|---|---|---|
| home-0101 | bldg-07 | A2 | 0 | twin_detected critical (fp-22fa303e) | enable_transition_disable |
| home-0102 | bldg-07 | A2 | 0 | twin_detected critical (fp-22fa303e) | enable_transition_disable |
| home-0103 | bldg-07 | A2 | 0 | twin_detected critical (fp-22fa303e) | enable_transition_disable |
| home-0104 | bldg-07 | A2 | 0 | twin_detected critical (fp-22fa303e) | enable_transition_disable |
| home-0105 | bldg-07 | A2 | 0 | twin_detected critical (fp-22fa303e) | enable_transition_disable |
| home-0106 | bldg-07 | A2 | 0 | twin_detected critical (fp-22fa303e) | enable_transition_disable |
| home-0107 | bldg-07 | B0 | 0 | - | enable_transition_disable |
| home-0108 | bldg-07 | B5 | 0 | - | enable_transition_disable |
| home-0109 | bldg-03 | A7 | 1 | twin_detected critical (fp-ee9516eb) | enable_transition_disable |
| home-0110 | bldg-03 | A7 | 1 | twin_detected critical (fp-ee9516eb) | enable_transition_disable |
| home-0111 | bldg-03 | A7 | 1 | twin_detected critical (fp-ee9516eb) | enable_transition_disable |
| home-0112 | bldg-12 | A4 | 0 | twin_detected critical (fp-90b2dc3e) | enable_transition_disable |
| home-0113 | bldg-12 | A6 | 0 | twin_detected critical (fp-7c7fc924), downgrade_attempt warning (fp-7c7fc924) | enable_transition_disable |
| home-0114 | - | B0 | 0 | - | enable_transition_disable |
| home-0115 | - | B1 | 0 | - | enable_transition_disable |
| home-0116 | - | B2 | 0 | - | enable_transition_disable |
| home-0117 | - | B4 | 0 | - | enable_transition_disable |
| home-0118 | - | B7 | 1 | - | enable_transition_disable |
| home-0119 | - | A1 | 1 | - | enable_transition_disable |
| home-0120 | - | B6 | 0 | - | enable_transition_disable |

Homes where a notice later escalated to an alarm on the same transmitter: home-0109, home-0110, home-0111.

## 12. Simulator assumptions and limits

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


## 13. Earlier published results (evaluation seeds 3000-3149, design before the two tiers, kept unchanged)

Everything below this heading is the summary published before this run, copied unchanged from `bench/results/earlier_published_summary_seeds_3000-3149.md` (only its headings are moved down two levels). Its numbers come from evaluation seeds 3000-3149 and the earlier design; they are simulation results. The compact numbers are in `earlier_published_results_seeds_3000-3149.json`.

### TwinSpotter edge benchmark

**All detection, false-alarm and timing numbers in this file are simulation results** from the TwinSpotter simulator (synthetic captures, no radio hardware). **Resource numbers are laptop measurements** on the machine listed below. Nothing here is a hardware measurement.

Generated 2026-12-11T08:03:04Z by `python -m bench.run` in 10.3 min. Machine: macOS-27.2.1-arm64-arm-64bit-Mach-O, Python 3.13.15, 10 CPUs.

#### What these results show (simulation)

1. **Mesh nodes add coverage.** Against the careful attacker (A4), detection is 82.7% with the gateway alone, 96.7% with one node and 98.7% with two (n=150 each). The gateway misses a twin it cannot hear; a node that hears both the twin and the real gateway catches it, mostly through the sequence-number check. A second node adds no difference the 95% intervals can resolve.
2. **Signal geometry: a weak result that costs false alarms.** Comparing signal levels from two or more places separates attacks from benign homes only poorly: the geometry checks also raised evidence in 51.2% of benign runs with two nodes (people moving, fading). At the frozen threshold (0.6) the cross-witness form (weight 0.6) can decide alone, and the only false alarms at the main operating point came from it (1 false alarm: B1 seed 3065, gateway + 2 nodes). With the sequence and clock checks removed (signal_only ablation), A4 is 82.7% / 82.7% / 96.7% (gateway alone / + 1 node / + 2 nodes). That two-node gain exists only because the frozen threshold lets one cross-witness indication decide; the earlier design (threshold 0.75) showed no geometry gain, and this threshold came from a tie-break on development data. Treat the geometry claim as unproven.
3. **Still missed.** Twins with their own BSSID: A1 0.0% / 0.0% / 0.0%; A5 41.3% / 45.3% / 45.3% (gateway alone / + 1 node / + 2 nodes). False alarms from a neighbour who switches on a same-SSID router (B6): 0 / 0 / 0 in 0.83 simulated days each. All benign scenarios: 0 / 0 / 1 alarms in 5.83 simulated days. A twin outside the home that does not copy the home's elements looks like a neighbour and is not caught; a same-model neighbour close to the home looks like a twin. Twins the gateway alone cannot hear are missed without nodes; a twin on another channel is never seen (not simulated).
4. **The own-BSSID evidence only pays off with false alarms.** At the zero-false-alarm point, development tuning set `theta_foreign` to 0.95, which the new evidence cannot reach, so it changes nothing there. At the more sensitive point (at most 5 false alarms per day on development seeds) A1 is 20.7% / 31.3% / 36.0% and A5 60.0% / 74.0% / 79.3%, with 13 / 20 / 25 false alarms in 5.83 simulated days, of which B6 6 / 9 / 12.

#### 1. Evaluation protocol

- Development seeds **0-39** (per scenario) were the only seeds used to develop and tune the engine.
- The consensus thresholds were tuned on the development seeds and frozen at 2026-12-11T07:54:50Z (`bench/results/frozen_params.json`) before any evaluation seed was simulated in this run.
- Evaluation seeds **3000-3149** (per scenario, 150 runs each) were never used for tuning. All tables below use evaluation seeds only, unless marked otherwise.
- Design history (2026-12-11): the earlier design caught twins that clone a home BSSID but missed every twin with its own BSSID (A1 0%, A5 55-58%), because evidence about an unknown BSSID could not reach the threshold without false alarms from same-SSID neighbours. The current design adds two evidence items for a same-SSID BSSID that first appears after learning: `element_copy` (its static beacon elements are a near-copy of the home access point's) and `stronger_than_neighbours` (its signal exceeds every neighbouring network the witness heard while learning). Benign scenario B6 (a neighbour switching on a same-SSID router after learning, half of them the same router model as the home) was added. A first tuning with one shared threshold froze `theta` at 0.95, because the new evidence also fires on B6 neighbours and the only way to keep zero false alarms was to raise the bar for every twin, including cloned-BSSID twins (development detection fell from 71.4% to 69.6%). That run was stopped before any evaluation result was computed, and twins with a BSSID of their own got their own threshold `theta_foreign`. Nothing else in the engine changed; development tuning was rerun on seeds 0-39 and the thresholds frozen before the fresh evaluation seeds 3000-3149 were simulated, once. The earlier design's numbers are kept in section 10.
- Earlier runs of the earlier design used evaluation seeds 2000-2149, and seeds 1000-1009 served once as a pipeline check; neither set is used below.
- Tuning objective: maximise mean development detection over attack scenarios A1-A6 and the three deployments, subject to at most 1 false alarm per simulated day per deployment on the development benign runs; among tied points, the centre of the tied plateau in each dimension.
- Frozen values: decision threshold `theta` = 0.6 (twins on a home BSSID), `theta_foreign` = 0.95 (twins with a BSSID of their own), downgrade threshold `theta_downgrade` = 0.8, signal gate for unknown BSSIDs `imp_rssi_min` = -73 dBm. Development result at these values: mean detection 71.7%, false alarms per day gw 0.00, gw+1 0.00, gw+2 0.00.
- The witness gates (window lengths, outlier rules, check weights) were fixed by design and adjusted only while developing on development seeds; they are listed in `frozen_params.json` under `params`.
- Deployments: every simulated home has a gateway and two mesh nodes as access points. The three deployments differ only in which of them run the Witness software: the gateway alone, the gateway and node-1, or all three. The same simulated run is scored for all three deployments (paired comparison).
- Detection: an incident (`twin_detected` or `downgrade_attempt`) that names the attacker's BSSID at or after the attack start. 95% intervals are Wilson score intervals.

#### 2. Detection rate per attack scenario (simulation, evaluation seeds)

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A1 Naive twin: same SSID, different BSSID (n=150) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A2 Cloned BSSID, different hardware (n=150) | 96.0% (91.5%-98.2%) | 100.0% (97.5%-100.0%) | 100.0% (97.5%-100.0%) |
| A3 Cloned BSSID and cloned elements (n=150) | 96.0% (91.5%-98.2%) | 100.0% (97.5%-100.0%) | 100.0% (97.5%-100.0%) |
| A4 Careful: A3 + faked clock, tracked sequence, power matched at one node (n=150) | 82.7% (75.8%-87.9%) | 96.7% (92.4%-98.6%) | 98.7% (95.3%-99.6%) |
| A5 Downgrade twin: home SSID with WPA2-only (n=150) | 41.3% (33.8%-49.3%) | 45.3% (37.6%-53.3%) | 45.3% (37.6%-53.3%) |
| A6 Client downgrade in transition mode (probe-response twin) (n=150) | 89.3% (83.4%-93.3%) | 98.0% (94.3%-99.3%) | 98.7% (95.3%-99.6%) |

Cells: detection rate (95% interval).

##### Does a second vantage point help? (simulation)

- **A1**: gateway + 1 node: same as gateway alone; gateway + 2 nodes: same as gateway alone; two nodes vs one node: no difference.
- **A2**: gateway + 1 node: +4.0 points vs gateway alone (95% intervals overlap, not a clear difference); gateway + 2 nodes: +4.0 points vs gateway alone (95% intervals overlap, not a clear difference); two nodes vs one node: no difference.
- **A3**: gateway + 1 node: +4.0 points vs gateway alone (95% intervals overlap, not a clear difference); gateway + 2 nodes: +4.0 points vs gateway alone (95% intervals overlap, not a clear difference); two nodes vs one node: no difference.
- **A4**: gateway + 1 node: +14.0 points vs gateway alone (intervals do not overlap); gateway + 2 nodes: +16.0 points vs gateway alone (intervals do not overlap); two nodes vs one node: +2.0 points (intervals overlap).
- **A5**: gateway + 1 node: +4.0 points vs gateway alone (95% intervals overlap, not a clear difference); gateway + 2 nodes: +4.0 points vs gateway alone (95% intervals overlap, not a clear difference); two nodes vs one node: no difference.
- **A6**: gateway + 1 node: +8.7 points vs gateway alone (intervals do not overlap); gateway + 2 nodes: +9.3 points vs gateway alone (intervals do not overlap); two nodes vs one node: +0.7 points (intervals overlap).

##### Ablation: an attacker that hides its sequence counter and clock perfectly (simulation)

Same evaluation runs, consensus replayed with evidence from some checks removed. `no_seq_clock` drops `seq_interleave` and `skew_bimodal`; `signal_only` also drops `ie_mismatch`, so only the self check, the signal-geometry check, the unknown-BSSID checks and the security checks remain. This isolates the core claim (signal geometry seen from two or more places).

**no_seq_clock**

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A1 | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A2 | 96.0% (91.5%-98.2%) | 99.3% (96.3%-99.9%) | 100.0% (97.5%-100.0%) |
| A3 | 96.0% (91.5%-98.2%) | 96.0% (91.5%-98.2%) | 99.3% (96.3%-99.9%) |
| A4 | 82.7% (75.8%-87.9%) | 82.7% (75.8%-87.9%) | 96.7% (92.4%-98.6%) |
| A5 | 41.3% (33.8%-49.3%) | 45.3% (37.6%-53.3%) | 45.3% (37.6%-53.3%) |
| A6 | 89.3% (83.4%-93.3%) | 98.0% (94.3%-99.3%) | 98.7% (95.3%-99.6%) |

- A3 under `no_seq_clock`: gateway + 1 node: same as gateway alone; gateway + 2 nodes: +3.3 points vs gateway alone (95% intervals overlap, not a clear difference); two nodes vs one node: +3.3 points (intervals overlap).
- A4 under `no_seq_clock`: gateway + 1 node: same as gateway alone; gateway + 2 nodes: +14.0 points vs gateway alone (intervals do not overlap); two nodes vs one node: +14.0 points.

**signal_only**

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A1 | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A2 | 96.0% (91.5%-98.2%) | 96.0% (91.5%-98.2%) | 97.3% (93.3%-99.0%) |
| A3 | 96.0% (91.5%-98.2%) | 96.0% (91.5%-98.2%) | 99.3% (96.3%-99.9%) |
| A4 | 82.7% (75.8%-87.9%) | 82.7% (75.8%-87.9%) | 96.7% (92.4%-98.6%) |
| A5 | 41.3% (33.8%-49.3%) | 41.3% (33.8%-49.3%) | 44.7% (36.9%-52.7%) |
| A6 | 89.3% (83.4%-93.3%) | 98.0% (94.3%-99.3%) | 98.7% (95.3%-99.6%) |

- A3 under `signal_only`: gateway + 1 node: same as gateway alone; gateway + 2 nodes: +3.3 points vs gateway alone (95% intervals overlap, not a clear difference); two nodes vs one node: +3.3 points (intervals overlap).
- A4 under `signal_only`: gateway + 1 node: same as gateway alone; gateway + 2 nodes: +14.0 points vs gateway alone (intervals do not overlap); two nodes vs one node: +14.0 points.

##### Second operating point: more sensitive (simulation, evaluation seeds)

Chosen on development seeds by the rule: same objective with at most 5 false alarms per simulated day per deployment on development benign runs. Values: `theta` = 0.6, `theta_foreign` = 0.95, `theta_downgrade` = 0.5, `imp_rssi_min` = -67 dBm. Same evaluation runs, consensus replayed. The main operating point above remains the default.

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A1 | 20.7% (15.0%-27.8%) | 31.3% (24.5%-39.1%) | 36.0% (28.8%-43.9%) |
| A2 | 96.0% (91.5%-98.2%) | 100.0% (97.5%-100.0%) | 100.0% (97.5%-100.0%) |
| A3 | 96.0% (91.5%-98.2%) | 100.0% (97.5%-100.0%) | 100.0% (97.5%-100.0%) |
| A4 | 82.7% (75.8%-87.9%) | 96.7% (92.4%-98.6%) | 98.7% (95.3%-99.6%) |
| A5 | 60.0% (52.0%-67.5%) | 74.0% (66.4%-80.4%) | 79.3% (72.2%-85.0%) |
| A6 | 98.0% (94.3%-99.3%) | 100.0% (97.5%-100.0%) | 100.0% (97.5%-100.0%) |

False alarms at this point, all benign scenarios pooled: gateway alone 13 in 5.83 simulated days (2.23 per day), gateway + 1 node 20 in 5.83 simulated days (3.43 per day), gateway + 2 nodes 25 in 5.83 simulated days (4.29 per day). By scenario: B0 0/0/0; B1 7/11/13; B2 0/0/0; B3 0/0/0; B4 0/0/0; B5 0/0/0; B6 6/9/12 (gateway alone / + 1 node / + 2 nodes).

##### Which checks produce evidence (simulation, evaluation seeds)

Share of runs in which each check produced any evidence at least once (before the decision threshold). For `rssi_geometry` this includes both the one-witness and the cross-witness form.

| Scenario | Deployment | self_bssid | seq_interleave | skew_bimodal | ie_mismatch | rssi_geometry | ssid_impersonation | element_copy | stronger_than_neighbours | rsn_downgrade | client_downgrade |
|---|---|---|---|---|---|---|---|---|---|---|---|
| A1 | gateway alone | 0% | 0% | 0% | 82% | 7% | 82% | 0% | 53% | 39% | 0% |
| A1 | gateway + 1 node | 0% | 0% | 0% | 94% | 18% | 94% | 0% | 76% | 46% | 0% |
| A1 | gateway + 2 nodes | 0% | 0% | 0% | 99% | 29% | 99% | 0% | 87% | 49% | 0% |
| A2 | gateway alone | 96% | 0% | 0% | 0% | 9% | 0% | 0% | 0% | 0% | 0% |
| A2 | gateway + 1 node | 96% | 96% | 95% | 96% | 91% | 0% | 0% | 0% | 0% | 0% |
| A2 | gateway + 2 nodes | 96% | 99% | 98% | 99% | 97% | 0% | 0% | 0% | 0% | 0% |
| A3 | gateway alone | 96% | 0% | 0% | 0% | 6% | 0% | 0% | 0% | 0% | 0% |
| A3 | gateway + 1 node | 96% | 97% | 97% | 0% | 90% | 0% | 0% | 0% | 0% | 0% |
| A3 | gateway + 2 nodes | 96% | 99% | 99% | 0% | 98% | 0% | 0% | 0% | 0% | 0% |
| A4 | gateway alone | 83% | 0% | 0% | 0% | 9% | 0% | 0% | 0% | 0% | 0% |
| A4 | gateway + 1 node | 83% | 93% | 16% | 0% | 87% | 0% | 0% | 0% | 0% | 0% |
| A4 | gateway + 2 nodes | 83% | 100% | 20% | 0% | 98% | 0% | 0% | 0% | 0% | 0% |
| A5 | gateway alone | 41% | 0% | 0% | 44% | 5% | 44% | 44% | 26% | 44% | 0% |
| A5 | gateway + 1 node | 41% | 45% | 45% | 96% | 51% | 51% | 51% | 37% | 96% | 0% |
| A5 | gateway + 2 nodes | 41% | 45% | 45% | 98% | 58% | 53% | 53% | 43% | 98% | 0% |
| A6 | gateway alone | 89% | 0% | 0% | 0% | 9% | 0% | 0% | 0% | 0% | 93% |
| A6 | gateway + 1 node | 89% | 87% | 86% | 87% | 74% | 0% | 0% | 0% | 87% | 100% |
| A6 | gateway + 2 nodes | 89% | 96% | 95% | 96% | 93% | 0% | 0% | 0% | 96% | 100% |
| B0 | gateway alone | 0% | 0% | 0% | 0% | 20% | 0% | 0% | 0% | 0% | 0% |
| B0 | gateway + 1 node | 0% | 0% | 0% | 0% | 35% | 0% | 0% | 0% | 0% | 0% |
| B0 | gateway + 2 nodes | 0% | 0% | 0% | 0% | 53% | 0% | 0% | 0% | 0% | 0% |
| B1 | gateway alone | 0% | 0% | 0% | 24% | 18% | 27% | 13% | 7% | 17% | 0% |
| B1 | gateway + 1 node | 0% | 0% | 0% | 30% | 37% | 35% | 17% | 11% | 21% | 0% |
| B1 | gateway + 2 nodes | 0% | 0% | 0% | 33% | 50% | 37% | 19% | 14% | 23% | 0% |
| B2 | gateway alone | 0% | 0% | 0% | 0% | 21% | 0% | 0% | 0% | 0% | 0% |
| B2 | gateway + 1 node | 0% | 0% | 0% | 0% | 33% | 0% | 0% | 0% | 0% | 0% |
| B2 | gateway + 2 nodes | 0% | 0% | 0% | 0% | 45% | 0% | 0% | 0% | 0% | 0% |
| B3 | gateway alone | 0% | 0% | 0% | 0% | 25% | 0% | 0% | 0% | 0% | 0% |
| B3 | gateway + 1 node | 0% | 0% | 0% | 0% | 39% | 0% | 0% | 0% | 0% | 0% |
| B3 | gateway + 2 nodes | 0% | 0% | 0% | 0% | 58% | 0% | 0% | 0% | 0% | 0% |
| B4 | gateway alone | 0% | 0% | 0% | 0% | 31% | 0% | 0% | 0% | 0% | 0% |
| B4 | gateway + 1 node | 0% | 0% | 0% | 0% | 48% | 0% | 0% | 0% | 0% | 0% |
| B4 | gateway + 2 nodes | 0% | 0% | 0% | 0% | 62% | 0% | 0% | 0% | 0% | 0% |
| B5 | gateway alone | 0% | 0% | 0% | 0% | 18% | 0% | 0% | 0% | 0% | 0% |
| B5 | gateway + 1 node | 0% | 0% | 0% | 0% | 31% | 0% | 0% | 0% | 0% | 0% |
| B5 | gateway + 2 nodes | 0% | 0% | 0% | 0% | 45% | 0% | 0% | 0% | 0% | 0% |
| B6 | gateway alone | 0% | 0% | 0% | 41% | 16% | 50% | 21% | 21% | 21% | 0% |
| B6 | gateway + 1 node | 0% | 0% | 0% | 63% | 37% | 76% | 33% | 37% | 34% | 0% |
| B6 | gateway + 2 nodes | 0% | 0% | 0% | 65% | 46% | 79% | 34% | 43% | 35% | 0% |

##### Development trade-off for unknown-BSSID twins (simulation, development seeds)

A twin with its own BSSID (A1, and A5 when it does not clone) can only raise the unknown-BSSID checks: `ssid_impersonation` (0.6), `ie_mismatch` (0.3), `element_copy` (up to 0.5), `stronger_than_neighbours` (0.4) and, for the downgrade event, `rsn_downgrade` (0.7). A neighbour who switches on a same-SSID router raises the same items when it is close or the same router model. The table is a slice of the development grid at the frozen `theta` and `theta_downgrade`: for each signal gate, the most sensitive `theta_foreign` that keeps development false alarms at or below 1, 5 and any number per day.

| `imp_rssi_min` | FA budget per day (dev) | theta_foreign | A1 dev detection | A5 dev detection | mean dev detection | false alarms per day (dev) |
|---|---|---|---|---|---|---|
| -82 dBm | 1 | 0.95 | 0.0% | 42.5% | 71.7% | 0.00 |
| -82 dBm | 5 | 0.9 | 0.0% | 80.0% | 77.9% | 4.50 |
| -82 dBm | any | 0.7 | 90.0% | 93.3% | 95.1% | 24.43 |
| -79 dBm | 1 | 0.95 | 0.0% | 42.5% | 71.7% | 0.00 |
| -79 dBm | 5 | 0.9 | 0.0% | 80.0% | 77.9% | 4.50 |
| -79 dBm | any | 0.7 | 84.2% | 90.0% | 93.6% | 21.86 |
| -76 dBm | 1 | 0.95 | 0.0% | 42.5% | 71.7% | 0.00 |
| -76 dBm | 5 | 0.9 | 0.0% | 77.5% | 77.5% | 4.50 |
| -76 dBm | any | 0.7 | 77.5% | 87.5% | 92.1% | 18.00 |
| -73 dBm | 1 | 0.95 | 0.0% | 42.5% | 71.7% | 0.00 |
| -73 dBm | 5 | 0.9 | 0.0% | 75.0% | 77.1% | 4.50 |
| -73 dBm | any | 0.7 | 75.8% | 84.2% | 91.3% | 13.50 |
| -70 dBm | 1 | 0.95 | 0.0% | 42.5% | 71.7% | 0.00 |
| -70 dBm | 5 | 0.9 | 0.0% | 70.8% | 76.4% | 4.50 |
| -70 dBm | any | 0.7 | 68.3% | 78.3% | 89.0% | 11.57 |
| -67 dBm | 1 | 0.95 | 0.0% | 42.5% | 71.7% | 0.00 |
| -67 dBm | 5 | 0.9 | 0.0% | 70.0% | 76.2% | 3.86 |
| -67 dBm | any | 0.7 | 63.3% | 77.5% | 88.1% | 8.36 |
| -64 dBm | 1 | 0.95 | 0.0% | 42.5% | 71.7% | 0.00 |
| -64 dBm | 5 | 0.9 | 0.0% | 66.7% | 75.7% | 3.86 |
| -64 dBm | any | 0.7 | 48.3% | 70.8% | 84.4% | 7.71 |
| -61 dBm | 1 | 0.95 | 0.0% | 42.5% | 71.7% | 0.00 |
| -61 dBm | 5 | 0.85 | 0.0% | 66.7% | 75.7% | 4.50 |
| -61 dBm | any | 0.7 | 47.5% | 66.7% | 83.6% | 7.07 |

##### Plain reading of the core claim (simulation)

- Careful attacker (A4): 82.7% with the gateway alone, 96.7% with one node, 98.7% with two nodes. gateway + 1 node: +14.0 points vs gateway alone (intervals do not overlap); gateway + 2 nodes: +16.0 points vs gateway alone (intervals do not overlap); two nodes vs one node: +2.0 points (intervals overlap).
- With only the self check and the signal-geometry checks left (`signal_only`), A4 is 82.7% / 82.7% / 96.7% and A3 is 96.0% / 96.0% / 99.3% (gateway alone / + 1 node / + 2 nodes).
- Here the signal-geometry checks alone do add detections with two nodes (A4 82.7% to 96.7%), because at the frozen threshold (0.6) one cross-witness indication (weight 0.6) can decide. The same evidence caused 1 false alarm: B1 seed 3065, gateway + 2 nodes at the main operating point and appeared in many benign runs (firing table). With one node there is no gain, because the cross-witness form needs two witnesses that are not the cloned access point. The earlier design, with threshold 0.75, showed no geometry gain.
- Two nodes against one node: no difference that the 95% intervals can resolve in any scenario.

#### 3. False alarms per simulated day (simulation, evaluation seeds)

Exposure is monitored time after the learning window (each benign run is 600 s, of which 480 s are monitored). Each benign run contains its confounder once (one reboot, one channel switch, one node move, repeated roaming, one same-SSID neighbour), so these runs are far more eventful than a real day; the rates are a stress figure, not a forecast. 95% intervals are exact Poisson intervals.

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| B0 Quiet home | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d |
| B1 Dense neighbours, one with the same SSID | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d | 1.20 (0.03-6.69); 1 in 0.83 d |
| B2 Gateway reboot (sequence and clock reset) | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d |
| B3 Channel switch | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d |
| B4 Mesh node moved to another room | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d |
| B5 Client roaming between gateway and nodes | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d |
| B6 Neighbour switches on a router with the same SSID after learning | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d |

All benign scenarios pooled: gateway alone 0 alarms in 5.83 simulated days (0.00 per day), gateway + 1 node 0 alarms in 5.83 simulated days (0.00 per day), gateway + 2 nodes 1 alarms in 5.83 simulated days (0.17 per day).

False alarms seen (deployment, seed, checks, confounder):

- B1, gateway + 2 nodes, seed 3065: checks rssi_geometry; confounder: same_ssid_neighbour (same model: True, WPA2, on at 0.0 s)

Incidents in attack runs that did not name the attacker (before the attack or another BSSID): gateway alone 0, gateway + 1 node 1, gateway + 2 nodes 2.

#### 4. Time to detect (simulation, evaluation seeds, detected runs only)

From the attacker's first transmission to the decision. The engine decides on a 1 s tick, so values are rounded up to the tick. The contract field `time_to_detect_ms` (first suspicious frame heard to decision) is shown as well.

| Scenario | Deployment | n | median | 95th percentile | contract field median | contract field p95 |
|---|---|---|---|---|---|---|
| A2 | gateway alone | 144 | 0.7 s | 1.2 s | 0.6 s | 1.1 s |
| A2 | gateway + 1 node | 150 | 0.7 s | 1.1 s | 0.7 s | 1.1 s |
| A2 | gateway + 2 nodes | 150 | 0.7 s | 1.1 s | 0.7 s | 1.1 s |
| A3 | gateway alone | 144 | 0.7 s | 3.0 s | 0.6 s | 1.1 s |
| A3 | gateway + 1 node | 150 | 0.7 s | 1.2 s | 0.7 s | 1.2 s |
| A3 | gateway + 2 nodes | 150 | 0.7 s | 1.2 s | 0.7 s | 1.6 s |
| A4 | gateway alone | 124 | 0.8 s | 3.4 s | 0.7 s | 1.5 s |
| A4 | gateway + 1 node | 145 | 0.8 s | 20.6 s | 0.8 s | 24.9 s |
| A4 | gateway + 2 nodes | 148 | 0.8 s | 2.9 s | 0.8 s | 4.6 s |
| A5 | gateway alone | 62 | 0.7 s | 1.6 s | 0.6 s | 1.1 s |
| A5 | gateway + 1 node | 68 | 0.7 s | 1.1 s | 0.7 s | 1.2 s |
| A5 | gateway + 2 nodes | 68 | 0.7 s | 1.1 s | 0.7 s | 1.3 s |
| A6 | gateway alone | 134 | 6.3 s | 15.8 s | 0.8 s | 3.3 s |
| A6 | gateway + 1 node | 147 | 5.6 s | 15.4 s | 1.1 s | 4.3 s |
| A6 | gateway + 2 nodes | 148 | 5.6 s | 15.0 s | 1.3 s | 7.2 s |

#### 5. Known failures: what is missed and why (simulation, evaluation seeds)

Reasons are assigned from the simulator's ground truth: how many attacker frames each active witness received, and which checks produced any evidence.

- **A1, gateway alone**: 150 missed of 150. 124 heard, evidence below the decision threshold; 16 heard, but no check produced evidence; 5 not heard by any witness of this deployment; 5 heard only a few frames (signal near the sensitivity floor). Attacker position: 80 outside the home, 70 inside the home.
  - Checks that produced some evidence in the below-threshold misses: ie_mismatch (123), ssid_impersonation (123), stronger_than_neighbours (80), rsn_downgrade (59), rssi_geometry (10).
- **A1, gateway + 1 node**: 150 missed of 150. 142 heard, evidence below the decision threshold; 6 heard, but no check produced evidence; 1 not heard by any witness of this deployment; 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 80 outside the home, 70 inside the home.
  - Checks that produced some evidence in the below-threshold misses: ie_mismatch (141), ssid_impersonation (141), stronger_than_neighbours (114), rsn_downgrade (69), rssi_geometry (26).
- **A1, gateway + 2 nodes**: 150 missed of 150. 150 heard, evidence below the decision threshold. Attacker position: 80 outside the home, 70 inside the home.
  - Checks that produced some evidence in the below-threshold misses: ie_mismatch (148), ssid_impersonation (148), stronger_than_neighbours (130), rsn_downgrade (74), rssi_geometry (44).
- **A2, gateway alone**: 6 missed of 150. 5 not heard by any witness of this deployment; 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 6 outside the home.
- **A3, gateway alone**: 6 missed of 150. 5 not heard by any witness of this deployment; 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 5 outside the home, 1 inside the home.
- **A4, gateway alone**: 26 missed of 150. 23 not heard by any witness of this deployment; 3 heard only a few frames (signal near the sensitivity floor). Attacker position: 18 inside the home, 8 outside the home.
- **A4, gateway + 1 node**: 5 missed of 150. 2 heard, evidence below the decision threshold; 2 not heard by any witness of this deployment; 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 3 inside the home, 2 outside the home.
  - Checks that produced some evidence in the below-threshold misses: rssi_geometry (2), seq_interleave (2).
- **A4, gateway + 2 nodes**: 2 missed of 150. 2 heard, evidence below the decision threshold. Attacker position: 1 outside the home, 1 inside the home.
  - Checks that produced some evidence in the below-threshold misses: seq_interleave (2), rssi_geometry (1).
- **A5, gateway alone**: 88 missed of 150. 66 heard, evidence below the decision threshold; 10 not heard by any witness of this deployment; 7 heard only a few frames (signal near the sensitivity floor); 5 heard, but no check produced evidence. Attacker position: 55 outside the home, 33 inside the home.
  - Checks that produced some evidence in the below-threshold misses: element_copy (66), ie_mismatch (66), rsn_downgrade (66), ssid_impersonation (66), stronger_than_neighbours (39), rssi_geometry (4).
- **A5, gateway + 1 node**: 82 missed of 150. 76 heard, evidence below the decision threshold; 3 heard only a few frames (signal near the sensitivity floor); 3 heard, but no check produced evidence. Attacker position: 49 outside the home, 33 inside the home.
  - Checks that produced some evidence in the below-threshold misses: element_copy (76), ie_mismatch (76), rsn_downgrade (76), ssid_impersonation (76), stronger_than_neighbours (56), rssi_geometry (13).
- **A5, gateway + 2 nodes**: 82 missed of 150. 81 heard, evidence below the decision threshold; 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 49 outside the home, 33 inside the home.
  - Checks that produced some evidence in the below-threshold misses: element_copy (79), ie_mismatch (79), rsn_downgrade (79), ssid_impersonation (79), stronger_than_neighbours (65), rssi_geometry (19).
- **A6, gateway alone**: 16 missed of 150. 11 not heard by any witness of this deployment; 5 heard only a few frames (signal near the sensitivity floor). Attacker position: 14 outside the home, 2 inside the home.
- **A6, gateway + 1 node**: 3 missed of 150. 2 not heard by any witness of this deployment; 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 3 outside the home.
- **A6, gateway + 2 nodes**: 2 missed of 150. 1 heard only a few frames (signal near the sensitivity floor); 1 not heard by any witness of this deployment. Attacker position: 2 outside the home.

Patterns behind the misses (simulation):

- A1, gateway alone: 5 misses where the gateway received no attacker frame. This is the out-of-range case the mesh nodes are meant to cover.
- A2, gateway alone: 5 misses where the gateway received no attacker frame. This is the out-of-range case the mesh nodes are meant to cover.
- A3, gateway alone: 5 misses where the gateway received no attacker frame. This is the out-of-range case the mesh nodes are meant to cover.
- A4, gateway alone: 23 misses where the gateway received no attacker frame. This is the out-of-range case the mesh nodes are meant to cover.
- A5, gateway alone: 10 misses where the gateway received no attacker frame. This is the out-of-range case the mesh nodes are meant to cover.
- A6, gateway alone: 11 misses where the gateway received no attacker frame. This is the out-of-range case the mesh nodes are meant to cover.
- A4, gateway + 1 node: 2 of 5 misses had the attacker's power matched at node-1, the only node witness in that deployment.
- A1, and A5 with the attacker's own BSSID: 639 misses (all deployments) were heard and raised unknown-BSSID evidence that stayed below the thresholds (theta_foreign 0.95, downgrade 0.8) or below the -73 dBm signal gate. Typical case: a naive twin with its own hardware's elements (no copy evidence) that is not stronger than the strongest neighbouring network at any witness, i.e. an attacker outside the home.

#### 6. Sensitivity: lighter walls (simulation, evaluation seeds 3000-3059)

Same frozen thresholds; interior walls 4-8 dB and outer walls 10-16 dB instead of 6-10 dB and 12-20 dB.

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A2 (light walls) | 100.0% (94.0%-100.0%) | 100.0% (94.0%-100.0%) | 100.0% (94.0%-100.0%) |
| A3 (light walls) | 100.0% (94.0%-100.0%) | 100.0% (94.0%-100.0%) | 100.0% (94.0%-100.0%) |
| A4 (light walls) | 95.0% (86.3%-98.3%) | 100.0% (94.0%-100.0%) | 100.0% (94.0%-100.0%) |

- A2, default walls: the gateway received no attacker frame in 5 of 150 evaluation runs.
- A3, default walls: the gateway received no attacker frame in 5 of 150 evaluation runs.
- A4, default walls: the gateway received no attacker frame in 23 of 150 evaluation runs.

#### 7. Readiness parsing accuracy (simulation: synthetic device profiles)

Each of the 14 synthetic device profiles builds an association request (3 random addresses each) against each access-point offer; the engine parses it. 'Caps exact' means all eight capability flags are right.

| Access point offers | devices | caps exact | verdict | Wi-Fi generation | vendor |
|---|---|---|---|---|---|
| WPA3-transition (SAE-EXT offered) | 42 | 100.0% | 100.0% | 100.0% | 100.0% |
| WPA3-transition | 42 | 85.7% | 100.0% | 100.0% | 100.0% |
| WPA3 (SAE-EXT offered) | 21 | 100.0% | 100.0% | 100.0% | 100.0% |
| WPA2 | 42 | 50.0% | 50.0% | 100.0% | 100.0% |

In a WPA2-only home the association request cannot show SAE, SAE-EXT-KEY or GCMP-256 support, because the access point does not offer them. Per-flag accuracy there: {'pmf_required': '71.4%', 'sae': '50.0%', 'sae_ext_key': '85.7%', 'gcmp256': '85.7%'}. The contract's boolean `caps` have no 'unknown' value, so these devices are reported as not capable.

In the evaluation runs (gateway + 2 nodes), per home security mode: WPA3-transition: 6135/6136 clients reported, caps exact 5524/6135, verdict right 6135/6135; WPA2: 2282/2282 clients reported, caps exact 1182/2282, verdict right 1182/2282; WPA3: 1341/1343 clients reported, caps exact 1089/1341, verdict right 1341/1341.

#### 8. Resource use (laptop measurements)

Measured on macOS-27.2.1-arm64-arm-64bit-Mach-O (10 CPUs), Python 3.13.15, pure-Python engine, one process. A gateway CPU (ARM, lower clock) will be slower; these are not gateway numbers.

| Run (fresh process) | frames | capture time | CPU time | frames per CPU second | CPU per frame | peak RSS of process | engine Python allocations peak |
|---|---|---|---|---|---|---|---|
| B1 seed 3000, gateway + 2 nodes | 110,304 | 600 s | 1.16 s | 94,857 | 10.5 us | 108 MB (after imports 108 MB) | 2.3 MB |
| A4 seed 3000, gateway + 2 nodes | 31,330 | 300 s | 0.57 s | 54,523 | 18.3 us | 92 MB (after imports 92 MB) | 2.4 MB |
| B0 seed 3000, gateway alone | 34,101 | 600 s | 0.25 s | 133,893 | 7.5 us | 100 MB (after imports 100 MB) | 1.0 MB |

The process RSS includes Python, scapy and the simulator's numpy (imported by the benchmark); the engine itself adds little on top (last column: peak of the engine's own Python allocations, measured with tracemalloc).

All evaluation runs together (frames read from capture files, all witnesses of the deployment):

| Deployment | frames | CPU time | frames per CPU second | CPU share of real time |
|---|---|---|---|---|
| gateway alone | 31,876,372 | 310 s | 102,686 | 0.03% |
| gateway + 1 node | 64,096,831 | 879 s | 72,922 | 0.10% |
| gateway + 2 nodes | 96,447,673 | 1654 s | 58,325 | 0.18% |

Event bytes per home per day (computed from simulated event sizes, gateway + 2 nodes): one heartbeat per hour (244 B), one readiness report per day (1851 B), incidents at the simulated false-alarm rate (0.17 per day x 1178 B): **7.7 KiB per home per day**, uncompressed JSON.

#### 9. Demo events for the cloud (simulation)

`demo_events.jsonl`: 49 contract events from 20 simulated homes (seeds 5000-5019), gateway + 2 nodes, frozen thresholds. Contract problems found by the validator: 0.

| Home | Building | Scenario | Incidents (attacker_fp) |
|---|---|---|---|
| home-0101 | bldg-07 | A2 | twin_detected (fp-22fa303e) |
| home-0102 | bldg-07 | A2 | twin_detected (fp-22fa303e) |
| home-0103 | bldg-07 | A2 | twin_detected (fp-22fa303e) |
| home-0104 | bldg-07 | A2 | twin_detected (fp-22fa303e) |
| home-0105 | bldg-07 | A2 | twin_detected (fp-22fa303e) |
| home-0106 | bldg-07 | A2 | twin_detected (fp-22fa303e) |
| home-0107 | bldg-07 | B0 | - |
| home-0108 | bldg-07 | B5 | - |
| home-0109 | bldg-03 | A1 | - |
| home-0110 | bldg-03 | A1 | - |
| home-0111 | bldg-03 | A1 | - |
| home-0112 | bldg-12 | A4 | twin_detected (fp-90b2dc3e) |
| home-0113 | bldg-12 | A6 | twin_detected (fp-7c7fc924), downgrade_attempt (fp-7c7fc924) |
| home-0114 | - | B0 | - |
| home-0115 | - | B1 | - |
| home-0116 | - | B2 | - |
| home-0117 | - | B3 | - |
| home-0118 | - | B4 | - |
| home-0119 | - | B5 | - |
| home-0120 | - | B0 | - |

- bldg-07: 6 homes with incidents; most common `attacker_fp` fp-22fa303e on 6 twin events.
- bldg-12: 2 homes with incidents; most common `attacker_fp` fp-90b2dc3e on 1 twin events.

#### 10. Earlier design (kept for comparison, simulation)

Earlier design (before own-BSSID evidence), full benchmark run of 2026-12-11, evaluation seeds 2000-2149. Simulation results. Frozen then: theta 0.75, downgrade 0.8, gate -73 dBm. Changed on 2026-12-11: own-BSSID evidence (`element_copy`, `stronger_than_neighbours`) and benign scenario B6 added, thresholds re-tuned on development seeds, fresh evaluation seeds. The two designs were evaluated on different seeds, so differences within the intervals are noise.

| Scenario | Deployment | earlier design (seeds 2000-2149) | current design (seeds 3000-3149) |
|---|---|---|---|
| A1 | gateway alone | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A1 | gateway + 1 node | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A1 | gateway + 2 nodes | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A2 | gateway alone | 96.7% (92.4%-98.6%) | 96.0% (91.5%-98.2%) |
| A2 | gateway + 1 node | 100.0% (97.5%-100.0%) | 100.0% (97.5%-100.0%) |
| A2 | gateway + 2 nodes | 100.0% (97.5%-100.0%) | 100.0% (97.5%-100.0%) |
| A3 | gateway alone | 96.7% (92.4%-98.6%) | 96.0% (91.5%-98.2%) |
| A3 | gateway + 1 node | 99.3% (96.3%-99.9%) | 100.0% (97.5%-100.0%) |
| A3 | gateway + 2 nodes | 100.0% (97.5%-100.0%) | 100.0% (97.5%-100.0%) |
| A4 | gateway alone | 86.7% (80.3%-91.2%) | 82.7% (75.8%-87.9%) |
| A4 | gateway + 1 node | 98.0% (94.3%-99.3%) | 96.7% (92.4%-98.6%) |
| A4 | gateway + 2 nodes | 98.7% (95.3%-99.6%) | 98.7% (95.3%-99.6%) |
| A5 | gateway alone | 54.7% (46.7%-62.4%) | 41.3% (33.8%-49.3%) |
| A5 | gateway + 1 node | 58.0% (50.0%-65.6%) | 45.3% (37.6%-53.3%) |
| A5 | gateway + 2 nodes | 58.0% (50.0%-65.6%) | 45.3% (37.6%-53.3%) |
| A6 | gateway alone | 92.7% (87.3%-95.9%) | 89.3% (83.4%-93.3%) |
| A6 | gateway + 1 node | 100.0% (97.5%-100.0%) | 98.0% (94.3%-99.3%) |
| A6 | gateway + 2 nodes | 100.0% (97.5%-100.0%) | 98.7% (95.3%-99.6%) |

Shared-threshold change for twins on a home BSSID (A2, A3, A4, A6, cloned A5): `theta` 0.75 in the earlier design, 0.6 now (the centre of the tied development plateau moved once own-BSSID twins got their own threshold). Nothing else that decides these scenarios changed; their differences above are within the 95% intervals.
A5 split by whether the attacker clones the gateway's BSSID (from the simulator's ground truth): earlier design, seeds 2000-2149: cloned 82/87 with the gateway alone and 87/87 with two nodes, own BSSID 0/63 with two nodes; current design, seeds 3000-3149: cloned 62/68 with the gateway alone and 68/68 with two nodes, own BSSID 0/82 with two nodes. The lower A5 rate on the new seeds comes from more own-BSSID attackers in that seed set, not from a change in detection.

False alarms, earlier design: B0 0/0/0; B1 0/0/0; B2 0/0/0; B3 0/0/0; B4 0/0/0; B5 0/0/0 (B6 did not exist). Current design: B0 0/0/0; B1 0/0/1; B2 0/0/0; B3 0/0/0; B4 0/0/0; B5 0/0/0; B6 0/0/0 (gateway alone / + 1 node / + 2 nodes).

#### 11. Simulator assumptions and limits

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


