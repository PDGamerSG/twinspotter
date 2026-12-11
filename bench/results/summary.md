# TwinSpotter edge benchmark

**All detection, false-alarm and timing numbers in this file are simulation results** from the TwinSpotter simulator (synthetic captures, no radio hardware). **Resource numbers are laptop measurements** on the machine listed below. Nothing here is a hardware measurement.

Generated 2026-12-11T07:41:38Z by `python -m bench.run` in 9.0 min. Machine: macOS-27.2.1-arm64-arm-64bit-Mach-O, Python 3.13.15, 10 CPUs.

## 1. Evaluation protocol

- Development seeds **0-39** (per scenario) were the only seeds used to develop and tune the engine.
- The consensus thresholds were tuned on the development seeds and frozen at 2026-12-11T07:34:22Z (`bench/results/frozen_params.json`) before any evaluation seed was simulated in this run.
- Evaluation seeds **2000-2149** (per scenario, 150 runs each) were never used for tuning. All tables below use evaluation seeds only, unless marked otherwise.
- Seeds 1000-1009 were used only for a `--quick` pipeline check while the benchmark code was being written; they are not part of the development or evaluation sets.
- Run history: the full benchmark was run three times on the same seeds with the same procedure, and each run froze the same thresholds. The first run showed A1 at 0%. Later runs changed reporting only, not any threshold, weight or check: they added the sensitive operating point (section 2, chosen on development seeds only), per-check firing rates and the development trade-off table, and fixed the contract field `time_to_detect_ms` (it now counts from the sustained run of suspicious frames in the evidence that made the decision, instead of from an isolated earlier outlier or from sub-threshold evidence that opened the incident). Detection and false-alarm decisions were checked to be identical across the runs.
- Tuning objective: maximise mean development detection over attack scenarios A1-A6 and the three deployments, subject to at most 1 false alarm per simulated day per deployment on the development benign runs; among tied points, the centre of the tied plateau in each dimension.
- Frozen values: decision threshold `theta` = 0.75, downgrade threshold `theta_downgrade` = 0.8, signal gate for unknown BSSIDs `imp_rssi_min` = -73 dBm. Development result at these values: mean detection 71.4%, false alarms per day gw 0.00, gw+1 0.00, gw+2 0.00.
- The witness gates (window lengths, outlier rules, check weights) were fixed by design and adjusted only while developing on development seeds; they are listed in `frozen_params.json` under `params`.
- Deployments: every simulated home has a gateway and two mesh nodes as access points. The three deployments differ only in which of them run the Witness software: the gateway alone, the gateway and node-1, or all three. The same simulated run is scored for all three deployments (paired comparison).
- Detection: an incident (`twin_detected` or `downgrade_attempt`) that names the attacker's BSSID at or after the attack start. 95% intervals are Wilson score intervals.

## 2. Detection rate per attack scenario (simulation, evaluation seeds)

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A1 Naive twin: same SSID, different BSSID (n=150) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A2 Cloned BSSID, different hardware (n=150) | 96.7% (92.4%-98.6%) | 100.0% (97.5%-100.0%) | 100.0% (97.5%-100.0%) |
| A3 Cloned BSSID and cloned elements (n=150) | 96.7% (92.4%-98.6%) | 99.3% (96.3%-99.9%) | 100.0% (97.5%-100.0%) |
| A4 Careful: A3 + faked clock, tracked sequence, power matched at one node (n=150) | 86.7% (80.3%-91.2%) | 98.0% (94.3%-99.3%) | 98.7% (95.3%-99.6%) |
| A5 Downgrade twin: home SSID with WPA2-only (n=150) | 54.7% (46.7%-62.4%) | 58.0% (50.0%-65.6%) | 58.0% (50.0%-65.6%) |
| A6 Client downgrade in transition mode (probe-response twin) (n=150) | 92.7% (87.3%-95.9%) | 100.0% (97.5%-100.0%) | 100.0% (97.5%-100.0%) |

Cells: detection rate (95% interval).

### Does a second vantage point help? (simulation)

- **A1**: gateway + 1 node: same as gateway alone; gateway + 2 nodes: same as gateway alone; two nodes vs one node: no difference.
- **A2**: gateway + 1 node: +3.3 points vs gateway alone (95% intervals overlap, not a clear difference); gateway + 2 nodes: +3.3 points vs gateway alone (95% intervals overlap, not a clear difference); two nodes vs one node: no difference.
- **A3**: gateway + 1 node: +2.7 points vs gateway alone (95% intervals overlap, not a clear difference); gateway + 2 nodes: +3.3 points vs gateway alone (95% intervals overlap, not a clear difference); two nodes vs one node: +0.7 points (intervals overlap).
- **A4**: gateway + 1 node: +11.3 points vs gateway alone (intervals do not overlap); gateway + 2 nodes: +12.0 points vs gateway alone (intervals do not overlap); two nodes vs one node: +0.7 points (intervals overlap).
- **A5**: gateway + 1 node: +3.3 points vs gateway alone (95% intervals overlap, not a clear difference); gateway + 2 nodes: +3.3 points vs gateway alone (95% intervals overlap, not a clear difference); two nodes vs one node: no difference.
- **A6**: gateway + 1 node: +7.3 points vs gateway alone (intervals do not overlap); gateway + 2 nodes: +7.3 points vs gateway alone (intervals do not overlap); two nodes vs one node: no difference.

### Ablation: an attacker that hides its sequence counter and clock perfectly (simulation)

Same evaluation runs, consensus replayed with evidence from some checks removed. `no_seq_clock` drops `seq_interleave` and `skew_bimodal`; `signal_only` also drops `ie_mismatch`, so only the self check, the signal-geometry check, the unknown-BSSID checks and the security checks remain. This isolates the core claim (signal geometry seen from two or more places).

**no_seq_clock**

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A1 | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A2 | 96.7% (92.4%-98.6%) | 96.7% (92.4%-98.6%) | 100.0% (97.5%-100.0%) |
| A3 | 96.7% (92.4%-98.6%) | 96.7% (92.4%-98.6%) | 96.7% (92.4%-98.6%) |
| A4 | 86.7% (80.3%-91.2%) | 86.7% (80.3%-91.2%) | 86.7% (80.3%-91.2%) |
| A5 | 54.7% (46.7%-62.4%) | 54.7% (46.7%-62.4%) | 56.0% (48.0%-63.7%) |
| A6 | 92.7% (87.3%-95.9%) | 100.0% (97.5%-100.0%) | 100.0% (97.5%-100.0%) |

- A3 under `no_seq_clock`: gateway + 1 node: same as gateway alone; gateway + 2 nodes: same as gateway alone; two nodes vs one node: no difference.
- A4 under `no_seq_clock`: gateway + 1 node: same as gateway alone; gateway + 2 nodes: same as gateway alone; two nodes vs one node: no difference.

**signal_only**

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A1 | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) | 0.0% (0.0%-2.5%) |
| A2 | 96.7% (92.4%-98.6%) | 96.7% (92.4%-98.6%) | 96.7% (92.4%-98.6%) |
| A3 | 96.7% (92.4%-98.6%) | 96.7% (92.4%-98.6%) | 96.7% (92.4%-98.6%) |
| A4 | 86.7% (80.3%-91.2%) | 86.7% (80.3%-91.2%) | 86.7% (80.3%-91.2%) |
| A5 | 54.7% (46.7%-62.4%) | 54.7% (46.7%-62.4%) | 54.7% (46.7%-62.4%) |
| A6 | 92.7% (87.3%-95.9%) | 100.0% (97.5%-100.0%) | 100.0% (97.5%-100.0%) |

- A3 under `signal_only`: gateway + 1 node: same as gateway alone; gateway + 2 nodes: same as gateway alone; two nodes vs one node: no difference.
- A4 under `signal_only`: gateway + 1 node: same as gateway alone; gateway + 2 nodes: same as gateway alone; two nodes vs one node: no difference.

### Second operating point: more sensitive (simulation, evaluation seeds)

Chosen on development seeds by the rule: same objective with at most 5 false alarms per simulated day per deployment on development benign runs. Values: `theta` = 0.65, `theta_downgrade` = 0.8, `imp_rssi_min` = -73 dBm. Same evaluation runs, consensus replayed. The main operating point above remains the default.

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A1 | 62.7% (54.7%-70.0%) | 83.3% (76.6%-88.4%) | 89.3% (83.4%-93.3%) |
| A2 | 96.7% (92.4%-98.6%) | 100.0% (97.5%-100.0%) | 100.0% (97.5%-100.0%) |
| A3 | 96.7% (92.4%-98.6%) | 99.3% (96.3%-99.9%) | 100.0% (97.5%-100.0%) |
| A4 | 86.7% (80.3%-91.2%) | 98.0% (94.3%-99.3%) | 98.7% (95.3%-99.6%) |
| A5 | 80.0% (72.9%-85.6%) | 94.7% (89.8%-97.3%) | 97.3% (93.3%-99.0%) |
| A6 | 92.7% (87.3%-95.9%) | 100.0% (97.5%-100.0%) | 100.0% (97.5%-100.0%) |

False alarms at this point, all benign scenarios pooled: gateway alone 9 in 5.00 simulated days (1.80 per day), gateway + 1 node 16 in 5.00 simulated days (3.20 per day), gateway + 2 nodes 19 in 5.00 simulated days (3.80 per day). By scenario: B0 0/0/0; B1 9/16/19; B2 0/0/0; B3 0/0/0; B4 0/0/0; B5 0/0/0 (gateway alone / + 1 node / + 2 nodes).

### Which checks produce evidence (simulation, evaluation seeds)

Share of runs in which each check produced any evidence at least once (before the decision threshold). For `rssi_geometry` this includes both the one-witness and the cross-witness form.

| Scenario | Deployment | self_bssid | seq_interleave | skew_bimodal | ie_mismatch | rssi_geometry | ssid_impersonation | rsn_downgrade | client_downgrade |
|---|---|---|---|---|---|---|---|---|---|
| A1 | gateway alone | 0% | 0% | 0% | 87% | 16% | 87% | 53% | 0% |
| A1 | gateway + 1 node | 0% | 0% | 0% | 97% | 25% | 97% | 57% | 0% |
| A1 | gateway + 2 nodes | 0% | 0% | 0% | 97% | 35% | 97% | 57% | 0% |
| A2 | gateway alone | 97% | 0% | 0% | 0% | 7% | 0% | 0% | 0% |
| A2 | gateway + 1 node | 97% | 98% | 97% | 98% | 91% | 0% | 0% | 0% |
| A2 | gateway + 2 nodes | 97% | 99% | 99% | 99% | 99% | 0% | 0% | 0% |
| A3 | gateway alone | 97% | 0% | 0% | 0% | 12% | 0% | 0% | 0% |
| A3 | gateway + 1 node | 97% | 98% | 98% | 0% | 92% | 0% | 0% | 0% |
| A3 | gateway + 2 nodes | 97% | 99% | 99% | 0% | 99% | 0% | 0% | 0% |
| A4 | gateway alone | 87% | 0% | 0% | 0% | 13% | 0% | 0% | 0% |
| A4 | gateway + 1 node | 87% | 97% | 10% | 0% | 89% | 0% | 0% | 0% |
| A4 | gateway + 2 nodes | 87% | 100% | 16% | 0% | 98% | 0% | 0% | 0% |
| A5 | gateway alone | 55% | 0% | 0% | 40% | 8% | 40% | 40% | 0% |
| A5 | gateway + 1 node | 55% | 57% | 57% | 99% | 60% | 42% | 99% | 0% |
| A5 | gateway + 2 nodes | 55% | 58% | 58% | 100% | 67% | 42% | 100% | 0% |
| A6 | gateway alone | 93% | 0% | 0% | 0% | 7% | 0% | 0% | 95% |
| A6 | gateway + 1 node | 93% | 95% | 95% | 95% | 76% | 0% | 95% | 100% |
| A6 | gateway + 2 nodes | 93% | 99% | 99% | 99% | 95% | 0% | 99% | 100% |
| B0 | gateway alone | 0% | 0% | 0% | 0% | 21% | 0% | 0% | 0% |
| B0 | gateway + 1 node | 0% | 1% | 0% | 0% | 45% | 0% | 0% | 0% |
| B0 | gateway + 2 nodes | 0% | 1% | 0% | 0% | 59% | 0% | 0% | 0% |
| B1 | gateway alone | 0% | 0% | 0% | 21% | 25% | 27% | 15% | 0% |
| B1 | gateway + 1 node | 0% | 0% | 0% | 28% | 41% | 36% | 19% | 0% |
| B1 | gateway + 2 nodes | 0% | 0% | 0% | 31% | 54% | 39% | 20% | 0% |
| B2 | gateway alone | 0% | 0% | 0% | 0% | 16% | 0% | 0% | 0% |
| B2 | gateway + 1 node | 0% | 0% | 0% | 0% | 30% | 0% | 0% | 0% |
| B2 | gateway + 2 nodes | 0% | 0% | 0% | 0% | 43% | 0% | 0% | 0% |
| B3 | gateway alone | 0% | 0% | 0% | 0% | 21% | 0% | 0% | 0% |
| B3 | gateway + 1 node | 0% | 0% | 0% | 0% | 47% | 0% | 0% | 0% |
| B3 | gateway + 2 nodes | 0% | 0% | 0% | 0% | 65% | 0% | 0% | 0% |
| B4 | gateway alone | 0% | 0% | 0% | 0% | 20% | 0% | 0% | 0% |
| B4 | gateway + 1 node | 0% | 0% | 0% | 0% | 40% | 0% | 0% | 0% |
| B4 | gateway + 2 nodes | 0% | 0% | 0% | 0% | 57% | 0% | 0% | 0% |
| B5 | gateway alone | 0% | 0% | 0% | 0% | 23% | 0% | 0% | 0% |
| B5 | gateway + 1 node | 0% | 0% | 0% | 0% | 34% | 0% | 0% | 0% |
| B5 | gateway + 2 nodes | 0% | 0% | 0% | 0% | 44% | 0% | 0% | 0% |

### Development trade-off for unknown-BSSID twins (simulation, development seeds)

A twin with its own BSSID (A1, and A5 when it does not clone) can only raise the unknown-BSSID checks (`ssid_impersonation` weight 0.6, `ie_mismatch` 0.3, `rsn_downgrade` 0.7). Together they reach at most 0.72 for a twin event and 0.70 for a downgrade event, so the thresholds decide whether such twins can be caught at all. The same evidence comes from a neighbour that uses the same SSID. Best development point per signal gate when the thresholds are low enough to allow it (theta and theta_downgrade at most 0.70):

| `imp_rssi_min` | theta | theta_downgrade | A1 dev detection | A5 dev detection | mean dev detection | max false alarms per day (dev) |
|---|---|---|---|---|---|---|
| -82 dBm | 0.65 | 0.5 | 90.0% | 93.3% | 95.6% | 15.00 |
| -79 dBm | 0.65 | 0.5 | 84.2% | 90.0% | 94.0% | 13.50 |
| -76 dBm | 0.65 | 0.5 | 77.5% | 87.5% | 92.5% | 11.25 |
| -73 dBm | 0.65 | 0.5 | 75.8% | 84.2% | 91.7% | 7.50 |
| -70 dBm | 0.65 | 0.5 | 68.3% | 78.3% | 89.4% | 5.25 |
| -67 dBm | 0.65 | 0.5 | 63.3% | 77.5% | 88.5% | 3.75 |
| -64 dBm | 0.65 | 0.5 | 48.3% | 70.8% | 84.9% | 3.75 |
| -61 dBm | 0.65 | 0.5 | 47.5% | 66.7% | 84.0% | 3.75 |

### Plain reading of the core claim (simulation)

- Careful attacker (A4): 86.7% with the gateway alone, 98.0% with one node, 98.7% with two nodes. gateway + 1 node: +11.3 points vs gateway alone (intervals do not overlap); gateway + 2 nodes: +12.0 points vs gateway alone (intervals do not overlap); two nodes vs one node: +0.7 points (intervals overlap).
- With only the self check and the signal-geometry checks left (`signal_only`), A4 is 86.7% / 86.7% / 86.7% and A3 is 96.7% / 96.7% / 96.7% (gateway alone / + 1 node / + 2 nodes).
- So, in this simulation, the mesh nodes help because they hear the twin when the gateway does not, and then the sequence-number check catches it. The signal-geometry checks on their own add no detection: the claim that two receivers defeat power matching through signal geometry is **not supported** by these runs.
- Why: the geometry checks do produce evidence in most A4 runs with nodes (88.7% with one node, 98.0% with two), but they also produce evidence in 53.4% of benign runs with two nodes (people moving, fading). Their weights (0.5 for one witness, 0.6 across witnesses) are below the frozen threshold (0.75), so geometry only corroborates other checks and never decides alone. Signal strength in the simulation (and in real homes) varies too much for a per-frame test to separate a twin whose level differs by a few dB from normal variation.
- Two nodes against one node: no difference that the 95% intervals can resolve in any scenario.

## 3. False alarms per simulated day (simulation, evaluation seeds)

Exposure is monitored time after the learning window (each benign run is 600 s, of which 480 s are monitored). Each benign run contains its confounder once (one reboot, one channel switch, one node move, repeated roaming, one same-SSID neighbour), so these runs are far more eventful than a real day; the rates are a stress figure, not a forecast. 95% intervals are exact Poisson intervals.

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| B0 Quiet home | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d |
| B1 Dense neighbours, one with the same SSID | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d |
| B2 Gateway reboot (sequence and clock reset) | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d |
| B3 Channel switch | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d |
| B4 Mesh node moved to another room | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d |
| B5 Client roaming between gateway and nodes | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d | 0.00 (0.00-4.43); 0 in 0.83 d |

All benign scenarios pooled: gateway alone 0 alarms in 5.00 simulated days (0.00 per day), gateway + 1 node 0 alarms in 5.00 simulated days (0.00 per day), gateway + 2 nodes 0 alarms in 5.00 simulated days (0.00 per day).

Incidents in attack runs that did not name the attacker (before the attack or another BSSID): gateway alone 0, gateway + 1 node 0, gateway + 2 nodes 0.

## 4. Time to detect (simulation, evaluation seeds, detected runs only)

From the attacker's first transmission to the decision. The engine decides on a 1 s tick, so values are rounded up to the tick. The contract field `time_to_detect_ms` (first suspicious frame heard to decision) is shown as well.

| Scenario | Deployment | n | median | 95th percentile | contract field median | contract field p95 |
|---|---|---|---|---|---|---|
| A2 | gateway alone | 145 | 0.8 s | 24.2 s | 0.6 s | 1.1 s |
| A2 | gateway + 1 node | 150 | 0.7 s | 1.2 s | 0.7 s | 1.2 s |
| A2 | gateway + 2 nodes | 150 | 0.7 s | 1.2 s | 0.7 s | 2.4 s |
| A3 | gateway alone | 145 | 0.7 s | 2.7 s | 0.6 s | 1.2 s |
| A3 | gateway + 1 node | 149 | 0.7 s | 1.5 s | 0.6 s | 1.6 s |
| A3 | gateway + 2 nodes | 150 | 0.7 s | 1.2 s | 0.6 s | 1.6 s |
| A4 | gateway alone | 130 | 0.7 s | 4.8 s | 0.7 s | 1.1 s |
| A4 | gateway + 1 node | 147 | 0.8 s | 8.4 s | 0.8 s | 25.6 s |
| A4 | gateway + 2 nodes | 148 | 0.8 s | 2.4 s | 0.8 s | 26.2 s |
| A5 | gateway alone | 82 | 0.7 s | 1.2 s | 0.6 s | 1.0 s |
| A5 | gateway + 1 node | 87 | 0.7 s | 1.2 s | 0.6 s | 1.2 s |
| A5 | gateway + 2 nodes | 87 | 0.7 s | 1.2 s | 0.6 s | 1.1 s |
| A6 | gateway alone | 139 | 6.1 s | 20.2 s | 1.0 s | 2.9 s |
| A6 | gateway + 1 node | 150 | 5.8 s | 18.0 s | 1.2 s | 5.0 s |
| A6 | gateway + 2 nodes | 150 | 5.8 s | 17.3 s | 1.2 s | 5.2 s |

## 5. Known failures: what is missed and why (simulation, evaluation seeds)

Reasons are assigned from the simulator's ground truth: how many attacker frames each active witness received, and which checks produced any evidence.

- **A1, gateway alone**: 150 missed of 150. 132 heard, evidence below the decision threshold; 9 heard, but no check produced evidence; 6 not heard by any witness of this deployment; 3 heard only a few frames (signal near the sensitivity floor). Attacker position: 79 inside the home, 71 outside the home.
  - Checks that produced some evidence in the below-threshold misses: ie_mismatch (130), ssid_impersonation (130), rsn_downgrade (80), rssi_geometry (23).
- **A1, gateway + 1 node**: 150 missed of 150. 146 heard, evidence below the decision threshold; 3 heard, but no check produced evidence; 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 79 inside the home, 71 outside the home.
  - Checks that produced some evidence in the below-threshold misses: ie_mismatch (145), ssid_impersonation (145), rsn_downgrade (86), rssi_geometry (37).
- **A1, gateway + 2 nodes**: 150 missed of 150. 147 heard, evidence below the decision threshold; 2 heard, but no check produced evidence; 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 79 inside the home, 71 outside the home.
  - Checks that produced some evidence in the below-threshold misses: ie_mismatch (146), ssid_impersonation (146), rsn_downgrade (86), rssi_geometry (52).
- **A2, gateway alone**: 5 missed of 150. 5 not heard by any witness of this deployment. Attacker position: 5 outside the home.
- **A3, gateway alone**: 5 missed of 150. 3 heard only a few frames (signal near the sensitivity floor); 2 not heard by any witness of this deployment. Attacker position: 3 outside the home, 2 inside the home.
- **A3, gateway + 1 node**: 1 missed of 150. 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 1 outside the home.
- **A4, gateway alone**: 20 missed of 150. 16 not heard by any witness of this deployment; 4 heard only a few frames (signal near the sensitivity floor). Attacker position: 13 inside the home, 7 outside the home.
- **A4, gateway + 1 node**: 3 missed of 150. 3 heard, evidence below the decision threshold. Attacker position: 3 outside the home.
  - Checks that produced some evidence in the below-threshold misses: seq_interleave (3), rssi_geometry (1).
- **A4, gateway + 2 nodes**: 2 missed of 150. 2 heard, evidence below the decision threshold. Attacker position: 2 outside the home.
  - Checks that produced some evidence in the below-threshold misses: seq_interleave (2), rssi_geometry (1).
- **A5, gateway alone**: 68 missed of 150. 60 heard, evidence below the decision threshold; 5 not heard by any witness of this deployment; 2 heard, but no check produced evidence; 1 heard only a few frames (signal near the sensitivity floor). Attacker position: 34 outside the home, 34 inside the home.
  - Checks that produced some evidence in the below-threshold misses: ie_mismatch (60), rsn_downgrade (60), ssid_impersonation (60), rssi_geometry (3).
- **A5, gateway + 1 node**: 63 missed of 150. 63 heard, evidence below the decision threshold. Attacker position: 34 inside the home, 29 outside the home.
  - Checks that produced some evidence in the below-threshold misses: ie_mismatch (63), rsn_downgrade (63), ssid_impersonation (63), rssi_geometry (7).
- **A5, gateway + 2 nodes**: 63 missed of 150. 63 heard, evidence below the decision threshold. Attacker position: 34 inside the home, 29 outside the home.
  - Checks that produced some evidence in the below-threshold misses: ie_mismatch (63), rsn_downgrade (63), ssid_impersonation (63), rssi_geometry (15).
- **A6, gateway alone**: 11 missed of 150. 7 not heard by any witness of this deployment; 4 heard only a few frames (signal near the sensitivity floor). Attacker position: 10 outside the home, 1 inside the home.

Patterns behind the misses (simulation):

- A1, gateway alone: 6 misses where the gateway received no attacker frame. This is the out-of-range case the mesh nodes are meant to cover.
- A2, gateway alone: 5 misses where the gateway received no attacker frame. This is the out-of-range case the mesh nodes are meant to cover.
- A3, gateway alone: 2 misses where the gateway received no attacker frame. This is the out-of-range case the mesh nodes are meant to cover.
- A4, gateway alone: 16 misses where the gateway received no attacker frame. This is the out-of-range case the mesh nodes are meant to cover.
- A5, gateway alone: 5 misses where the gateway received no attacker frame. This is the out-of-range case the mesh nodes are meant to cover.
- A6, gateway alone: 7 misses where the gateway received no attacker frame. This is the out-of-range case the mesh nodes are meant to cover.
- A4, gateway + 1 node: 3 of 3 misses had the attacker's power matched at node-1, the only node witness in that deployment.
- A1, and A5 with the attacker's own BSSID: 611 misses (all deployments) were heard and raised unknown-BSSID evidence, but that evidence tops out at 0.72 for a twin event (threshold 0.75) and 0.70 for a downgrade event (threshold 0.8); in some runs the signal was also below the -73 dBm gate. At the main operating point these twins are structurally undetectable: development tuning chose zero false alarms from same-SSID neighbours over catching them (see the trade-off table and the sensitive operating point in section 2).

## 6. Sensitivity: lighter walls (simulation, evaluation seeds 2000-2059)

Same frozen thresholds; interior walls 4-8 dB and outer walls 10-16 dB instead of 6-10 dB and 12-20 dB.

| Scenario | gateway alone | gateway + 1 node | gateway + 2 nodes |
|---|---|---|---|
| A2 (light walls) | 100.0% (94.0%-100.0%) | 100.0% (94.0%-100.0%) | 100.0% (94.0%-100.0%) |
| A3 (light walls) | 100.0% (94.0%-100.0%) | 100.0% (94.0%-100.0%) | 100.0% (94.0%-100.0%) |
| A4 (light walls) | 93.3% (84.1%-97.4%) | 98.3% (91.1%-99.7%) | 98.3% (91.1%-99.7%) |

- A2, default walls: the gateway received no attacker frame in 5 of 150 evaluation runs.
- A3, default walls: the gateway received no attacker frame in 2 of 150 evaluation runs.
- A4, default walls: the gateway received no attacker frame in 16 of 150 evaluation runs.

## 7. Readiness parsing accuracy (simulation: synthetic device profiles)

Each of the 14 synthetic device profiles builds an association request (3 random addresses each) against each access-point offer; the engine parses it. 'Caps exact' means all eight capability flags are right.

| Access point offers | devices | caps exact | verdict | Wi-Fi generation | vendor |
|---|---|---|---|---|---|
| WPA3-transition (SAE-EXT offered) | 42 | 100.0% | 100.0% | 100.0% | 100.0% |
| WPA3-transition | 42 | 85.7% | 100.0% | 100.0% | 100.0% |
| WPA3 (SAE-EXT offered) | 21 | 100.0% | 100.0% | 100.0% | 100.0% |
| WPA2 | 42 | 50.0% | 50.0% | 100.0% | 100.0% |

In a WPA2-only home the association request cannot show SAE, SAE-EXT-KEY or GCMP-256 support, because the access point does not offer them. Per-flag accuracy there: {'pmf_required': '71.4%', 'sae': '50.0%', 'sae_ext_key': '85.7%', 'gcmp256': '85.7%'}. The contract's boolean `caps` have no 'unknown' value, so these devices are reported as not capable.

In the evaluation runs (gateway + 2 nodes), per home security mode: WPA3-transition: 5830/5831 clients reported, caps exact 5243/5830, verdict right 5830/5830; WPA2: 1958/1958 clients reported, caps exact 958/1958, verdict right 958/1958; WPA3: 1243/1243 clients reported, caps exact 996/1243, verdict right 1243/1243.

## 8. Resource use (laptop measurements)

Measured on macOS-27.2.1-arm64-arm-64bit-Mach-O (10 CPUs), Python 3.13.15, pure-Python engine, one process. A gateway CPU (ARM, lower clock) will be slower; these are not gateway numbers.

| Run (fresh process) | frames | capture time | CPU time | frames per CPU second | CPU per frame | peak RSS of process | engine Python allocations peak |
|---|---|---|---|---|---|---|---|
| B1 seed 2000, gateway + 2 nodes | 112,091 | 600 s | 1.18 s | 94,652 | 10.6 us | 106 MB (after imports 106 MB) | 2.1 MB |
| A4 seed 2000, gateway + 2 nodes | 37,527 | 300 s | 0.56 s | 66,806 | 15.0 us | 92 MB (after imports 92 MB) | 2.3 MB |
| B0 seed 2000, gateway alone | 26,674 | 600 s | 0.23 s | 114,801 | 8.7 us | 102 MB (after imports 102 MB) | 1.0 MB |

The process RSS includes Python, scapy and the simulator's numpy (imported by the benchmark); the engine itself adds little on top (last column: peak of the engine's own Python allocations, measured with tracemalloc).

All evaluation runs together (frames read from capture files, all witnesses of the deployment):

| Deployment | frames | CPU time | frames per CPU second | CPU share of real time |
|---|---|---|---|---|
| gateway alone | 28,707,587 | 273 s | 105,256 | 0.03% |
| gateway + 1 node | 58,018,756 | 784 s | 74,019 | 0.10% |
| gateway + 2 nodes | 87,242,471 | 1482 s | 58,869 | 0.18% |

Event bytes per home per day (computed from simulated event sizes, gateway + 2 nodes): one heartbeat per hour (244 B), one readiness report per day (1848 B), incidents at the simulated false-alarm rate (0.00 per day x 1179 B): **7.5 KiB per home per day**, uncompressed JSON.

## 9. Demo events for the cloud (simulation)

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

## 10. Simulator assumptions and limits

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

