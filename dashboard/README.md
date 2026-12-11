# TwinSpotter Fleet dashboard

Operator dashboard for an ISP network-operations team. It reads everything from the
Fleet API (`../cloud`) and has three views:

- **Fleet** (`/fleet`): homes protected, open incidents, active campaigns, homes ready
  for WPA3-only, median readiness, the readiness distribution, the ranked device models
  that block WPA3-only, every home, and the latest incidents.
- **Home** (`/homes/:homeId`): incident timeline; for the selected incident, which
  witness heard the transmitter and which did not, and each check's observed value
  against the learned profile; the plain-language explanation with an English / Hindi /
  Tamil switch; the device readiness table; the migration plan.
- **Campaigns** (`/campaigns`): homes that saw the same transmitter, with a per-home
  timeline and a 6 h / 24 h / 72 h correlation window switch.

Stack: Vite, React 19, TypeScript, Tailwind CSS 4, shadcn/ui (Base UI primitives,
installed with `shadcn` CLI into `src/components/ui`), recharts through the shadcn
`chart` component, NumberFlow, react-router.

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
  with reduced motion). Home: none.
- **Honesty labels**: a "Simulated data" badge in the header and a footer note on every
  page; every time is UTC; "open" and "active" are defined in the footer.
- Theme: the header button or the `D` key switches light and dark.

Section headings inside the explanation card ("What happened", "What it means", and so
on) are English interface labels; the explanation text itself comes from the API in the
chosen language.
