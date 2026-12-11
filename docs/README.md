# Documentation

Where to find each part of the TwinSpotter documentation. Everything here describes the repository as it is. Statements cite the files they come from, and every result is labelled as simulation or laptop measurement.

## Start here

| Document | What it covers |
| --- | --- |
| [README](../README.md) | What TwinSpotter is, the team, the live link, how it works, results and the quick start |
| [Judge guide](../JUDGING.md) | Each review area mapped to a file, a command and the expected result |
| [User guide](user-guide.md) | Each page of the site and what it shows |
| [Troubleshooting](TROUBLESHOOTING.md) | Setup, run, Docker and deploy problems |

## Suggested reading order

1. [README](../README.md): what TwinSpotter does and the "How it works" diagram.
2. [User guide](user-guide.md): try the live site page by page.
3. [Architecture](ARCHITECTURE.md): how the parts connect and what is not built yet.
4. [Benchmark report](../bench/results/summary.md): how the results were measured, and their limits.
5. [Threat model](security/threat-model.md): what is protected, and the gaps.

## Reference

| Document | What it covers |
| --- | --- |
| [Architecture](ARCHITECTURE.md) | The parts, outside systems, one event step by step, the data model and the deployment |
| [Configuration](CONFIGURATION.md) | Every environment variable, its default and what reads it |
| [HTTP API](api/README.md) | Every route of the Fleet service and the twelve MCP tools |
| [Deployment](operations/deployment.md) | The image, Render and the checks after a deploy |
| [Threat model](security/threat-model.md) | What is stored and sent, the controls in the code, and the gaps |
| [Test plan](testing/test-plan.md) | The test suites, what they cover and what CI runs |
| [Glossary](glossary.md) | Wi-Fi and operator terms used in the code and the docs |

## Inside each part

| Document | What it covers |
| --- | --- |
| [edge/README.md](../edge/README.md) | Install, simulate a home, run the engine on captures, the uplink, the TR-181 reader, device pseudonyms, the benchmark and the engine modules |
| [cloud/README.md](../cloud/README.md) | Seeding, every route in detail, notices and alarms, triage, household confirmation, replay, what-if and USP plans, the assistant, translation, MCP, integrations, privacy, witness health, evidence bundles, metrics and search |
| [dashboard/README.md](../dashboard/README.md) | Every view and panel, install and run, and the design choices |
| [bench/results/summary.md](../bench/results/summary.md) | The evaluation protocol, results, failures, ablations, resource use and simulator limits |
| [bench/results/showcase.md](../bench/results/showcase.md) | How the simulated week on the live demo was made and what is in it |

Screenshots are in [images/](images/). Earlier screenshots are kept in [screenshots/](screenshots/).
