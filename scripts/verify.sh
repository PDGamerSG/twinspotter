#!/usr/bin/env bash
# Run every check CI runs (.github/workflows/ci.yml), in the same order, from a clean checkout:
#
#   scripts/verify.sh
#   SKIP_DOCKER=1 scripts/verify.sh     # skip the Docker image check
#
# Needs Python 3.13 and uv, Node.js 24 and pnpm 10, and Docker for the last step.
# No API keys are needed: the assistant and machine translation stay off without them.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"

step() { printf '\n==> %s\n' "$*"; }
pass() { printf 'PASS  %s\n' "$*"; }

step "Python environment (.venv, Python 3.13)"
[ -x .venv/bin/python ] || uv venv .venv --python 3.13
uv pip install --quiet --python .venv/bin/python -e edge -e sim -e "cloud[test]" pytest
pass "python install"

step "Edge engine, simulator and benchmark tests (CI job: edge)"
.venv/bin/python -m pytest edge/tests sim/tests bench/tests -q
pass "edge"

step "Fleet cloud tests (CI job: cloud)"
(cd cloud && ../.venv/bin/python -m pytest -q)
pass "cloud"

step "Dashboard: install, lint, build and unit tests (CI job: dashboard)"
(cd dashboard && pnpm install --frozen-lockfile && pnpm lint && pnpm build && pnpm test)
pass "dashboard"

if [ "${SKIP_DOCKER:-0}" != "1" ]; then
  step "Docker image builds and serves /v1/health (CI job: docker)"
  docker build -q -t twinspotter:verify .
  docker rm -f twinspotter-verify >/dev/null 2>&1 || true
  trap 'docker rm -f twinspotter-verify >/dev/null 2>&1 || true' EXIT
  docker run -d --name twinspotter-verify --env-file .env.example -p 8765:8787 twinspotter:verify >/dev/null
  ok=0
  for _ in $(seq 1 60); do
    if curl -sf http://localhost:8765/v1/health; then ok=1; break; fi
    sleep 2
  done
  [ "$ok" = 1 ] || { docker logs twinspotter-verify; exit 1; }
  echo
  curl -sf -o /dev/null http://localhost:8765/
  pass "docker /v1/health and the dashboard at /"
fi

printf '\nAll checks passed.\n'
