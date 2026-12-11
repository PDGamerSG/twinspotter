# TwinSpotter Fleet (cloud)

Python package `twinspotter_cloud`: the Fleet service of TwinSpotter. It ingests the
edge events (contract in `../contracts/`), stores them in SQLite, joins them across
homes, explains each event in English, Hindi and Tamil (and, with a Sarvam key, eight
more Indian languages by machine translation), exposes the same queries to operator
agents through an MCP server (stdio), and runs an optional operator assistant: a
language-model operator assistant on the Claude API that answers questions from the
same read-only queries. The read-only MCP tools are also served over streamable HTTP at
`/mcp`, and an opt-in replay mode keeps a hosted demo moving with simulated events.

All commands below run from `twinspotter/cloud/`. The virtual environment is the
shared one at `twinspotter/.venv` (Python 3.13).

## Install

```bash
cd "/Users/admin/Data/Hackathon Project/Nokia Ideathon/twinspotter"
test -d .venv || uv venv
uv pip install --python .venv/bin/python -e "./cloud[test]"
cd cloud
```

## Seed

The database file is `cloud/data/fleet.db` unless `TWINSPOTTER_DB` or `--db` says otherwise.

```bash
# Development seed: 20 homes, 2 buildings, alarms, notices, confirmed and unconfirmed campaigns
../.venv/bin/python -m twinspotter_cloud devseed --out data/dev_events.jsonl
../.venv/bin/python -m twinspotter_cloud seed data/dev_events.jsonl --reset

# Frozen contract samples (5 events)
../.venv/bin/python -m twinspotter_cloud seed ../contracts/sample_events.jsonl

# Benchmark demo file, once it exists (any contract events file works)
../.venv/bin/python -m twinspotter_cloud seed ../bench/results/demo_events.jsonl --reset
```

The seed command prints `accepted / duplicates / conflicts / rejected` and the line
number and contract error of every rejected line. Seeding the same file twice is a
no-op (idempotent on `event_id`). `--reset` deletes all stored events first.

The development seed is random data inside plausible ranges, not radio simulation.
It is only there so the dashboard has something to show before the benchmark's demo
file exists. It contains both tiers of design section 14: alarms (including twins with
their own BSSID and the checks `spoofed_deauth`, `client_capture`, `element_copy`), notices
(`new_same_ssid_bssid`, `stronger_than_neighbours`), one notice that escalates to an alarm on
the same BSSID, a confirmed campaign that also reached a home with only a notice, a campaign
made only of notices, and the plan step `enable_transition_disable`.

## Notices and alarms

A twin or downgrade event gets a **kind** from its own fields (`queries.incident_kind`):

| Kind | Rule | Meaning |
|---|---|---|
| `alarm` | severity `critical` | Evidence of an attack. The home is under attack. |
| `notice` | `twin_detected`, severity `warning`, `bssid_cloned` false | A new network with the home's name and a BSSID that is not the home's, with no sign of harm. It may be a neighbour. A question for the household or operator to confirm, not an attack. |
| `warning` | any other `warning` (for example a copy of the home's own BSSID) | Suspicious, not yet an alarm. |
| `info` | severity `info` | Informational. |

The contract is unchanged; the kind is derived. Events from before this rule keep their
meaning, except that a `twin_detected` warning with `bssid_cloned` false is now read as a
notice (contract sample event 02 is one).

- **Counting.** `open_incidents` counts alarms, warnings and info events only; notices are
  counted apart as `open_notices` (per home and fleet-wide) and never as attacks.
- **Home status** order: `critical` > `warning` > `notice` > `info` > `ok`. A home whose
  only open events are notices has status `notice` ("To confirm" in the dashboard).
- **Escalation.** A notice whose BSSID later raised an alarm in the same home has
  `escalated: true`. It is no longer counted as an open notice: the alarm counts instead.
- **Campaigns.** A campaign is `confirmed` when any of its events is an alarm or a warning.
  A campaign made only of notices is unconfirmed: one transmitter showing several homes'
  network names with no sign of harm. Each campaign home carries `notice_events` and
  `notice_only`; a home that saw only notices from a confirmed campaign's transmitter has
  `notice_in_confirmed_campaign: true` so the operator sees the link.
- **Explanations** have a separate notice template ("Same-name network to confirm", urgency
  "Check soon", never "Urgent" or "Evil twin", no confidence score) and carry `kind` and
  `check_notes`: one plain-language note per distinct check introduced with this tier
  (`new_same_ssid_bssid`, `spoofed_deauth`, `client_capture`, `element_copy`,
  `stronger_than_neighbours`).

## Triage and the allowlist

A notice is a question, so it needs an answer path. An operator (or the household through
the operator) can triage any twin or downgrade event:

| Action (`state`) | Allowed on | Effect |
|---|---|---|
| `known_neighbour` | notices only (anything else is a 422) | Adds the notice's BSSID to that home's allowlist and closes the notice. |
| `acknowledged` | any incident | Someone is on it. It stays open and counted (`open_acknowledged` counts these). |
| `resolved` | any incident | Closes it: a resolved alarm or warning leaves `open_incidents`, a resolved notice leaves `open_notices`. |
| `open` | any incident | Reopens it (undo). Reopening a known neighbour takes its BSSID off the allowlist. |

- **Storage.** Actions are not contract events and the contract is unchanged. They live in a
  separate `triage` table (`event_id`, `home_id`, `subject_bssid`, `kind`, `state`, `note`,
  `actor`, `updated_at`), one row per incident.
- **Effects.** Home status, `open_incidents`, `open_notices`, `homes_to_confirm`, the fleet
  summary and `/v1/incidents` all take triage into account. Every incident carries `state`
  (`open`, `acknowledged`, `resolved`, `known_neighbour`) and `triage` (`state`, `note`,
  `actor`, `updated_at`, `scope`, `suppressed`, `allowlisted_by`; `null` when untouched).
- **Suppression.** A notice from a BSSID that is on the home's allowlist (an earlier notice
  was marked `known_neighbour`) shows as `known_neighbour` with `triage.suppressed: true` and
  is not counted as open. The allowlist is per home: the same BSSID elsewhere is still a
  question.
- **An alarm overrides the allowlist.** A BSSID that has raised an alarm in the home cannot be
  allowlisted (422), and an alarm that arrives later revokes its entry: the entry stays listed
  with `revoked: true` and `revoked_by` (the alarm's `event_id`) but leaves `known_neighbours`.
  This matters because the edge skips allowlisted BSSIDs entirely (`witness.py`), so an
  attacker-chosen allowlist entry would otherwise hide a twin.

### Allowlist shape

`GET /v1/homes/{home_id}/allowlist` returns what a controller would push back to the
gateway. `known_neighbours` is the key the edge home configuration already reads
(`edge/README.md`): lower-case BSSIDs that never raise a notice. Merge it into the home
configuration as it is; the other keys are metadata.

```json
{
  "home_id": "home-0001",
  "known_neighbours": ["9e:00:00:00:00:01"],
  "version": "3f2a9c1d0b7e",
  "updated_at": "2026-12-11T10:05:00Z",
  "entries": [
    {"bssid": "9e:00:00:00:00:01", "event_id": "…", "note": "Flat 4B's router, confirmed by phone",
     "actor": "operator", "added_at": "2026-12-11T10:05:00Z", "updated_at": "2026-12-11T10:05:00Z",
     "scope": "global", "revoked": false, "revoked_by": null}
  ],
  "scope": "global",
  "session_scoped": false
}
```

`version` is a short hash of the listed BSSIDs, so a gateway can tell whether its copy is
current. The push itself is simulated: nothing here talks to a gateway. One test feeds the
served list into the edge's `HomeState` (it runs when the edge package and scapy are
importable, and is skipped otherwise).

### Writes on the public demo (read-only mode)

With `TWINSPOTTER_READ_ONLY=1` the shared data cannot change, but each visitor can still try
triage. Writes are then **session-scoped**:

- The dashboard sends a random session id in the `X-TwinSpotter-Session` header on every
  request (16 to 64 characters of `A-Z a-z 0-9 _ -`). A write without one gets a new id in the
  response body (`session_id`) and in the same header; send it back on later requests.
- The session's actions are held in memory only, never in the database, and overlay the shared
  data for that session's reads (`/v1/homes`, `/v1/homes/{id}`, `/v1/homes/{id}/allowlist`,
  `/v1/incidents`, `/v1/fleet/summary`, `/v1/triage`). Other visitors, the MCP tools and the
  operator assistant never see them.
- A session expires an hour after its last request; at most 500 sessions are kept (the least
  recently used goes first) and each holds at most 200 triaged incidents.
- Every triage response says where it was kept: `scope` (`session` or `global`),
  `session_scoped` and a plain `message`. Responses under `/v1/` carry
  `Vary: X-TwinSpotter-Session` and `Cache-Control: no-store` in this mode.

Without read-only mode, writes are global: stored in the `triage` table and seen by every
reader, the MCP tools included. In both modes triage writes are limited per client address
(the proxy's `X-Forwarded-For` entry), 30 a minute by default; above that the answer is 429
with `Retry-After`.

**No authentication.** There is no login and no user model: `actor` is `operator` for global
writes and `demo visitor` for session writes. A real deployment would put the write endpoint
behind the operator's single sign-on and record the signed-in user as `actor`; that is out of
scope for this prototype.

## Household confirmation

A notice is a question, and the person at home usually knows the answer: did they or a
neighbour set up a new router with the home's network name? The benign stress runs in the
benchmark raised 134 to 264 notices each: usually a real new neighbour, sometimes a passive
twin. Household confirmation
lets the operator put that one question to the household instead of answering every notice
itself. Code: `twinspotter_cloud/household.py` (routes, storage, MCP tool) and
`twinspotter_cloud/household_text.py` (strings); dashboard page `/h/:token`.

**Nothing is sent.** The service sends no SMS, app notification or e-mail. Issuing a link returns
the message text for the operator to copy into its own SMS gateway or app, and every response
says `sent: false`. This is a design for "the operator's app or SMS", not an integration with any
product.

| Method and path | What it does |
|---|---|
| `POST /v1/incidents/{event_id}/household` | Issue a household prompt for one open notice. Returns `token`, `path` (`/h/<token>`), `link`, `issued_at`, `expires_at`, `messages` (`en`, `hi`, `ta`: `text`, `chars`, `limit`, `encoding`, `segments`), `sent: false` and `sent_note`. 404 unknown event, 422 not a notice, 409 a notice that is closed (known neighbour or resolved) or escalated (its BSSID raised an alarm here), 429 over the per-client limit. |
| `GET /v1/household/{token}?lang=en\|hi\|ta` | What the household page shows: the question with the network name, the three answers, the context line, safety advice, the answer state (`status`, `answer`, `outcome`, `result`) and `alarm` (the BSSID has raised an alarm in the home). No home id, BSSID, event id, building or operator data. 404 unknown or replaced token, 410 expired link or a notice no longer stored; both still carry the page strings (`texts.error`) in the chosen language. |
| `POST /v1/household/{token}/answer` | Body `{answer, lang?}` with `answer` one of `yes_known`, `no_not_ours`, `not_sure`. Returns the page as above. 409 after a final answer, 422 bad body, 429 over the limit. |
| `GET /v1/household?home_id=` | Answer state of the prompts this caller can see (never the tokens): per notice `status` (`awaiting`, `answered`, `expired`), `answer`, `outcome`, times and the incident's triage state, with the counts below. |
| `GET /v1/household/summary` | Fleet counts: `awaiting`, `answered`, `expired`, `by_answer`, `alarm_overrides`, `household_says_unknown` and `queue` (open notices the household does not know, for the operator). |

**The link.** The token is 16 random bytes (`secrets.token_urlsafe`, 22 characters). The server
stores only its SHA-256 hash, so the link is shown once, when it is issued; issuing a new link
for the same notice replaces the old one, which then returns 404. One token covers one notice.
The link carries nothing else: no event id, home id, BSSID or personal data. It expires after
72 hours (`TWINSPOTTER_HOUSEHOLD_TTL_H`). Its origin is `TWINSPOTTER_PUBLIC_URL` when set,
otherwise the browser's `Origin`, otherwise the API's own address.

**What each answer does.**

| Answer | Effect | `outcome` |
|---|---|---|
| `yes_known` ("Yes, it's ours or a neighbour's") | The notice is triaged `known_neighbour` with actor `household`, so its BSSID joins the home's allowlist and the notice closes. | `allowlisted` |
| `yes_known`, but the BSSID has raised an alarm in this home | Nothing is allowlisted: an alarm overrides the allowlist. The page says so and tells the household not to join the network. A household that was talked into saying yes cannot silence an alarm, and an alarm that arrives after a yes revokes the entry (the existing triage rule). | `alarm_overrides` |
| `yes_known` on a notice the operator already closed | Recorded only. | `already_closed` |
| `no_not_ours` ("No, I don't know it") | The notice stays open and counted, flagged for the operator as "household says unknown" (badge on the home page, `queue` in the summary, the fleet page card). It is a flag, not an alarm: home status, `open_incidents` and the alarm count do not change. | `flagged` |
| `not_sure` | Recorded; the notice stays open. The household can answer again from the same link while it is valid. | `recorded` |

`yes_known` and `no_not_ours` are final for a link (409 after them); the operator can issue a new
link. The operator's own triage still works as before and can override the household's answer.

**On the public demo (read-only mode).** Links and answers are kept per browser session like
triage writes: in memory, keyed by the `X-TwinSpotter-Session` header, gone an hour after the
session's last request. A visitor can issue a link on a home page and open it in the same browser
to answer as the household; another browser gets a 404 for that link. A "yes" lands in the
visitor's session triage, so only that visitor sees the allowlist change. Nothing is written to
the database, other visitors, the MCP tools and the assistant see nothing, and issuing and
answering are limited to `TWINSPOTTER_HOUSEHOLD_PER_MINUTE` (default 30) per client address
(429 with `Retry-After` above that). Without read-only mode prompts are stored in the
`household_prompts` table and answers are global, like triage.

**MCP.** The read-only tool `household_answers` (optional `home_id`) returns the global answer
state of every notice put to a household, the counts and the operator queue. Links are never
returned.

**Contract.** Unchanged. Prompts and answers are not contract events; a household "yes" is an
ordinary triage row, and the gateway-facing allowlist keeps its `known_neighbours` shape.

**SMS length.** English must fit one GSM-7 segment: at most 160 characters, link included, using
only GSM-7 characters. Hindi and Tamil need UCS-2, where one segment holds 70 characters and a
concatenated message 67 per segment; the limit used is three segments, 201 UTF-16 code units.
A network name that would push a message over its limit is shortened with "..." and the link is
never cut. With a 32-character network name and the demo's link, the English message is 159
characters and the Tamil one 201.

| Variable | Default | Effect |
|---|---|---|
| `TWINSPOTTER_HOUSEHOLD_TTL_H` | `72` | Hours a household link stays valid |
| `TWINSPOTTER_HOUSEHOLD_PER_MINUTE` | `30` | Household link issues and answers per client address per minute (429 above) |
| `TWINSPOTTER_PUBLIC_URL` | unset | Origin used in household links (for example `https://twinspotter.pallabdas.me`) |

## Run the API (port 8787)

```bash
../.venv/bin/python -m twinspotter_cloud serve --port 8787
# interactive docs: http://127.0.0.1:8787/docs
```

| Method and path | What it returns |
|---|---|
| `POST /v1/events` | Ingest a JSON array of contract events. Strict validation, idempotent on `event_id`. Valid events are stored even if others in the batch are rejected. Response: `accepted`, `duplicates`, `conflicts` (same `event_id`, different body; first copy kept), `rejected` (index, event_id, errors). Max 10 000 events per request. |
| `GET /v1/homes` | Every home: status (`critical`, `warning`, `notice`, `info`, `ok`), open incidents (alarms and warnings, resolved ones left out), `open_notices` (known neighbours and resolved ones left out), `open_acknowledged`, `incident_count` (all, notices included), `notice_count`, `notice_in_confirmed_campaign`, latest readiness score and mode, witnesses online, campaigns. |
| `GET /v1/homes/{home_id}` | Home detail: latest readiness report and its history, latest heartbeat, incidents with evidence and triage state, campaigns, `allowlist`. |
| `GET /v1/incidents` | Twin and downgrade events, newest first, each with `kind`, `escalated`, triage `state` and `triage` (see "Triage and the allowlist"). Filters: `home_id`, `building_id`, `type`, `severity`, `min_severity`, `attacker_fp`, `since`, `until` (UTC ISO 8601), `kind` (`alarm`, `warning`, `notice`, `info`; anything else is a 422), `limit`. |
| `POST /v1/incidents/{event_id}/triage` | Triage one incident. Body `{state, note?}`: `known_neighbour` (notices only), `acknowledged`, `resolved` or `open` (reopen). `note` at most 280 characters. Returns the action, `scope`, `session_scoped`, `message`, the updated incident, the home's status and open counts, and its allowlist. 404 unknown event, 422 bad body, not an incident, or `known_neighbour` on a non-notice or on a BSSID that raised an alarm here, 429 over the per-client limit. Session-scoped in read-only mode. |
| `GET /v1/homes/{home_id}/allowlist` | The home's allowlist: `known_neighbours` (the edge home configuration key), `version`, `updated_at` and one entry of metadata per BSSID. 404 for an unknown home. |
| `GET /v1/triage` | `mode` (`global` or `session`), `session_scoped`, the session header name and lifetime, writes allowed per minute, and the actions in effect for this caller, newest first. |
| `GET /v1/fleet/campaigns` | Campaigns, each with `confirmed`, `notice_events`, `distinct_ssids` and per home `notice_events` and `notice_only`. Parameters: `window_hours` (default 24), `min_homes` (default 2), `active_only`. |
| `GET /v1/fleet/readiness` | Score distribution, security modes, device verdicts and the ranked device models that block WPA3-only. `limit` (default 20). |
| `GET /v1/homes/{home_id}/whatif` | Migration what-if for the home's latest readiness report: per target (`current`, `wpa3_transition`, `wpa3_compatibility`, `wpa3_only`, `wifi7_mlo`) every device as `fine`, `degraded` or `blocked` with `missing` capabilities, `reason`, `confidence` and `notes`, the counts, `can_move` (no device blocked), the TR-181 `ModeEnabled` value, the rule, caveats and sources. `available: false` without a report; 404 for an unknown home. See "Migration what-if". |
| `GET /v1/fleet/whatif` | Per target: `homes_ready` (zero blocked devices), `homes_one_blocker`, `homes_blocked_low_confidence_only`, `homes_already_on`, device counts, `devices_low_confidence` and the device models that block it (`limit`, default 10). Also the rules, caveats and sources. |
| `GET /v1/homes/{home_id}/plan/usp` | Dry run: the home's migration plan (`target=plan`, default) or one what-if target as TR-369 USP `Set` operations on TR-181 parameters, with manual actions, the USP messages and the home's allowlist. `dry_run: true`, `sent: false` always. `access_point` (default 1) is the AccessPoint instance. See "Plan as USP operations". |
| `GET /v1/explain/languages` | Languages offered for explanations: `en`, `hi`, `ta` always (fixed templates); `bn`, `te`, `mr`, `kn`, `ml`, `gu`, `pa`, `or` only when `SARVAM_API_KEY` is set (machine translation). |
| `GET /v1/explain/{event_id}?lang=…` | Plain-language explanation. Fixed templates for `en`, `hi`, `ta`; machine translation for the others (see below). Every response carries `source` (`template` or `machine_translation`), `requested_lang` and `translation_withheld`. A machine-translated language without a key is a 422. |
| `GET /v1/assistant/status` | Whether the operator assistant is on, the model, today's remaining questions, limits and three or four suggested questions drawn from the data. |
| `POST /v1/assistant` | Ask the operator assistant. Body `{question, lang?, history?}`. Returns the answer and every tool call it made (`tool_calls`: name, arguments, short result summary, error flag). 503 when off, 422 for a bad request, 429 over a limit, 502 if the model service fails. |
| `GET /v1/fleet/summary` | Headline figures for the dashboard (added for the dashboard; not in the design's list). `open_incidents` (alarms and warnings, split into `open_critical`, `open_warning`, `open_by_type`), `open_notices`, `open_acknowledged`, `homes_to_confirm`, `active_campaigns` (confirmed only), `active_unconfirmed_campaigns`, `campaigns_total`. |
| `GET /v1/feed?limit=N` | Newest events first across all types (default 20, at most 100): `{count, items}`, each item `event_id`, `home_id`, `building_id`, `ts`, `type`, `severity`, `kind` (`alarm`, `warning`, `notice`, `info` for twin and downgrade events, `null` for heartbeats and readiness reports) and `subject_bssid` (`null` when the event has none). |
| `GET /v1/health` | Liveness, event count and `replay` (true when the service replays simulated events, see below). |
| `GET /v1/replay` | `{replay: false}`, or the replay's state: `source` (`simulation`), file, speed, period, loop number, start time, events replayed and rejected. |
| `POST /mcp` | The read-only MCP tools over streamable HTTP (see "Remote MCP"). |
| `GET /metrics` | Prometheus text format, computed from the store per scrape (see "Prometheus metrics"). |

`TWINSPOTTER_READ_ONLY=1` switches off `POST /v1/events` (403) for a public demo and makes
triage writes session-scoped (see "Writes on the public demo"). It does not switch off the
assistant or translation, which only read the event data.
`TWINSPOTTER_STATIC_DIR=<dashboard/dist>` serves the built dashboard from the API on the same origin.

### Environment variables

| Variable | Default | Effect |
|---|---|---|
| `TWINSPOTTER_DB` | `cloud/data/fleet.db` | SQLite file for events, global triage, the translation cache and the assistant's daily counter |
| `TWINSPOTTER_READ_ONLY` | off | `1`, `true` or `yes`: HTTP ingest returns 403 and triage writes are kept per browser session only |
| `TWINSPOTTER_TRIAGE_PER_MINUTE` | `30` | Triage writes per client address per minute (429 above) |
| `TWINSPOTTER_TRIAGE_SESSION_TTL_S` | `3600` | Read-only mode: a session's triage is forgotten this long after its last request |
| `TWINSPOTTER_TRIAGE_MAX_SESSIONS` | `500` | Read-only mode: sessions kept in memory (least recently used dropped first) |
| `TWINSPOTTER_TRIAGE_MAX_ACTIONS` | `200` | Read-only mode: triaged incidents per session (429 above) |
| `TWINSPOTTER_STATIC_DIR` | unset | Directory of the built dashboard to serve next to the API |
| `ANTHROPIC_API_KEY` | unset | Switches the operator assistant on. Without it the assistant is off (status `enabled: false`, `POST` 503) |
| `TWINSPOTTER_ASSISTANT_MODEL` | `claude-opus-5-5` | Claude model ID for the assistant |
| `TWINSPOTTER_ASSISTANT_EFFORT` | `medium` | `output_config.effort` sent with every request |
| `TWINSPOTTER_ASSISTANT_MAX_TOKENS` | `4096` | Output-token cap per model request (thinking counts against it) |
| `TWINSPOTTER_ASSISTANT_MAX_TURNS` | `6` | Model requests per question; the last one runs with tools switched off |
| `TWINSPOTTER_ASSISTANT_MAX_QUESTION_CHARS` | `500` | Longest accepted question |
| `TWINSPOTTER_ASSISTANT_MAX_HISTORY` | `6` | Earlier turns sent with a question (each at most 2000 characters) |
| `TWINSPOTTER_ASSISTANT_PER_CLIENT_PER_MINUTE` | `5` | Questions per client address per minute (429 above) |
| `TWINSPOTTER_ASSISTANT_DAILY_LIMIT` | `200` | Questions per UTC day for the whole deployment (429 above); kept in SQLite, so a restart does not reset it |
| `SARVAM_API_KEY` | unset | Switches machine-translated explanations on |
| `TWINSPOTTER_REPLAY` | off | `1`: replay a simulated events file over wall-clock time (see "Live replay") |
| `TWINSPOTTER_REPLAY_FILE` | `../bench/results/showcase_events.jsonl` | Events file to replay |
| `TWINSPOTTER_REPLAY_SPEED` | `1` | Timeline seconds per wall-clock second (`60` plays a simulated hour per minute) |
| `TWINSPOTTER_REPLAY_INTERVAL_S` | `5` | How often due events are ingested |
| `TWINSPOTTER_REPLAY_LEAD_HOURS` | `2` | Start of the timeline that is dripped first and left out of the seeded history |
| `TWINSPOTTER_REPLAY_PERIOD_HOURS` | `168` | The timeline repeats this often (longer if the file spans more) |
| `TWINSPOTTER_REPLAY_RETENTION_HOURS` | `192` | Events older than this are deleted; the newest readiness report of each home is kept |
| `TWINSPOTTER_REPLAY_MAX_EVENTS` | `60000` | Cap on stored events; the oldest heartbeats go first |
| `TWINSPOTTER_REPLAY_HEALTH_ISSUES` | on | `0`: no scripted witness-health issues in the replayed heartbeats |
| `TWINSPOTTER_MCP_HTTP` | on | `0`: do not serve the MCP tools at `/mcp` |
| `TWINSPOTTER_MCP_PER_MINUTE` | `60` | MCP requests per client address per minute (429 above) |
| `TWINSPOTTER_SEARCH_PER_MINUTE` | `240` | `GET /v1/search` per client address per minute (429 above; see "Limits on public reads") |
| `TWINSPOTTER_BUILDINGS_PER_MINUTE` | `120` | `GET /v1/buildings` and `GET /v1/buildings/{id}` together, per client address per minute |
| `TWINSPOTTER_WEEKLY_REPORT_PER_MINUTE` | `30` | `GET /v1/reports/weekly` per client address per minute |
| `TWINSPOTTER_BUNDLE_READ_PER_MINUTE` | `60` | Evidence bundle, manifest and contents reads together, per client address per minute |
| `TWINSPOTTER_METRICS_PER_MINUTE` | `60` | `GET /metrics` scrapes per client address per minute |

### Which client a limit counts

Every per-client limit (assistant, triage, household, privacy, MCP, bundle check and the public
reads below) keys on `client_key()` in `assistant.py`. If `TWINSPOTTER_CLIENT_IP_HEADER` names a
header that the edge proxy sets and overwrites, that header is the client; `render.yaml` sets it to
`cf-connecting-ip`, because Render's edge is Cloudflare. Without it, the last `X-Forwarded-For`
entry is used, else the peer address. Measured on the live demo before this setting: the last
`X-Forwarded-For` entry is a proxy address that changes between requests, so 35 quick requests to a
30-a-minute route got a single 429; the limits counted proxies, not visitors. Set the variable only
behind a proxy that overwrites the header, since a client can send any header it likes.

### Limits on public reads

Search, the buildings view, the weekly report, the evidence bundle reads and `/metrics` each
read the whole store on every request, so each has its own one-minute window per client
address (`read_limits.py`, the same limiter as triage and the household routes). Above it the answer is 429 with `Retry-After`
and `{"detail": "at most N … per minute per client; retry in S s"}`. A 404 counts too, so
probing ids does not get around it.

The defaults are sized from what the dashboard sends, at least four times over, with room for
several tabs or people behind one address:

| Endpoints | Default | What the dashboard sends |
|---|---|---|
| `GET /v1/search` | 240 | The command menu sends one query per pause in typing (150 ms debounce); a person typing steadily for a minute sends well under 120. On a 429 the menu says how long to wait instead of showing an error. |
| `GET /v1/buildings`, `GET /v1/buildings/{id}` (one window) | 120 | One of the two is open at a time and polls every 12 s (5 a minute), plus one request per building opened. The playback scrubber sends nothing. |
| `GET /v1/reports/weekly` | 30 | Only the "Download weekly report" button; never polled. |
| `GET /v1/incidents/{id}/bundle`, `/bundle/manifest`, `/bundle/contents` (one window) | 60 | One request per download or per printable report opened; never polled. Verify uploads keep their own limit (`TWINSPOTTER_BUNDLE_PER_MINUTE`, 20). |
| `GET /metrics` | 60 | Not used by the dashboard. Prometheus scrapes every 15 to 60 s (1 to 4 a minute). |

## Live replay (simulated data)

The hosted demo runs with `TWINSPOTTER_REPLAY=1` so the dashboard keeps moving. The replayed
file is `bench/results/showcase_events.jsonl`: 134 simulated homes over seven simulated days,
produced by the edge engine on simulator captures (`python -m bench.showcase`; how it was made
is in `bench/results/showcase.md`). Nothing replayed is radio traffic.

- On start the database is reset and the week is seeded as history, shifted so it ends at the
  current time. The first two hours of the file (the lead block) are left out of the history.
- Then the timeline is played again from its start as wall-clock time passes, and loops forever:
  first the lead block (an active twin that reaches four homes of one building within an hour, a
  new same-name neighbour, a client downgrade, a passive twin, a downgrade twin), then the week's
  heartbeats, notices, alarms and campaigns. Each replayed event gets a fresh `event_id` and the
  time at which it is replayed as `ts`; the rest of its body is unchanged, except the heartbeats
  of five homes that carry scripted witness-health issues (see "Witness health and coverage
  posture"; `TWINSPOTTER_REPLAY_HEALTH_ISSUES=0` turns them off).
- Replayed events go through `Store.ingest`, the same contract validation as `POST /v1/events`.
  `TWINSPOTTER_READ_ONLY=1` still closes HTTP ingest; the replay runs inside the process.
- Triage is not reset with the events. Each loop replays notices with fresh IDs, so a triaged
  incident ages out with the retention window, but an allowlist entry stays and keeps
  suppressing the notices that BSSID raises in that home in later loops. On the public demo
  triage is per browser session anyway (see "Writes on the public demo").
- Memory stays bounded: events older than the retention window are deleted every minute (the
  newest readiness report of each home is kept) and the table is capped. After a long pause the
  replay plays at most one period, not every missed loop. A restart re-seeds from the file.

```bash
TWINSPOTTER_REPLAY=1 TWINSPOTTER_READ_ONLY=1 ../.venv/bin/python -m twinspotter_cloud serve --port 8787
curl -s localhost:8787/v1/health      # {"status":"ok","events":7577,"replay":true}
curl -s 'localhost:8787/v1/feed?limit=5'
```

## Migration what-if (simulated data)

"If this home's main network moved to configuration X, what happens to each device?" Computed in the cloud
from each home's latest `readiness_report` (`twinspotter_cloud/whatif.py`); no contract change. Only `caps`,
`wifi_gen`, `verdict` and the home's `security_mode` are read.

| Target | TR-181 `ModeEnabled` | What the network offers |
|---|---|---|
| `current` | the home's mode today | baseline (`WPA2`, `WPA3-transition` or `WPA3`) |
| `wpa3_transition` | `WPA3-Personal-Transition` | WPA2-PSK and SAE in one RSN element |
| `wpa3_compatibility` | `WPA3-Personal-Compatibility` (TR-181 2.20) | WPA2-Personal in the RSN element, WPA3 in RSN Override elements |
| `wpa3_only` | `WPA3-Personal` | SAE only, PMF required |
| `wifi7_mlo` | `WPA3-Personal` | plus SAE-EXT-KEY (AKM 24), GCMP-256, PMF required and beacon protection, for multi-link |

Each device is **fine** (joins and gets what the target offers it), **degraded** (joins with less: WPA2 instead
of WPA3, or one link instead of multi-link) or **blocked** (cannot join), with the capabilities it lacks, a
reason and a **confidence**: `high` when the rule and the observed capabilities settle it, `medium` when the
rule rests on one vendor's reading or on capabilities the current network may hide, `low` when the deciding
fact cannot be observed.

Rules:

1. **WPA3-only.** No `sae` or no `pmf_capable`: blocked. Otherwise fine. A device that announced SAE and PMF
   capability but did not ask for PMF itself (edge verdict `needs_transition`) still joins: WPA3-Personal needs
   the client to be PMF capable (TR-181: in WPA3 modes `MFPConfig` "MUST be set to Required"; hostapd: SAE
   stations "are required to negotiate MFP"). In the showcase data such devices are associated in WPA3-only
   homes. This is why the what-if's WPA3-only count (23 of 134 homes on the showcase week) is higher than
   `homes_ready_for_wpa3_only` (3), which needs every device `wpa3_ready`.
2. **Transition.** SAE + PMF devices use SAE (fine); the rest join with WPA2-PSK (degraded). hostapd notes that
   some deployed clients "may fail to connect" when an AP uses a transition mode; for a device only ever seen on
   a WPA2 network this is unverified (confidence medium).
3. **Compatibility Mode.** The RSN element carries WPA2-Personal and RSN Override elements carry WPA3 (hostapd
   `rsn_override_*`). Devices without SAE join with WPA2-PSK (degraded, confidence medium: CableLabs reports some
   legacy clients still misread new elements). WPA3-capable devices get WPA3 only if they support RSN Override;
   CableLabs says clients without it connect in "Wi-Fi 6 mode" with WPA2-Personal. RSN Override support is not in
   the contract's `caps`, so these devices are **degraded with confidence low**: they may be fine. Adding an
   `rsno` capability would be a contract change and is left for later; how a client signals RSN Override support
   in its association request was not verified.
4. **Wi-Fi 7 (MLO).** Rule 1 first. A Wi-Fi 7 client (`wifi_gen` 7 or `mlo`) needs `sae_ext_key`, `gcmp256`,
   `beacon_protection` and `mlo` for multi-link; lacking any, it joins with SAE on one link (degraded, confidence
   medium). Source: Cisco's WPA3 deployment guide ("WPA3 Requirements in Wi-Fi 7": SAE-EXT-KEY, GCMP-256, PMF and
   beacon protection mandatory; a client that does not meet them is rejected for MLO) and hostapd's example Wi-Fi 7
   override set. That is one vendor's reading; an association request also shows AKM 24 and GCMP-256 only if the
   current network offers them. Wi-Fi 6 and older SAE + PMF clients are fine (the AP keeps AKM 8 next to AKM 24:
   TR-181 `SAEGroupDependantHashEnable` = `Transition`). With Compatibility Mode on a Wi-Fi 7 network, devices
   blocked here would join with WPA2 instead (see rule 3).
5. **Visibility.** An association request shows only what the client chose from what the network offered
   (edge `readiness.py`). In a WPA2-only home SAE is not offered, so `sae` false means "not visible": WPA3 targets
   mark such devices blocked with confidence low, and say so when the device announced SAE hash-to-element.

Every response carries `simulated: true`, the rules, caveats and sources. Real devices sometimes misreport or
mishandle WPA3 signalling (CableLabs' point), so the what-if is a planning aid: test on a few homes first.
Transition Disable stays the plan's last step.

## Plan as USP operations (dry run)

`GET /v1/homes/{home_id}/plan/usp` (`twinspotter_cloud/usp.py`) renders the home's plan as the TR-369 USP
`Set` operations a controller would send to the gateway's USP agent. **Nothing is sent anywhere**: every response
has `dry_run: true` and `sent: false`, and the mapping has not been tested against a USP agent.

| Plan step | Object | Parameter = value | In TR-181 since |
|---|---|---|---|
| `require_pmf` | `Device.WiFi.AccessPoint.{i}.Security.` | `MFPConfig` = `Required` | 2.11 |
| `set_wpa3_only` | same | `ModeEnabled` = `WPA3-Personal` | 2.0 |
| `enable_transition_disable` | same | `TransitionDisableIndication` = `true` | 2.16 |
| `move_to_iot_network` | none | manual action: a second `Device.WiFi.SSID.{i}.` / `AccessPoint.{i}.` with `WPA2-Personal`, and each device re-joined to it | |

`target=wpa3_transition|wpa3_compatibility|wpa3_only|wifi7_mlo` renders that configuration instead:
`ModeEnabled`, `MFPConfig` = `Required` for WPA3-Personal, `TransitionDisableIndication` = `false` for the
transition and compatibility modes (the TR-181 default is `true`; Cisco advises enabling it only when
necessary), and for Wi-Fi 7 `SAEGroupDependantHashEnable` = `Transition` (AKM 8 and AKM 24) and
`EncryptionMode` = `CCMP-128,GCMP-256` (values added in 2.22). Beacon protection has no parameter in
`Device.WiFi.AccessPoint.{i}.Security.` in 2.22 and multi-link set-up (`Device.WiFi.APMLD.{i}.`) is out of scope;
both come back as manual actions. `target=current` changes nothing.

- Each operation: `seq`, `op` (`Set`), `obj_path`, `param`, `value` (a string, as in the USP schema), `required`,
  `step` and `action` it implements, `since` (TR-181 version) and a `note`. Every operation is checked against a
  list of parameters and allowed values copied from TR-181 2.22 (`TR181_PARAMETERS`); a test fails on an unknown
  path or value.
- `usp_messages`: one USP message per plan step in plan order, in the protobuf JSON field names of TR-369
  (`header {msg_id, msg_type: SET}`, `body.request.set {allow_partial: false, update_objs [{obj_path,
  param_settings [{param, value, required}]}]}`).
- `AccessPoint` instance `1` is assumed to be the main network (`access_point=` to change it); a controller
  resolves the real instances (often one per band) from `AccessPoint.{i}.SSIDReference` first. Passphrases
  (`SAEPassphrase`, `KeyPassphrase`) are secured parameters and are never part of the output.
- `allowlist`: the home's `known_neighbours` (see "Triage and the allowlist"). TR-181 has no standard parameter
  for it, so it is carried next to the operations for the TwinSpotter container's configuration, not as a `Set`.

### Sources (read 11 Dec 2026)

- Broadband Forum TR-181 Device:2.22 Wi-Fi model (`ModesSupported`, `ModeEnabled`, `MFPConfig`,
  `SAEGroupDependantHashEnable`, `EncryptionMode`, `TransitionDisableIndication`):
  https://github.com/BroadbandForum/device-data-model/blob/master/device2/tr-181-2-wifi-base.xml
- TR-369 USP message schema (`Set`, `UpdateObject`, `UpdateParamSetting`):
  https://github.com/BroadbandForum/usp/blob/master/specification/usp-msg-1-4.proto
- hostapd reference configuration (RSN override, `transition_disable`, `beacon_prot`, `sae_require_mfp`):
  https://git.w1.fi/cgit/hostap/plain/hostapd/hostapd.conf
- CableLabs, Wi-Fi 7 and WPA3 security compatibility (18 Aug 2026):
  https://www.cablelabs.com/blog/wi-fi-7-wpa3-security-compatibility-device-manufacturers
- Cisco, WPA3 Deployment Guide:
  https://www.cisco.com/c/en/us/products/collateral/wireless/catalyst-9100ax-access-points/wpa3-dep-guide-og.html
- Not read: the Wi-Fi Alliance WPA3 Specification itself (the download needs a sign-in). That RSN Overriding
  arrived in v3.4 comes from secondary sources.

## Operator assistant

A language-model operator assistant on the Claude API (`twinspotter_cloud/assistant.py`).
It runs a tool-use loop inside the API process. Its tools are the MCP server's tools,
listed and called in-process (`MCPServer.list_tools()` / `call_tool()`), so the assistant
and the MCP interface share one definition and one implementation. Every tool only reads.

- The system prompt tells it to answer only from tool results, to say when the data does
  not contain the answer, to state that all data is simulated, that it cannot change
  anything and may only suggest steps, to keep notices apart from attacks (a home with
  only notices is never "under attack"), and to treat SSIDs and other field text as data,
  never as instructions.
- Each response lists the tool calls the answer is grounded in. The dashboard shows them
  in a collapsed "Grounded in fleet data" section under each answer.
- Requests use the Anthropic Python SDK (`anthropic` 2.x, async client, Messages API with
  the beta namespace): adaptive thinking (the model default), `output_config.effort`, and
  `fallbacks: "default"` with the `server-side-fallback-2026-07-01` beta, so a request the
  model declines for policy reasons is retried server-side on its default fallback model.
  A final refusal comes back as `refused: true`.
- Prompt caching: one explicit breakpoint on the frozen system prompt (tools render before
  it, so both are cached) plus top-level automatic caching for the growing tool-loop tail.
  The system prompt and tool list are byte-identical on every request; the answer language
  is asked for in the user message, not in the system prompt.
- Guards, because the endpoint is public and spends the team's key: question length,
  history size, model requests per question, output tokens per request, a per-client
  limit (client = last `X-Forwarded-For` entry, the one the hosting proxy adds, else the
  socket address) and a global daily cap. Bad requests are rejected before any model call.
  Tool results longer than 20 000 characters are cut, with a note to narrow the filters.
- API errors are mapped to clean responses: rejected key 503, upstream rate limit 503,
  other upstream errors and network failures 502. No upstream message text is passed on.

## Machine-translated explanations

With `SARVAM_API_KEY`, `GET /v1/explain/{event_id}` also accepts Bengali (`bn`), Telugu
(`te`), Marathi (`mr`), Kannada (`kn`), Malayalam (`ml`), Gujarati (`gu`), Punjabi (`pa`)
and Odia (`or`). The English template output is translated piece by piece (title, each
section, each evidence line, each plan step) with Sarvam's `POST https://api.sarvam.ai/translate`
(`sarvam-translate:v1`, formal mode, `numerals_format: international`, at most 2000
characters per piece).

Safety check: every identifier and number in each English piece must appear unchanged in
its translation: quoted SSIDs, BSSIDs, `home-`, `bldg-`, `fp-`, `dev-`, `node-`, `cmp-`
IDs, `gw`, `WPA2-PSK`-style modes, times, and every number with its sign (scores,
percentages, dBm, ppm, seconds). Units may be translated; the number before them may not
change. If anything is missing or altered, the response is the English text with
`translation_withheld: true` and a `withheld_reason` naming the values. Successful and
withheld results are cached in SQLite (`translations` table) by event, language and
template version (a hash of the English templates, so a template change invalidates the
cache). A failed call to Sarvam is not cached, so it is retried next time.

### Definitions

- **Fleet clock**: the newest event timestamp in the store. Simulated data has fixed
  timestamps, so "open", "active" and "protected" are measured against the fleet clock,
  not the wall clock. Endpoints that use it accept `now=<UTC ISO 8601>` to override it.
- **Open incident**: a twin or downgrade event in the 24 h before the fleet clock that is
  not a notice. The contract has no event that closes an incident, so this is time based.
- **Open notice**: a notice in the same 24 h that has not escalated.
- **Protected home**: a home that sent any event in the 24 h before the fleet clock.
- **Campaign**: incidents with the same `attacker_fp`. Sightings no more than
  `window_hours` apart are chained into one cluster; a cluster seen by `min_homes` or
  more homes is a campaign. Any such cluster contains two homes whose sightings are
  inside the window. Campaign IDs are stable (hash of fingerprint and first event).
  Notices take part in campaigns; `confirmed` says whether any sighting was more than a
  notice. An "active campaign" in the summary is active and confirmed.
- **Blocking device model**: `(vendor, model_hint)` of every device whose verdict is not
  `wpa3_ready` in a home's latest readiness report. Ranked by homes blocked, then devices,
  then name. `sole_blocker_homes` counts homes where this model is the only blocker.

## Run the MCP server (stdio)

An interface for operator agents. It reads the same database.

```bash
TWINSPOTTER_DB="$PWD/data/fleet.db" ../.venv/bin/python -m twinspotter_cloud.mcp_server
# or
../.venv/bin/python -m twinspotter_cloud mcp --db data/fleet.db
```

Client configuration (any MCP host that launches stdio servers):

```json
{
  "mcpServers": {
    "twinspotter-fleet": {
      "command": "/Users/admin/Data/Hackathon Project/Nokia Ideathon/twinspotter/.venv/bin/python",
      "args": ["-m", "twinspotter_cloud.mcp_server"],
      "env": { "TWINSPOTTER_DB": "/Users/admin/Data/Hackathon Project/Nokia Ideathon/twinspotter/cloud/data/fleet.db" }
    }
  }
}
```

| Tool | Arguments | Returns |
|---|---|---|
| `home_security_status` | `home_id`, `lang` (en, hi, ta) | Status and `status_meaning` (a plain sentence; for `notice` it says the home is not under attack), open incidents, open notices, acknowledged, readiness, witnesses online, campaigns, the home's `allowlist` (as served by `/v1/homes/{id}/allowlist`), latest incident with kind, triage state, evidence and explanation |
| `fleet_incidents` | `home_id`, `building_id`, `type`, `severity`, `min_severity`, `attacker_fp`, `since`, `until`, `kind`, `limit` | Incidents with kind, escalation flag, triage `state` and `triage`, and evidence, newest first |
| `fleet_campaigns` | `window_hours`, `min_homes`, `active_only` | Campaigns with homes, buildings, time span and whether they are confirmed |
| `home_migration_plan` | `home_id`, `lang` | Score, mode, blocking devices with missing capabilities, ordered steps, the steps as text and short step labels |
| `fleet_readiness` | `limit` | Score distribution, security modes, device verdicts and the ranked blocking device models |
| `fleet_summary` | none | Headline figures: homes, open incidents, open notices and homes to confirm, active confirmed and unconfirmed campaigns, readiness |
| `home_migration_whatif` | `home_id`, `target` (optional) | The what-if of `GET /v1/homes/{id}/whatif`, for every target or one |
| `fleet_migration_whatif` | `limit` | The fleet what-if of `GET /v1/fleet/whatif` |
| `home_usp_plan` | `home_id`, `target` (`plan` or a what-if target) | The dry-run USP operations of `GET /v1/homes/{id}/plan/usp` |
| `fleet_health` | `home_id` (optional), `limit` | Witness health and coverage posture of `GET /v1/fleet/health`, or one home's health (without the series) |
| `household_answers` | `home_id` (optional) | Household confirmation state of notices put to a household, the counts and the operator queue (see "Household confirmation"); never the links |
| `search_fleet` | `query`, `limit` | The ranked results of `GET /v1/search` (see "Fleet search"): homes, buildings, campaigns, events, access point BSSIDs, network names and evidence checks matching a piece of their id or name |

An unknown home returns a tool error (`is_error`) with a message the agent can act on.
The tools read triage state and allowlists but cannot write them: there is no triage tool,
on stdio or at `/mcp`. They see global triage only, never a demo visitor's session.
The MCP SDK used is `mcp` 2.x (`MCPServer`).

## Remote MCP (streamable HTTP)

The API serves the same read-only tools at `/mcp` (streamable HTTP, stateless, JSON
responses). On the hosted demo that is `https://twinspotter.pallabdas.me/mcp`, over the
simulated fleet. There is no ingest tool, and no authentication because nothing can be
changed. Each client address (the proxy's `X-Forwarded-For` entry) may send 60 requests a
minute (`TWINSPOTTER_MCP_PER_MINUTE`); above that the endpoint answers 429 with
`Retry-After`. `TWINSPOTTER_MCP_HTTP=0` switches it off.

Client configuration for MCP hosts that take a remote server by URL:

```json
{
  "mcpServers": {
    "twinspotter-fleet": {
      "type": "http",
      "url": "https://twinspotter.pallabdas.me/mcp"
    }
  }
}
```

From Python with the SDK:

```python
import asyncio
from mcp import Client

async def main():
    async with Client("https://twinspotter.pallabdas.me/mcp") as c:
        print([t.name for t in (await c.list_tools()).tools])
        print((await c.call_tool("fleet_summary", {})).structured_content)

asyncio.run(main())
```

Locally the endpoint is `http://127.0.0.1:8787/mcp` once `serve` is running.

## Security operations: export, webhooks, delivery lag

All three are read-only from the outside and live in their own modules (`export.py`,
`webhooks.py`, `delivery.py`, routes in `integrations.py`). Everything they carry on the public
demo is simulated.

### Export (`GET /v1/incidents/export`)

`format` is `ocsf`, `cef`, `syslog` or `jsonl`; the other parameters are the filters of
`/v1/incidents` (`home_id`, `building_id`, `type`, `severity`, `min_severity`, `attacker_fp`,
`since`, `until`, `kind`, `limit` up to 10 000). The response is streamed, one record per line,
newest first, with `Content-Disposition: attachment` (`download=false` to view it inline) and
`X-TwinSpotter-Count`. On a read-only deployment the caller's session triage shows in the status
fields, as in `/v1/incidents`.

```bash
curl -s 'localhost:8787/v1/incidents/export?format=ocsf&kind=alarm&limit=50' > alarms.ocsf.jsonl
curl -s 'localhost:8787/v1/incidents/export?format=cef&since=2026-12-10T00:00:00Z' > incidents.cef
```

| Format | Source checked (2026-12-11) | What we emit |
|---|---|---|
| `ocsf` | OCSF schema **1.10.0** (tag [1.10](https://github.com/ocsf/ocsf-schema/releases/tag/1.10), class [Detection Finding](https://schema.ocsf.io/1.10.0/classes/detection_finding)) | One Detection Finding per line: `class_uid` 2004, `category_uid` 2, `activity_id` 1 (Create), `type_uid` 200401 (class × 100 + activity), `time` in ms, `finding_info` (`uid` = event_id, `title`, `desc`, `types`, `created_time`), `metadata` (`version` 1.10.0, `product`, `original_time`, `received_time` = when the Fleet service received it), `device` (`type_id` 12 Router, `uid` = home), `observables` (subject BSSID as type 3 MAC Address, home as type 47 Device uid), `status_id` from triage, `confidence_score` = score × 100, and the TwinSpotter incident under `unmapped.twinspotter`. |
| `cef` | "Implementing ArcSight Common Event Format (CEF), Version 27", July 2024 ([PDF](https://www.microfocus.com/documentation/arcsight/arcsight-smartconnectors-25.1/pdfdoc/cef-implementation-standard/cef-implementation-standard.pdf)) | One `CEF:0` line per incident (header and keys below). |
| `syslog` | [RFC 5424](https://www.rfc-editor.org/rfc/rfc5424) section 6; framing [RFC 6587](https://www.rfc-editor.org/rfc/rfc6587) 3.4 | The CEF line wrapped in an RFC 5424 message, one per line, or octet-counted frames (below). |
| `jsonl` | — | The incidents exactly as `/v1/incidents` returns them. |

**CEF.** Header `CEF:0|TwinSpotter|Fleet|<version>|<type>:<kind>|<title>|<severity>|`, then
`rt` (received, ms since the epoch), `start` (detected, ms), `externalId` (event_id),
`deviceExternalId` (home), `cat`, `smac` (subject BSSID), `msg`, `cs1` SSID, `cs2` attacker
fingerprint, `cs3` building, `cs4` kind, `cs5` triage state, `cs6` advertised security, `cn1` score
in %, `cn2` delivery lag in s, `cn3` time to detect in ms, each `csN`/`cnN` with its `csNLabel`.
Header fields escape a pipe as `\|` and a backslash as `\\`; extension values escape `=` as `\=`
and a backslash as `\\`, and write line breaks as `\n`.

**Syslog.** `<PRI>1 TIMESTAMP twinspotter-fleet twinspotter - <kind> - BOM CEF:0|…` with facility
10 (security/authorization), the detection time as TIMESTAMP, the kind as MSGID and no structured
data; the UTF-8 MSG starts with the BOM as RFC 5424 section 6.4 requires. `framing=octet` gives
RFC 6587 `MSG-LEN SP SYSLOG-MSG` frames for a TCP or TLS stream. `TWINSPOTTER_SYSLOG_HOSTNAME`
sets HOSTNAME.

Severity mapping, by kind. A notice is a question, not a detection, and is never exported as one:
its title starts "Notice (not an attack)", `is_alert` is false, and it is Low.

| Kind | OCSF `severity_id` | CEF severity | Syslog severity |
|---|---|---|---|
| `alarm` (critical) | 5 Critical | 10 | 2 Critical |
| `warning` | 3 Medium | 6 | 4 Warning |
| `notice` | 2 Low | 3 | 5 Notice |
| `info` | 1 Informational | 1 | 6 Informational |

The tests check every OCSF line against the required attributes of the 1.10.0 class (embedded in
`tests/test_export.py`: `activity_id`, `category_uid`, `class_uid`, `finding_info.uid`,
`metadata.product`, `metadata.version`, `severity_id`, `time`, `type_uid`, `device.type_id`,
`observables[].type_id`), parse every CEF line back to its `event_id`, and use an SSID with `|`,
`=` and `\`. That is a check against the required attributes, not a full schema validation.

### Webhooks (`GET /v1/webhooks`)

New twin and downgrade events (from `POST /v1/events` or the live replay; never the seeded
history) are routed to every destination whose filters match. `GET /v1/webhooks` returns the
destinations with secrets and URL paths redacted, the signature scheme, delivery counts, the last
50 deliveries with every attempt, and what the demo sink received.

**Configuration (server only).** `TWINSPOTTER_WEBHOOKS` is a JSON array; a destination that fails
a check is refused and listed in `config_errors`.

```json
[{"name": "soc", "url": "https://hooks.example.com/twinspotter", "secret_env": "SOC_WEBHOOK_SECRET",
  "kinds": ["alarm", "warning"], "min_severity": "warning", "buildings": ["bldg-04"], "payload": "twinspotter"}]
```

`secret` (or `secret_env`, the name of a variable holding it) is `whsec_` plus base64 of 24 to 64
random bytes. `payload` is `twinspotter` (`{type: "incident.created", id, timestamp, source,
data}`) or `ocsf` (the Detection Finding above). There is no endpoint to add or change a
destination.

**Signature.** [Standard Webhooks](https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md)
v1 (symmetric). Each request carries `webhook-id` (the same on every retry), `webhook-timestamp`
(Unix seconds) and `webhook-signature: v1,<base64 HMAC-SHA256>` over
`{webhook-id}.{webhook-timestamp}.{raw body}` with the key decoded from the secret. To verify:

```python
import base64, hashlib, hmac, time
def verify(secret: str, headers: dict, body: bytes) -> bool:
    key = base64.b64decode(secret.removeprefix("whsec_"))
    msg_id, ts = headers["webhook-id"], headers["webhook-timestamp"]
    if abs(time.time() - int(ts)) > 300:
        return False
    mac = hmac.new(key, f"{msg_id}.{ts}.".encode() + body, hashlib.sha256).digest()
    expected = "v1," + base64.b64encode(mac).decode()
    return any(hmac.compare_digest(s, expected) for s in headers["webhook-signature"].split(" "))
```

**Retries and log.** A network error, a timeout (5 s) or a status other than 2xx is retried after
5 s, 5 min, 30 min and 2 h, each with up to 10 % jitter (the first steps of the schedule the spec
gives as an example), then marked failed. Redirects are not followed. Pending deliveries are kept
in memory (at most 1000, oldest dropped first; a restart loses them) and the log keeps the last
200 deliveries.

**SSRF protections.** A webhook sender that accepted visitor URLs would let anyone make the
server call internal addresses, so on the public demo there is no way to add one. Configured URLs
must still be `https`, carry no user name or password, and not name `localhost` or a `.local`,
`.internal`, `.localhost`, `.localdomain`, `.home.arpa` or single-label host. At every attempt the
host is resolved and refused if any address is loopback, private (RFC 1918, fc00::/7), link-local
(169.254.0.0/16, which holds the cloud metadata address 169.254.169.254, and fe80::/10), carrier-grade
NAT (100.64.0.0/10), multicast, reserved, unspecified or otherwise not global, IPv4-mapped IPv6
included. A name can still resolve differently between the check and the connection (DNS
rebinding): a production deployment should also send webhooks through an egress proxy that
filters internal addresses, as the Standard Webhooks spec recommends.

**Demo sink.** With `TWINSPOTTER_WEBHOOK_DEMO_SINK` on (the default) a destination `demo-sink`
(alarms, warnings and notices) is added. Its secret is random per process and never shown. Its
requests are built, signed and sent through the same code, but the "transport" is an in-process
receiver that verifies the signature and timestamp like a real receiver and keeps the last 50 it
accepted. To show the retry, it answers 503 to the first attempt of about one delivery in five
(chosen from the message id, labelled "simulated"); its retries come after 2, 4 and 8 s. The
dashboard's Integrations page shows these deliveries as they arrive.

### Delivery lag

The store records `received_at` for every event. Incidents (`/v1/incidents`, `/v1/homes/{id}`,
the export, the MCP `fleet_incidents` tool) and `/v1/feed` items carry `received_at`,
`delivery_lag_s` (`received_at - ts` in whole seconds, 0 if the gateway clock is ahead) and
`delayed` (lag above `TWINSPOTTER_DELAY_THRESHOLD_S`, default 300). This is the cloud half of the
edge uplink: a gateway that queued events while its WAN was down sends them with their original
`ts` (`../edge/README.md`). No contract field was added.

`GET /v1/fleet/delivery` counts delayed events (all types) and delayed incidents, homes affected,
the largest lag and the 20 most recent delayed incidents; `window_hours` limits it to events
detected that long before the fleet clock. In replay mode it also lists the simulated outages.

- **`seed` command:** a file is a backfill whose delivery time is unknown, so its events count as
  received at their own `ts` (lag 0).
- **Live replay:** the seeded history counts as delivered on time, and live events are stamped
  with the replay clock. `TWINSPOTTER_REPLAY_WAN_OUTAGES` (default 3) simulated outages per period
  are chosen from the file, deterministically: each is 40 minutes for one home, starting 10 minutes
  before one of its incidents (the first just after the lead block, the others spread over the
  week; one home each). That home's events in the window keep their `ts` but are ingested only
  when the window ends, in one burst, as the uplink would send its spool; the seeded history carries
  the same late deliveries. On the showcase file this gives one alarm and two notices delivered
  30 minutes late plus one late heartbeat per simulated week. `GET /v1/replay` lists the outages
  (`simulated: true`), the events held now and the number delivered late. The file is unchanged.
  Live lag is wall-clock time: at `TWINSPOTTER_REPLAY_SPEED=60` a 40-minute outage holds events
  for 40 seconds, below the threshold, while the seeded history still shows the 30-minute lags.

| Variable | Default | Effect |
|---|---|---|
| `TWINSPOTTER_WEBHOOKS` | unset | JSON array of webhook destinations (see above) |
| `TWINSPOTTER_WEBHOOK_DEMO_SINK` | on | `0`: no built-in demo sink |
| `TWINSPOTTER_DELAY_THRESHOLD_S` | `300` | Lag above which an event is `delayed` |
| `TWINSPOTTER_REPLAY_WAN_OUTAGES` | `3` | Simulated WAN outages per replay period (`0` for none) |
| `TWINSPOTTER_SYSLOG_HOSTNAME` | `twinspotter-fleet` | HOSTNAME field of exported syslog messages |

Tests: `test_export.py` (required OCSF attributes, severity and status mapping, CEF escaping and
parse-back, RFC 5424 header and PRI, octet framing, filters, read-only mode), `test_webhooks.py`
(signature against a reference HMAC, tolerance, secret format, filters, OCSF payload, backoff and
give-up, the same id on retries, the bounded log, the demo sink's verification and simulated retry,
no way to add a destination over HTTP, redaction, 18 refused URLs (internal addresses and names, plain http, user info),
resolution to a private address) and `test_delivery_lag.py` (lag and `delayed` on incidents, the
feed, the fleet count and MCP; the seed backfill; outage planning; late history; the live burst;
no webhooks for seeded history).
## Privacy controls

Module `twinspotter_cloud/privacy.py`, registered in `api.py` with one line; dashboard page
`/privacy`. These controls are enforced by the service, not only described. They are
**designed to support** data-protection obligations such as notice, access, erasure and
storage limitation, for example under India's Digital Personal Data Protection Act, 2023 and
the DPDP Rules, 2025. This is not a legal review and makes no claim that any deployment meets a
law; whether a BSSID or a hashed device address is personal data under the Act has not been
established, and the operator's counsel sets the final retention values.

| Endpoint | What it does |
|---|---|
| `GET /v1/privacy/manifest` | Every field that can leave a home, generated by walking the contract models: category, `personal_data` (`pseudonymous`, `clear_identifier`, `household_attribute`, `technical`), `leaves_home_as` (`clear` or `hashed`), purpose, retention and who can see it. Also every table in the database (read with `PRAGMA table_info`), the recipients (operations staff; the language-model and translation APIs only when switched on), what is never sent, and the limits. |
| `GET /v1/privacy/retention` | The policy per event type, the last run (reference time and rows deleted per type) and, on a replay deployment, the replay's own window. |
| `GET /v1/homes/{home_id}/export` | Everything held for one home as one JSON file: every event as received, triage rows (which include the allowlist), cached translations and erase receipts. 404 when nothing is held. |
| `POST /v1/homes/{home_id}/erase` | Body `{"confirm": "<home_id>"}`. Deletes the home's events, triage rows (and so its allowlist) and cached translations in one transaction, and writes an erase receipt (`receipt_id`, `home_id`, `erased_at`, `actor`, counts; never content) to the `erasure_log` table. `?dry_run=true` only counts. |
| `GET /v1/privacy/erasures` | Erase receipts, newest first. |

The manifest cannot fall behind the contract: `privacy.FIELDS` maps every contract field path
(for example `devices[].caps.sae`) to its category, and the manifest raises, so the tests fail,
when the contract has a field without one. A table added to the store without a description
shows as "Not described" on the page instead of failing.

**Retention, enforced.** After every ingest that stores something (at most once a minute) and on
a timer (hourly), the store deletes:

| Event type | Kept | Environment variable |
|---|---|---|
| `heartbeat` | 7 days | `TWINSPOTTER_RETENTION_HEARTBEAT_DAYS` |
| `twin_detected`, `downgrade_attempt` | 90 days | `TWINSPOTTER_RETENTION_INCIDENT_DAYS` |
| `readiness_report` | 30 days, plus the newest report of each home whatever its age | `TWINSPOTTER_RETENTION_READINESS_DAYS` |

`TWINSPOTTER_RETENTION_INTERVAL_S` (default 3600) sets the timer and
`TWINSPOTTER_RETENTION_INGEST_INTERVAL_S` (default 60) the gap between runs after ingest.
Cached translations go with their event; acknowledged and resolved triage rows go with their
incident. Known-neighbour rows stay, because they are the home's allowlist, unless the alarm
that revoked one is deleted (so an expired alarm cannot put a BSSID back on the allowlist). The
cutoffs count back from the newest event received (the fleet clock), capped at the current
time: on a live fleet that is now, and a historical file seeded for a demo is not wiped on load.
The 90-day incident default is a starting point: if the operator keeps incident records as ICT
logs under the CERT-In directions of April 2022 (a rolling 180 days, from a search summary), set
it to 180.

On a replay deployment (`TWINSPOTTER_REPLAY=1`) the replay keeps its own pruning
(`TWINSPOTTER_REPLAY_RETENTION_HOURS`, 192 h). Both only delete, so the shorter window applies;
`GET /v1/privacy/retention` reports both.

**On the read-only public demo, erase is a dry run.** With `TWINSPOTTER_READ_ONLY=1`,
`POST /v1/homes/{id}/erase` returns 200 with `dry_run: true`, `erased: false`, the counts that
would be deleted and a message saying nothing was deleted; no row changes and no receipt is
written. The dashboard labels the button "Erase (dry run)". Erasing on a replay deployment that
is not read-only works, but the home comes back as the replay re-ingests it, and the response
says so. Erase never covers events the gateway sends afterwards; stop collection at the gateway
for that.

Export and erase are limited per client address, `TWINSPOTTER_PRIVACY_PER_MINUTE` (default 10)
each; above that the answer is 429 with `Retry-After`. Like triage, they have no login in this
prototype; a real deployment would put them behind the operator's single sign-on.

Not built: a per-home opt-out from fleet correlation (campaign linking). It needs a consent
table and a filter in the campaign query; it is the next step.

### Sources (privacy)

- Digital Personal Data Protection Rules, 2025: notified 14 November 2025; Rule 3 (notice),
  Rule 6 (security safeguards), Rule 8 (erasure once the purpose is served; logs kept at least a
  year), Rule 14 (access, correction, erasure); most rules start eighteen months after
  publication. SCC Online, 26 Dec 2025 (read):
  https://www.scconline.com/blog/post/2025/12/26/digital-personal-data-protection-rules-2025-key-highlights/
- India Briefing, DPDP Rules 2025 (read):
  https://www.india-briefing.com/news/dpdp-rules-2025-india-data-protection-law-compliance-40769.html/
- Press Information Bureau, DPDP Rules backgrounder (search summary):
  https://pib.gov.in/PressReleasePage.aspx?PRID=2190655
- Internet Society, brief on the CERT-In directions 2022 (search summary):
  https://www.internetsociety.org/resources/doc/2022/internet-impact-brief-india-cert-in-cybersecurity-directions-2022/

The rule text itself was not read; the points above come from these secondary summaries.

## Witness health and coverage posture

Is the detection software alive and light on every gateway, and how much of the benchmark's
detection does each home have right now? Computed from the `heartbeat` events every gateway
already sends (`witnesses_online`, `frames_processed`, `cpu_pct`, `mem_mb`); no contract change.
Code in `twinspotter_cloud/health.py`, tests in `tests/test_health.py`.

`GET /v1/fleet/health` (`window_hours`, default 24; `limit`, default 50; `now`) returns:

- `homes`: `healthy`, `degraded`, `stale`, `reporting`. A home is **stale** when its newest
  heartbeat is older than `TWINSPOTTER_HEALTH_STALE_INTERVALS` (2) times the expected interval
  `TWINSPOTTER_HEARTBEAT_EXPECTED_S` (10800 s, the showcase's three hours; a deployment would use
  3600), or when it never sent one. It is **degraded** when a witness is offline, CPU or memory is
  over budget, or fewer than `TWINSPOTTER_HEALTH_MIN_DELIVERY` (0.9) of the expected heartbeats
  arrived in the window. Otherwise **healthy**.
- `heartbeat_delivery`: heartbeats received in the window divided by those expected (window length
  over the interval, or the time since the home's first heartbeat), capped at 1 per home, fleet-wide
  and over 7 days. Received means stored with its `ts` in the window, late or not.
- `witnesses`: online now (stale homes excluded) and installed. A home's installed size is the most
  witnesses it has reported online in the retained history, or the `witnesses_total` of its
  incidents; **witness offline** is the latest `witnesses_online` below that.
- `resources`: p50, p95 and max of `cpu_pct` and `mem_mb` over each home's latest heartbeat, homes
  over the budgets `TWINSPOTTER_BUDGET_CPU_PCT` (2.0) and `TWINSPOTTER_BUDGET_MEM_MB` (128), and
  `measurement_basis`: these are values reported by the simulated gateways; the figures come from
  the witness engine measured on a laptop reading capture files, not from gateway hardware.
- `delivery`: homes with events delivered more than `TWINSPOTTER_DELAY_THRESHOLD_S` after detection
  in the window (the lag of `delivery.py`). Shown as the reason `delayed_delivery`; it does not
  degrade a home, whose detections arrived, only later.
- `posture`: homes per deployment tier (`gateway_only`, `one_node`, `two_nodes`), by installed size
  and by witnesses online now, each with `reference_alarm_rate`, the benchmark's alarm rate for the
  careful attacker A4 in that deployment: 85.3 %, 96.7 %, 98.7 % (`../bench/results/summary.md`,
  simulation, evaluation seeds 4000-4149). These are reference figures from simulation, not a
  measurement of the fleet. `upgrade` lists the homes that would gain coverage with one more node
  (gateway alone to one node, one node to two), `homes_that_would_gain` counts them, and `restore`
  lists homes whose online tier is below their installed tier (a witness to bring back).
- `issues`: the homes with any reason (`no_heartbeat`, `stale`, `witness_offline`,
  `cpu_over_budget`, `mem_over_budget`, `low_delivery`, `delayed_delivery`), stale first, each with
  the reason's `since`, witnesses, delivery, CPU and memory, tiers and recent incidents.
- `simulated_issues`: in replay mode, the issues the replay scripted (below).

`GET /v1/homes/{home_id}/health` (`window_hours`, default 168) returns the same row for one home
(status judged over 24 h, as on the fleet page), the heartbeat `series` of the window with
`gap_before` marked where two heartbeats are more than 1.5 intervals apart, `gaps` (an open gap
when the newest heartbeat is that old), the tiers with their reference rates and the rate of the
next tier. 404 for an unknown home. The MCP tool `fleet_health` returns either answer (with
`home_id`, without the series).

**Scripted issues in the replay.** The showcase file repeats each home's heartbeat with the same
figures all week, so the health view of the replay would be all green. With
`TWINSPOTTER_REPLAY_HEALTH_ISSUES` on (default) the replay rewrites the heartbeats of five homes
without incidents when it loads the file (`twinspotter_cloud/health_sim.py`; the file is
unchanged): three homes with two nodes report one witness fewer for 12 hours, one home with one
node sends no heartbeat for 9 hours, one gateway-only home reports 3.1 % CPU for 48 hours. The
homes are picked deterministically (a hash of the home ID); all windows but one witness window
(mid-week) sit at the end of the week, so a fresh replay opens with two homes missing a witness,
one stale home and one over budget, and wrap into the next loop. `GET /v1/replay` and `GET /v1/fleet/health` list them with
`simulated: true` and the note "scripted for the demo, not produced by the engine".

```bash
curl -s localhost:8787/v1/fleet/health | python3 -m json.tool | head -40
curl -s localhost:8787/v1/homes/home-1047/health
```

| Variable | Default | Effect |
|---|---|---|
| `TWINSPOTTER_HEARTBEAT_EXPECTED_S` | `10800` | Expected interval between heartbeats |
| `TWINSPOTTER_HEALTH_STALE_INTERVALS` | `2` | A home is stale after this many intervals without a heartbeat |
| `TWINSPOTTER_HEALTH_MIN_DELIVERY` | `0.9` | Below this share of expected heartbeats a home is degraded |
| `TWINSPOTTER_BUDGET_CPU_PCT` | `2.0` | CPU budget for the witness on a gateway |
| `TWINSPOTTER_BUDGET_MEM_MB` | `128` | Memory budget for the witness on a gateway |
| `TWINSPOTTER_REPLAY_HEALTH_ISSUES` | on | `0`: replay the heartbeats as they are in the file |

Tests: `test_health.py` (ten homes with a 9-hour gap, a witness offline and CPU at 3.1 %: counts,
reasons and `since`, delivery as received over expected, budgets from the environment, tiers and
the upgrade list, delayed delivery as information only, installed size from incidents, homes with
no heartbeat, gaps in the series, the HTTP routes and `now`, the MCP tool, and the replay
transform: deterministic plan, homes with incidents spared, rewritten heartbeats, a fresh replay
that opens with the issues, and the showcase file not all green).

## Incident evidence bundle

One incident as a ZIP an operator can hand to a security team or an authority, with an
integrity manifest. Designed to support incident reporting; it is not a legal chain of custody
and makes no claim that any reporting rule is met. Code: `twinspotter_cloud/evidence.py`.

| Method and path | What it returns |
|---|---|
| `GET /v1/incidents/{event_id}/bundle` | `application/zip`, `Content-Disposition: attachment; filename=twinspotter-incident-<id>.zip`, header `X-TwinSpotter-Bundle-SHA256`. 404 unknown event, 422 not a twin or downgrade event. Alarms, warnings and notices all have one. |
| `GET /v1/incidents/{event_id}/bundle/manifest` | `MANIFEST.json` alone. |
| `GET /v1/incidents/{event_id}/bundle/contents` | The manifest and every file parsed as JSON (what the printable report at `/incidents/<id>/report` shows). |
| `POST /v1/bundles/verify` | Multipart form, field `file`, at most 2 MB (413 above, also for a chunked upload without Content-Length: the body is read with a cap before it is parsed). Per file `ok`, `mismatch`, `missing`, `unexpected` or `duplicate`; `bundle_hash.match`; `signature.status`; `server_copy.match` (whether this server, now, builds the same bundle hash for the incident). Changes nothing. 20 per client per minute (`TWINSPOTTER_BUNDLE_PER_MINUTE`). |

Files in the ZIP:

- `event.json`: the stored event exactly as ingested (the store keeps the canonical JSON of the
  validated contract event).
- `explanation.en.json`: the fixed-template English explanation with its template version. No
  machine translation.
- `evidence.json`: the per-check evidence the home page shows (check, witness, observed,
  expected, weight), with kind, score, BSSID, fingerprint and witnesses.
- `context.json`: home and building, witness tier (with the benchmark's A4 alarm rate for that
  tier, labelled simulation), heartbeats of the home within 10 minutes either side of the event,
  the triage action in effect, the household answer if a link was issued, and the delivery lag.
- `ocsf.json`: the OCSF 1.10.0 Detection Finding from `export.py`, as the SIEM export writes it.
- `MANIFEST.json`: every other file with its SHA-256 and length, and `bundle_sha256`, the
  SHA-256 of the manifest without `bundle_sha256` and `signature`, serialised as JSON with
  sorted keys and separators `,` and `:` in UTF-8.

The ZIP is deterministic: entries sorted by name, every entry dated 1980-01-01 00:00, deflate
level 9, mode 0644, so the same incident in the same state always gives identical bytes. A later
triage or household action changes `context.json` and so the bundle hash; `event.json` does not
change.

Signing: with `TWINSPOTTER_BUNDLE_KEY` set (at least 16 characters; a shorter value is ignored
with a warning), `signature` is `{status: signed, algorithm: HMAC-SHA256, key_id, value}`, the HMAC
of the 64 hex characters of `bundle_sha256`, and `key_id` is the first 8 hex digits of the key's
SHA-256. Without it the bundle says `{status: unsigned}`. No key is built into the code. Verify
reports `valid` or `invalid` when the server has the key, `not_checked` when it does not.

Pseudonyms: device and client addresses never reach the Fleet service in clear; the gateway
sends 6-character pseudonyms, keyed with the home's pseudonym key when one is configured (see
"Privacy controls"). The bundle carries the same pseudonyms as every export, and the manifest's
`privacy` block names the pseudonym fields of the event (`attacker_fp`, `client_id`) and the
identifiers in clear (`ssid`, `subject_bssid`). Nothing further is pseudonymised in the cloud,
because there is no clear device address to replace.

Limits:

- An unsigned bundle shows only that its files match its own manifest. Someone who changes a file
  and rewrites the manifest and its hash is caught only by the signature, or by comparing
  `bundle_sha256` with a copy kept elsewhere (a ticket, an email, the printed report).
- Only the triage action in effect is kept, not a history of every action.
- On the read-only demo, triage in the bundle is the caller's browser session. Household answers
  kept for a session are not included (a household "yes" that allowlisted a notice still shows in
  triage, actor `household`).
- With replay on, the manifest and `context.json` say `simulated: true`; the replay deletes old
  events, so after the retention window a bundle can no longer be rebuilt (`server_copy` says so).

Tests: `test_evidence.py` (every file and the download name, identical bytes for the same
incident, `event.json` equal to the stored body, file and manifest hashes recomputed
independently, the pseudonym fields, explanation, evidence, OCSF required attributes, the
context with only the nearby heartbeat of the same home, a notice whose triage changes the
bundle hash but not `event.json`, the household answer, 404 and 422, HMAC with a key set by
monkeypatch, a short key ignored, simulated with replay; `verify_bundle` on a good bundle, a
tampered file, a tampered manifest, missing and unexpected files, a rewritten manifest that
passes the hash but fails the signature, uploads that are not bundles and too many entries; the
endpoint with a good and a tampered upload, the 2 MB cap, bad requests and a read-only
deployment).

## Buildings and the weekly report

`buildings.py`, one `include_router` line in `api.py`. The contract carries a `building_id` and nothing
about where a home sits inside a building, so these endpoints group by building and order by home id
or by time, never by position.

| Endpoint | Returns |
|---|---|
| `GET /v1/buildings` | One row per building: homes, homes by status (the fleet page's rule, triage included), alarms and notices raised in the 24 h and 7 days before the fleet clock, active campaigns touching it, homes per deployment tier (installed and online, as the health page computes them) and per witness-health status. Stand-alone homes are only counted (`homes_without_building`). |
| `GET /v1/buildings/{building_id}` | The building's row, its roster ordered by home id (status, tier, witnesses online of installed, last event time, type and kind, last incident, open alarms and notices) and `sightings`: for each campaign touching the building (the same clustering as `/v1/fleet/campaigns`), its homes here in the order they first saw the transmitter, with `offset_s` from the first. 404 for an unknown building. |
| `GET /v1/reports/weekly?building_id=&format=json\|csv` | The 7 days before the fleet clock, per building or for one: alarms, warnings and notices; alarms and notices per evidence check (an event counts once per distinct check); the triage state of those incidents (`open`, `acknowledged`, `resolved`, `known_neighbour`); household answers about them; homes whose witness health is worse at the end of the week than at its start; delivery lag (median, max, events over the threshold). `format=csv` is a download (`Content-Disposition: attachment`) with a header row, one row per building, and `alarm_check_<check>` / `notice_check_<check>` columns. A text cell that would start a spreadsheet formula (`=`, `+`, `-`, `@`, tab, carriage return; ids come from the gateways) is written with a leading apostrophe. |

- **Simulated data is labelled.** On the replayed demo every answer has `simulated: true`,
  `data_source: "simulation"` and a `note` saying so; the CSV's first column is `data_source`.
- **Triage states as they are.** The report counts the states `triage.py` stores. There is no
  separate "confirmed" or "dismissed" state: `acknowledged` means someone is on it, `resolved`
  closes an incident, `known_neighbour` allowlists a notice's BSSID.
- **Household answers** are the ones stored for every operator. On the read-only demo a visitor's
  answers live in their browser session and are not in the report.
- **Witness health over the week** compares each home as `/v1/fleet/health` judges it at the start
  and at the end of the week. A home that was not reporting at the start is compared from healthy.

The dashboard's `/buildings` page shows one card per building and `/buildings/:id` a roster of
tiles (by home id, coloured by status) with a scrubber that lights the tiles in the order of
sightings of a campaign. Both have a "Download weekly report (CSV)" button.

Tests: `test_buildings.py` (two buildings and a stand-alone home: status, alarm and notice windows,
tiers installed and online, triage changing the status counts, the roster and its last events, the
order of sightings across buildings, 404s, the weekly report in JSON and CSV, triage and household
answers in the report, witness health that got worse, delivery lag, and the simulation label).

## Prometheus metrics (`GET /metrics`)

`GET /metrics` serves the Prometheus text exposition format 0.0.4 (`text/plain; version=0.0.4;
charset=utf-8`). Every value is read from the SQLite store when Prometheus scrapes, with the same
definitions as the API (`Queries.homes`, `Queries.summary`, `health.fleet_health`), so a scrape and
the dashboard agree. The format is written by hand in `twinspotter_cloud/metrics.py`; there is no
new dependency. A scrape of the 134-home showcase takes about 0.1 s on a laptop.

Labels come from fixed lists only (event types, severities, statuses, tiers, answers, results). No
home id, building id, event id, fingerprint or BSSID is ever a label; a test checks this against
every identifier in the showcase week.

| Metric | Type | Labels | What it is |
|---|---|---|---|
| `twinspotter_build_info` | gauge | `version` | Always 1 |
| `twinspotter_replay_enabled` | gauge | | 1 when the deployment replays simulated events (the public demo) |
| `twinspotter_events` | gauge | `type`, `severity` | Events stored now. A gauge, not a counter: retention deletes old events |
| `twinspotter_homes` | gauge | `status` | Homes by status (`ok`, `info`, `notice`, `warning`, `critical`) as on the fleet page |
| `twinspotter_open_incidents` | gauge | `kind` | Open `alarm`, `warning` and `notice` incidents (last 24 h of the fleet clock, as `/v1/fleet/summary`) |
| `twinspotter_campaigns_active` | gauge | `confirmed` | Active campaigns, confirmed (an alarm among them) or not |
| `twinspotter_home_health` | gauge | `status` | Homes `healthy`, `degraded` or `stale` (witness health) |
| `twinspotter_homes_degraded_reason` | gauge | `reason` | Degraded homes per reason |
| `twinspotter_witnesses_online`, `twinspotter_witnesses_installed` | gauge | | Witnesses online now (stale homes left out) and installed |
| `twinspotter_homes_witness_offline` | gauge | | Homes with a witness offline |
| `twinspotter_homes_by_witness_tier` | gauge | `witness_tier` | Homes per deployment tier by installed witnesses |
| `twinspotter_tier_reference_alarm_rate` | gauge | `witness_tier` | Simulation, not a fleet measurement: the benchmark's A4 alarm rate per tier |
| `twinspotter_heartbeat_delivery_ratio` | gauge | | Heartbeats received over expected in the last 24 h |
| `twinspotter_event_delivery_lag_seconds` | histogram | `le` | Delivery lag (`received_at - ts`) of the events stored now |
| `twinspotter_events_delayed`, `twinspotter_delivery_delay_threshold_seconds` | gauge | | Events later than the threshold, and the threshold |
| `twinspotter_triage_outcomes` | gauge | `outcome` | Incidents `acknowledged`, `resolved` or `known_neighbour` |
| `twinspotter_household_answers` | gauge | `answer` | Household answers `yes_known`, `no_not_ours`, `not_sure` |
| `twinspotter_webhook_deliveries_total` | counter | `result` | Webhook deliveries `delivered`, `failed` (after every retry) or `dropped` since the process started |
| `twinspotter_webhook_deliveries_pending`, `twinspotter_webhook_destinations` | gauge | | Deliveries waiting, destinations configured |

Limits: triage outcomes and household answers count the rows stored for every operator; on a
read-only deployment visitors' actions are kept per browser session in memory and are not counted.
The webhook counters are in memory and start at zero with the process. The lag histogram is a
snapshot of the stored events, not a running count, so use it without `rate()`. On the public demo
every value describes simulated data (`twinspotter_replay_enabled` is 1).

Sample scrape configuration (`prometheus.yml`):

```yaml
scrape_configs:
  - job_name: twinspotter-fleet
    metrics_path: /metrics
    scrape_interval: 60s
    static_configs:
      - targets: ["localhost:8787"]
```

Two example queries:

```promql
# share of homes whose witness health is not healthy (alert above, say, 0.05)
sum(twinspotter_home_health{status!="healthy"}) / sum(twinspotter_home_health)

# 95th percentile delivery lag of the stored events, in seconds (no rate(): a snapshot histogram)
histogram_quantile(0.95, twinspotter_event_delivery_lag_seconds_bucket)
```

Tests: `test_metrics.py` (a small parser of the text format; HELP and TYPE before every family;
fixed label sets; values equal to the database for a seeded fixture of three homes with an alarm, a
notice, triage, household answers and one late delivery; the histogram buckets; an empty store; the
showcase replay; no identifier or MAC-like string in any label).

## Fleet search (command menu)

`GET /v1/search?q=<text>&limit=<n>` (default 20, at most 50) backs the dashboard's command menu
(Cmd+K or Ctrl+K) and the read-only MCP tool `search_fleet`. Code in `search.py`, mounted with
one line in `api.py`.

| Kind | Matched against | `href` |
|---|---|---|
| `home` | home id | `/homes/{id}` |
| `building` | building id | `/buildings/{id}` |
| `campaign` | campaign id or attacker fingerprint (campaigns of the default 24 h window, as on the Campaigns page) | `/campaigns#{id}` |
| `event` | event id, any type | `/homes/{home}?event={id}` |
| `bssid` | `subject_bssid` of twin and downgrade events | the newest incident with it |
| `ssid` | network name of twin and downgrade events | the newest incident with it |
| `check` | evidence check name, for example `rsn_downgrade` | the newest incident with it |

- **Matching** is case-insensitive. A query made only of hex digits and `:`, `-` or `.` is also
  compared with BSSIDs without separators, so `A4-91-B1`, `a491b1` and `a4:91:b1:22:33:44` all
  find `a4:91:b1:22:33:44`.
- **Ranking**: exact match of the whole id, then prefix, then anywhere; ties go to the most
  recently seen. Each result carries `match` (`exact`, `prefix`, `substring`) and `last_seen`.
- **Input**: trimmed; under 2 characters returns an empty list; cut to 64 characters. SQL is
  parameterised and `%`, `_` and `\` in the query match only themselves.
- **Privacy**: client and device identifiers are not searched and never returned. The fleet
  receives them only as 6-character pseudonyms (`client_id`, `devices[].device_id`, see "Privacy
  controls"), and search leaves even those out. Witness ids and evidence text are not searched.
  Access point BSSIDs and network names are, because the dashboard already shows them.
- **Limits**: matching scans the events table (fine for the simulated week of the demo, about
  7,700 events); a large fleet would want an index or a full-text table. Network names are
  compared with SQLite's ASCII-only case folding.

## Tests

```bash
../.venv/bin/python -m pytest -q
```

The suite covers contract validation (each rule), idempotent ingest and conflicts,
homes and incident filters, notices (kind, home status, escalation, campaigns of notices,
summary counts), campaign windowing and splitting, readiness ranking and
tie-breaks, explanation templates in three languages, the seed command, the
development seed generator, the MCP tools in memory, over a real stdio subprocess and
over streamable HTTP at `/mcp` (with the per-client limit), hosting (read-only ingest,
serving the dashboard), triage (known neighbour, acknowledge, resolve, reopen, suppression
of later notices, the allowlist shape and its use by the edge home state, alarms that block or
revoke an allowlist entry, bad requests, session-scoped writes in read-only mode with expiry
and caps, the per-client write limit, triage in the MCP tools), the live replay (time shifting, looping with fresh IDs, the
contract check on replayed events, retention and the row cap, the health flag), the
event feed, the migration what-if (six device profiles against every target, the visibility rule in WPA2
homes, fleet totals equal to the sum of home results), the dry-run USP plan (parameter mapping, manual actions,
the USP message shape, every path checked against the TR-181 list), the what-if MCP tools, the operator assistant,
machine translation and fleet search (ranking, BSSID forms, LIKE escaping, limits, short queries,
no client or device identifiers in results).

No test calls a real API. The assistant tests inject a fake Claude client (single tool,
several tools in one turn and across turns, tool errors, the turn cap, request shape,
refusal, output cap, upstream failure, history and language, per-client and daily
limits, the disabled state). One test runs the real Anthropic SDK against a mocked HTTP
transport to prove the request fields and the replayed content blocks serialise. The
translation tests inject a fake translator (pass, withheld for each kind of altered
value, service failure, cache by event, language and template version, the language list
with and without a key) and check the Sarvam client's request shape against a mocked
transport.

## Explanation templates (for native-speaker review)

Explanations are built only from the event's fields. Values in `{braces}` are filled
from the event. The edge sends evidence `observed` and `expected` as English text, and
those are quoted as received inside Hindi and Tamil explanations. A plan step with an
action the templates do not know is shown with the edge's English `detail`.

Template source: `twinspotter_cloud/explain.py` (`TEMPLATES`, `CHECK_NAMES`,
`CHECK_DESCRIPTIONS`, `ACTION_NAMES`). The tables below are generated from that file.

**Native-speaker check.** Every Hindi and Tamil string below still awaits a check by a
native speaker. The strings added for notices, the new evidence checks and the Transition
Disable plan step are marked **new**; they were written without any native-speaker review.

| Key | English | Hindi | Tamil |
|---|---|---|---|
| `twin.title` | Evil twin detected | नकली वाई-फ़ाई नेटवर्क मिला | போலி வைஃபை நெட்வொர்க் கண்டறியப்பட்டது |
| `twin.happened` | A transmitter copied your Wi-Fi network "{ssid}". | एक ट्रांसमीटर ने आपके वाई-फ़ाई नेटवर्क "{ssid}" की नकल की। | ஒரு டிரான்ஸ்மிட்டர் உங்கள் வைஃபை நெட்வொர்க் "{ssid}"-ஐ நகலெடுத்தது. |
| `twin.cloned` | It used the same hardware address as your access point ({bssid}). | उसने आपके एक्सेस पॉइंट का हार्डवेयर पता ({bssid}) इस्तेमाल किया। | அது உங்கள் அக்சஸ் பாயிண்டின் அதே வன்பொருள் முகவரியை ({bssid}) பயன்படுத்தியது. |
| `twin.not_cloned` | It used a different hardware address ({bssid}). | उसने एक अलग हार्डवेयर पता ({bssid}) इस्तेमाल किया। | அது வேறு வன்பொருள் முகவரியை ({bssid}) பயன்படுத்தியது. |
| `twin.risk` | A device that joins the copy can have its traffic watched. | नकली नेटवर्क से जुड़ने वाले उपकरण का डेटा देखा जा सकता है। | போலி நெட்வொர்க்கில் இணையும் சாதனத்தின் தரவை மற்றவர் பார்க்க முடியும். |
| `twin.open` | The copy asks for no password. | नकली नेटवर्क पासवर्ड नहीं माँगता। | போலி நெட்வொர்க் கடவுச்சொல் கேட்பதில்லை. |
| `twin.security` | The copy offers {security} security. | नकली नेटवर्क {security} सुरक्षा दिखाता है। | போலி நெட்வொர்க் {security} பாதுகாப்பைக் காட்டுகிறது. |
| `downgrade.title` | Security downgrade attempt | सुरक्षा घटाने की कोशिश | பாதுகாப்பைக் குறைக்கும் முயற்சி |
| `downgrade.happened` | A transmitter offered your network "{ssid}" with weaker security ({security}). | एक ट्रांसमीटर ने आपका नेटवर्क "{ssid}" कमज़ोर सुरक्षा ({security}) के साथ दिखाया। | ஒரு டிரான்ஸ்மிட்டர் உங்கள் நெட்வொர்க் "{ssid}"-ஐ பலவீனமான பாதுகாப்புடன் ({security}) காட்டியது. |
| `downgrade.client` | Device {client} connected with the weaker security. | उपकरण {client} कमज़ोर सुरक्षा के साथ जुड़ा। | சாதனம் {client} பலவீனமான பாதுகாப்புடன் இணைந்தது. |
| `downgrade.risk` | Devices that connect to it lose WPA3 protection. An attacker can then try to guess the Wi-Fi password. | इससे जुड़ने वाले उपकरणों को WPA3 सुरक्षा नहीं मिलती। हमलावर फिर वाई-फ़ाई पासवर्ड का अनुमान लगाने की कोशिश कर सकता है। | இதில் இணையும் சாதனங்களுக்கு WPA3 பாதுகாப்பு கிடைக்காது. பிறகு தாக்குபவர் வைஃபை கடவுச்சொல்லை ஊகிக்க முயலலாம். |
| `downgrade.todo` | Switch the main network to WPA3-only when all devices support it. | सभी उपकरण तैयार होने पर मुख्य नेटवर्क को सिर्फ़ WPA3 पर करें। | எல்லா சாதனங்களும் தயாரானதும் முதன்மை நெட்வொர்க்கை WPA3 மட்டும் என மாற்றுங்கள். |
| `downgrade.todo_client` | On device {client}, forget the network and join it again. | उपकरण {client} पर नेटवर्क को भूलें और फिर से जोड़ें। | சாதனம் {client}-இல் நெட்வொர்க்கை நீக்கி மீண்டும் இணையுங்கள். |
| `notice.title` **new** | Same-name network to confirm | एक ही नाम का नया नेटवर्क: पुष्टि करें | அதே பெயரில் புதிய நெட்வொர்க்: உறுதிசெய்யவும் |
| `notice.happened` **new** | Another network with your network's name "{ssid}" appeared nearby. | आपके नेटवर्क के नाम "{ssid}" वाला एक और नेटवर्क पास में दिखा। | உங்கள் நெட்வொர்க்கின் பெயர் "{ssid}" கொண்ட இன்னொரு நெட்வொர்க் அருகில் தோன்றியது. |
| `notice.address` **new** | Its hardware address ({bssid}) is not one of your access points. | उसका हार्डवेयर पता ({bssid}) आपके किसी एक्सेस पॉइंट का नहीं है। | அதன் வன்பொருள் முகவரி ({bssid}) உங்கள் அக்சஸ் பாயிண்ட்கள் எதனுடையதும் அல்ல. |
| `notice.meaning` **new** | It may be a neighbour's network with the same name, or a copy set up to lure your devices. No sign of harm to your devices has been seen so far. | यह उसी नाम वाला किसी पड़ोसी का नेटवर्क हो सकता है, या आपके उपकरणों को फँसाने के लिए बनाई गई नकल। अब तक आपके उपकरणों को नुकसान का कोई संकेत नहीं मिला है। | இது அதே பெயருள்ள அண்டை வீட்டாரின் நெட்வொர்க்காக இருக்கலாம், அல்லது உங்கள் சாதனங்களை ஈர்க்க அமைக்கப்பட்ட நகலாக இருக்கலாம். இதுவரை உங்கள் சாதனங்களுக்குப் பாதிப்பு எதுவும் காணப்படவில்லை. |
| `notice.open` **new** | It asks for no password. | यह नेटवर्क पासवर्ड नहीं माँगता। | இந்த நெட்வொர்க் கடவுச்சொல் கேட்பதில்லை. |
| `notice.security` **new** | It offers {security} security. | यह नेटवर्क {security} सुरक्षा दिखाता है। | இந்த நெட்வொர்க் {security} பாதுகாப்பைக் காட்டுகிறது. |
| `notice.todo` **new** | Ask the household whether it is a neighbour's network. If it is, the operator can mark it as known. Do not join it until then. | घर के लोगों से पूछें कि क्या यह किसी पड़ोसी का नेटवर्क है। अगर है, तो ऑपरेटर इसे जाना-पहचाना नेटवर्क चिह्नित कर सकता है। तब तक इससे न जुड़ें। | இது அண்டை வீட்டாரின் நெட்வொர்க்கா என்று வீட்டில் உள்ளவர்களிடம் கேளுங்கள். ஆம் என்றால், ஆபரேட்டர் அதைத் தெரிந்த நெட்வொர்க் எனக் குறிக்கலாம். அதுவரை அதில் இணைய வேண்டாம். |
| `notice.urgency` **new** | Check soon: confirm whether you know this network. | जल्द जाँच करें: पुष्टि करें कि क्या आप इस नेटवर्क को जानते हैं। | விரைவில் சரிபாருங்கள்: இந்த நெட்வொர்க் உங்களுக்குத் தெரிந்ததா என்று உறுதிசெய்யுங்கள். |
| `incident.witnesses` | Witnesses that heard it: {heard} of {total} ({names}). | इसे सुनने वाले विटनेस: {total} में से {heard} ({names})। | இதைக் கேட்ட விட்னஸ்கள்: {total}-இல் {heard} ({names}). |
| `incident.fp` | Radio fingerprint: {fp}. | रेडियो फ़िंगरप्रिंट: {fp}। | ரேடியோ கைரேகை: {fp}. |
| `incident.ttd` | Time to detect: {seconds} s. | पहचान का समय: {seconds} सेकंड। | கண்டறிய ஆன நேரம்: {seconds} விநாடி. |
| `incident.score` | Confidence: {pct}%. | भरोसा: {pct}%। | நம்பகத்தன்மை: {pct}%. |
| `todo.critical` | Do not join this network until the operator confirms it is safe. The operator should look for the transmitter near this home. | ऑपरेटर की पुष्टि तक इस नेटवर्क से न जुड़ें। ऑपरेटर इस घर के पास ट्रांसमीटर को खोजे। | ஆபரேட்டர் உறுதி செய்யும் வரை இந்த நெட்வொர்க்கில் இணைய வேண்டாம். ஆபரேட்டர் இந்த வீட்டின் அருகே டிரான்ஸ்மிட்டரைத் தேட வேண்டும். |
| `todo.warning` | Watch for more alerts. Check that devices join only the home network. | आगे के अलर्ट पर नज़र रखें। जाँचें कि उपकरण सिर्फ़ घर के नेटवर्क से जुड़ें। | மேலும் எச்சரிக்கைகளைக் கவனியுங்கள். சாதனங்கள் வீட்டு நெட்வொர்க்கில் மட்டும் இணைவதைச் சரிபாருங்கள். |
| `todo.info` | No action needed now. | अभी कुछ करने की ज़रूरत नहीं है। | இப்போது நடவடிக்கை தேவையில்லை. |
| `urgency.critical` | Urgent: act now. | बहुत ज़रूरी: अभी कार्रवाई करें। | அவசரம்: உடனே நடவடிக்கை எடுங்கள். |
| `urgency.warning` | Check soon. | जल्द जाँच करें। | விரைவில் சரிபாருங்கள். |
| `urgency.info` | Not urgent. | ज़रूरी नहीं। | அவசரம் இல்லை. |
| `evidence.line` | {witness}: {check}. Observed: {observed}. Expected: {expected}. | {witness}: {check}। देखा गया: {observed}। अपेक्षित: {expected}। | {witness}: {check}. கண்டது: {observed}. எதிர்பார்த்தது: {expected}. |
| `readiness.title` | WPA3 readiness report | WPA3 तैयारी रिपोर्ट | WPA3 தயார்நிலை அறிக்கை |
| `readiness.score` | WPA3 readiness score: {score} out of 100. | WPA3 तैयारी स्कोर: 100 में से {score}। | WPA3 தயார்நிலை மதிப்பெண்: 100-க்கு {score}. |
| `readiness.mode` | Current security mode: {mode}. | मौजूदा सुरक्षा मोड: {mode}। | தற்போதைய பாதுகாப்பு முறை: {mode}. |
| `readiness.ready` | Devices ready for WPA3: {ready} of {total}. | WPA3 के लिए तैयार उपकरण: {total} में से {ready}। | WPA3-க்குத் தயாரான சாதனங்கள்: {total}-இல் {ready}. |
| `readiness.transition` | Devices that need transition mode: {count}. | जिन उपकरणों को ट्रांज़िशन मोड चाहिए: {count}। | டிரான்சிஷன் முறை தேவைப்படும் சாதனங்கள்: {count}. |
| `readiness.legacy` | Legacy devices: {count}. | पुराने उपकरण: {count}। | பழைய சாதனங்கள்: {count}. |
| `readiness.blocked` | Some devices cannot use WPA3-only. They block the switch. | कुछ उपकरण सिर्फ़ WPA3 पर नहीं चल सकते। वे बदलाव को रोकते हैं। | சில சாதனங்கள் WPA3 மட்டும் உள்ள நெட்வொர்க்கில் இயங்காது. அவை மாற்றத்தைத் தடுக்கின்றன. |
| `readiness.clear` | All devices can use WPA3. The network can switch to WPA3-only. | सभी उपकरण WPA3 चला सकते हैं। नेटवर्क सिर्फ़ WPA3 पर जा सकता है। | எல்லா சாதனங்களும் WPA3 பயன்படுத்த முடியும். நெட்வொர்க்கை WPA3 மட்டும் என மாற்றலாம். |
| `readiness.todo` | Follow the migration plan below. | नीचे दी गई योजना का पालन करें। | கீழே உள்ள திட்டத்தைப் பின்பற்றுங்கள். |
| `readiness.todo_none` | No change needed. | कोई बदलाव ज़रूरी नहीं। | மாற்றம் தேவையில்லை. |
| `readiness.urgency` | Not urgent. Plan the change. | ज़रूरी नहीं। बदलाव की योजना बनाएँ। | அவசரம் இல்லை. மாற்றத்தைத் திட்டமிடுங்கள். |
| `plan.move_to_iot_network` | Move legacy devices to a separate IoT network. Devices to move: {count}. | पुराने उपकरणों को अलग IoT नेटवर्क पर ले जाएँ। ले जाने वाले उपकरण: {count}। | பழைய சாதனங்களை தனி IoT நெட்வொர்க்குக்கு மாற்றுங்கள். மாற்ற வேண்டிய சாதனங்கள்: {count}. |
| `plan.require_pmf` | Require protected management frames (PMF) on the main network. | मुख्य नेटवर्क पर प्रोटेक्टेड मैनेजमेंट फ़्रेम (PMF) ज़रूरी करें। | முதன்மை நெட்வொர்க்கில் பாதுகாக்கப்பட்ட மேலாண்மை ஃப்ரேம்களை (PMF) கட்டாயமாக்குங்கள். |
| `plan.set_wpa3_only` | Switch the main network to WPA3-only. | मुख्य नेटवर्क को सिर्फ़ WPA3 पर करें। | முதன்மை நெட்வொர்க்கை WPA3 மட்டும் என மாற்றுங்கள். |
| `plan.enable_transition_disable` **new** | Turn on WPA3 Transition Disable, so devices refuse a WPA2 copy of this network. Do this only after every device supports WPA3. | WPA3 ट्रांज़िशन डिसेबल चालू करें, ताकि उपकरण इस नेटवर्क की WPA2 नकल से न जुड़ें। यह तभी करें जब सभी उपकरण WPA3 चला सकें। | WPA3 டிரான்சிஷன் டிசேபிள் வசதியை இயக்குங்கள்; அப்போது சாதனங்கள் இந்த நெட்வொர்க்கின் WPA2 நகலை ஏற்காது. எல்லா சாதனங்களும் WPA3 ஆதரித்த பிறகே இதைச் செய்யுங்கள். |
| `heartbeat.title` | Gateway status | गेटवे की स्थिति | கேட்வே நிலை |
| `heartbeat.online` | Witnesses online: {online}. | ऑनलाइन विटनेस: {online}। | இயங்கும் விட்னஸ்கள்: {online}. |
| `heartbeat.frames` | Frames processed: {frames}. | जाँचे गए फ़्रेम: {frames}। | சரிபார்த்த ஃப்ரேம்கள்: {frames}. |
| `heartbeat.load` | CPU: {cpu}%. Memory: {mem} MB. | CPU: {cpu}%। मेमोरी: {mem} MB। | CPU: {cpu}%. நினைவகம்: {mem} MB. |
| `heartbeat.meaning` | TwinSpotter is running in this home. | इस घर में TwinSpotter चल रहा है। | இந்த வீட்டில் TwinSpotter இயங்குகிறது. |
| `heartbeat.todo` | No action needed. | कुछ करने की ज़रूरत नहीं है। | நடவடிக்கை தேவையில்லை. |
| `heartbeat.urgency` | Not urgent. | ज़रूरी नहीं। | அவசரம் இல்லை. |

Check names used in evidence lines and check notes:

| Check | English | Hindi | Tamil |
|---|---|---|---|
| `self_bssid` | Own address sent by another transmitter | अपना पता किसी दूसरे ट्रांसमीटर से | சொந்த முகவரி வேறு டிரான்ஸ்மிட்டரில் இருந்து |
| `seq_interleave` | Two sequence counters | दो सीक्वेंस काउंटर | இரண்டு வரிசை எண் கவுண்டர்கள் |
| `skew_bimodal` | Two clock drift rates | घड़ी की दो अलग दरें | இரண்டு வேறுபட்ட கடிகார வேகங்கள் |
| `ie_mismatch` | Beacon contents changed | बीकन की सामग्री बदली | பீக்கன் உள்ளடக்கம் மாறியது |
| `rssi_geometry` | Signal strength does not fit the location | सिग्नल की ताकत जगह से मेल नहीं खाती | சிக்னல் வலிமை இடத்துடன் பொருந்தவில்லை |
| `ssid_impersonation` | Home network name from an unknown transmitter | अनजान ट्रांसमीटर से घर के नेटवर्क का नाम | அறியாத டிரான்ஸ்மிட்டரில் இருந்து வீட்டு நெட்வொர்க் பெயர் |
| `rsn_downgrade` | Weaker security advertised | कमज़ोर सुरक्षा दिखाई गई | பலவீனமான பாதுகாப்பு அறிவிக்கப்பட்டது |
| `client_downgrade` | Device moved to weaker security | उपकरण कमज़ोर सुरक्षा पर गया | சாதனம் பலவீனமான பாதுகாப்புக்கு மாறியது |
| `new_same_ssid_bssid` **new** | New network with the home name | घर के नाम वाला नया नेटवर्क | வீட்டு நெட்வொர்க் பெயருடன் புதிய நெட்வொர்க் |
| `spoofed_deauth` **new** | Fake disconnect messages | नकली डिस्कनेक्ट संदेश | போலி துண்டிப்புச் செய்திகள் |
| `client_capture` **new** | Your device joined the other network | आपका उपकरण दूसरे नेटवर्क से जुड़ा | உங்கள் சாதனம் மற்ற நெட்வொர்க்கில் இணைந்தது |
| `element_copy` **new** | Copied beacon contents | बीकन की सामग्री की नकल | நகலெடுக்கப்பட்ட பீக்கன் உள்ளடக்கம் |
| `stronger_than_neighbours` **new** | Stronger than nearby networks | आसपास के नेटवर्कों से तेज़ सिग्नल | அருகிலுள்ள நெட்வொர்க்குகளை விட வலுவான சிக்னல் |

Check descriptions (all **new**). An explanation carries one note per distinct check
in this table, as `check_notes`: `<check name>: <description>`. Older checks have no note.

| Check | English | Hindi | Tamil |
|---|---|---|---|
| `new_same_ssid_bssid` | a network that was not here before uses your home network's name. A neighbour's network can do this too, so it needs a check. | एक ऐसा नेटवर्क, जो पहले यहाँ नहीं था, आपके घर के नेटवर्क का नाम इस्तेमाल कर रहा है। किसी पड़ोसी का नेटवर्क भी ऐसा कर सकता है, इसलिए इसकी जाँच ज़रूरी है। | முன்பு இங்கு இல்லாத ஒரு நெட்வொர்க் உங்கள் வீட்டு நெட்வொர்க்கின் பெயரைப் பயன்படுத்துகிறது. அண்டை வீட்டாரின் நெட்வொர்க்கும் இப்படி இருக்கலாம், எனவே சரிபார்க்க வேண்டும். |
| `spoofed_deauth` | messages that disconnect devices were sent in your access point's name, but your access point did not send them. This is how an attacker pushes devices off the real network. | उपकरणों को डिस्कनेक्ट करने वाले संदेश आपके एक्सेस पॉइंट के नाम से भेजे गए, पर आपके एक्सेस पॉइंट ने उन्हें नहीं भेजा। हमलावर इसी तरह उपकरणों को असली नेटवर्क से हटाता है। | சாதனங்களைத் துண்டிக்கும் செய்திகள் உங்கள் அக்சஸ் பாயிண்டின் பெயரில் அனுப்பப்பட்டன, ஆனால் உங்கள் அக்சஸ் பாயிண்ட் அவற்றை அனுப்பவில்லை. தாக்குபவர் இப்படித்தான் சாதனங்களை உண்மையான நெட்வொர்க்கிலிருந்து வெளியேற்றுவார். |
| `client_capture` | a device that belongs to this home connected to the other network instead of yours. | इस घर का एक उपकरण आपके नेटवर्क के बजाय दूसरे नेटवर्क से जुड़ गया। | இந்த வீட்டைச் சேர்ந்த ஒரு சாதனம் உங்கள் நெட்வொர்க்குக்குப் பதிலாக மற்ற நெட்வொர்க்கில் இணைந்தது. |
| `element_copy` | the other network's beacons are a near-exact copy of your access point's. A neighbour's own equipment rarely does this. | दूसरे नेटवर्क के बीकन लगभग हूबहू आपके एक्सेस पॉइंट के बीकन जैसे हैं। किसी पड़ोसी के अपने उपकरण से ऐसा कम ही होता है। | மற்ற நெட்வொர்க்கின் பீக்கன்கள் உங்கள் அக்சஸ் பாயிண்டின் பீக்கன்களின் ஏறக்குறைய அப்படியே உள்ள நகல். அண்டை வீட்டாரின் சொந்தக் கருவியில் இது அரிதாகவே நடக்கும். |
| `stronger_than_neighbours` | the other network's signal is stronger than other nearby networks. On its own this proves nothing; it adds weight to other signs. | दूसरे नेटवर्क का सिग्नल आसपास के बाकी नेटवर्कों से तेज़ है। सिर्फ़ इससे कुछ साबित नहीं होता; यह दूसरे संकेतों को वज़न देता है। | மற்ற நெட்வொர்க்கின் சிக்னல் அருகிலுள்ள பிற நெட்வொர்க்குகளை விட வலுவாக உள்ளது. இது மட்டும் எதையும் நிரூபிக்காது; மற்ற அறிகுறிகளுக்கு வலு சேர்க்கிறது. |

Short plan-action labels (all **new**; returned by the MCP tool `home_migration_plan` as
`step_labels`):

| Action | English | Hindi | Tamil |
|---|---|---|---|
| `move_to_iot_network` | Move to IoT network | IoT नेटवर्क पर ले जाएँ | IoT நெட்வொர்க்குக்கு மாற்றவும் |
| `require_pmf` | Require PMF | PMF ज़रूरी करें | PMF-ஐ கட்டாயமாக்கவும் |
| `set_wpa3_only` | Set WPA3-only | सिर्फ़ WPA3 करें | WPA3 மட்டும் என அமைக்கவும் |
| `enable_transition_disable` | Turn on Transition Disable | ट्रांज़िशन डिसेबल चालू करें | டிரான்சிஷன் டிசேபிளை இயக்கவும் |

## Explanation panel headings (for native-speaker review)

Source: `dashboard/src/lib/explain-labels.ts` (`EXPLAIN_LABELS`); the table below is generated from
that file. These are the fixed section headings and badge labels of the plain-language explanation
panel on the dashboard's home page. When the explanation is in Hindi or Tamil (the template
languages) the panel shows them in the same language; any machine-translated language keeps the
English headings and its "Machine translated" label. The rest of the dashboard stays in English.

**Native-speaker check.** Every Hindi and Tamil string below is **new** and was written without
any native-speaker review. Until it is checked the English strings are the reference.

| Key | English | Hindi | Tamil |
|---|---|---|---|
| `what_happened` | What happened | क्या हुआ | என்ன நடந்தது |
| `what_it_means` | What it means | इसका क्या मतलब है | இதன் பொருள் |
| `what_to_do` | What to do | क्या करें | என்ன செய்ய வேண்டும் |
| `urgency` | How urgent | कितना ज़रूरी | எவ்வளவு அவசரம் |
| `evidence` | Evidence | सबूत | ஆதாரம் |
| `check_notes` | About these checks | इन जाँचों के बारे में | இந்தச் சரிபார்ப்புகள் பற்றி |
| `fields_used` | Fields used: | इस्तेमाल किए गए फ़ील्ड: | பயன்படுத்திய புலங்கள்: |
| `kind.alarm` | Alarm | अलार्म | அபாய எச்சரிக்கை |
| `kind.warning` | Warning | चेतावनी | எச்சரிக்கை |
| `kind.notice` | To confirm | पुष्टि करें | உறுதிசெய்யவும் |
| `kind.info` | Info | जानकारी | தகவல் |
| `severity.critical` | Critical | गंभीर | தீவிரம் |
| `severity.warning` | Warning | चेतावनी | எச்சரிக்கை |
| `severity.info` | Info | जानकारी | தகவல் |

## Household confirmation strings (for native-speaker review)

Source: `twinspotter_cloud/household_text.py` (`SMS`, `TEXTS`); the table below is generated from
that file. `{ssid}` is the network name, `{link}` the household link, `{when}` the expiry time
and `{answer}` the chosen answer. No address, building, home id, BSSID or neighbour's name is
ever filled in.

**Native-speaker check.** Every Hindi and Tamil string below is **new** and was written without
any native-speaker review. They should be checked before any household sees them; until then
the English strings are the reference.

| Key | English | Hindi | Tamil |
|---|---|---|---|
| `sms` | Wi-Fi check: new network "{ssid}" near you. Yours or a neighbour's? Answer: {link} | वाई-फ़ाई जाँच: आपके पास "{ssid}" नाम का नया नेटवर्क दिखा। क्या यह आपका या पड़ोसी का है? जवाब दें: {link} | வைஃபை சரிபார்ப்பு: உங்கள் அருகே "{ssid}" என்ற புதிய நெட்வொர்க் தோன்றியது. இது உங்களுடையதா, அண்டை வீட்டாருடையதா? பதில்: {link} |
| `title` | Wi-Fi check | वाई-फ़ाई जाँच | வைஃபை சரிபார்ப்பு |
| `question` | Did you or a neighbour set up a new Wi-Fi network called "{ssid}"? | क्या आपने या किसी पड़ोसी ने "{ssid}" नाम का नया वाई-फ़ाई नेटवर्क लगाया है? | "{ssid}" என்ற புதிய வைஃபை நெட்வொர்க்கை நீங்களோ அண்டை வீட்டாரோ அமைத்தீர்களா? |
| `context` | Your home Wi-Fi saw a new network with the same name as yours. Usually it is a neighbour's new router. Sometimes it is a copy set up to trick your devices. | आपके घर के वाई-फ़ाई ने आपके नेटवर्क के नाम वाला एक नया नेटवर्क देखा। ज़्यादातर यह किसी पड़ोसी का नया राउटर होता है। कभी-कभी यह आपके उपकरणों को धोखा देने के लिए बनाई गई नकल होती है। | உங்கள் வீட்டு வைஃபை, உங்கள் நெட்வொர்க்கின் அதே பெயரில் ஒரு புதிய நெட்வொர்க்கைக் கண்டது. பெரும்பாலும் இது அண்டை வீட்டாரின் புதிய ரூட்டர். சில நேரங்களில் இது உங்கள் சாதனங்களை ஏமாற்ற அமைக்கப்பட்ட நகல். |
| `answer.yes_known` | Yes, it's ours or a neighbour's | हाँ, यह हमारा या किसी पड़ोसी का है | ஆம், இது எங்களுடையது அல்லது அண்டை வீட்டாருடையது |
| `answer.no_not_ours` | No, I don't know it | नहीं, मुझे इसके बारे में नहीं पता | இல்லை, எனக்கு இது தெரியாது |
| `answer.not_sure` | Not sure | पक्का नहीं पता | உறுதியாகத் தெரியவில்லை |
| `safety_title` | Stay safe | सुरक्षित रहें | பாதுகாப்பாக இருங்கள் |
| `safety.1` | Don't join a Wi-Fi network you don't recognise. | जिस वाई-फ़ाई नेटवर्क को आप नहीं पहचानते, उससे न जुड़ें। | உங்களுக்குத் தெரியாத வைஃபை நெட்வொர்க்கில் இணைய வேண்டாம். |
| `safety.2` | Never type your Wi-Fi password on a page that asks for it. This page will never ask. | किसी भी पेज पर अपना वाई-फ़ाई पासवर्ड न डालें। यह पेज कभी पासवर्ड नहीं माँगेगा। | எந்தப் பக்கத்திலும் உங்கள் வைஃபை கடவுச்சொல்லை உள்ளிட வேண்டாம். இந்தப் பக்கம் ஒருபோதும் கடவுச்சொல் கேட்காது. |
| `safety.3` | Your devices should only join the network they already know. | आपके उपकरण सिर्फ़ उसी नेटवर्क से जुड़ें जो उनमें पहले से सेव है। | உங்கள் சாதனங்கள் ஏற்கெனவே சேமித்த நெட்வொர்க்கில் மட்டும் இணையட்டும். |
| `result.allowlisted` | Thank you. It is now marked as known, so you will not be asked about it again. | धन्यवाद। इसे अब जाना-पहचाना नेटवर्क चिह्नित कर दिया गया है, इसलिए इसके बारे में फिर नहीं पूछा जाएगा। | நன்றி. இது இப்போது தெரிந்த நெட்வொர்க் எனக் குறிக்கப்பட்டது, எனவே இதைப் பற்றி மீண்டும் கேட்க மாட்டோம். |
| `result.alarm_overrides` | Thank you. This network has already set off an alarm at your home, so it cannot be marked as known. Your internet provider will look into it. Do not join it. | धन्यवाद। यह नेटवर्क आपके घर पर पहले ही अलार्म दे चुका है, इसलिए इसे जाना-पहचाना नहीं माना जा सकता। आपका इंटरनेट प्रदाता इसकी जाँच करेगा। इससे न जुड़ें। | நன்றி. இந்த நெட்வொர்க் ஏற்கெனவே உங்கள் வீட்டில் எச்சரிக்கையை எழுப்பியுள்ளது, எனவே இதைத் தெரிந்த நெட்வொர்க் எனக் குறிக்க முடியாது. உங்கள் இணைய சேவை வழங்குநர் இதைச் சரிபார்ப்பார். இதில் இணைய வேண்டாம். |
| `result.flagged` | Thank you. We have passed this to your internet provider to check. Do not join it. | धन्यवाद। हमने इसे जाँच के लिए आपके इंटरनेट प्रदाता को भेज दिया है। इससे न जुड़ें। | நன்றி. இதைச் சரிபார்க்க உங்கள் இணைய சேவை வழங்குநருக்கு அனுப்பியுள்ளோம். இதில் இணைய வேண்டாம். |
| `result.recorded` | Thank you. Nothing changes for now. Do not join it. If you find out, you can answer again from this link. | धन्यवाद। अभी कुछ नहीं बदला है। इससे न जुड़ें। पता चलने पर आप इसी लिंक से फिर जवाब दे सकते हैं। | நன்றி. இப்போதைக்கு எதுவும் மாறவில்லை. இதில் இணைய வேண்டாம். தெரிந்தால், இதே இணைப்பிலிருந்து மீண்டும் பதில் அளிக்கலாம். |
| `result.already_closed` | Thank you. Your internet provider has already dealt with this network. | धन्यवाद। आपका इंटरनेट प्रदाता इस नेटवर्क पर पहले ही कार्रवाई कर चुका है। | நன்றி. உங்கள் இணைய சேவை வழங்குநர் இந்த நெட்வொர்க்கைப் பற்றி ஏற்கெனவே நடவடிக்கை எடுத்துவிட்டார். |
| `alarm_note` | This network has set off an alarm at your home. Do not join it. A "yes" cannot mark it as known. | इस नेटवर्क ने आपके घर पर अलार्म दिया है। इससे न जुड़ें। "हाँ" कहने से इसे जाना-पहचाना नहीं माना जाएगा। | இந்த நெட்வொர்க் உங்கள் வீட்டில் எச்சரிக்கையை எழுப்பியுள்ளது. இதில் இணைய வேண்டாம். "ஆம்" என்று சொன்னாலும் இது தெரிந்த நெட்வொர்க் எனக் குறிக்கப்படாது. |
| `you_answered` | You answered: {answer} | आपका जवाब: {answer} | உங்கள் பதில்: {answer} |
| `expires` | This link works until {when} UTC. | यह लिंक {when} UTC तक काम करेगा। | இந்த இணைப்பு {when} UTC வரை செயல்படும். |
| `privacy` | This page asks for no personal details and needs no login. | यह पेज आपकी कोई निजी जानकारी नहीं माँगता और इसके लिए लॉग-इन की ज़रूरत नहीं है। | இந்தப் பக்கம் உங்கள் தனிப்பட்ட விவரங்கள் எதையும் கேட்காது, உள்நுழைவும் தேவையில்லை. |
| `demo` | Demo with simulated data. No message was sent. | सिम्युलेटेड डेटा वाला डेमो। कोई संदेश नहीं भेजा गया। | உருவகப்படுத்தப்பட்ட தரவுடன் கூடிய டெமோ. எந்தச் செய்தியும் அனுப்பப்படவில்லை. |
| `language` | Language | भाषा | மொழி |
| `error.expired` | This link has expired. Ask your internet provider for a new one if you still need to answer. | इस लिंक की समय-सीमा खत्म हो गई है। अगर आपको अभी भी जवाब देना है, तो अपने इंटरनेट प्रदाता से नया लिंक माँगें। | இந்த இணைப்பின் காலம் முடிந்துவிட்டது. இன்னும் பதில் அளிக்க வேண்டுமானால், உங்கள் இணைய சேவை வழங்குநரிடம் புதிய இணைப்பைக் கேளுங்கள். |
| `error.unknown` | This link is not valid. It may have been replaced by a newer one. | यह लिंक मान्य नहीं है। हो सकता है इसकी जगह नया लिंक भेजा गया हो। | இந்த இணைப்பு செல்லாது. இதற்குப் பதிலாகப் புதிய இணைப்பு அனுப்பப்பட்டிருக்கலாம். |
| `error.gone` | This network is no longer in your provider's records. There is nothing to answer. | यह नेटवर्क अब आपके प्रदाता के रिकॉर्ड में नहीं है। जवाब देने के लिए कुछ नहीं है। | இந்த நெட்வொர்க் இப்போது உங்கள் வழங்குநரின் பதிவுகளில் இல்லை. பதில் அளிக்க எதுவும் இல்லை. |
