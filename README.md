# TwinSpotter

Radio-layer security for the home Wi-Fi gateway.

TwinSpotter uses a home's own mesh nodes as mutual witnesses to detect evil twins and WPA3 downgrade attempts, audits each device's WPA3 and Wi-Fi 7 readiness, and gives the internet service provider a fleet view across homes.

## Parts

| Path | What it is |
|---|---|
| `edge/` | Detection engine for the gateway and mesh nodes (Witness and Ready) |
| `sim/` | Home and attack simulator that writes capture files; it never transmits |
| `bench/` | Benchmark runner and results |
| `cloud/` | Fleet service: event ingest, campaigns, readiness ranking, explanations, MCP tools |
| `dashboard/` | Operator dashboard |
| `contracts/` | Event contract samples shared by edge and cloud |

Each part has its own README with install and run commands.

## Live demo

https://twinspotter.pallabdas.me shows the fleet dashboard on simulated data. It is read-only. The free hosting tier sleeps when idle, so the first load can take about 50 seconds.

## Results so far

All detection results come from simulation, not from radio hardware. Thresholds were frozen on development seeds before the evaluation seeds were run (150 runs per scenario).

| Attack | Gateway alone | Gateway + 1 mesh node | Gateway + 2 mesh nodes |
|---|---|---|---|
| Careful attacker (clones BSSID and beacon, fakes clock, tracks sequence numbers) | 82.7% | 96.7% | 98.7% |
| Cloned BSSID | 96.0% | 100% | 100% |
| Client downgrade in transition mode | 89.3% | 98.0% | 98.7% |
| Twin with its own BSSID | 0% | 0% | 0% |

False alarms across the benign stress scenarios in 5.83 simulated days: 0, 0 and 1.

- **What holds:** a mesh node hears a twin that the gateway cannot hear.
- **What is unproven:** comparing signal levels across witnesses. It raised evidence in about half of the benign runs.
- **What is not covered yet:** a twin that uses its own BSSID.

The full report, including the evaluation protocol, limits and the earlier design's numbers, is in [`bench/results/summary.md`](bench/results/summary.md).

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

Proof of concept. Next steps: twins with their own BSSID, capture on real OpenWrt hardware, and a trial in a real building.
