# TwinSpotter

**Team TwinSpotter**

- Pallab Das
- Aditya Arnav
- Sriram

Live link: [twinspotter.pallabdas.me](https://twinspotter.pallabdas.me/)

<p align="center">
  <img src="docs/images/landing.webp" width="760"
       alt="TwinSpotter landing page with the headline 'The twin your router can't hear, a mesh node can.', a button to open the live fleet, and the note that every result comes from simulation">
</p>

Judges: [JUDGING.md](JUDGING.md) maps each review area to a file, a command and the expected result, and `scripts/verify.sh` runs every CI check in one command.

TwinSpotter protects home Wi-Fi from evil twins: fake access points that copy a home's network name to lure its devices away. It runs on the home gateway and the mesh nodes a home already has. Each one only listens, never transmits, and together they act as witnesses: a mesh node can hear a twin outside a wall that the gateway cannot. TwinSpotter also checks which devices in a home are ready for WPA3, and gives the internet service provider one view of every home, so an attacker who works through a whole building shows up as one campaign. It is an entry to the Nokia University Connect Ideathon 2026, focus area 2.3 Security, 2.3.2 Wi-Fi.

The repository holds the detection engine for gateways and mesh nodes (`edge/`), a home and attack simulator that writes capture files (`sim/`), the benchmark and its results (`bench/`), the Fleet cloud service (`cloud/`), and the operator dashboard with its landing page (`dashboard/`). The live demo replays a simulated week of 134 homes in 8 buildings. It is read-only, and none of it is real traffic.

## Features

| Feature | What it does |
| --- | --- |
| Witness detection | The gateway and each mesh node compare what they hear with a profile they learned of the home's own access points, and flag cloned BSSIDs, copied beacons, spoofed disconnections and security downgrades. Nothing transmits a frame. |
| Notices and alarms | A new network with the home's name and an unknown hardware address raises a notice ("To confirm"), because a new neighbour looks the same. An alarm needs evidence of harm. |
| WPA3 readiness | The gateway reads each device's association request, reports which devices block a move to WPA3-only, plans the migration, and shows what each target setting would break. |
| Fleet view and campaigns | The operator sees every home, building and campaign (one transmitter seen by several homes), with triage, a per-home allowlist and a weekly report. |
| Household confirmation | The operator can send the household a link that asks whether the new network is theirs or a neighbour's. |
| Plain-language explanations | Each event is explained in English, Hindi and Tamil from fixed templates, and in eight more Indian languages by machine translation when a key is set. An optional assistant answers operator questions from read-only queries. |
| MCP server | Twelve read-only tools let an operator's agent query the fleet, over stdio or at `/mcp` on the live demo. |
| Operator integrations | OCSF, CEF and syslog export, signed webhooks, Prometheus metrics, incident evidence bundles with a SHA-256 manifest, and a dry-run TR-369 USP plan for the operator's controller. |

## How it works

Witnesses in each home turn radio frames into small events, the gateway forwards them, and the Fleet service joins them across homes for the dashboard, the MCP tools and the operator's systems.

```mermaid
flowchart TB
  air["Wi-Fi management frames<br/>beacons, probes, deauthentication"]
  subgraph home["In the home · edge/twinspotter_edge"]
    direction LR
    gw["Gateway witness and Ready<br/>witness.py, readiness.py"]
    nodes["Mesh node witnesses<br/>witness.py, listen only"]
    cons["Consensus across witnesses<br/>consensus.py"]
    spool["Store and forward<br/>uplink.py spool"]
    gw --> cons
    nodes -. "node-to-gateway link not built" .-> cons
    cons --> spool
  end
  subgraph fleet["Fleet service · cloud/twinspotter_cloud (FastAPI)"]
    direction LR
    ingest["Ingest and validate<br/>POST /v1/events"] --> db[("SQLite<br/>events, triage")]
    db --> queries["Queries and campaigns<br/>queries.py"]
  end
  replay["Demo replay of a simulated week<br/>replay.py"]
  dash["Operator dashboard<br/>dashboard/ (React)"]
  mcp["MCP tools, 12 read-only<br/>/mcp and stdio"]
  ops["Operator systems<br/>webhooks, OCSF, CEF, syslog, metrics"]
  llm["Assistant and translation<br/>Claude API, Sarvam API"]

  air --> home
  spool -- "JSON events" --> ingest
  replay -.-> ingest
  queries --> dash
  queries --> mcp
  queries -.-> ops
  queries -.-> llm
```

Every witness listens to 802.11 management frames and scores evidence against the profile it learned of the home. The consensus step fuses the evidence of all witnesses into one decision, and the uplink keeps events in an on-disk spool on the gateway until the cloud accepts them. In this repository the engine reads one capture per witness in a single process; the link that would carry a mesh node's evidence to the gateway is not built (dashed). The Fleet service validates each event against the shared contract, stores it in SQLite, and groups incidents into campaigns. The dashboard, the MCP tools and the export and webhook routes all read the same queries. On the live demo, a replay of the simulated week takes the place of real gateways, and the assistant and machine translation call outside services only when their keys are set. [The architecture notes](docs/ARCHITECTURE.md) have the component diagram, the request flow, the data model and the deployment.

## Results

All detection results come from simulation, not from radio hardware. Thresholds were frozen on development seeds 0-39 before the evaluation seeds 4000-4149 (150 runs per scenario) were run once. Source: [`bench/results/summary.md`](bench/results/summary.md).

Alarm rate per attack (simulation, evaluation seeds 4000-4149):

| Attack | Gateway alone | Gateway + 1 mesh node | Gateway + 2 mesh nodes |
| --- | --- | --- | --- |
| A1 Passive twin: own BSSID, home network name, beacons only | 0.0% (notice 75.3%) | 0.0% (notice 92.0%) | 0.0% (notice 95.3%) |
| A2 Cloned BSSID, different hardware | 96.0% | 99.3% | 100.0% |
| A3 Cloned BSSID and cloned beacon elements | 92.7% | 99.3% | 99.3% |
| A4 Careful attacker: A3 plus faked clock, tracked sequence numbers, power matched at one node | 85.3% | 96.7% | 98.7% |
| A5 Downgrade twin: home network name with WPA2 only | 48.0% | 49.3% | 49.3% |
| A6 Client downgrade in transition mode | 89.3% | 98.7% | 99.3% |
| A7 Active twin: own BSSID, spoofed disconnection, then capture | 92.0% | 99.3% | 100.0% |
| A8 Lure twin: own BSSID, capture without disconnection | 2.0% | 3.3% | 3.3% |

Benign stress runs (simulation, 6.67 simulated days per deployment, all benign scenarios pooled): false alarms 0, 3 and 4; notices 134, 232 and 264 (gateway alone, + 1 node, + 2 nodes). Most notices come from a genuine new neighbour with the same network name, which is expected to cost one notice.

- **Proven in simulation:** a mesh node hears a twin that the gateway cannot hear (for A4, the gain from one node is outside the 95% intervals), and a twin that pushes a home device off the network is caught even with its own BSSID.
- **Unproven:** comparing signal levels across witnesses. It produced evidence in about half of the benign runs (47% to 65% per benign scenario, gateway + 2 nodes), and 2 of the 4 false alarms with two mesh nodes came from it.
- **Not covered:** a twin with its own BSSID that only waits (a notice, never an alarm) and one that lures a device without disconnecting it.

Resource use (laptop measurement, not a gateway): the pure-Python engine processed 59,039 frames per CPU second for gateway + 2 nodes across all evaluation runs, a CPU share of 0.18% of real time, with a peak process memory of 87 MB to 97 MB in single runs.

## Screenshots

Taken from the live site on 11 December 2026 at 1440 × 900 in headless Chromium, light theme, reduced motion. Every home, event and figure on screen is simulated data.

<p align="center">
  <img src="docs/images/fleet.webp" width="860"
       alt="Fleet page: 134 of 134 simulated homes protected, 6 open incidents, 1 notice to confirm, 1 active campaign, readiness figures, and the list of homes sorted by status">
  <br><em>The fleet view: open alarms, notices to confirm, campaigns and WPA3 readiness across 134 simulated homes.</em>
</p>

<table>
  <tr>
    <td width="50%"><img src="docs/images/home.webp"
         alt="Home page for home-1016: a critical evil-twin alarm with a cloned BSSID heard by 3 of 3 witnesses, witness health, the allowlist and the plain-language explanation with English, Hindi and Tamil tabs"></td>
    <td width="50%"><img src="docs/images/building.webp"
         alt="Building bldg-08: eight home tiles, four of them critical, and the order in which three homes first saw the same campaign"></td>
  </tr>
  <tr>
    <td><em>A home with an alarm: which witnesses heard the twin, the evidence and the triage buttons.</em></td>
    <td><em>A building: the homes that saw one campaign, in the order they first saw it.</em></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/how-it-works.webp"
         alt="How it works page: an architecture diagram from the home gateway and mesh nodes through the spool to the Fleet cloud API, the dashboard, the MCP server and webhooks"></td>
    <td width="50%"><img src="docs/images/search.webp"
         alt="Command menu opened with Cmd+K, searching '5c:e9' and listing matching access point BSSIDs with the homes where they appeared"></td>
  </tr>
  <tr>
    <td><em>The public "How it works" page.</em></td>
    <td><em>Fleet search (Cmd+K or Ctrl+K) finds a partial BSSID.</em></td>
  </tr>
</table>

## Tech stack

| Component | Purpose | License |
| --- | --- | --- |
| Python 3.13 | Edge engine, simulator, benchmark and Fleet service | PSF-2.0 |
| Scapy | Reads 802.11 frames on the edge; writes captures in the simulator | GPL-2.0-only |
| NumPy | Radio model in the simulator | BSD-3-Clause |
| FastAPI, Uvicorn, Pydantic | Fleet HTTP API and validation | MIT, BSD-3-Clause, MIT |
| SQLite | Fleet storage (events, triage, household prompts, erase receipts) | Public domain |
| MCP Python SDK | The twelve read-only MCP tools, stdio and streamable HTTP | MIT |
| Anthropic Python SDK | Optional operator assistant | Apache-2.0 |
| Sarvam translate API | Optional machine-translated explanations | Outside service |
| React 19, Vite, TypeScript | Dashboard and landing page | MIT, MIT, Apache-2.0 |
| Tailwind CSS 4, shadcn/ui, Base UI | Styling and accessible components | MIT |
| recharts, NumberFlow, motion, Sonner, cmdk | Charts, animated figures, motion, toasts, command menu | MIT |
| Vitest, pytest | Dashboard and Python tests | MIT |
| Docker, Render | One image that serves the API and the dashboard; hosting | Apache-2.0 (Docker Engine), hosted service |

## Quick start

You need Python 3.13 and [uv](https://docs.astral.sh/uv/), Node.js 24 and pnpm 10, and optionally Docker. No API keys are needed. If a step fails, see [the troubleshooting guide](docs/TROUBLESHOOTING.md).

```bash
git clone https://github.com/PDGamerSG/twinspotter.git
cd twinspotter
uv venv .venv --python 3.13
uv pip install --python .venv/bin/python -e edge -e sim -e "cloud[test]" pytest
(cd dashboard && pnpm install --frozen-lockfile && pnpm build)
cd cloud
TWINSPOTTER_REPLAY=1 TWINSPOTTER_STATIC_DIR=../dashboard/dist \
  ../.venv/bin/python -m twinspotter_cloud serve --port 8787   # http://127.0.0.1:8787
```

This replays the simulated week, as the live demo does. Settings come from the process environment; nothing reads a `.env` file by itself. Every variable is listed in [`.env.example`](.env.example) and [the configuration guide](docs/CONFIGURATION.md).

Or run the same image as the live demo:

```bash
docker build -t twinspotter .
docker run --rm -p 8787:8787 --env-file .env.example twinspotter   # http://127.0.0.1:8787
```

### Checks

Run every check with one command: `scripts/verify.sh` (set `SKIP_DOCKER=1` to skip the image). Or one at a time:

```bash
.venv/bin/python -m pytest edge/tests sim/tests bench/tests -q
(cd cloud && ../.venv/bin/python -m pytest -q)
(cd dashboard && pnpm lint && pnpm build && pnpm test)
```

CI (`.github/workflows/ci.yml`) runs these on every pull request and every push to `main`: the `edge` job runs the engine, simulator and benchmark tests, `cloud` runs the Fleet service tests, `dashboard` runs lint, the type-checked build and the unit tests, and `docker` builds the image, starts it with `.env.example` and checks `/v1/health`. The `gate` job passes only when all four pass, and `main` requires it.

### Deploy

The live site is a Render web service built from the `Dockerfile` and configured by `render.yaml`. It deploys from `main`, serves the custom domain `twinspotter.pallabdas.me`, and runs read-only with the replay on (`TWINSPOTTER_READ_ONLY=1`, `TWINSPOTTER_REPLAY=1`). `ANTHROPIC_API_KEY` and `SARVAM_API_KEY` are set in Render, not in the repository. See [the deployment notes](docs/operations/deployment.md).

## Repository map

| Path | What it holds |
| --- | --- |
| `edge/` | Detection engine for gateways and mesh nodes (Witness and Ready), store-and-forward uplink, TR-181 reader, device pseudonyms ([edge/README.md](edge/README.md)) |
| `sim/` | Home and attack simulator that writes radiotap capture files; it never transmits |
| `bench/` | Benchmark runner, the showcase generator and every published result (`bench/results/`) |
| `contracts/` | Event contract samples shared by edge and cloud |
| `cloud/` | Fleet service: API, storage, campaigns, MCP server, assistant, integrations ([cloud/README.md](cloud/README.md)) |
| `dashboard/` | Landing page, "How it works" page and operator dashboard ([dashboard/README.md](dashboard/README.md)) |
| `docs/` | Architecture, configuration, user guide, API index, security, tests and screenshots |
| `scripts/verify.sh` | Every CI check in one command |
| `Dockerfile`, `render.yaml` | The image the live demo runs, and its Render configuration |
| `.github/` | CI workflow and Dependabot configuration |

## Documentation

- [Judge guide](JUDGING.md): each review area mapped to a command, a file and the expected result.
- [Documentation index](docs/README.md): every guide below, with a suggested reading order.
- [Architecture](docs/ARCHITECTURE.md): the parts, outside services, the flow of one event, the data model and the deployment.
- [Configuration](docs/CONFIGURATION.md): every environment variable, its default and what reads it.
- [User guide](docs/user-guide.md): each page of the site and what it shows.
- [HTTP API](docs/api/README.md): every route of the Fleet service.
- [Security](docs/security/threat-model.md): what is stored and sent, how it is protected, and the gaps.
- [Tests](docs/testing/test-plan.md): the test suites, what they cover and what CI runs.
- [Deployment](docs/operations/deployment.md): the image, Render and the custom domain.
- [Troubleshooting](docs/TROUBLESHOOTING.md): setup, run and deploy problems and their fixes.
- [Glossary](docs/glossary.md): Wi-Fi and operator terms used in the code and the docs.
- [Benchmark report](bench/results/summary.md): the full evaluation protocol, results, failures and simulator limits.

## Known limits

- Every detection number comes from simulation. No radio hardware has been tested, and the resource figures are laptop measurements, not gateway measurements.
- A twin with its own BSSID that only beacons raises a notice, never an alarm (alarm rate 0.0%), and a lure twin that captures a device without disconnecting it is almost never caught (alarm rate 2.0% to 3.3%).
- A downgrade twin that offers WPA2 with its own BSSID raises an alarm in only 48.0% to 49.3% of runs; otherwise it raises a notice.
- Comparing signal levels across witnesses is unproven and caused some of the false alarms.
- The simulator models one 5 GHz channel per witness, no co-channel traffic, no protected management frames (802.11w) and no attacker that tracks the access point's sequence counter for its spoofed frames.
- The gateway and mesh node witnesses run as one engine process over one capture file per witness. The link that would carry a mesh node's evidence to the gateway is not built.
- The Fleet API has no operator login and does not check the edge's optional bearer token. The public demo closes ingest with read-only mode and keeps each visitor's triage in their own browser session.
- The store-and-forward uplink was tested with simulated outages on a laptop, the TR-181 reader on hand-made snapshots only, and the allowlist push and the USP plan are simulated or dry runs: nothing is sent to a gateway.
- The Hindi and Tamil explanation strings still need a native speaker's review (listed in `cloud/README.md`).

## License

Copyright 2026 Pallab Das, Aditya Arnav and Sriram. All rights reserved: see [LICENSE](LICENSE). Whether to publish under an open-source license is left to the team until the contest's intellectual-property terms are known. Third-party components keep their own licenses, listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
