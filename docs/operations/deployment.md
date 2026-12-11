# Deployment

How the live demo at [twinspotter.pallabdas.me](https://twinspotter.pallabdas.me/) is built and hosted. Everything it serves is simulated data, and it is read-only.

## The image

`Dockerfile` builds one image in two stages:

1. `node:24-slim` installs pnpm 10, runs `pnpm install --frozen-lockfile` and `pnpm build` in `dashboard/`.
2. `python:3.13-slim` installs `cloud/` with pip, copies the built dashboard to `/app/site`, `bench/results/demo_events.jsonl` and `bench/results/showcase_events.jsonl` to `/app/data`, and `bench/results/summary.md` to `/app/site/benchmark-summary.txt`.

The image sets `TWINSPOTTER_DB=/tmp/fleet.db`, `TWINSPOTTER_STATIC_DIR=/app/site`, `TWINSPOTTER_READ_ONLY=1`, `TWINSPOTTER_REPLAY=1` and `TWINSPOTTER_REPLAY_FILE=/app/data/showcase_events.jsonl`. On start, with replay on, the service re-seeds the simulated week as history ending at the current time and keeps replaying it; with `TWINSPOTTER_REPLAY=0` it loads the 20-home demo file once. It listens on `PORT` (default 8787). `.dockerignore` keeps `edge/`, `sim/`, `docs/` and everything in `bench/` except the three files above out of the build context.

```bash
docker build -t twinspotter .
docker run --rm -p 8787:8787 --env-file .env.example twinspotter
curl -s localhost:8787/v1/health
```

CI's `docker` job runs the same three steps on every pull request.

## Render

`render.yaml` describes one Docker web service:

| Setting | Value |
| --- | --- |
| Runtime | Docker, built from `./Dockerfile` |
| Plan and region | `standard`, `singapore` |
| Health check | `/v1/health` |
| Custom domain | `twinspotter.pallabdas.me` |
| Environment | `TWINSPOTTER_READ_ONLY=1`, `TWINSPOTTER_REPLAY=1`, `TWINSPOTTER_REPLAY_FILE=/app/data/showcase_events.jsonl`, `TWINSPOTTER_CLIENT_IP_HEADER=cf-connecting-ip` |
| Secrets | `ANTHROPIC_API_KEY` and `SARVAM_API_KEY` with `sync: false`: set in the Render dashboard, never in the repository |

The service deploys from `main`. Code reaches `main` only through pull requests, and branch protection requires the CI `gate` job. Render's edge is Cloudflare, which is why the client-address header is `cf-connecting-ip` (see `cloud/README.md`, "Which client a limit counts").

Two notes from setting it up: Render showed the custom domain as "Waiting for DNS" until Verify was clicked, and the `plan:` field in `render.yaml` did not change the instance by itself; the instance type was changed on the service's Compute page.

## Endpoints worth checking after a deploy

| URL | Expect |
| --- | --- |
| `/v1/health` | `{"status":"ok","events":…,"replay":true}` |
| `/fleet` | The fleet dashboard with "Live · simulated replay" in the header |
| `/mcp` | The twelve read-only MCP tools (an MCP client lists them) |
| `/benchmark-summary.txt` | The benchmark report |
| `/docs` | The interactive API documentation |
| `POST /v1/events` | 403, because the demo is read-only |
