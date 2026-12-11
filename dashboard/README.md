# TwinSpotter Fleet dashboard

Operator dashboard for an ISP network-operations team. It reads everything from the
Fleet API (`../cloud`) and has three views:

- **Fleet** (`/fleet`): homes protected, open incidents (alarms and warnings), notices to
  confirm, active campaigns (confirmed only, with the count of unconfirmed ones), homes ready
  for WPA3-only, median readiness, the readiness distribution, the ranked device models
  that block WPA3-only, every home (with a "To confirm" column), and the latest incidents
  with an All / Alarms / Warnings / To confirm filter (`/v1/incidents?kind=`).
- **Home** (`/homes/:homeId`): incident timeline with a kind badge per event (alarm,
  warning, or "To confirm" for a notice; an escalated notice is marked); for the selected
  incident, which witness heard the transmitter and which did not, and each check's
  observed value against the learned profile; the plain-language explanation with an
  English / Hindi / Tamil switch and a note for each newer check; the device readiness
  table; the migration plan, whose last step can be "Turn on Transition Disable".
- **Campaigns** (`/campaigns`): homes that saw the same transmitter, with a per-home
  timeline (notices drawn as grey squares) and a 6 h / 24 h / 72 h correlation window
  switch. Each campaign is marked confirmed (an alarm or warning in some home) or
  unconfirmed (notices only); homes that only saw notices are marked "To confirm".

A **notice** is a new network with a home's name and a BSSID that is not the home's, with
no sign of harm (see `../cloud/README.md`, "Notices and alarms"). It is never shown in the
alarm colour: "To confirm" uses a dashed neutral badge.

Two optional features follow what the API reports, so the dashboard needs no settings of
its own:

- **Operator assistant** (side sheet, opened from "Ask the assistant" in the header on
  every view). A language-model operator assistant on the Claude API that answers from
  read-only fleet queries. The button appears only when `GET /v1/assistant/status`
  reports `enabled: true` (the API has `ANTHROPIC_API_KEY`). The panel shows the model,
  the questions left today, four suggested questions built from the current data, and an
  answer-language picker. Each answer has a collapsed "Grounded in fleet data" list of
  the queries it used (tool, arguments, short result). Limit and service errors show as
  an alert in the thread. `?assistant=open` on any URL opens the panel on load.
- **More explanation languages.** The Home view's language switch always offers English,
  हिन्दी and தமிழ் (fixed templates). When `GET /v1/explain/languages` reports machine
  translation (the API has `SARVAM_API_KEY`), a "More languages" menu adds Bengali,
  Telugu, Marathi, Kannada, Malayalam, Gujarati, Punjabi and Odia under a "Machine
  translated" heading. A machine-translated explanation carries a "Machine translated"
  badge; if the API withheld the translation because an identifier or number changed,
  the card shows the English text under a "Translation withheld" notice with the reason.

Stack: Vite, React 19, TypeScript, Tailwind CSS 4, shadcn/ui (Base UI primitives,
installed with `shadcn` CLI into `src/components/ui`), recharts through the shadcn
`chart` component, NumberFlow, react-router. The assistant panel is composed from the
shadcn chat primitives that the AI Elements Base UI patterns use (`sheet`,
`message-scroller`, `message`, `bubble`, `trace`, `input-group`), installed with the
shadcn CLI and styled by the same tokens as the rest of the dashboard.

## Install

Use pnpm. (On this machine a global npm `allow-scripts` setting makes `npm install`
fail inside a project; pnpm is not affected.)

```bash
cd "/Users/admin/Data/Hackathon Project/Nokia Ideathon/twinspotter/dashboard"
pnpm install
```

## Run

Start the API first (see `../cloud/README.md`), then:

```bash
# terminal 1: API on 8787, with the development seed loaded
cd "/Users/admin/Data/Hackathon Project/Nokia Ideathon/twinspotter/cloud"
../.venv/bin/python -m twinspotter_cloud devseed --out data/dev_events.jsonl
../.venv/bin/python -m twinspotter_cloud seed data/dev_events.jsonl --reset
../.venv/bin/python -m twinspotter_cloud serve --port 8787

# terminal 2: dashboard on 5273
cd "/Users/admin/Data/Hackathon Project/Nokia Ideathon/twinspotter/dashboard"
pnpm dev
# open http://127.0.0.1:5273/fleet
```

The dev server proxies `/v1` to `http://127.0.0.1:8787`. Set `TWINSPOTTER_API` to point
the proxy elsewhere, or `VITE_API_BASE` at build time to call an API directly.

## Build and type-check

```bash
pnpm build          # tsc -b, then vite build into dist/
pnpm preview        # serves dist/ on 5273 with the same /v1 proxy
```

## Design choices

- **Palette**: cool slate neutrals (hue 250) and a petrol-blue signal colour as primary,
  chosen to read as calm infrastructure rather than as an alert board. Three status
  colours carry meaning only: critical red, warning amber, OK green. The readiness chart
  uses a single-hue petrol ramp (light = low score, dark = high). Dark mode uses a
  deep navy-slate base with a brighter cyan primary. Tokens live in `src/index.css`;
  status colours are also `Badge` variants (`critical`, `warning`, `ok`, `info`).
- **Typography**: IBM Plex Sans for interface text, IBM Plex Mono for identifiers
  (home IDs, BSSIDs, fingerprints, device IDs) and measured values so they can be
  compared by eye, IBM Plex Sans Devanagari for Hindi and Noto Sans Tamil for Tamil.
  Fonts are bundled through Fontsource; nothing loads from a CDN. Tabular figures on.
- **Radius**: 4 px on cards and controls, 2 to 3 px on badges and small elements. Hard
  edges and hairline borders, as in an operations console. Base style: shadcn `mira`
  (compact controls, dense tables), then re-themed.
- **Motion**: one animated moment per page. Fleet: the headline figures count up once
  (NumberFlow). Campaigns: a slow pulse on campaigns that are still active (disabled
  with reduced motion). Home: none. The assistant sheet uses the stock sheet slide and
  a shimmer on the "Querying fleet data" line while a question runs; both are component
  defaults, and the shimmer is off with reduced motion.
- **Honesty labels**: a "Simulated data" badge in the header and a footer note on every
  page; every time is UTC; "open" and "active" are defined in the footer.
- Theme: the header button or the `D` key switches light and dark.

Section headings inside the explanation card ("What happened", "What it means", and so
on) are English interface labels; the explanation text itself comes from the API in the
chosen language.
