# HTTP API

Every route of the Fleet service (`cloud/twinspotter_cloud`). The list was taken from the running app's OpenAPI schema (`GET /openapi.json`), plus `/metrics` and `/mcp`, which are left out of the schema. Interactive documentation is served at `/docs` on any running instance, including the live demo. `cloud/README.md` gives the parameters and response fields of each route.

There is no authentication. On a read-only deployment (`TWINSPOTTER_READ_ONLY=1`, as on the live demo), `POST /v1/events` returns 403, triage and household answers are kept per browser session (header `X-TwinSpotter-Session`), and erase is a dry run. Routes marked "limited" answer 429 with `Retry-After` above their per-client limit (see [CONFIGURATION.md](../CONFIGURATION.md)).

## Events and homes

| Method | Path | What it does |
| --- | --- | --- |
| POST | `/v1/events` | Ingest a JSON array of contract events (at most 10 000). Strict validation, idempotent on `event_id`; returns accepted, duplicates, conflicts and rejected |
| GET | `/v1/health` | Liveness, the event count and whether replay is on |
| GET | `/v1/replay` | The replay's state, or `{replay: false}` |
| GET | `/v1/feed` | Newest events across all types |
| GET | `/v1/homes` | Every home with status, open incidents and notices, readiness, witnesses online and campaigns |
| GET | `/v1/homes/{home_id}` | One home: readiness and its history, latest heartbeat, incidents with evidence and triage state, campaigns, allowlist |
| GET | `/v1/homes/{home_id}/allowlist` | The home's `known_neighbours`, in the shape the edge home configuration reads |
| GET | `/v1/incidents` | Twin and downgrade events, newest first, filtered by home, building, type, severity, kind or time |
| GET | `/v1/search` | Homes, buildings, campaigns, events, BSSIDs, network names and checks matching a piece of their id or name (limited) |

## Fleet

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/v1/fleet/summary` | Headline figures for the dashboard |
| GET | `/v1/fleet/campaigns` | Campaigns: one transmitter seen by several homes within a window, confirmed or not |
| GET | `/v1/fleet/readiness` | Readiness score distribution, security modes and the device models that block WPA3-only |
| GET | `/v1/fleet/whatif` | Per target configuration, homes that could move with no device blocked |
| GET | `/v1/fleet/health` | Witness health and coverage posture across the fleet |
| GET | `/v1/fleet/delivery` | Events that reached the service late, and why |
| GET | `/v1/buildings` | One row per building (limited) |
| GET | `/v1/buildings/{building_id}` | One building's homes and the order in which they first saw each campaign (limited) |
| GET | `/v1/reports/weekly` | Weekly operator report as JSON or CSV, first column `data_source` (limited) |

## Per home: readiness, health and the migration plan

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/v1/homes/{home_id}/health` | The home's witness health and its deployment tier with reference alarm rates (simulation) |
| GET | `/v1/homes/{home_id}/whatif` | For each target configuration, every device as fine, degraded or blocked |
| GET | `/v1/homes/{home_id}/plan/usp` | The migration plan as TR-369 USP `Set` operations; always `dry_run: true`, `sent: false` |

## Triage and household confirmation

| Method | Path | What it does |
| --- | --- | --- |
| POST | `/v1/incidents/{event_id}/triage` | Known neighbour, acknowledge, resolve or reopen (limited; session-scoped when read-only) |
| GET | `/v1/triage` | Where triage is kept for this caller and the actions in effect |
| POST | `/v1/incidents/{event_id}/household` | Issue a household link for an open notice; nothing is sent (limited) |
| GET | `/v1/household` | Answer state of the household prompts this caller can see, never the tokens |
| GET | `/v1/household/summary` | Fleet counts of household prompts and answers |
| GET | `/v1/household/{token}` | What the household page shows |
| POST | `/v1/household/{token}/answer` | The household's answer: theirs or a neighbour's, not theirs, or not sure (limited) |

## Explanations and the assistant

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/v1/explain/languages` | Languages offered; machine-translated ones only with `SARVAM_API_KEY` |
| GET | `/v1/explain/{event_id}` | Plain-language explanation from fixed templates (en, hi, ta) or machine translation |
| GET | `/v1/assistant/status` | Whether the assistant is on, the model, questions left today and suggested questions |
| POST | `/v1/assistant` | Ask the assistant; returns the answer and every read-only tool call it made (limited; 503 without `ANTHROPIC_API_KEY`) |

## Evidence, export and integrations

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/v1/incidents/{event_id}/bundle` | One incident as a deterministic ZIP with a SHA-256 manifest; HMAC-signed only with `TWINSPOTTER_BUNDLE_KEY` (limited) |
| GET | `/v1/incidents/{event_id}/bundle/manifest` | The bundle's `MANIFEST.json` alone (limited) |
| GET | `/v1/incidents/{event_id}/bundle/contents` | The manifest and every file parsed as JSON, for the printable report (limited) |
| POST | `/v1/bundles/verify` | Check an uploaded bundle (at most 2 MB) file by file against its manifest (limited) |
| GET | `/v1/incidents/export` | Incidents as OCSF, CEF, syslog or JSON Lines, one record per line |
| GET | `/v1/webhooks` | Webhook destinations with secrets and URL paths redacted, the signature scheme and recent deliveries |
| GET | `/metrics` | Prometheus text format, computed from the store at scrape time, with no identifiers as labels (limited) |
| POST | `/mcp` | The twelve read-only MCP tools over streamable HTTP (limited) |

## Privacy

| Method | Path | What it does |
| --- | --- | --- |
| GET | `/v1/privacy/manifest` | Every field that can leave a home, generated from the contract, with its category |
| GET | `/v1/privacy/retention` | The retention policy per event type and the last run |
| GET | `/v1/privacy/erasures` | Erase receipts: home, time, actor and counts, never content |
| GET | `/v1/homes/{home_id}/export` | Everything held for one home as one JSON document (limited) |
| POST | `/v1/homes/{home_id}/erase` | Erase everything held for one home; a dry run on a read-only deployment or with `?dry_run=true` (limited) |

## MCP tools

The same twelve read-only tools are served over stdio (`python -m twinspotter_cloud.mcp_server`) and at `/mcp`: `home_security_status`, `fleet_incidents`, `fleet_campaigns`, `home_migration_plan`, `fleet_readiness`, `fleet_summary`, `home_migration_whatif`, `fleet_migration_whatif`, `home_usp_plan`, `fleet_health`, `household_answers` and `search_fleet`. None can write: there is no ingest or triage tool. See `cloud/twinspotter_cloud/mcp_server.py` and `cloud/README.md`, "Run the MCP server".
