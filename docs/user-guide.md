# User guide

Each page of the site and what it shows. The live demo at [twinspotter.pallabdas.me](https://twinspotter.pallabdas.me/) replays a simulated week of 134 homes: 94 in 8 buildings and 40 stand-alone. Every home, event and figure on it is simulated, and it is read-only: triage and household answers stay in your own browser session for an hour. The routes are in `dashboard/src/App.tsx`; `dashboard/README.md` describes every panel in detail.

## Public pages

| Page | Path | What it shows |
| --- | --- | --- |
| Landing | `/` | What TwinSpotter is, an animated floor plan where a mesh node hears a twin the gateway misses, alarm versus "To confirm", and the results labelled as simulation |
| How it works | `/how-it-works` | The architecture diagram, the notice and alarm tiers, and the alarm and notice tables copied from `bench/results/summary.md`; a test fails if they drift (`dashboard/tests/how-it-works.test.tsx`) |
| Benchmark report | `/benchmark-summary.txt` | The full benchmark report as plain text |

## Operator dashboard

The header links every view, shows "Live · simulated replay" while the replay runs, and opens fleet search with Cmd+K or Ctrl+K. Every view checks for new events every 12 seconds and pauses while the tab is hidden.

| Page | Path | What it shows |
| --- | --- | --- |
| Fleet | `/fleet` | Homes protected, open incidents, notices to confirm, active campaigns, WPA3 readiness, every home with status filters, recent events and the latest incidents |
| Home | `/homes/:homeId` | One home: witness health, the incident timeline with triage buttons, which witness heard the transmitter, each check's evidence, the plain-language explanation (English, Hindi, Tamil), the allowlist, device readiness, the migration plan and the migration what-if with a dry-run USP export |
| Campaigns | `/campaigns` | Homes that saw the same transmitter, with a per-home timeline and a 6 h, 24 h or 72 h window; confirmed campaigns have an alarm or warning in some home |
| Buildings | `/buildings`, `/buildings/:id` | Homes grouped by building, and the order in which a building's homes first saw a campaign, with a weekly report download (CSV or JSON from `/v1/reports/weekly`) |
| Explorer | `/explorer` | Place a twin in or around a simulated flat and see which witnesses would hear it. Illustrative: it draws the simulator's mean path-loss model and does not locate anything |
| Health | `/health` | Witness health and coverage posture: healthy, degraded and stale homes, heartbeat delivery, each witness's CPU and memory against a budget, and how many homes would gain coverage with one more node |
| Integrations | `/integrations` | OCSF, CEF, syslog and JSON Lines export with a preview, webhook destinations and deliveries to the built-in demo receiver, and events delivered late |
| Privacy | `/privacy` | What leaves each home, how long it is kept, who can see it, and one home's export and erase (a dry run on the demo) |

## Pages opened from a link

| Page | Path | What it shows |
| --- | --- | --- |
| Household confirmation | `/h/:token` | The question a household answers about a new network with its name: it is theirs or a neighbour's, it is not, or they are not sure. Opened from a link the operator issues on the Home view |
| Case report | `/incidents/:eventId/report` | A printable report of one incident from its evidence bundle, with the SHA-256 integrity manifest |

## Triage

On the Home view and in the Fleet view's latest incidents, each incident has pill buttons:

- **Known neighbour** (notices only) adds the BSSID to the home's allowlist and closes the notice.
- **Acknowledge** keeps the incident open and marks it as being handled.
- **Resolve** closes it. **Reopen** undoes a decision.

Each opens a confirmation with a short note field, and a toast offers Undo for ten seconds. On the demo the decision is kept for your browser session only, so other visitors do not see it.

## Optional features

- **Ask the assistant** appears in the header only when the service has `ANTHROPIC_API_KEY`. It answers from read-only fleet queries and lists the queries it used under each answer.
- **More languages** appears in the explanation panel only when the service has `SARVAM_API_KEY`, and labels each answer "Machine translated".
