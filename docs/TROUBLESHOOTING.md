# Troubleshooting

Problems the setup makes likely, and their fixes. Commands run from the repository root unless a step says otherwise.

## Setup

| Problem | Cause | Fix |
| --- | --- | --- |
| `npm install` fails in `dashboard/` | The project uses pnpm (`dashboard/pnpm-lock.yaml`), and a global npm `allow-scripts` setting can make `npm install` fail | `cd dashboard && pnpm install --frozen-lockfile` (pnpm 10, Node.js 24, as in CI) |
| `uv venv` picks another Python | uv uses the first Python it finds | `uv venv .venv --python 3.13` (the packages need Python 3.11 or later; CI and the image use 3.13) |
| `ModuleNotFoundError: twinspotter_cloud` or `twinspotter_edge` | The packages are not installed in the virtual environment | `uv pip install --python .venv/bin/python -e edge -e sim -e "cloud[test]" pytest` |

## Running the Fleet service

| Problem | Cause | Fix |
| --- | --- | --- |
| A setting in `.env` has no effect | Nothing loads `.env` by itself | Export the variable in the shell, or use `docker run --env-file` |
| The service fails to open its database | `TWINSPOTTER_DB` is set but empty, or points somewhere the process cannot write | Unset it (the default is `cloud/data/fleet.db`, whose folder is created on first use) or give a writable path |
| `http://127.0.0.1:8787/` shows `{"detail":"Not Found"}` | The API serves the dashboard only when `TWINSPOTTER_STATIC_DIR` points at a build | `(cd dashboard && pnpm build)`, then start the API with `TWINSPOTTER_STATIC_DIR=../dashboard/dist` from `cloud/`, or run `pnpm dev` and open port 5273 |
| The dashboard is empty | Nothing is stored yet | Start with `TWINSPOTTER_REPLAY=1` to replay the simulated week, or seed the development data: `python -m twinspotter_cloud devseed --out data/dev_events.jsonl` then `python -m twinspotter_cloud seed data/dev_events.jsonl --reset` (from `cloud/`, see `cloud/README.md`) |
| `pnpm dev` shows network errors | The dev server proxies `/v1` to `http://127.0.0.1:8787`, and no API runs there | Start the API on 8787 first, or set `TWINSPOTTER_API` to where it runs |
| Port 8787 or 5273 is already in use | Another copy is running (Vite uses `strictPort`) | Stop the other process, or pass `--port` to `serve` and set `TWINSPOTTER_API` to match |
| `POST /v1/events` returns 403 | Read-only mode is on (the Docker image sets `TWINSPOTTER_READ_ONLY=1`) | Run without it, for example `docker run -e TWINSPOTTER_READ_ONLY=0 ...` |
| A request returns 429 | A per-client limit was reached | Wait for the `Retry-After` seconds, or raise the limit (see [CONFIGURATION.md](CONFIGURATION.md)) |
| Behind a proxy, the rate limits count the proxy instead of the visitor | The limits count the last `X-Forwarded-For` entry, which a proxy can rewrite on each request | Set `TWINSPOTTER_CLIENT_IP_HEADER` to a header the proxy sets and overwrites (`cf-connecting-ip` on Render). This was measured on the live demo before the setting was added (`cloud/README.md`, "Which client a limit counts") |
| No "Ask the assistant" button | `ANTHROPIC_API_KEY` is not set, so `GET /v1/assistant/status` reports `enabled: false` | Set the key, or use the dashboard without the assistant |
| Only English, Hindi and Tamil explanations | `SARVAM_API_KEY` is not set | Set the key for the eight machine-translated languages |
| An explanation shows "Translation withheld" | The translation changed an identifier or a number, so the service kept the English text | Expected behaviour; the English text is shown with the reason |
| A machine-translated explanation falls back to English during a burst | The translation provider answered 429 | Retry later; the explanation is labelled when this happens |

## Docker

| Problem | Cause | Fix |
| --- | --- | --- |
| `docker run --env-file .env.example` serves no dashboard | `TWINSPOTTER_STATIC_DIR` was set to an empty value in a copied env file | Leave it commented out, as in `.env.example`; the image sets `/app/site` |
| The container restarts with fresh data | The database lives in `/tmp/fleet.db` and replay re-seeds the simulated week on every start | Expected: the demo keeps no state across restarts |
| `docker build` fails in the dashboard stage | `pnpm install --frozen-lockfile` needs `dashboard/pnpm-lock.yaml` to match `package.json` | Run `pnpm install` in `dashboard/` and commit the updated lockfile |

## Deploy

| Problem | Cause | Fix |
| --- | --- | --- |
| Render shows the custom domain as "Waiting for DNS" after the CNAME is in place | Render had not re-checked the record | Click Verify on the domain in Render; the certificate is issued after verification |
| A change to `plan:` in `render.yaml` does not change the instance | Render did not apply the plan from the Blueprint | Change the instance type on the service's Compute page in Render |
