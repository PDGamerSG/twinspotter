# Architecture

How the parts of TwinSpotter fit together, for anyone reading the code for the first time. The [README](../README.md) shows how to run it, [CONFIGURATION.md](CONFIGURATION.md) lists every setting, and [TROUBLESHOOTING.md](TROUBLESHOOTING.md) helps with setup problems.

Each part below has a status: **Implemented** (works end to end in software), **Simulated** (works, but on simulated data or as a dry run) or **Not built**. Every diagram is followed by the files it was drawn from. Every detection result in this repository comes from simulation; none comes from radio hardware.

## The parts

```mermaid
flowchart LR
  subgraph edgepkg["edge/twinspotter_edge"]
    capture["Frame reader<br/>capture.py"] --> witness["Per-witness checks<br/>witness.py, profile.py"]
    witness --> consensus["Consensus and decisions<br/>consensus.py"]
    capture --> ready["WPA3 readiness<br/>readiness.py"]
    consensus --> events["Contract events<br/>events.py"]
    ready --> events
    events --> uplink["Spool and sender<br/>uplink.py"]
  end
  sim["Simulator<br/>sim/twinspotter_sim"] -- "capture files" --> capture
  bench["Benchmark<br/>bench/run.py, bench/showcase.py"] --> sim
  subgraph cloudpkg["cloud/twinspotter_cloud"]
    api["HTTP API<br/>api.py and routers"] --> store[("Store<br/>store.py, SQLite")]
    store --> queries["Queries and campaigns<br/>queries.py"]
    mcp["MCP server<br/>mcp_server.py"] --> queries
    api --> queries
  end
  uplink -- "POST /v1/events" --> api
  bench -. "showcase_events.jsonl<br/>replay.py" .-> api
  dash["Dashboard<br/>dashboard/src"] -- "GET /v1/*" --> api
```

Sources: `edge/twinspotter_edge/engine.py:46`, `edge/twinspotter_edge/uplink.py:337`, `cloud/twinspotter_cloud/api.py:50`, `cloud/twinspotter_cloud/store.py:123`, `cloud/twinspotter_cloud/replay.py:133`, `dashboard/src/lib/api.ts:351`.

- **`edge/`**: the detection engine, in Python with Scapy as its only runtime dependency. `run_home` (`engine.py:46`) merges the frames of every witness by receive time; each tick, every witness emits evidence from its checks, and `Consensus` (`consensus.py:73`) fuses it into notices and alarms. `readiness.py` parses association requests into device capabilities, a home score and a migration plan. `uplink.py` keeps events in an on-disk spool and sends them in batches with backoff. `tr181.py` produces readiness and notices from a TR-181 data model snapshot, never an alarm.
- **`sim/`**: writes one radiotap capture file per witness plus the ground truth for each run. It models walls, path loss, shadowing, fading, clocks and sequence counters, and it never transmits (`bench/results/summary.md`, section 12).
- **`bench/`**: runs the simulator and the engine over the development and evaluation seeds and writes `bench/results/`. `bench/showcase.py` makes the simulated week the live demo replays.
- **`contracts/`**: sample events of the frozen event contract that the edge writes and the cloud validates (`cloud/twinspotter_cloud/contract.py:178`).
- **`cloud/`**: the Fleet service, FastAPI over SQLite. The routers live in their own modules (`buildings.py`, `evidence.py`, `health.py`, `household.py`, `integrations.py`, `privacy.py`, `search.py`, `metrics.py`, `whatif_routes.py`) and are included from `api.py`.
- **`dashboard/`**: React 19 and TypeScript, built with Vite and served by the API from the same origin in the Docker image. It polls the API every 12 s (`dashboard/src/lib/live-context.ts:7`).

| Folder | What it holds | Status |
| --- | --- | --- |
| `edge/twinspotter_edge` | Witness checks, consensus, readiness, contract events, uplink, TR-181 reader, device pseudonyms | Implemented on capture files; not run on gateway hardware |
| `sim/twinspotter_sim` | Home, attack and benign-scenario simulator | Implemented |
| `bench/` | Benchmark runner, results and the showcase week | Implemented |
| `cloud/twinspotter_cloud` | Fleet API, storage, campaigns, triage, MCP server, assistant, translation, integrations, privacy controls | Implemented |
| `dashboard/` | Landing page, "How it works" page, operator dashboard, household page, printable case report | Implemented |

## Context

Who uses TwinSpotter and which outside systems it talks to.

```mermaid
flowchart LR
  household["Household<br/>answers a confirmation link"]
  operator["ISP operations team<br/>dashboard"]
  agent["Operator's agent<br/>MCP client"]
  subgraph sys["TwinSpotter"]
    edge["Witnesses on the gateway<br/>and mesh nodes"]
    fleet["Fleet service<br/>and dashboard"]
  end
  acs["Operator controller (ACS)<br/>TR-181 and TR-369 USP"]
  siem["Operator security tools<br/>webhooks, OCSF, CEF, syslog, Prometheus"]
  claude["Claude API<br/>operator assistant"]
  sarvam["Sarvam API<br/>machine translation"]

  edge --> fleet
  operator --> fleet
  household --> fleet
  agent --> fleet
  fleet -. "dry-run USP plan, not sent" .-> acs
  acs -. "TR-181 snapshots, hand-made in tests" .-> edge
  fleet --> siem
  fleet -. "only with ANTHROPIC_API_KEY" .-> claude
  fleet -. "only with SARVAM_API_KEY" .-> sarvam
```

*System context: TwinSpotter, the people who use it and the outside systems it calls.*

| Outside system | Data sent | When |
| --- | --- | --- |
| Claude API | The operator's question, earlier turns, and the results of read-only fleet queries | `POST /v1/assistant`, only when `ANTHROPIC_API_KEY` is set (`cloud/twinspotter_cloud/assistant.py`) |
| Sarvam translate API | English explanation text with identifiers replaced by placeholders | `GET /v1/explain/{event_id}?lang=` for a machine-translated language, only when `SARVAM_API_KEY` is set (`cloud/twinspotter_cloud/translate.py:32`) |
| Webhook receivers | Signed incident payloads (TwinSpotter or OCSF format) | After each ingest, for destinations in `TWINSPOTTER_WEBHOOKS`, plus the built-in demo receiver (`cloud/twinspotter_cloud/integrations.py:112`) |
| Operator controller | Nothing is sent. `GET /v1/homes/{id}/plan/usp` returns the USP `Set` operations as a dry run | On request |

## One event, step by step

What happens when a mesh node hears an evil twin that clones the home's BSSID.

```mermaid
sequenceDiagram
  autonumber
  participant N as Mesh node witness
  participant C as Consensus (edge)
  participant S as Spool (uplink.py)
  participant A as Fleet API
  participant D as SQLite store
  participant W as Webhook router
  participant B as Dashboard
  N->>C: Evidence: own BSSID from a foreign transmitter
  C->>C: Score against theta, decide alarm
  C->>S: twin_detected, severity critical
  S->>A: POST /v1/events (batch)
  A->>D: Validate against the contract, store once by event_id
  A-->>S: accepted, duplicates, conflicts, rejected
  S->>S: Remove delivered events from the spool
  D-)W: Listener gets the new events
  W-)W: Sign and deliver to each matching destination
  B->>A: GET /v1/homes, /v1/incidents (every 12 s)
  A-->>B: Home is critical, incident with evidence
  B-->>B: Toast with a link to the home
```

Sources: `edge/twinspotter_edge/consensus.py:73`, `edge/twinspotter_edge/uplink.py:131`, `cloud/twinspotter_cloud/api.py:185`, `cloud/twinspotter_cloud/store.py:123`, `cloud/twinspotter_cloud/integrations.py:112`, `dashboard/src/lib/live-context.ts:7`.

In this repository steps 1 and 2 happen inside one engine process that reads one capture file per witness (`engine.py:46`). The link that would carry a mesh node's evidence to the gateway is not built. On the live demo, steps 1 to 6 are replaced by `replay.py`, which feeds the simulated week into the same `Store.ingest`.

## Data model

```mermaid
erDiagram
  EVENTS ||--o| TRIAGE : "triaged as"
  EVENTS ||--o{ TRANSLATIONS : "explained as"
  EVENTS ||--o| HOUSEHOLD_PROMPTS : "asked about"
  EVENTS {
    text event_id PK
    text home_id
    text building_id
    text ts
    text type
    text severity
    text attacker_fp
    text body
    text received_at
  }
  TRIAGE {
    text event_id PK
    text home_id
    text subject_bssid
    text kind
    text state
    text note
    text actor
  }
  TRANSLATIONS {
    text event_id PK
    text lang PK
    text template_version PK
    text body
  }
  HOUSEHOLD_PROMPTS {
    text event_id PK
    text home_id
    text token_hash
    text expires_at
    text answer
  }
  ERASURE_LOG {
    text receipt_id PK
    text home_id
    text erased_at
    text counts
  }
  ASSISTANT_USAGE {
    text day PK
    int requests
  }
```

Sources: `cloud/twinspotter_cloud/store.py:19`, `cloud/twinspotter_cloud/household.py:57`, `cloud/twinspotter_cloud/privacy.py:57`.

| Entity | Stored in | What it holds |
| --- | --- | --- |
| Event | `events` | Every contract event as ingested (`body` is the JSON), with the fields the queries filter on |
| Triage | `triage` | The operator's or household's decision on an incident; `known_neighbour` entries make up the home's allowlist |
| Translation | `translations` | Cached machine translations of explanations |
| Household prompt | `household_prompts` | A hash of each confirmation link's token, its expiry and the answer |
| Erase receipt | `erasure_log` | Who erased a home's data, when, and how many rows of each kind; never the content |
| Assistant usage | `assistant_usage` | Questions asked per UTC day, for the daily limit |

On the read-only demo, triage and household answers are kept in memory per browser session instead of in these tables (`cloud/README.md`, "Writes on the public demo").

## Deployment

```mermaid
flowchart LR
  pr["Pull request"] --> ci["GitHub Actions<br/>edge, cloud, dashboard, docker, gate"]
  ci --> main["Merge to main"]
  main --> render["Render web service<br/>Dockerfile, render.yaml"]
  subgraph image["Container"]
    direction TB
    uv["Fleet API on PORT<br/>uvicorn"] --> site["Built dashboard<br/>/app/site"]
    uv --> replay["Replay of the simulated week<br/>/app/data/showcase_events.jsonl"]
    uv --> db[("SQLite<br/>/tmp/fleet.db")]
  end
  render --> image
  domain["twinspotter.pallabdas.me"] --> render
```

Sources: `Dockerfile`, `render.yaml`, `.github/workflows/ci.yml`.

The image has two stages: Node 24 builds the dashboard with pnpm, then a Python 3.13 image installs `cloud/` and copies the built dashboard, the two simulated event files and the benchmark report (served at `/benchmark-summary.txt`). The database lives in `/tmp` and is re-seeded from the simulated week on every start. More in [the deployment notes](operations/deployment.md).

## What is not built yet

| Part | Status | Evidence |
| --- | --- | --- |
| Capture on real gateway or mesh node hardware | Not built | Every result is from simulator captures (`bench/results/summary.md`) |
| Link that carries a mesh node's evidence to the gateway | Not built | `edge/twinspotter_edge/engine.py:46` reads every witness in one process |
| Authentication on event ingest | Not built | `POST /v1/events` (`cloud/twinspotter_cloud/api.py:185`) does not check the edge's bearer token; read-only mode closes it on the demo |
| Operator login | Not built | `dashboard/README.md`: "There is no login" |
| Allowlist push to the gateway | Simulated | `GET /v1/homes/{id}/allowlist` serves the payload; nothing pushes it |
| USP plan sent to a controller | Simulated (dry run) | `GET /v1/homes/{id}/plan/usp` always returns `dry_run: true`, `sent: false` |
| TR-181 snapshot ingest | Implemented, tested on hand-made snapshots only | `edge/tests/fixtures/tr181/` |
| Store-and-forward through a real outage | Tested with simulated outages on a laptop only | `edge/README.md`, "Uplink measurements" |
