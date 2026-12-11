import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { ArrowUpRight01Icon } from "@hugeicons/core-free-icons"

import { ExplorerPlan, type WitnessRegion } from "@/components/explorer-plan"
import { Eyebrow, PageHeader } from "@/components/status"
import { Button } from "@/components/ui/button"
import { Slider } from "@/components/ui/slider"
import { Switch } from "@/components/ui/switch"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import {
  BACKGROUND_LOSS,
  DEFAULT_SETTINGS,
  DEVICE_LABEL,
  EDGE_DBM,
  FLAT,
  HOME_AP_POWER_DBM,
  PRESETS,
  VIEW,
  activeWitnesses,
  atVictim,
  evaluate,
  fmtDbm,
  fmtPct,
  radioParams,
  summarise,
  type DeviceId,
  type Hearing,
  type Positions,
  type Settings,
  type WitnessResult,
} from "@/lib/explorer"
import {
  ATTACKER_POWER_RANGE,
  CONSTRUCTION,
  EXPONENT_RANGE,
  MAX_WALL_DB,
  RX_SLOPE_DB,
  SENSITIVITY_DBM,
  SHADOW_SIGMA_DB,
  constructionMidpoints,
  levelGrid,
  pl0Db,
  type Point,
} from "@/lib/radio"
import { usePageTitle } from "@/lib/use-page-title"
import { cn } from "@/lib/utils"

const REPORT_URL = "/benchmark-summary.txt"
const GRID_STEP_M = 0.2
/** Band outside the flat used for the coverage figure, m from the outer wall. */
const BAND_M = 4

const STATE_LABEL: Record<Hearing, string> = {
  hears: "Hears it",
  some: "Some beacons",
  none: "Does not hear",
}

function StatePill({ state }: { state: Hearing }) {
  return (
    <span
      className={cn(
        "inline-flex h-6 items-center rounded-full px-2.5 text-[12px] font-medium whitespace-nowrap",
        state === "hears" && "bg-signal text-white",
        state === "some" &&
          "border border-dashed border-foreground/35 text-foreground",
        state === "none" && "bg-secondary text-muted-foreground"
      )}
    >
      {STATE_LABEL[state]}
    </span>
  )
}

function WitnessRow({
  r,
  variation,
}: {
  r: WitnessResult
  variation: boolean
}) {
  return (
    <li className="grid grid-cols-[1fr_auto] items-center gap-x-3 gap-y-0.5 rounded-2xl bg-muted/70 px-3.5 py-3">
      <span className="text-[14px] font-semibold">{DEVICE_LABEL[r.id]}</span>
      <StatePill state={r.state} />
      <span className="col-span-2 font-mono text-[12.5px] text-muted-foreground">
        {fmtDbm(r.rxDbm)} · {fmtPct(r.p)} of beacons
      </span>
      {variation ? (
        <span className="col-span-2 font-mono text-[11.5px] text-muted-foreground">
          ±{SHADOW_SIGMA_DB} dB: {fmtDbm(r.low.rxDbm)} to {fmtDbm(r.high.rxDbm)}{" "}
          · {fmtPct(r.low.p)} to {fmtPct(r.high.p)}
        </span>
      ) : null}
    </li>
  )
}

function Field({
  label,
  value,
  children,
}: {
  label: string
  value?: React.ReactNode
  children: React.ReactNode
}) {
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-baseline justify-between gap-3">
        <Eyebrow>{label}</Eyebrow>
        {value ? <span className="font-mono text-[12px]">{value}</span> : null}
      </div>
      {children}
    </div>
  )
}

/** Share of plan positions just outside the flat from which a twin is heard: by the gateway, and by any witness. */
function coverage(
  regions: WitnessRegion[]
): { gateway: number; any: number } | null {
  if (!regions.length) return null
  const g = regions[0].grid
  let total = 0
  let gw = 0
  let any = 0
  for (let j = 0; j < g.ny; j++) {
    const y = g.y0 + j * g.step
    for (let i = 0; i < g.nx; i++) {
      const x = g.x0 + i * g.step
      const dx = Math.max(0 - x, 0, x - FLAT.width)
      const dy = Math.max(0 - y, 0, y - FLAT.height)
      const d = Math.hypot(dx, dy)
      if (d <= 0 || d > BAND_M) continue
      total++
      const k = j * g.nx + i
      const heardGw = regions[0].grid.values[k] >= EDGE_DBM
      if (heardGw) gw++
      if (heardGw || regions.some((r) => r.grid.values[k] >= EDGE_DBM)) any++
    }
  }
  return { gateway: gw / total, any: any / total }
}

export function ExplorerPage() {
  usePageTitle("Blind-spot explorer")
  const [settings, setSettings] = React.useState<Settings>({
    ...DEFAULT_SETTINGS,
    ...PRESETS[0].settings,
  })
  const [positions, setPositions] = React.useState<Positions>(
    PRESETS[0].positions
  )
  const [presetId, setPresetId] = React.useState<string | null>(PRESETS[0].id)
  const [selected, setSelected] = React.useState<DeviceId>("twin")

  const set = <K extends keyof Settings>(k: K, v: Settings[K]) =>
    setSettings((s) => ({ ...s, [k]: v }))
  const params = React.useMemo(() => radioParams(settings), [settings])
  const results = React.useMemo(
    () => evaluate(params, positions, settings),
    [params, positions, settings]
  )
  const victim = React.useMemo(
    () => atVictim(params, positions, settings),
    [params, positions, settings]
  )
  const text = summarise(results)

  // Hearing regions depend on each witness's position and the settings, not on where the twin is.
  const { gateway: gwPos, node1: n1Pos, node2: n2Pos } = positions
  const regions = React.useMemo<WitnessRegion[]>(() => {
    const pos = { gateway: gwPos, node1: n1Pos, node2: n2Pos }
    return activeWitnesses(settings.nodes).map((id) => ({
      id,
      grid: levelGrid(
        params,
        pos[id],
        settings.twinPowerDbm,
        VIEW,
        GRID_STEP_M
      ),
    }))
  }, [params, gwPos, n1Pos, n2Pos, settings.nodes, settings.twinPowerDbm])
  const cover = React.useMemo(() => coverage(regions), [regions])

  const move = React.useCallback((id: DeviceId, p: Point) => {
    setPresetId(null)
    setPositions((s) =>
      s[id][0] === p[0] && s[id][1] === p[1] ? s : { ...s, [id]: p }
    )
  }, [])

  const applyPreset = (id: string) => {
    const p = PRESETS.find((x) => x.id === id)
    if (!p) return
    setPositions(p.positions)
    setSettings((s) => ({ ...s, ...p.settings }))
    setPresetId(id)
    setSelected("twin")
  }

  const movable: DeviceId[] = [
    "twin",
    "victim",
    ...activeWitnesses(settings.nodes),
  ]
  const walls = constructionMidpoints(settings.construction)
  const preset = PRESETS.find((p) => p.id === presetId)

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Blind-spot explorer"
        description="Place a twin in or around a simulated flat and see which of the home's witnesses would hear its beacons: the gateway alone, or a mesh node as well."
      >
        <span className="inline-flex h-7 items-center rounded-full border border-dashed border-foreground/30 px-3 text-[12px] font-medium">
          Illustrative · mean model
        </span>
      </PageHeader>

      <div className="flex flex-col gap-2">
        <Eyebrow>Presets</Eyebrow>
        <div className="flex flex-wrap gap-2">
          {PRESETS.map((p) => (
            <Button
              key={p.id}
              size="sm"
              variant={presetId === p.id ? "default" : "secondary"}
              aria-pressed={presetId === p.id}
              onClick={() => applyPreset(p.id)}
            >
              {p.label}
            </Button>
          ))}
        </div>
      </div>

      <div className="grid items-start gap-4 lg:grid-cols-[minmax(0,1.55fr)_minmax(320px,1fr)]">
        <section
          aria-labelledby="plan-title"
          className="flex flex-col gap-3 panel p-3 sm:p-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 px-1">
            <h2
              id="plan-title"
              className="font-display text-[20px] leading-none"
            >
              Simulated flat
            </h2>
            <ToggleGroup
              size="sm"
              value={[selected]}
              onValueChange={(v) => v[0] && setSelected(v[0] as DeviceId)}
              aria-label="Device to move"
            >
              {movable.map((id) => (
                <ToggleGroupItem key={id} value={id}>
                  {DEVICE_LABEL[id]}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
          </div>
          <div className="overflow-hidden rounded-3xl bg-background/60">
            <ExplorerPlan
              params={params}
              positions={positions}
              results={results}
              regions={regions}
              variation={settings.variation}
              selected={selected}
              onSelect={setSelected}
              onMove={move}
            />
          </div>
          <p className="px-1 text-[12.5px] text-muted-foreground">
            Drag a device, or tap the plan to move the selected one there. With
            a keyboard, Tab to a device and use the arrow keys (25 cm; with
            Shift, 1 m). For a twin at {settings.twinPowerDbm} dBm placed
            anywhere on the plan:{" "}
            <span className="font-medium text-foreground">grey</span>, the
            gateway would hear it;{" "}
            <span className="font-medium text-signal">blue</span>, the gateway
            would not and a mesh node would; unshaded, no witness would. Each
            edge is where a witness's mean level falls to {SENSITIVITY_DBM} dBm
            (half the beacons): dashed grey for the gateway, blue for the nodes.
            {settings.variation
              ? ` Dotted edges: the same with ${SHADOW_SIGMA_DB} dB of shadowing either way.`
              : ""}
          </p>
          {preset ? <p className="px-1 text-[12.5px]">{preset.note}</p> : null}
        </section>

        <div className="flex flex-col gap-4">
          <section
            aria-labelledby="who-title"
            className="flex flex-col gap-3 panel p-4 sm:p-5"
          >
            <h2
              id="who-title"
              className="font-display text-[20px] leading-none"
            >
              Who hears the twin
            </h2>
            <p aria-live="polite" className="text-[15px] leading-snug">
              {text.heard} <span className="font-semibold">{text.verdict}</span>
            </p>
            <ul className="flex flex-col gap-2">
              {results.map((r) => (
                <WitnessRow key={r.id} r={r} variation={settings.variation} />
              ))}
            </ul>
            {cover ? (
              <p className="text-[13px] text-muted-foreground">
                Within {BAND_M} m outside the outer wall, a twin at{" "}
                {settings.twinPowerDbm} dBm is heard from{" "}
                <span className="font-mono text-foreground">
                  {Math.round(cover.gateway * 100)}%
                </span>{" "}
                of positions by the gateway alone
                {settings.nodes ? (
                  <>
                    {" "}
                    and from{" "}
                    <span className="font-mono text-foreground">
                      {Math.round(cover.any * 100)}%
                    </span>{" "}
                    with {settings.nodes === 1 ? "node 1" : "both nodes"}
                  </>
                ) : null}
                .
              </p>
            ) : null}
            <p className="text-[13px] text-muted-foreground">
              At the victim: twin {fmtDbm(victim.twin)}, strongest home access
              point {fmtDbm(victim.home)} (home access points at{" "}
              {HOME_AP_POWER_DBM} dBm). In the simulator a victim moves to a
              twin only when the twin is the stronger signal.
            </p>
          </section>

          <section
            aria-labelledby="ctl-title"
            className="flex flex-col gap-5 panel p-4 sm:p-5"
          >
            <h2
              id="ctl-title"
              className="font-display text-[20px] leading-none"
            >
              Layout and radio
            </h2>
            <Field label="Mesh nodes">
              <ToggleGroup
                size="sm"
                value={[String(settings.nodes)]}
                onValueChange={(v) => {
                  if (!v[0]) return
                  const n = Number(v[0]) as 0 | 1 | 2
                  set("nodes", n)
                  if (!movable.slice(0, 3 + n).includes(selected))
                    setSelected("twin")
                }}
                aria-label="Mesh nodes"
              >
                {["0", "1", "2"].map((n) => (
                  <ToggleGroupItem key={n} value={n} className="min-w-12">
                    {n}
                  </ToggleGroupItem>
                ))}
              </ToggleGroup>
            </Field>
            <Field
              label="Twin transmit power"
              value={`${settings.twinPowerDbm} dBm`}
            >
              <Slider
                value={[settings.twinPowerDbm]}
                min={ATTACKER_POWER_RANGE[0]}
                max={ATTACKER_POWER_RANGE[1]}
                step={1}
                onValueChange={(v) =>
                  set("twinPowerDbm", Array.isArray(v) ? v[0] : v)
                }
                aria-label="Twin transmit power, dBm"
              />
            </Field>
            <Field
              label="Path-loss exponent"
              value={settings.exponent.toFixed(2)}
            >
              <Slider
                value={[settings.exponent]}
                min={EXPONENT_RANGE[0]}
                max={EXPONENT_RANGE[1]}
                step={0.05}
                onValueChange={(v) =>
                  set("exponent", Array.isArray(v) ? v[0] : v)
                }
                aria-label="Path-loss exponent"
              />
            </Field>
            <div className="grid grid-cols-2 gap-4">
              <Field label="Walls">
                <ToggleGroup
                  size="sm"
                  value={[settings.construction]}
                  onValueChange={(v) =>
                    v[0] &&
                    set("construction", v[0] as Settings["construction"])
                  }
                  aria-label="Wall construction"
                >
                  <ToggleGroupItem value="brick">Brick</ToggleGroupItem>
                  <ToggleGroupItem value="light">Light</ToggleGroupItem>
                </ToggleGroup>
              </Field>
              <Field label="Channel">
                <ToggleGroup
                  size="sm"
                  value={[String(settings.channel)]}
                  onValueChange={(v) =>
                    v[0] && set("channel", Number(v[0]) as Settings["channel"])
                  }
                  aria-label="Channel"
                >
                  <ToggleGroupItem value="36">36</ToggleGroupItem>
                  <ToggleGroupItem value="149">149</ToggleGroupItem>
                </ToggleGroup>
              </Field>
            </div>
            <label className="flex items-center justify-between gap-3">
              <span className="flex flex-col">
                <span className="text-[13.5px] font-medium">
                  Show variation
                </span>
                <span className="text-[12px] text-muted-foreground">
                  The simulator's static shadowing, {SHADOW_SIGMA_DB} dB either
                  way.
                </span>
              </span>
              <Switch
                checked={settings.variation}
                onCheckedChange={(v) => set("variation", v)}
                aria-label="Show variation"
              />
            </label>
          </section>
        </div>
      </div>

      <section
        aria-labelledby="honest-title"
        className="grid gap-6 panel p-5 sm:p-7 lg:grid-cols-2"
      >
        <div className="flex flex-col gap-3">
          <h2
            id="honest-title"
            className="font-display text-[22px] leading-none"
          >
            What this shows, and what it does not
          </h2>
          <p className="text-[14px] leading-relaxed">
            Illustrative: computed from the simulator's mean path-loss model. It
            shows which witnesses can <strong>hear</strong> a transmitter at a
            position. It does not locate anything; locating a twin from signal
            levels is unproven in our benchmark.
          </p>
          <p className="text-[13.5px] leading-relaxed text-muted-foreground">
            The benchmark's result here is coverage: in simulation, mesh nodes
            hear twins the gateway cannot. This page draws the same mean model
            the simulator uses, in one simulated flat. The walls are the
            simulator's room grid, which continues outside the flat; there are
            no doors. It is not a measurement and it is not a real home.
          </p>
          <div>
            <Button
              variant="secondary"
              nativeButton={false}
              render={<a href={REPORT_URL} target="_blank" rel="noreferrer" />}
            >
              Read the benchmark report
              <HugeiconsIcon
                icon={ArrowUpRight01Icon}
                strokeWidth={2}
                data-icon="inline-end"
              />
            </Button>
          </div>
        </div>
        <div className="flex flex-col gap-3 text-[13px]">
          <Eyebrow>Model (from sim/twinspotter_sim/radio.py)</Eyebrow>
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
            <dt className="text-muted-foreground">Received level</dt>
            <dd className="font-mono text-[12px]">
              P_tx − PL0(f) − 10·n·log10(max(0.5 m, d)) − walls
            </dd>
            <dt className="text-muted-foreground">PL0 at 1 m</dt>
            <dd className="font-mono text-[12px]">
              {pl0Db(5180).toFixed(1)} dB (ch 36), {pl0Db(5745).toFixed(1)} dB
              (ch 149)
            </dd>
            <dt className="text-muted-foreground">Walls per crossing</dt>
            <dd className="font-mono text-[12px]">
              {walls.wallDb} dB inside, {walls.extWallDb} dB outer (midpoints of{" "}
              {CONSTRUCTION[settings.construction][0]}–
              {CONSTRUCTION[settings.construction][1]} and{" "}
              {CONSTRUCTION[settings.construction][2]}–
              {CONSTRUCTION[settings.construction][3]}), capped at {MAX_WALL_DB}{" "}
              dB
            </dd>
            <dt className="text-muted-foreground">Reception</dt>
            <dd className="font-mono text-[12px]">
              logistic around {SENSITIVITY_DBM} dBm, {RX_SLOPE_DB} dB slope, ×
              (1 − {BACKGROUND_LOSS} background loss)
            </dd>
            <dt className="text-muted-foreground">Flat</dt>
            <dd className="font-mono text-[12px]">
              {FLAT.width} m × {FLAT.height} m, rooms{" "}
              {params.plan.roomW.toFixed(2)} m × {params.plan.roomH.toFixed(2)}{" "}
              m
            </dd>
          </dl>
          <p className="text-muted-foreground">
            Left out, as the simulator adds them per link and over time: static
            shadowing ({SHADOW_SIGMA_DB} dB, shown only with “Show variation”),
            slow fading, people walking between devices, per-frame fading and
            receiver calibration. A real radio adds more (see section 12 of the
            report). The TypeScript port matches the simulator's functions on
            200 random geometries to within 10⁻¹³ dB.
          </p>
        </div>
      </section>
    </div>
  )
}
