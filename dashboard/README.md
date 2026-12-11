# TwinSpotter Fleet dashboard

Operator dashboard for an ISP network-operations team, with a product landing page in
front of it. It reads everything from the Fleet API (`../cloud`).

- **Landing** (`/`): what TwinSpotter is, an animated floor plan (a twin outside the wall,
  the gateway's range misses it, a mesh node's range catches it; static with reduced
  motion), how it works (Witness, Ready, Fleet), alarm versus "To confirm", the measured
  results labelled "Simulation" (numbers only from `bench/results/summary.md`, evaluation
  seeds 4000-4149), their limits, and how they were measured.
- **How it works** (`/how-it-works`, outside the dashboard frame like the landing page; linked
  from the landing hero and the dashboard header): an architecture diagram drawn as inline SVG
  (`src/components/architecture-diagram.tsx`; a wide drawing from 1024 px, a stacked one below),
  the notice and alarm tiers with the four kinds of evidence, the alarm and notice tables and the
  pooled benign line copied from `bench/results/summary.md` (simulation, seeds 4000-4149), what is
  proven, unproven and not covered, and links to the report and the fleet. The text and figures are
  in `src/lib/how-it-works.ts`; `tests/how-it-works.test.tsx` renders the page and fails if a
  figure no longer matches the report.

The dashboard has three views:

- **Fleet** (`/fleet`): homes protected, open incidents (alarms and warnings), notices to
  confirm, active campaigns (confirmed only, with the count of unconfirmed ones), homes ready
  for WPA3-only, median readiness, the readiness distribution, the ranked device models
  that block WPA3-only, every home (search by home or building, status filter pills,
  12 per page, with a "To confirm" column), the recent-events list and the latest
  incidents with an All / Alarms / Warnings / To confirm filter (`/v1/incidents?kind=`).
- **Home** (`/homes/:homeId`): a searchable home picker (home or building), incident timeline with a kind badge per event (alarm,
  warning, or "To confirm" for a notice; an escalated notice is marked); for the selected
  incident, which witness heard the transmitter and which did not, and each check's
  observed value against the learned profile; the plain-language explanation with an
  English / Hindi / Tamil switch and a note for each newer check; the device readiness
  table; the migration plan, whose last step can be "Turn on Transition Disable".
- **Triage** (on the Home view and in the Fleet view's latest incidents). Pill buttons answer an
  incident: **Known neighbour** (notices only: adds the BSSID to the home's allowlist and
  closes the notice), **Acknowledge** (stays open, marked as being handled) and **Resolve**
  (closes it). Each opens a confirm popover with a short note field; **Reopen** undoes a
  decision. On the Home view the buttons sit under the selected timeline entry. The change
  shows at once (optimistic), every query refetches when the API answers, and a Sonner toast
  offers Undo for ten seconds. State badges read Acknowledged, Resolved, Known neighbour, or
  "Known neighbour · allowlisted" for a later notice that the allowlist suppresses. New
  replayed notices keep arriving as open.
- **Allowlist** panel (Home view, right column): the BSSIDs that sync back to the gateway as
  `known_neighbours` (from `GET /v1/homes/{id}/allowlist`), each with who added it, when and
  the note, entries revoked by a later alarm struck through, the version, and the exact
  payload the gateway would receive. The sync is simulated.
- **Migration what-if** panel (Home view, under the plan; `src/components/migration-whatif.tsx`). Pill tabs for
  the target configurations (current mode, WPA3 transition, WPA3 Compatibility Mode, WPA3-only, Wi-Fi 7 multi-link)
  with the blocked count on each tab. For the selected target: the TR-181 `ModeEnabled` value, fine / degraded /
  blocked counts, whether the home could move with no device blocked, the rule, and one row per device with its
  result, the capabilities it lacks, the reason and any note; a result the data cannot settle carries a dashed
  "low confidence" or "medium confidence" badge (for example RSN Override support in Compatibility Mode, or SAE in
  a WPA2-only home). **Export USP plan** opens the dry-run TR-369 USP `Set` operations
  (`GET /v1/homes/{id}/plan/usp`) for the migration plan or for the selected target: the operations as a list,
  the manual steps, and the full JSON with a **Copy JSON** button. Labelled as simulated data and as a dry run:
  nothing is sent to a gateway. Data from `GET /v1/homes/{id}/whatif`; rules in `../cloud/README.md`.
- **Ready for each target** panel (Fleet view, under the blocking models): per target, homes that could switch
  today with no device blocked (bar and count out of homes with a report), the two device models that block it
  most, homes with a single blocker, homes blocked only where SAE support is not visible, and for Compatibility
  Mode and Wi-Fi 7 how many devices are uncertain or lose multi-link. From `GET /v1/fleet/whatif?limit=3`.
- **Campaigns** (`/campaigns`): homes that saw the same transmitter, with a per-home
  timeline (notices drawn as grey squares) and a 6 h / 24 h / 72 h correlation window
  switch. Each campaign is marked confirmed (an alarm or warning in some home) or
  unconfirmed (notices only); homes that only saw notices are marked "To confirm".
- **Integrations** (`/integrations`): export buttons for OCSF, CEF, syslog and JSON Lines with
  the kind and time-window filters, and a preview of the first record or lines
  (`GET /v1/incidents/export`); the webhook destinations as the server reports them (secrets
  and URL paths redacted), how a receiver checks the signature, and the deliveries to the
  built-in demo sink as they arrive (polled every 4 s), each with its attempts (a simulated
  503 shows a retry) and "Signature valid" once the sink has checked it (`GET /v1/webhooks`);
  and the delivered-late summary with the replay's simulated WAN outages
  (`GET /v1/fleet/delivery`). Downloads go through `fetch` with the session header, so this
  browser's triage shows in the exported status fields.
- **Health** (`/health`): witness health and coverage posture from `GET /v1/fleet/health`. Six
  figures (healthy, degraded and stale homes; heartbeat delivery over 24 h with the 7-day rate;
  witnesses online of installed; homes over budget); a table of the homes with an issue, sortable
  by home, health, missing witnesses, heartbeats received, CPU and since, with one badge per
  reason (the detail in the tooltip); the cost of the witness on each gateway as one dot per home
  on a CPU and a memory scale with the budget as a dashed line, and the note that the figures are
  values reported by the simulated gateways, measured on a laptop; the coverage posture: homes per
  deployment tier as bars with the benchmark's A4 alarm rate under each bar, labelled simulation,
  homes that would gain coverage with one more node (expandable lists of home IDs) and homes
  below their installed tier now; and, in replay mode, the issues the replay scripted into the
  demo. Page code in `src/pages/health.tsx`, types and sorting in `src/lib/health.ts` (tested in
  `tests/health.test.ts`).
- **Witness health** strip (Home view, under the header; `src/components/home-health-strip.tsx`):
  the home's health and reasons, the last seven days of heartbeats as ticks (amber when a witness
  was missing, red when over budget, a dashed outline over a gap), heartbeats received of expected,
  and the deployment tier with the A4 alarm rate in simulation and the rate with one more node.
  A "Scripted" badge marks a home whose issue the replay scripted. From `GET /v1/homes/{id}/health`.
- **Delivered late** badge: on the Fleet incident list, the recent-events list and the Home
  timeline, for events that reached the Fleet service more than 5 minutes after detection
  (`delayed` from the API). The tooltip gives both times. The detection is unchanged; the
  gateway was offline and sent its queue later.

**Live updates.** Every view polls the API every 12 s and pauses while the tab is hidden.
The recent-events list reads `GET /v1/feed?limit=12` when `GET /v1/health` carries a
`replay` field (an API without it has no feed), and falls back to `/v1/incidents?limit=12`
otherwise or on a 404. The header shows "Live · simulated replay" when health reports
`replay: true`, otherwise "Snapshot". Events that arrive with a poll slide into the list,
and each new alarm raises a toast with a link to its home.

**Triage on the public demo.** The hosted API is read-only. The dashboard keeps a random
session id in `localStorage` and sends it as `X-TwinSpotter-Session` on every request; in
read-only mode the API keeps that session's triage in memory for an hour and shows it to that
browser only, so each visitor can try triage without changing what others see. Popovers,
toasts and the Allowlist panel say so. Against an API that is not read-only, triage is shared
by every operator. There is no login (see `../cloud/README.md`).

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
`chart` component, NumberFlow, motion, Sonner (through the shadcn `sonner` component), the
shadcn `popover` (Base UI) for triage confirmations,
the shadcn `combobox` for the home picker, react-router. The assistant panel is composed from the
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

- **Look**: warm light-grey canvas (`#EFEFEE`) with white panels at a 24 px radius and
  almost no shadow, near-black ink and mid-grey secondary text. Primary buttons are black
  pills, secondary buttons 6 % black pills; filters are pill tabs on a grey track.
- **Colour**: nearly monochrome with one accent, signal blue, used for witness range,
  selection, focus and readiness bars (the readiness chart is a single-hue blue ramp).
  Status colours carry meaning only: alarm red, warning amber, OK green. A notice
  ("To confirm") is never red: it uses a dashed neutral badge and panel. Light only; the
  earlier dark mode and its toggle were removed.
- **Typography**: Nunito (800-900, tight tracking) for headings and big numbers, Geist for
  interface text, Geist Mono for identifiers (home IDs, BSSIDs, fingerprints, device IDs)
  and measured values, IBM Plex Sans Devanagari for Hindi and Noto Sans Tamil for Tamil.
  All bundled through Fontsource; nothing loads from a CDN. Tabular figures on.
- **Motion**: one standout moment per page. Landing: the floor-plan story (motion). Fleet:
  headline figures count up and roll when a poll changes them (NumberFlow); new events slide
  into the recent-events list. Campaigns: a slow pulse on active confirmed campaigns. Home:
  none. All of it is off with reduced motion. Toasts use Sonner.
- **Honesty labels**: a "Simulated data" label in the header and a footer note on every
  page; the landing page labels its results "Simulation" and states their limits; every
  time is UTC.

Section headings inside the explanation card ("What happened", "What it means", and so
on) are English interface labels; the explanation text itself comes from the API in the
chosen language.
