# TwinSpotter edge: engine, simulator and benchmark

TwinSpotter runs on the home gateway and its mesh nodes. Each one is a **witness**: it listens passively to
802.11 management frames and checks the home's own access points for evil twins and WPA3 downgrades. The gateway
also reads client association requests to report WPA3 readiness (**Ready**).

Nothing in this project transmits a frame. The engine reads capture files (or, on Linux hardware, a monitor-mode
interface through a listen-only socket). The simulator only writes files.

| Path | What |
|---|---|
| `edge/twinspotter_edge/` | Engine. Runtime dependency: `scapy` only. |
| `sim/twinspotter_sim/` | Simulator: synthetic radiotap captures, one per witness, plus ground truth. Needs `scapy`, `numpy`. |
| `bench/` | Benchmark: `python -m bench.run` writes `bench/results/`. |

## Install

From the `twinspotter/` directory (Python 3.11 or later; the venv used here is CPython 3.13):

```sh
uv venv .venv                     # skip if .venv already exists
uv pip install --python .venv/bin/python -e edge -e sim pytest
source .venv/bin/activate
```

## Run the tests

```sh
python -m pytest edge/tests sim/tests bench/tests -q
```

## Simulate a home

```sh
python -m twinspotter_sim --scenario A4 --seed 7 --out /tmp/ts-a4
```

Scenarios: benign `B0` quiet home, `B1` dense neighbours with a same-SSID neighbour, `B2` gateway reboot, `B3` channel
switch, `B4` mesh node moved, `B5` client roaming, `B6` a neighbour switching on a same-SSID router after learning; attacks `A1` naive twin, `A2` cloned BSSID on other hardware, `A3`
cloned BSSID and elements, `A4` careful attacker (A3 plus faked clock, tracked sequence numbers, power matched at one
node), `A5` WPA2-only downgrade twin, `A6` client downgrade in transition mode. Add `--construction light` for lighter
walls.

The output directory holds `gw.pcap`, `node-1.pcap`, `node-2.pcap` (radiotap, link type 127), `home.json` (the home
configuration the engine reads) and `truth.json` (scenario, attack start, attacker position and power, which
witness heard how many attacker frames).

## Run the engine on captures

```sh
python -m twinspotter_edge run --home /tmp/ts-a4/home.json \
    --pcap gw=/tmp/ts-a4/gw.pcap --pcap node-1=/tmp/ts-a4/node-1.pcap --pcap node-2=/tmp/ts-a4/node-2.pcap \
    --out /tmp/ts-a4/events.jsonl
```

Pass fewer `--pcap` arguments to run a smaller deployment (for example only `gw=`). The output is one contract event
per line (`twin_detected`, `downgrade_attempt`, `readiness_report`, `heartbeat`, see section 8 of the design); every
event is checked against the contract before it is written. `--params` loads other thresholds (the defaults are the
frozen values), `--parser scapy` uses scapy's dissector instead of the fast byte parser (same output, slower).

Home configuration (supplied by the controller in a deployment):

```json
{"home_id": "home-0042", "building_id": "bldg-07", "ssid": "Sharma_Home", "security_mode": "WPA3-transition",
 "aps": [{"witness_id": "gw", "bssid": "a4:91:b1:22:33:44", "role": "gateway"},
         {"witness_id": "node-1", "bssid": "a4:91:b1:22:33:45", "role": "mesh_node"}],
 "learning_s": 120, "known_neighbours": ["3c:84:6a:12:34:56"]}
```

`known_neighbours` (optional) lists BSSIDs of genuine neighbours that use the same SSID; they never raise a notice
or an alarm.

Twins with a BSSID of their own are handled in two tiers. The first sight after learning of a new BSSID with the
home SSID raises one **notice** per BSSID per home (`twin_detected`, severity `warning`, `bssid_cloned` false), a
prompt to confirm it, because from the radio alone it looks the same as a same-name neighbour. An **alarm**
(severity `critical`) needs evidence of harm: deauthentication in a home access point's name that it did not send
(`spoofed_deauth`), a home client that joins it and stays (`client_capture`), security weak enough to harm a home
device (`rsn_downgrade`) or a copy of the home's beacon elements (`element_copy`).

## Run the benchmark

```sh
python -m bench.run --eval-seeds 4000-4149     # full run (about 15 min on a 10-core laptop)
python -m bench.run --dev-only --out /tmp/dev  # development seeds and tuning only
python -m bench.run --quick                    # small seed sets, pipeline check only
```

It simulates development seeds, tunes the consensus thresholds on them, freezes them, then runs evaluation
seeds that tuning never saw (ranges used by earlier published runs are refused), and writes:

- `bench/results/results.json`: every number, with seed ranges and the frozen parameters
- `bench/results/summary.md`: tables, failures, assumptions and limits
- `bench/results/demo_events.jsonl`: contract events from 20 simulated homes for the cloud demo
- `bench/results/frozen_params.json`: the tuning record

All detection and false-alarm numbers are simulation results; resource numbers are laptop measurements.

## Engine modules

| Module | Job |
|---|---|
| `capture.py` | `PcapSource`, `LiveSource`; radiotap and 802.11 parsing into `Frame` |
| `features.py` | element fingerprint, RSN parsing, security labels, sequence steps, clock skew, interleaving statistics |
| `profile.py` | learned profile per witness and home BSSID; slow updates; re-basing after a clean shift |
| `witness.py` | per-witness checks: `self_bssid`, `seq_interleave`, `skew_bimodal`, `ie_mismatch`, `rssi_geometry` (one witness), `new_same_ssid_bssid`, `spoofed_deauth`, `client_capture`, `element_copy`, `stronger_than_neighbours`, `rsn_downgrade`, `client_downgrade` |
| `consensus.py` | the cross-witness signal-vector form of `rssi_geometry`, scoring, incidents, notices and alarms |
| `readiness.py` | association-request parsing, device verdicts, home score, migration plan |
| `events.py` | contract event builders and validator |
| `engine.py`, `params.py`, `cli.py` | orchestration, parameters, command line |
