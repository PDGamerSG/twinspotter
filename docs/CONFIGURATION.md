# Configuration

Every environment variable TwinSpotter reads, its default, and the file that reads it. [`.env.example`](../.env.example) lists the same variables with safe values. Nothing reads a `.env` file by itself: export the variables in your shell, or pass `--env-file .env.example` to `docker run`.

An empty or unparseable number falls back to its default (`env_int` and `env_float` in `cloud/twinspotter_cloud/config.py:31`). A flag is on for `1`, `true`, `yes` or `on`, and an empty flag keeps its default (`config.py:48`). `cloud/README.md` describes each feature behind these settings in more detail.

## Secrets

None is set in the repository. On the live demo the two API keys are set in Render (`render.yaml` marks them `sync: false`).

| Variable | Default | Read by | Effect |
| --- | --- | --- | --- |
| `ANTHROPIC_API_KEY` | empty | `cloud/twinspotter_cloud/config.py:73` | Switches the operator assistant on. Empty: the assistant is off and `POST /v1/assistant` returns 503 |
| `SARVAM_API_KEY` | empty | `cloud/twinspotter_cloud/config.py:78` | Switches machine-translated explanations on (Bengali, Telugu, Marathi, Kannada, Malayalam, Gujarati, Punjabi, Odia). Empty: English, Hindi and Tamil only |
| `TWINSPOTTER_BUNDLE_KEY` | empty | `cloud/twinspotter_cloud/evidence.py:60` | HMAC key that signs evidence bundles. Empty: bundles carry an integrity manifest and say "unsigned" |
| `TWINSPOTTER_WEBHOOKS` | empty | `cloud/twinspotter_cloud/webhooks.py:246` | JSON array of webhook destinations. Each needs `secret`, or `secret_env` naming another variable that holds it |
| `TWINSPOTTER_UPLINK_TOKEN` | empty | `edge/twinspotter_edge/uplink.py:63` | Bearer token the edge sends with each batch. The Fleet API in this repository does not check it |

## Fleet service and the public demo

| Variable | Default | Read by | Effect |
| --- | --- | --- | --- |
| `TWINSPOTTER_DB` | `cloud/data/fleet.db` (image: `/tmp/fleet.db`) | `cloud/twinspotter_cloud/config.py:17` | SQLite file. Must be a path; leave it unset rather than empty |
| `TWINSPOTTER_STATIC_DIR` | unset (image: `/app/site`) | `cloud/twinspotter_cloud/config.py:27` | Directory of the built dashboard, served from the same origin as the API |
| `TWINSPOTTER_READ_ONLY` | off (image: `1`) | `cloud/twinspotter_cloud/config.py:22` | `POST /v1/events` returns 403, and triage and household answers are kept per browser session |
| `PORT` | `8787` | `Dockerfile:28` | Port the image listens on; Render sets it |
| `TWINSPOTTER_PUBLIC_URL` | empty | `cloud/twinspotter_cloud/household.py:182` | Origin used in household confirmation links. Empty: the browser's `Origin`, else the server's URL |
| `TWINSPOTTER_CLIENT_IP_HEADER` | empty (Render: `cf-connecting-ip`) | `cloud/twinspotter_cloud/assistant.py:148` | Header that names the client for every per-client limit. Set it only behind a proxy that overwrites that header |
| `TWINSPOTTER_SYSLOG_HOSTNAME` | `twinspotter-fleet` | `cloud/twinspotter_cloud/integrations.py:42` | Host name in syslog and CEF export lines |
| `TWINSPOTTER_WEBHOOK_DEMO_SINK` | on | `cloud/twinspotter_cloud/webhooks.py:428` | Built-in demo webhook receiver |

## Replay of the simulated week

| Variable | Default | Read by | Effect |
| --- | --- | --- | --- |
| `TWINSPOTTER_REPLAY` | off (image: `1`) | `cloud/twinspotter_cloud/config.py:57` | Seed the simulated week as history ending now, then keep replaying it |
| `TWINSPOTTER_REPLAY_FILE` | `bench/results/showcase_events.jsonl` (image: `/app/data/showcase_events.jsonl`) | `cloud/twinspotter_cloud/config.py:62` | Events file to replay |
| `TWINSPOTTER_REPLAY_SPEED` | `1` | `cloud/twinspotter_cloud/replay.py:97` | Timeline seconds per wall-clock second |
| `TWINSPOTTER_REPLAY_LEAD_HOURS` | `2` | `replay.py:98` | Start of the timeline that is dripped first and left out of the history |
| `TWINSPOTTER_REPLAY_PERIOD_HOURS` | `168` | `replay.py:99` | The timeline repeats this often |
| `TWINSPOTTER_REPLAY_INTERVAL_S` | `5` | `replay.py:100` | How often due events are ingested |
| `TWINSPOTTER_REPLAY_RETENTION_HOURS` | `192` | `replay.py:101` | Replayed events older than this are deleted |
| `TWINSPOTTER_REPLAY_MAX_EVENTS` | `60000` | `replay.py:102` | Cap on stored events |
| `TWINSPOTTER_REPLAY_WAN_OUTAGES` | `3` | `replay.py:103` | Simulated WAN outages per loop, for the delivered-late view |
| `TWINSPOTTER_REPLAY_HEALTH_ISSUES` | on | `replay.py:104` | Scripted witness-health issues in five homes' heartbeats |

## Per-client limits

Each limit counts requests per client per minute and answers 429 with `Retry-After` above it.

| Variable | Default | Read by | Applies to |
| --- | --- | --- | --- |
| `TWINSPOTTER_TRIAGE_PER_MINUTE` | `30` | `cloud/twinspotter_cloud/api.py:101` | Triage writes |
| `TWINSPOTTER_HOUSEHOLD_PER_MINUTE` | `30` | `cloud/twinspotter_cloud/household.py:207` | Issuing and answering household links |
| `TWINSPOTTER_PRIVACY_PER_MINUTE` | `10` | `cloud/twinspotter_cloud/privacy.py:618` | Per-home export and erase |
| `TWINSPOTTER_MCP_PER_MINUTE` | `60` | `cloud/twinspotter_cloud/api.py:118` | `/mcp` |
| `TWINSPOTTER_ASSISTANT_PER_CLIENT_PER_MINUTE` | `5` | `cloud/twinspotter_cloud/assistant.py:98` | Assistant questions |
| `TWINSPOTTER_BUNDLE_PER_MINUTE` | `20` | `cloud/twinspotter_cloud/evidence.py:488` | `POST /v1/bundles/verify` |
| `TWINSPOTTER_SEARCH_PER_MINUTE` | `240` | `cloud/twinspotter_cloud/read_limits.py:31` | `GET /v1/search` |
| `TWINSPOTTER_BUILDINGS_PER_MINUTE` | `120` | `read_limits.py:31` | `GET /v1/buildings` and `/v1/buildings/{id}` together |
| `TWINSPOTTER_WEEKLY_REPORT_PER_MINUTE` | `30` | `read_limits.py:31` | `GET /v1/reports/weekly` |
| `TWINSPOTTER_BUNDLE_READ_PER_MINUTE` | `60` | `read_limits.py:31` | Bundle, manifest and contents reads together |
| `TWINSPOTTER_METRICS_PER_MINUTE` | `60` | `read_limits.py:31` | `GET /metrics` |

## Triage sessions and household links

| Variable | Default | Read by | Effect |
| --- | --- | --- | --- |
| `TWINSPOTTER_TRIAGE_SESSION_TTL_S` | `3600` | `cloud/twinspotter_cloud/api.py:97` | A session's triage is forgotten this long after its last request |
| `TWINSPOTTER_TRIAGE_MAX_SESSIONS` | `500` | `api.py:98` | Sessions kept in memory, least recently used dropped first |
| `TWINSPOTTER_TRIAGE_MAX_ACTIONS` | `200` | `api.py:99` | Triaged incidents per session |
| `TWINSPOTTER_HOUSEHOLD_TTL_H` | `72` | `cloud/twinspotter_cloud/household.py:75` | Hours a household link stays valid |

## Operator assistant

| Variable | Default | Read by | Effect |
| --- | --- | --- | --- |
| `TWINSPOTTER_ASSISTANT_MODEL` | the model in `assistant.py` | `cloud/twinspotter_cloud/assistant.py:93` | Model ID |
| `TWINSPOTTER_ASSISTANT_EFFORT` | `medium` | `assistant.py:100` | Effort sent with every request |
| `TWINSPOTTER_ASSISTANT_MAX_TOKENS` | `4096` | `assistant.py:94` | Output-token cap per model request |
| `TWINSPOTTER_ASSISTANT_MAX_TURNS` | `6` | `assistant.py:95` | Model requests per question |
| `TWINSPOTTER_ASSISTANT_MAX_QUESTION_CHARS` | `500` | `assistant.py:96` | Longest accepted question |
| `TWINSPOTTER_ASSISTANT_MAX_HISTORY` | `6` | `assistant.py:97` | Earlier turns sent with a question |
| `TWINSPOTTER_ASSISTANT_DAILY_LIMIT` | `200` | `assistant.py:99` | Questions per UTC day for the whole deployment, kept in SQLite |

## Retention and witness health

| Variable | Default | Read by | Effect |
| --- | --- | --- | --- |
| `TWINSPOTTER_RETENTION_HEARTBEAT_DAYS` | `7` | `cloud/twinspotter_cloud/privacy.py:261` | Days heartbeats are kept |
| `TWINSPOTTER_RETENTION_INCIDENT_DAYS` | `90` | `privacy.py:262` | Days twin and downgrade events are kept |
| `TWINSPOTTER_RETENTION_READINESS_DAYS` | `30` | `privacy.py:263` | Days readiness reports are kept; the newest of each home is always kept |
| `TWINSPOTTER_RETENTION_INTERVAL_S` | `3600` | `privacy.py:264` | Seconds between retention runs on the timer |
| `TWINSPOTTER_RETENTION_INGEST_INTERVAL_S` | `60` | `privacy.py:265` | Least seconds between retention runs after an ingest |
| `TWINSPOTTER_HEARTBEAT_EXPECTED_S` | `10800` | `cloud/twinspotter_cloud/health.py:98` | Expected seconds between heartbeats (the showcase sends one every 3 h) |
| `TWINSPOTTER_HEALTH_STALE_INTERVALS` | `2` | `health.py:99` | Missed intervals before a home is stale |
| `TWINSPOTTER_BUDGET_CPU_PCT` | `2` | `health.py:100` | Witness CPU budget, percent |
| `TWINSPOTTER_BUDGET_MEM_MB` | `128` | `health.py:101` | Witness memory budget, MB |
| `TWINSPOTTER_HEALTH_MIN_DELIVERY` | `0.9` | `health.py:102` | Least share of expected heartbeats for a healthy home |
| `TWINSPOTTER_DELAY_THRESHOLD_S` | `300` | `cloud/twinspotter_cloud/delivery.py:24` | Seconds after detection beyond which an event counts as delivered late |

## MCP and the dashboard build

| Variable | Default | Read by | Effect |
| --- | --- | --- | --- |
| `TWINSPOTTER_MCP_HTTP` | on | `cloud/twinspotter_cloud/config.py:68` | Serve the read-only MCP tools at `/mcp` |
| `VITE_API_BASE` | empty | `dashboard/src/lib/api.ts:351` | Base URL of the Fleet API, read when the dashboard is built. Empty: same origin |
| `TWINSPOTTER_API` | `http://127.0.0.1:8787` | `dashboard/vite.config.ts:6` | Where `pnpm dev` and `pnpm preview` proxy `/v1` |
