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

## Status

Proof of concept. All detection results in `bench/results/` come from simulation, not from radio hardware.
