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

## Send events to the fleet cloud (store and forward)

Detection happens on the gateway; the cloud only joins events across homes. When the WAN link to the cloud is down,
the gateway keeps detecting and its events wait in a spool on disk until the link returns ("WAN disconnection
freeze"). The uplink is the WAN side only: it sends HTTP requests to the cloud and never touches the radio. Nothing
in TwinSpotter transmits an 802.11 frame.

```sh
# run the engine and deliver as it goes; --out still writes the JSON lines file
python -m twinspotter_edge run --home home.json --pcap gw=gw.pcap --out events.jsonl \
    --uplink https://fleet.example --spool /var/lib/twinspotter/spool.db

# spool only (no sender in this process)
python -m twinspotter_edge run --home home.json --pcap gw=gw.pcap --spool /var/lib/twinspotter/spool.db

# drain a spool once (exit 0 when empty, 3 if events remain after --timeout), or follow it as a service
python -m twinspotter_edge uplink --spool /var/lib/twinspotter/spool.db --url https://fleet.example --timeout 300
python -m twinspotter_edge uplink --spool /var/lib/twinspotter/spool.db --url https://fleet.example --follow
python -m twinspotter_edge uplink --spool /var/lib/twinspotter/spool.db --status     # rows, bytes, drop counters
```

`--url` / `--uplink` is the cloud's base URL (`/v1/events` is added) or the full endpoint. If the environment variable
`TWINSPOTTER_UPLINK_TOKEN` is set, every request carries `Authorization: Bearer <token>` (the token is never logged).
Other options: `--batch` (events per request, default 200), `--backoff-max` (default 300 s), `--http-timeout`
(default 15 s), `--max-events` and `--max-mb` (spool cap, default 20,000 events or 8 MB of event JSON),
`--flush-timeout` on `run` (how long to keep trying at the end, default 30 s; the rest stays in the spool).

How it works (`twinspotter_edge/uplink.py`, standard library only, so scapy stays the one runtime dependency):

- **Spool.** A SQLite file (WAL journal, `synchronous=FULL`): each event is committed to disk as the engine emits it,
  before any send. SQLite rather than an append-only file because the spool deletes from the middle of the queue
  (cap drops by priority, a rejected event) and keeps counters across restarts, atomically and with crash recovery.
  An event already waiting (same `event_id`) is not added twice. The spool survives a process restart (tested);
  SQLite's journal is built to survive power loss, which was not tested here.
- **Delivery.** Oldest first, in batches, to `POST /v1/events`. An event leaves the spool only after a 200 reply that
  accounts for it (`accepted`, `duplicates`, `conflicts` or `rejected`). Engine event IDs are deterministic and the
  cloud is idempotent on `event_id`, so when a reply is lost after the cloud stored the batch, the resend is counted
  as duplicates, never twice.
- **Retries.** Network errors, timeouts, 408, 429 and 5xx keep the events and retry with exponential backoff
  (1 s doubling, equal jitter, capped at `--backoff-max`); `Retry-After` is honoured up to the cap. A 200 reply that
  is not the cloud's JSON (a captive portal page, for example) is not an acknowledgement.
- **Rejections.** Events the cloud rejects against the contract (`rejected` in the reply) are dropped with a log line
  naming the event and the errors; they would be refused again. A whole batch refused with 413 or 422 is halved until
  the bad event is alone, then that event is dropped the same way. Any other 4xx (401, 403, 404, 400) is treated as a
  configuration problem (token, URL, a read-only cloud): the events stay and are retried, so a misconfiguration never
  empties the spool. A `conflict` (same ID, different body: rerunning the same capture gives heartbeats with new CPU
  and memory figures) is logged and the cloud keeps its first copy.
- **Cap.** Over `--max-events` or `--max-mb`, the spool drops, oldest first within each tier: heartbeats; readiness
  reports superseded by a newer one for the same home; info incidents; notices; remaining readiness reports; alarms
  last, only when nothing else is left. Drops are logged and counted per kind (`--status`). With hourly heartbeats the
  default cap holds over two years of heartbeats before anything is dropped.
- **Shutdown.** At the end of `run`, or on SIGINT/SIGTERM with `--follow`, the sender stops its backoff wait and tries
  once more to empty the spool; whatever is left stays on disk for the next start.
- `run_home(..., on_event=callback)` hands each event to the spool as it is emitted; the engine's output is the same
  with or without it.

Limits: no TLS client certificates and no authentication beyond the optional bearer token (use `https://` in a
deployment; a token over plain HTTP to a non-local host logs a warning); one sender per spool (a second sender only
causes duplicates, which the cloud absorbs); not tested on gateway hardware or a real WAN outage: the tests simulate
the outage with a local stand-in for the cloud (connection refused, dropped connections, 5xx, 429, a lost reply) and,
when the cloud package is installed, with the real ingest app in-process. The second half of Nokia's "WAN
disconnection freeze" item (changing access rules during an outage) is not addressed.

### Uplink measurements (laptop measurements)

Laptop measurements, not gateway numbers: Apple M1 Max, macOS 27.2, Python 3.13.15, SQLite 3.53.1, internal SSD.
`python edge/scripts/measure_uplink.py` (20,000 events per run, two runs; ranges cover both). Event bodies are the
engine's demo output (`bench/results/demo_events.jsonl`, 20 simulated homes) with fresh IDs. The drain goes to a
minimal local server that acknowledges everything, so it measures the edge side, not the cloud. macOS `fsync` does
not flush the drive's cache; on gateway flash, one-event-per-transaction appends will be slower.

| Event mix | JSON per 1,000 events | Spool on disk per 1,000 events | Append, one transaction per event | Append, 200 per transaction | Drain, batches of 200 |
|---|---|---|---|---|---|
| Demo mix (alarms, readiness reports, heartbeats) | 1.20 MB | 1.75 MB | 8,200 to 8,300 events/s | 36,700 to 37,600 events/s | 24,500 to 27,900 events/s |
| Heartbeats only | 0.25 MB | 0.43 MB | 10,000 to 10,100 events/s | 76,000 to 80,700 events/s | 27,100 to 40,300 events/s |
| Alarms only | 1.47 MB | 2.15 MB | 7,400 to 8,300 events/s | 36,700 to 37,100 events/s | 32,300 to 34,300 events/s |

A gateway emits one heartbeat an hour plus its incidents and readiness reports, so the spool is never the bottleneck.
At the default cap (8 MB of event JSON) the spool file stays near 12 MB for the demo mix. SQLite keeps freed pages
for reuse, so the file does not shrink after a drain; it does not grow past the cap either.

## Running from the TR-181 data model

An ISP controller already reads the gateway's TR-181 data model over TR-369 (USP). Two parts of it are enough for
Ready and for the notice tier, so these can run from data the controller already collects, with no new software on
the gateway. The frame-level checks still need the engine above.

```sh
python -m twinspotter_edge tr181 --home home.json --snapshot snap.json --state tr181-state.json --out events.jsonl
python -m twinspotter_edge tr181 ... --uplink https://fleet.example --spool /var/lib/twinspotter/spool.db
python -m twinspotter_edge tr181 ... --learn      # record the same-name networks in this scan, raise nothing
```

`--home` is the same home configuration as above (`ssid`, `security_mode` and `aps` become optional: the snapshot
supplies them). `--state` keeps the BSSIDs that already raised a notice, so a notice comes once per BSSID
across snapshots. The uplink options are those of `run`. Every event is checked against the contract.

Data model: TR-181 Issue 2 Amendment 22 (`Device:2.22`, published 2026-11-09). Names, types and enumerations were
checked against `tr-181-2-22-0-usp-full.xml` in
[BroadbandForum/usp-data-models](https://github.com/BroadbandForum/usp-data-models)
(<https://usp-data-models.broadband-forum.org/>) and the WiFi components in
[BroadbandForum/device-data-model](https://github.com/BroadbandForum/device-data-model) (`device2/tr-181-2-wifi-*.xml`).

| What | TR-181 parameters | Becomes |
|---|---|---|
| Client capabilities | `Device.WiFi.DataElements.Network.Device.{i}.Radio.{i}.BSS.{i}.STA.{i}.ClientCapabilities` (base64 body of the client's latest (re)association request; hex accepted too) and `.MACAddress`; the parent `BSS.{i}.BSSID` and `.SSID` | Device entries of a `readiness_report`, parsed by the same code as captured frames; device IDs hashed as on the frame path |
| Security mode | `Device.WiFi.AccessPoint.{i}.Security.ModeEnabled` of the access point whose `SSIDReference` names the home SSID | `security_mode`: `WPA2-Personal` and `WPA-WPA2-Personal` to `WPA2`; `WPA3-Personal-Transition` and `WPA3-Personal-Compatibility` to `WPA3-transition`; `WPA3-Personal` to `WPA3`. Other values have no contract mode: the home configuration's is used, or no report |
| Plan steps already done | `Security.MFPConfig` = `Required`; `Security.TransitionDisableIndication` = `true` | `require_pmf` or `enable_transition_disable` left out of the plan |
| The home's BSSIDs | `Device.WiFi.SSID.{i}.BSSID`, `.MACAddress`; `DataElements...BSS.{i}.BSSID` (mesh nodes); `aps` in the home configuration | Never a notice |
| Neighbouring networks | `Device.WiFi.NeighboringWiFiDiagnostic()` output (`Status`, `Result.{i}.SSID`, `.BSSID`, `.SignalStrength`, `.SecurityModeEnabled`, `.EncryptionMode`); the CWMP object `Device.WiFi.NeighboringWiFiDiagnostic.Result.{i}.` is read the same way | A notice (`twin_detected`, `warning`, `bssid_cloned` false, check `new_same_ssid_bssid`) for a BSSID with the home SSID that is not the home's, not in `known_neighbours`, at or above the notice gate (`notice_rssi_min`, -80 dBm), once per BSSID |
| Harmful security in the scan | The same results | No alarm. The notice also carries an `rsn_downgrade` evidence item (weight 0.7) when that network is open, WEP, WPA without RSN, TKIP only, or has no SAE when the home is WPA3-only (the frame path's `is_harmful_downgrade` rule), at or above `imp_rssi_min` (-73 dBm), as the frame path's notice does. A home BSSID seen with such security is only logged |

A snapshot can be a flat parameter map (as a USP Get response lists it), nested objects
(`{"Device": {"WiFi": {"SSID": {"1": {...}}}}}`), a USP GetResp body (`requested_path_results`), or carry the
diagnostic's output arguments under `Device.WiFi.NeighboringWiFiDiagnostic()` with relative keys (`Result.1.SSID`), as
a USP OperateResp returns them. An optional top-level `collected_at` (ISO 8601 or epoch seconds) is the event time.
A scan whose `Status` is not `Complete` is ignored (the standard says its results are then indeterminate). Samples:
`edge/tests/fixtures/tr181/` (made by `edge/scripts/make_tr181_fixtures.py`).

What it covers: Ready (the same verdicts and home score as the frame path for the same association requests, checked
in the tests on the simulator's device profiles and on simulated homes) and notices, with harmful security shown as
evidence on the notice.

What it cannot do: TR-181 data alone never raises an alarm, only notices. A scan result summarises beacons; it carries
no frames. So the frame-level twin checks (sequence numbers, clocks, signal geometry, element copies), spoofed
deauthentication and client capture are not possible from TR-181 data, and those are the evidence of harm an alarm
needs. Even an open copy of the home network is a notice here: on the evaluated frame path `rsn_downgrade` alone
(0.7) stays below `theta_alarm` (0.75) and `theta_downgrade` (0.8) and needs a second item of evidence, which a scan
cannot supply, so the two paths agree. Other differences from the frame path: there is no learning window
unless `--learn` is used on a first snapshot. `attacker_fp` is built without beacon elements, so it does not match the
frame path's fingerprint for the same transmitter. `ClientCapabilities` holds only each client's latest request per
access point, so capabilities are not merged over time as on the frame path.

Status: tested only on hand-made snapshots and on snapshots built from simulated captures, never against a real
controller or USP agent. Whether a given gateway fills in `ClientCapabilities` and offers `NeighboringWiFiDiagnostic()`
to an operator controller, and how often a scan can run without disturbing clients, is not verified.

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

## Device pseudonyms (optional key)

Device and client addresses leave the home only as a 6-character pseudonym: `device_id` in a
readiness report (`dev-xxxxxx`) and `client_id` in a downgrade event. By default it is
`sha256(home_id|address)[:6]`. That hides the address from casual reading, but it has no
secret: anyone who holds an event and can guess an address (an address prefix narrows the guess)
can recompute it.

With a **per-home secret key** the pseudonym is `HMAC-SHA256(key, home_id|address)[:6]`, which
nobody without the key can recompute, the fleet cloud included. The output has the same prefix,
length and hexadecimal alphabet, so the event contract does not change. The key stays on the
gateway; it is never put into an event, a spool row or a log line.

```bash
# create a key file (JSON, mode 0600); refuses to overwrite an existing one
../.venv/bin/python -m twinspotter_edge id-key init --file /etc/twinspotter/id_key.json
# rotate: new current key; keep the last previous key (--keep 0 drops them all)
../.venv/bin/python -m twinspotter_edge id-key rotate --file /etc/twinspotter/id_key.json --keep 1
# which pseudonym is this device, under the current and every kept previous key (local support tool)
../.venv/bin/python -m twinspotter_edge id-key lookup --home home.json --mac aa:bb:cc:dd:ee:ff
```

Point the home configuration at the file with `"id_key_file": "/etc/twinspotter/id_key.json"`
(absolute, or relative to the working directory). `"id_key": "<hex, at least 16 bytes>"` puts the
key in the configuration itself, for tests and simple set-ups. `init` and `rotate` print the key
id and dates, never the key.

- **No key configured, nothing changes.** The simulator, the benchmark, the showcase data and
  the tests use homes without a key, so every published number and event stays the same.
- **After a rotation** every device gets a new pseudonym in the cloud, and the cloud cannot link
  old to new. The gateway can, while it keeps the previous key (`lookup`); with `--keep 0` nobody
  can. Old pseudonyms in the cloud age out under the fleet's retention policy.
- **Limits.** A 6-character pseudonym is pseudonymisation, not anonymisation: it can collide
  within a large home, and anyone holding the key can recompute it. BSSIDs and SSIDs still leave
  the home in clear, because the operator must act on the exact transmitter. The fleet's data
  manifest (`GET /v1/privacy/manifest`, page `/privacy`) lists every field that leaves the home.
  This is designed to support data-protection obligations such as those of India's DPDP Act,
  2023; it is not a legal review or a statement that a deployment meets any law.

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
| `pseudonym.py` | device pseudonyms: unkeyed hash by default, HMAC with the home's key when configured; key files and rotation |
| `engine.py`, `params.py`, `cli.py` | orchestration, parameters, command line |
| `uplink.py` | store-and-forward uplink to the fleet cloud: durable spool, batch sender, backoff (WAN side only) |
| `tr181.py` | Ready and notices from a TR-181 data model snapshot (no capture; never an alarm) |
