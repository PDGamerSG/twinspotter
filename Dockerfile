# One image: the fleet API also serves the built dashboard.

FROM node:24-slim AS dashboard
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
COPY --from=dashboard /app/dashboard/dist site/

ENV TWINSPOTTER_DB=/tmp/fleet.db \
    TWINSPOTTER_STATIC_DIR=/app/site \
    TWINSPOTTER_READ_ONLY=1

# The database is rebuilt from the simulated demo events on every start.
CMD ["sh", "-c", "python -m twinspotter_cloud seed data/demo_events.jsonl --reset && exec python -m twinspotter_cloud serve --host 0.0.0.0 --port ${PORT:-8787}"]
