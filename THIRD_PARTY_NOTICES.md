# Third-party notices

Third-party code, fonts, icons and services that TwinSpotter uses, and their licenses. Licenses were read from each package's metadata (`package.json` in `dashboard/node_modules`, the `dist-info` metadata of the Python packages). Each component keeps its own license; the TwinSpotter code itself is under the terms in [LICENSE](LICENSE).

## Bundled into the dashboard

The dashboard build (`dashboard/dist`, served by the Docker image) includes these fonts and libraries.

| Component | How it is used | License |
| --- | --- | --- |
| Nunito (`@fontsource-variable/nunito`) | Headings, self-hosted from the bundle (`dashboard/src/index.css`) | OFL-1.1 |
| Geist and Geist Mono (`@fontsource-variable/geist`, `@fontsource-variable/geist-mono`) | Body text and identifiers, self-hosted | OFL-1.1 |
| IBM Plex Sans Devanagari (`@fontsource/ibm-plex-sans-devanagari`) | Hindi explanations, self-hosted | OFL-1.1 |
| Noto Sans Tamil (`@fontsource/noto-sans-tamil`) | Tamil explanations, self-hosted | OFL-1.1 |
| Hugeicons free icons (`@hugeicons/core-free-icons`, `@hugeicons/react`) | Interface icons | MIT |
| React, React DOM, React Router | Pages and routing | MIT |
| Base UI (`@base-ui/react`) and shadcn/ui components | Accessible primitives and the components copied into `dashboard/src/components/ui` | MIT |
| Tailwind CSS, tw-animate-css | Styling | MIT |
| recharts | Charts | MIT |
| NumberFlow (`@number-flow/react`) | Animated figures | MIT |
| motion | Animation | MIT |
| Sonner | Toasts | MIT |
| cmdk | Command menu | MIT |
| class-variance-authority | Component variants | Apache-2.0 |

## Python packages

| Component | How it is used | License |
| --- | --- | --- |
| Scapy | Frame parsing on the edge, capture writing in the simulator | GPL-2.0-only |
| NumPy | Radio model in the simulator | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 |
| FastAPI | Fleet HTTP API | MIT |
| Uvicorn | HTTP server | BSD-3-Clause |
| Pydantic | Request validation | MIT |
| MCP Python SDK (`mcp`) | MCP server, stdio and streamable HTTP | MIT |
| Anthropic Python SDK (`anthropic`) | Optional operator assistant | Apache-2.0 |
| httpx2 | Calls to the translation service | BSD-3-Clause |
| python-multipart | Evidence bundle uploads | Apache-2.0 |

## Outside services

Called only when their keys are set. Neither key is in the repository.

| Service | Data sent | Read by |
| --- | --- | --- |
| Claude API (Anthropic) | The operator's question and the results of read-only fleet queries | `cloud/twinspotter_cloud/assistant.py`, with `ANTHROPIC_API_KEY` |
| Sarvam translate API | The English explanation text, with identifiers masked before sending | `cloud/twinspotter_cloud/translate.py`, with `SARVAM_API_KEY` |
