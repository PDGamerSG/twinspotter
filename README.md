# TwinSpotter

Radio-layer security for the home Wi-Fi gateway.

TwinSpotter uses a home's own mesh nodes as mutual witnesses to detect evil twins and WPA3 downgrade attempts, audits each device's WPA3 and Wi-Fi 7 readiness, and gives the internet service provider a fleet view across homes.

## Parts

| Path | What it is |
|---|---|
| `edge/` | Detection engine for the gateway and mesh nodes (Witness and Ready), with a store-and-forward uplink that holds events on the gateway while the link to the cloud is down, and a reader that runs Ready and notices from the TR-181 data model an ISP controller already collects over TR-369 (tested on hand-made snapshots only) |
| `sim/` | Home and attack simulator that writes capture files; it never transmits |
| `bench/` | Benchmark runner and results |
| `cloud/` | Fleet service: event ingest, campaigns, readiness ranking, explanations, operator triage with a per-home allowlist, household confirmation of notices, migration what-if and dry-run USP plans, incident export (OCSF, CEF, syslog) and signed webhooks, witness health, privacy controls (data manifest, retention, per-home export and erase), eleven read-only MCP tools (stdio and HTTP) |
| `dashboard/` | Landing page and operator dashboard (fleet, home, campaigns, triage, blind-spot explorer, integrations, witness health, privacy) and the household confirmation page |
| `contracts/` | Event contract samples shared by edge and cloud |

Each part has its own README with install and run commands.

## Live demo

https://twinspotter.pallabdas.me is a landing page; the fleet dashboard is at https://twinspotter.pallabdas.me/fleet. Everything it shows is simulated and it is read-only.

It replays a simulated week of 134 homes in 8 buildings: 7,684 events produced by the edge engine with the frozen parameters on simulator captures (seeds 6000-6133; see `bench/results/showcase.md`). On each start it loads the week as history ending at the current time, then keeps replaying it with current timestamps, starting with a campaign that reaches four homes of one building within an hour, so a campaign unfolds while you watch. None of it is real traffic.

- Triage works on the demo, but each visitor's actions stay in their own browser session (see `cloud/README.md`).
- The eleven read-only MCP tools are served at https://twinspotter.pallabdas.me/mcp (rate-limited), so an operator's agent can query the fleet remotely.
- The full benchmark report is served at https://twinspotter.pallabdas.me/benchmark-summary.txt.

## Results so far

All detection results come from simulation, not from radio hardware. Thresholds were frozen on development seeds before the evaluation seeds (4000-4149, 150 runs per scenario) were run once.

TwinSpotter raises two kinds of event. An **alarm** means evidence of harm. A **notice** means a network with the home's name and a hardware address that is not the home's appeared; someone should confirm it, because a genuine new neighbour looks the same.

| Attack (alarm rate) | Gateway alone | Gateway + 1 mesh node | Gateway + 2 mesh nodes |
|---|---|---|---|
| Careful attacker (clones BSSID and beacon, fakes clock, tracks sequence numbers) | 85.3% | 96.7% | 98.7% |
| Cloned BSSID | 96.0% | 99.3% | 100% |
| Client downgrade in transition mode | 89.3% | 98.7% | 99.3% |
| Twin with its own BSSID that disconnects a home device and captures it | 92.0% | 99.3% | 100% |
| Twin with its own BSSID that only beacons | 0% (notice in 75.3%) | 0% (notice in 92.0%) | 0% (notice in 95.3%) |
| Twin with its own BSSID that lures a device without disconnecting it | 2.0% | 3.3% | 3.3% |

Benign stress scenarios, 6.67 simulated days per deployment: false alarms 0, 3 and 4; notices 134, 232 and 264, almost all from a genuine new neighbour with the same network name, which is expected to cost one notice.

- **What holds:** a mesh node hears a twin that the gateway cannot hear, and a twin that pushes a home device off the network is caught even when it uses its own BSSID.
- **What is unproven:** comparing signal levels across witnesses. It raised evidence in about half of the benign runs and caused two of the false alarms.
- **What is not covered:** a twin with its own BSSID that does nothing but wait (a notice only), and one that lures a device without disconnecting it.

The full report, including the evaluation protocol, limits and the earlier published numbers (seeds 3000-3149), is in [`bench/results/summary.md`](bench/results/summary.md).

## Run it

```bash
uv venv
uv pip install -e edge -e sim -e "cloud[test]" pytest
.venv/bin/python -m pytest edge/tests sim/tests bench/tests -q
(cd cloud && ../.venv/bin/python -m pytest -q)
```

Or run the hosted image locally:

```bash
docker build -t twinspotter .
docker run -p 8787:8787 twinspotter
```

Then open http://127.0.0.1:8787.

## Status

Proof of concept, built and tested in software on simulated data:

- Detection, notices and alarms, readiness and the migration plan on the edge; campaigns, explanations and MCP tools in the cloud.
- Operator triage: mark a notice "known neighbour", acknowledge or resolve an alarm. `GET /v1/homes/{id}/allowlist` serves `known_neighbours` in the shape the edge home configuration reads, which is what a controller would push back to the gateway; the push itself is simulated.
- Store-and-forward uplink on the gateway: events wait in an on-disk spool while the WAN is down and are delivered when it returns, each stored once by `event_id`. Tested with simulated outages on a laptop, not on gateway hardware or through a real outage.

Next steps: capture on real OpenWrt hardware, a trial in a real building, and SAE-PK for networks that share one password.
