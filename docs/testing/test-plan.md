# Test plan

What is tested, how to run it, and what CI runs. Counts are from a run on 11 December 2026 at the commit this document was added in.

## Suites

| Suite | Command (from the repository root) | Tests | What it covers |
| --- | --- | --- | --- |
| Edge, simulator and benchmark | `.venv/bin/python -m pytest edge/tests sim/tests bench/tests -q` | 245 passed | Frame parsing, each witness check, profiles, consensus and the notice and alarm tiers, readiness parsing, contract events, pseudonyms and key rotation, the TR-181 reader, the store-and-forward uplink against a fake cloud, simulator scenarios, benchmark statistics and the showcase week |
| Fleet cloud | `(cd cloud && ../.venv/bin/python -m pytest -q)` | 543 passed | Ingest and contract validation, every route, campaigns, triage and the allowlist, household links, what-if and USP plans, explanations and translation, the assistant with a fake model, MCP over stdio and HTTP, export, webhooks and their SSRF guards, evidence bundles, privacy controls, witness health, metrics, search, rate limits and client keys, replay, and serving the dashboard |
| Dashboard | `(cd dashboard && pnpm test)` | 82 passed | Pure helpers (search, health sorting, evidence, plan and explanation labels, buildings, explorer, session handling), radio-model parity with the simulator, and the "How it works" page, which fails if a figure no longer matches `bench/results/summary.md` |
| Dashboard lint and types | `(cd dashboard && pnpm lint && pnpm build)` | ESLint clean, `tsc -b` clean | Lint rules and type checks of the whole dashboard |
| Docker image | `scripts/verify.sh` (last step) | `/v1/health` answers | The image builds, starts with `.env.example`, serves `/v1/health` and the dashboard at `/` |

`scripts/verify.sh` runs all of these in the order CI runs them and ends with `All checks passed.`

## Tests that guard the published results

- `sim/tests/test_sim_twotier.py::test_earlier_attack_scenarios_are_byte_identical`: attacks A1 to A6 produce byte-for-byte the same captures as in the earlier published run, so their numbers stay comparable.
- `bench/tests/test_bench.py::test_notice_definition_matches_the_cloud`: the benchmark and the cloud count a notice the same way.
- `bench/tests/test_bench.py::test_replay_reproduces_live_decisions` and `test_grid_recording_matches_live_consensus_at_each_threshold`: the threshold search replays the same decisions the live engine makes.
- `dashboard/tests/how-it-works.test.tsx`: the tables on the public "How it works" page match `bench/results/summary.md`.
- `cloud/tests/test_mcp.py`: every place in the dashboard that states the number of MCP tools matches the server.

## CI

`.github/workflows/ci.yml` runs on every pull request and every push to `main`:

| Job | Runs |
| --- | --- |
| `edge` | `pip install -e edge -e sim pytest`, then the edge, simulator and benchmark tests on Python 3.13 |
| `cloud` | `pip install -e "cloud[test]"`, then the cloud tests on Python 3.13 |
| `dashboard` | `pnpm install --frozen-lockfile`, `pnpm lint`, `pnpm build`, `pnpm test` on Node.js 24 |
| `docker` | `docker build`, then `docker run --env-file .env.example` and a poll of `/v1/health` and `/` |
| `gate` | Fails if any job above failed or was cancelled; `main` requires it |

## Not tested

- No test runs on radio hardware or on a gateway; every detection test uses simulator captures or hand-made frames.
- The benchmark itself (`python -m bench.run --eval-seeds 4000-4149`) is not run in CI: it took 11.8 minutes on a 10-CPU laptop (laptop measurement, `bench/results/summary.md`), and its report records timings and the machine, so it is not byte-reproducible.
- No browser end-to-end tests; the dashboard tests cover helpers and one rendered page.
- The calls to the Claude API and the Sarvam API are tested against fakes, not the live services.
