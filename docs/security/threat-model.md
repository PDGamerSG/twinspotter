# Threat model

What TwinSpotter stores and sends, how each part is protected, and what is not protected yet. It covers the software in this repository and the live demo. The detection itself (what an evil twin can and cannot hide from the witnesses) is covered by the benchmark report, `bench/results/summary.md`, sections 6 and 12.

## What is stored and sent

| Data | Where | Notes |
| --- | --- | --- |
| Contract events (twin and downgrade incidents, readiness reports, heartbeats) | Sent by the edge to `POST /v1/events`; stored in SQLite (`events` table) | Device and client addresses leave the home only as 6-character pseudonyms (`edge/twinspotter_edge/pseudonym.py`). Access point BSSIDs and network names are sent as heard |
| Triage decisions and notes | SQLite (`triage`), or in memory per browser session on a read-only deployment | Notes are at most 280 characters |
| Household prompts | SQLite (`household_prompts`) | Tokens are 128-bit random values stored only as SHA-256 hashes, and expire (`cloud/twinspotter_cloud/household.py`) |
| Erase receipts | SQLite (`erasure_log`) | Counts only, never content |
| API keys (`ANTHROPIC_API_KEY`, `SARVAM_API_KEY`, `TWINSPOTTER_BUNDLE_KEY`, webhook secrets) | Environment only | None is in the repository; `.env` files are ignored by git (`.gitignore`) |
| Operator questions and fleet query results | Sent to the Claude API when the assistant is on | Only with `ANTHROPIC_API_KEY` |
| Explanation text | Sent to the Sarvam translate API when a machine-translated language is asked for | Identifiers are replaced by placeholders before sending and checked after (`cloud/twinspotter_cloud/translate.py`) |

The privacy page and `GET /v1/privacy/manifest` list every field that can leave a home. The controls are designed to support data-protection obligations such as notice, access, erasure and storage limitation; they have not been reviewed against any regulation.

## Controls in the code

| Threat | Control | Where |
| --- | --- | --- |
| A visitor to the public demo changes what others see | Read-only mode: ingest returns 403, triage and household answers are kept per browser session, erase is a dry run | `cloud/twinspotter_cloud/api.py:193`, `cloud/README.md` ("Writes on the public demo"), `cloud/twinspotter_cloud/privacy.py` |
| Scraping or flooding the public endpoints | Per-client limits on triage, household, privacy, MCP, assistant, bundle verify, search, buildings, the weekly report, bundle reads and `/metrics` | `cloud/twinspotter_cloud/read_limits.py`, [CONFIGURATION.md](../CONFIGURATION.md) |
| Limits that count a proxy instead of the visitor | `TWINSPOTTER_CLIENT_IP_HEADER=cf-connecting-ip` on Render. Checked on the live demo: 35 quick requests to a 30-a-minute route gave 30 answers and 5 refusals, a forged `X-Forwarded-For` stayed limited, and a forged `CF-Connecting-IP` was refused by Cloudflare | `cloud/twinspotter_cloud/assistant.py:148`, `render.yaml` |
| An operator's agent changes state | The twelve MCP tools are read-only; there is no ingest or triage tool | `cloud/twinspotter_cloud/mcp_server.py` |
| Webhooks used to reach internal addresses (SSRF) | Destinations must use https; every address a name resolves to, at each attempt, must be public (loopback, private, link-local, carrier-grade NAT, multicast and reserved addresses are refused); redirects are not followed. DNS rebinding between the check and the connection is still possible, so a deployment should add an egress proxy | `cloud/twinspotter_cloud/webhooks.py` (module docstring, `check_url`, `resolve_public`) |
| Forged webhook deliveries | Each delivery is signed with HMAC-SHA256 over its id, timestamp and body; secrets and URL paths are redacted from `GET /v1/webhooks` | `cloud/twinspotter_cloud/webhooks.py` |
| An edited evidence bundle passes as the original | Deterministic ZIP with a SHA-256 manifest; HMAC signature when `TWINSPOTTER_BUNDLE_KEY` is set; `POST /v1/bundles/verify` reports each file as ok or mismatch | `cloud/twinspotter_cloud/evidence.py` |
| Oversized or malformed bundle uploads | Uploads are capped at 2 MB while reading; a deeply nested or non-ASCII manifest returns an error, not a crash | `cloud/twinspotter_cloud/evidence.py:63` |
| Spreadsheet formula injection from the weekly CSV | Cells that start with `=`, `+`, `-`, `@`, tab or carriage return are neutralised | `cloud/twinspotter_cloud/buildings.py:371` |
| Machine translation that changes an identifier | Identifiers are masked before translation; a translation that alters one is withheld and the English text is shown | `cloud/twinspotter_cloud/translate.py` |
| Linking device pseudonyms back to addresses | With a per-home key, pseudonyms are `HMAC-SHA256(key, home_id|mac)`; the key never leaves the gateway and can be rotated | `edge/twinspotter_edge/pseudonym.py` |
| Identifiers in monitoring | `/metrics` labels come from fixed lists; no home id, building id, BSSID or event id is ever a label value | `cloud/twinspotter_cloud/metrics.py` |
| Attacker radio activity | Witnesses never transmit; the simulator only writes files | `edge/README.md`, `sim/` |

## Gaps

- **Event ingest has no authentication.** The edge can send a bearer token (`TWINSPOTTER_UPLINK_TOKEN`), but `POST /v1/events` does not check it. Anyone who can reach a writable deployment can add events. The live demo closes ingest with read-only mode.
- **No operator login or roles.** Anyone who can reach the dashboard or the API can read the whole fleet. On the live demo all data is simulated.
- **Without a pseudonym key**, a device pseudonym is `sha256(home_id|mac)[:6]`, which anyone who holds an event and guesses an address can recompute. The simulator, the benchmark and the demo use the unkeyed form.
- **No TLS client certificates** between the edge and the cloud; use `https://` for the uplink in a deployment.
- **Evidence bundles on the live demo are unsigned**, because no `TWINSPOTTER_BUNDLE_KEY` is set there. The SHA-256 manifest is an integrity check, not a chain of custody.
- **The detection has blind spots** that an attacker could choose: a twin with its own BSSID that only beacons raises a notice, not an alarm, and a lure twin that does not disconnect anyone is rarely caught (simulation; `bench/results/summary.md`, section 6).
