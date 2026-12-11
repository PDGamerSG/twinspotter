# Judge guide

Each review area, the file or command that shows it, and what you should see. Commands run from the repository root on a clean checkout. No API keys are needed: without them the operator assistant and machine translation stay off, and everything else runs.

TwinSpotter is an entry to the Nokia University Connect Ideathon 2026, focus area 2.3 Security, 2.3.2 Wi-Fi. The Ideathon's judging criteria are not recorded in this repository, so the areas below are assumed: they follow the focus area (Wi-Fi security for home networks) and the questions a technical reviewer usually asks. Every detection number is a simulation result, and every resource number is a laptop measurement.

## Fastest path

| Time | What to do | What you should see |
| --- | --- | --- |
| 1 minute | Open [twinspotter.pallabdas.me](https://twinspotter.pallabdas.me/) | The landing page, "The twin your router can't hear, a mesh node can.", with the note that every result comes from simulation |
| 3 minutes | Open [the fleet](https://twinspotter.pallabdas.me/fleet), then a critical home and [a building](https://twinspotter.pallabdas.me/buildings) | 134 simulated homes, open alarms, notices to confirm, a campaign across homes of one building, and for one alarm which witnesses heard the twin and why |
| 2 minutes | Open [How it works](https://twinspotter.pallabdas.me/how-it-works) | The architecture and the results tables, copied from `bench/results/summary.md` |
| About 5 minutes | `scripts/verify.sh` | Every CI check on your machine, ending with `All checks passed.` |

`scripts/verify.sh` needs Python 3.13 and uv, Node.js 24 and pnpm 10, and Docker (or set `SKIP_DOCKER=1`).

## Review areas

| Area | Evidence | Command or file | Expected result |
| --- | --- | --- | --- |
| Fit with the focus area (2.3.2 Wi-Fi security) | Detects evil twins and WPA3 downgrades on the home gateway and mesh nodes, and audits WPA3 readiness | [README.md](README.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Witness checks for cloned BSSIDs, copied beacons, spoofed deauthentication, client capture and security downgrades (`edge/twinspotter_edge/witness.py`) |
| Approach and originality | Uses the mesh nodes a home already has as listen-only witnesses, and separates notices (a same-name network, maybe a neighbour) from alarms (evidence of harm) | [README.md](README.md#how-it-works), `edge/twinspotter_edge/consensus.py` | A mesh node hears a twin the gateway cannot; for A4, the gain from one node is outside the 95% intervals (simulation) |
| Results | Alarm and notice rates per attack, false alarms and notices on benign homes, time to alarm, known failures | [bench/results/summary.md](bench/results/summary.md), sections 2 to 6 | A4 careful attacker 85.3% / 96.7% / 98.7%; A7 active twin 92.0% / 99.3% / 100.0%; benign false alarms 0 / 3 / 4 in 6.67 simulated days (gateway alone / + 1 node / + 2 nodes, simulation) |
| Honest limits | What is proven, unproven and not covered, and why alarms are missed | [README.md](README.md#known-limits), [bench/results/summary.md](bench/results/summary.md), sections 6 and 12 | A1 passive twin 0.0% alarms (notice 75.3% / 92.0% / 95.3%); A8 lure twin 2.0% / 3.3% / 3.3% (simulation) |
| Evaluation protocol | Thresholds frozen on development seeds 0-39 before evaluation seeds 4000-4149 were run once; earlier published results kept | [bench/results/summary.md](bench/results/summary.md), sections 1 and 13; `bench/results/frozen_params.json` | Frozen at 2026-12-11T09:47:25Z; 150 runs per scenario |
| Results reproduce | The benchmark regenerates `bench/results/` | `.venv/bin/python -m bench.run --eval-seeds 4000-4149` | The same rates; it took 11.8 minutes on a 10-CPU laptop (laptop measurement). Timings and the machine line differ from run to run |
| Feasibility on a gateway | CPU and memory of the pure-Python engine, and event volume per home | [bench/results/summary.md](bench/results/summary.md), section 10 | 59,039 frames per CPU second, 0.18% of real time for gateway + 2 nodes; 54.2 KiB per home per day (laptop measurement and simulated event sizes; not gateway numbers) |
| Operator integration | Fleet view, campaigns, triage, MCP tools, OCSF, CEF and syslog export, signed webhooks, Prometheus metrics, dry-run TR-369 USP plans | [docs/api/README.md](docs/api/README.md), the live [integrations page](https://twinspotter.pallabdas.me/integrations) | 12 read-only MCP tools at `https://twinspotter.pallabdas.me/mcp`; the USP plan returns `dry_run: true` |
| Working demo | The live site replays a simulated week of 134 homes in 8 buildings, read-only | `curl -s https://twinspotter.pallabdas.me/v1/health` | `{"status":"ok","events":…,"replay":true}` |
| Tests | Edge, simulator and benchmark; Fleet cloud; dashboard | `.venv/bin/python -m pytest edge/tests sim/tests bench/tests -q`, `(cd cloud && ../.venv/bin/python -m pytest -q)`, `(cd dashboard && pnpm test)` | 245 passed, 543 passed, 82 passed |
| Frontend | Lint, type-checked build and unit tests | `(cd dashboard && pnpm install --frozen-lockfile && pnpm lint && pnpm build && pnpm test)` | ESLint clean, build succeeds, 82 tests pass |
| Deployment | Docker image, Render configuration, example environment | [`Dockerfile`](Dockerfile), [`render.yaml`](render.yaml), [`.env.example`](.env.example) | `docker run --env-file .env.example -p 8787:8787 twinspotter` serves `/v1/health` and the dashboard at `/` |
| CI | Every pull request and every push to `main` | [`.github/workflows/ci.yml`](.github/workflows/ci.yml) | Jobs `edge`, `cloud`, `dashboard` (lint, build, tests), `docker` (build and health check), and `gate`, which `main` requires |
| Security and privacy | Read-only demo, per-client limits, SSRF guards on webhooks, signed webhooks and bundles, device pseudonyms, retention and per-home erase; the gaps are listed | [docs/security/threat-model.md](docs/security/threat-model.md) | `POST /v1/events` on the live demo returns 403 |
| Documentation | Index of every guide | [docs/README.md](docs/README.md) | Architecture with diagrams, configuration, user guide, API, threat model, test plan, deployment, troubleshooting, glossary |
| License | All rights reserved, pending the contest's intellectual-property terms | [LICENSE](LICENSE), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) | Third-party licenses listed |

## Known limits

The [README](README.md#known-limits) lists them. In short: every detection number comes from simulation, with no radio hardware tested, and a twin with its own BSSID that only beacons or only lures is rarely or never alarmed on.
