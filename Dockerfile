# One image: the fleet API also serves the built dashboard.

FROM node:25-slim AS dashboard
WORKDIR /app/dashboard
RUN npm install -g pnpm@10
COPY dashboard/package.json dashboard/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY dashboard/ ./
RUN pnpm build

FROM python:3.13-slim
WORKDIR /app
COPY cloud/ cloud/
RUN pip install --no-cache-dir ./cloud
COPY bench/results/demo_events.jsonl data/demo_events.jsonl
COPY bench/results/showcase_events.jsonl data/showcase_events.jsonl
COPY --from=dashboard /app/dashboard/dist site/
COPY bench/results/summary.md site/benchmark-summary.txt

ENV TWINSPOTTER_DB=/tmp/fleet.db \
    TWINSPOTTER_STATIC_DIR=/app/site \
    TWINSPOTTER_READ_ONLY=1 \
    TWINSPOTTER_REPLAY=1 \
    TWINSPOTTER_REPLAY_FILE=/app/data/showcase_events.jsonl

# All data is simulated. With replay on (the default here) the service re-seeds the showcase week on
# every start and keeps replaying it; with TWINSPOTTER_REPLAY=0 it loads the 20-home demo file once.
CMD ["sh", "-c", "case \"$TWINSPOTTER_REPLAY\" in 1|true|yes|on) ;; *) python -m twinspotter_cloud seed data/demo_events.jsonl --reset ;; esac; exec python -m twinspotter_cloud serve --host 0.0.0.0 --port ${PORT:-8787}"]
