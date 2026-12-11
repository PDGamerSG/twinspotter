import * as React from "react"
import { AnimatePresence, motion, useReducedMotion } from "motion/react"
import { HugeiconsIcon } from "@hugeicons/react"
import { ArrowLeft01Icon, Download04Icon, PauseIcon, PlayIcon } from "@hugeicons/core-free-icons"
import { Link, useParams } from "react-router"

import { useFleetClock } from "@/components/app-shell"
import { ApiError, Eyebrow, Mono, PageHeader, PageSkeleton, StatusBadge } from "@/components/status"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty"
import { Slider } from "@/components/ui/slider"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { useApi } from "@/lib/api"
import {
  TONE_BAR,
  TONE_TILE,
  clampStep,
  fmtOffset,
  marksAt,
  nextStep,
  playFrom,
  rosterOrder,
  sightingOrder,
  statusSegments,
  toneOf,
  weeklyReportUrl,
  type BuildingDetail,
  type BuildingList,
  type BuildingRow,
  type Mark,
  type RosterHome,
  type Sighting,
} from "@/lib/buildings"
import { STATUS_LABEL, ago, fmtTime } from "@/lib/format"
import { HEALTH_LABEL } from "@/lib/health"
import { usePageTitle } from "@/lib/use-page-title"
import { cn } from "@/lib/utils"

const STEP_MS = 900
const ease = [0.22, 1, 0.36, 1] as const

function ReportButton({ buildingId }: { buildingId?: string }) {
  return (
    <Button
      variant="secondary"
      size="sm"
      nativeButton={false}
      render={<a href={weeklyReportUrl(buildingId)} download />}
      title="The 7 days before the fleet clock: alarms and notices by evidence check, triage, household answers, witness health and delivery lag. One row per building."
    >
      <HugeiconsIcon icon={Download04Icon} strokeWidth={2} data-icon="inline-start" />
      Download weekly report (CSV)
    </Button>
  )
}

function SourceLine({ simulated, note }: { simulated: boolean; note: string }) {
  return (
    <p className="text-[12.5px] text-muted-foreground">
      {simulated ? <Badge variant="outline" className="mr-1.5 border-dashed">Simulation</Badge> : null}
      {note}
    </p>
  )
}

function StatusBar({ status }: { status: BuildingRow["status"] }) {
  const segs = statusSegments(status)
  const label = segs.map((s) => `${s.count} ${s.tone === "notice" ? "to confirm" : s.tone}`).join(", ")
  return (
    <div className="flex h-2 w-full overflow-hidden rounded-full bg-secondary" role="img" aria-label={`Homes by status: ${label}`}>
      {segs.map((s) => (
        <span key={s.tone} className={cn("h-full", TONE_BAR[s.tone])} style={{ width: `${s.pct}%` }} />
      ))}
    </div>
  )
}

function Figure({ label, value, sub }: { label: string; value: React.ReactNode; sub?: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <Eyebrow>{label}</Eyebrow>
      <span className="font-mono text-[15px] text-foreground">
        {value}
        {sub !== undefined ? <span className="text-muted-foreground"> {sub}</span> : null}
      </span>
    </div>
  )
}

function BuildingCard({ b }: { b: BuildingRow }) {
  const t = b.tiers_installed
  return (
    <Link
      to={`/buildings/${encodeURIComponent(b.building_id)}`}
      className="rounded-[20px] outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
    >
      <Card className="h-full gap-4 transition-colors hover:bg-muted/60">
        <CardHeader>
          <CardTitle className="font-mono text-[15px]">{b.building_id}</CardTitle>
          <CardDescription>
            {b.homes} homes
            {b.homes_with_open_alarm_or_warning ? ` · ${b.homes_with_open_alarm_or_warning} with an open alarm or warning` : ""}
            {b.homes_to_confirm ? ` · ${b.homes_to_confirm} to confirm` : ""}
          </CardDescription>
          <CardAction>
            {b.campaigns_active ? (
              <Badge variant="critical">
                {b.campaigns_active} active {b.campaigns_active === 1 ? "campaign" : "campaigns"}
              </Badge>
            ) : (
              <Badge variant="secondary">No active campaign</Badge>
            )}
          </CardAction>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <StatusBar status={b.status} />
          <div className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-3">
            <Figure label="Alarms 24 h · 7 d" value={b.alarms_24h} sub={`· ${b.alarms_7d}`} />
            <Figure label="Notices 24 h · 7 d" value={b.notices_24h} sub={`· ${b.notices_7d}`} />
            <Figure label="Campaigns seen" value={b.campaigns_total} />
            <Figure label="Gateway · +1 · +2 nodes" value={`${t.gateway_only} · ${t.one_node} · ${t.two_nodes}`} />
            <Figure
              label="Witness health"
              value={b.health.healthy}
              sub={`healthy${b.health.degraded ? ` · ${b.health.degraded} degraded` : ""}${b.health.stale ? ` · ${b.health.stale} stale` : ""}`}
            />
          </div>
        </CardContent>
      </Card>
    </Link>
  )
}

export function BuildingsPage() {
  usePageTitle("Buildings")
  const data = useApi<BuildingList>("/v1/buildings", { live: true })
  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Buildings"
        description="Homes grouped by the building id their gateways report. Status follows the fleet page; alarms and notices are counted over the 24 h and 7 days before the fleet clock, whatever their triage state. Tiers are the witnesses installed in each home."
      >
        <ReportButton />
      </PageHeader>
      {data.error ? (
        <ApiError error={data.error} />
      ) : !data.data ? (
        <PageSkeleton />
      ) : data.data.buildings.length === 0 ? (
        <Card>
          <CardContent>
            <Empty>
              <EmptyHeader>
                <EmptyTitle>No buildings yet</EmptyTitle>
                <EmptyDescription>No stored event carries a building id.</EmptyDescription>
              </EmptyHeader>
            </Empty>
          </CardContent>
        </Card>
      ) : (
        <>
          <SourceLine simulated={data.data.simulated} note={data.data.note} />
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
            {data.data.buildings.map((b) => (
              <BuildingCard key={b.building_id} b={b} />
            ))}
          </div>
          {data.data.homes_without_building ? (
            <p className="text-[12.5px] text-muted-foreground">
              {data.data.homes_without_building} stand-alone homes report no building id and are not shown here.
            </p>
          ) : null}
        </>
      )}
    </div>
  )
}

// ---- one building ----------------------------------------------------------------------------------------------

function HomeTile({ h, mark, rank, dim }: { h: RosterHome; mark: Mark | undefined; rank: number | undefined; dim: boolean }) {
  const reduce = useReducedMotion()
  const tone = toneOf(h.status)
  return (
    <motion.li
      animate={{ opacity: dim ? 0.4 : 1, scale: mark === "current" && !reduce ? 1.04 : 1 }}
      transition={reduce ? { duration: 0 } : { duration: 0.35, ease }}
      className="relative"
    >
      <Link
        to={`/homes/${encodeURIComponent(h.home_id)}`}
        className={cn(
          "flex h-full flex-col gap-1 rounded-2xl border p-3 outline-none hover:brightness-[0.97] focus-visible:ring-2 focus-visible:ring-ring/50",
          TONE_TILE[tone],
          mark && "ring-2 ring-signal",
          mark === "current" && "ring-[3px]"
        )}
        aria-label={`${h.home_id}, ${STATUS_LABEL[h.status]}${rank ? `, sighting ${rank}` : ""}`}
      >
        <span className="flex items-center justify-between gap-2">
          <Mono className="font-medium">{h.home_id}</Mono>
          {rank ? (
            <span className="inline-flex size-5 items-center justify-center rounded-full bg-signal font-mono text-[11px] text-white">
              {rank}
            </span>
          ) : null}
        </span>
        <span className="text-[12px] font-medium">{STATUS_LABEL[h.status]}</span>
        <span className="text-[11.5px] text-muted-foreground">
          <span className="font-mono">
            {h.witnesses_online ?? "—"}/{h.witnesses_total ?? "—"}
          </span>{" "}
          witnesses
          {h.open_alarms ? ` · ${h.open_alarms} alarm${h.open_alarms === 1 ? "" : "s"}` : ""}
          {h.open_notices ? ` · ${h.open_notices} to confirm` : ""}
        </span>
      </Link>
    </motion.li>
  )
}

function PlayButton({ playing, onClick, disabled }: { playing: boolean; onClick: () => void; disabled: boolean }) {
  const reduce = useReducedMotion()
  return (
    <Button
      size="icon-sm"
      variant="default"
      onClick={onClick}
      disabled={disabled}
      aria-label={playing ? "Pause" : "Play the order of sightings"}
      aria-pressed={playing}
    >
      <AnimatePresence mode="popLayout" initial={false}>
        <motion.span
          key={playing ? "pause" : "play"}
          initial={reduce ? false : { opacity: 0, scale: 0.6 }}
          animate={{ opacity: 1, scale: 1 }}
          exit={reduce ? { opacity: 0, transition: { duration: 0 } } : { opacity: 0, scale: 0.6 }}
          transition={{ duration: 0.18, ease }}
          className="inline-flex"
        >
          <HugeiconsIcon icon={playing ? PauseIcon : PlayIcon} strokeWidth={2} />
        </motion.span>
      </AnimatePresence>
    </Button>
  )
}

function useStepper(total: number) {
  const [step, setStep] = React.useState(0)
  const [playing, setPlaying] = React.useState(false)
  React.useEffect(() => {
    const next = nextStep(step, total)
    if (!playing || next === null) return
    const id = window.setTimeout(() => {
      setStep(next)
      if (nextStep(next, total) === null) setPlaying(false) // the last home: stop there
    }, STEP_MS)
    return () => window.clearTimeout(id)
  }, [playing, step, total])
  // a poll can shorten the order under a running playback: it counts as playing only while a step is left
  const live = playing && clampStep(step, total) < total
  const toggle = () => {
    if (live) return setPlaying(false)
    setStep((s) => playFrom(s, total))
    setPlaying(true)
  }
  const seek = (s: number) => {
    setPlaying(false)
    setStep(clampStep(s, total))
  }
  const reset = () => {
    setPlaying(false)
    setStep(0)
  }
  return { step: clampStep(step, total), playing: live, toggle, seek, reset }
}

function SightingsPanel({
  sightings,
  selected,
  onSelect,
  order,
  stepper,
  clock,
}: {
  sightings: Sighting[]
  selected: Sighting | undefined
  onSelect: (id: string) => void
  order: ReturnType<typeof sightingOrder>
  stepper: ReturnType<typeof useStepper>
  clock: string | null
}) {
  const { step, playing, toggle, seek } = stepper
  const current = step > 0 ? order[step - 1] : undefined
  return (
    <Card className="min-w-0">
      <CardHeader>
        <CardTitle>Order of sightings</CardTitle>
        <CardDescription>
          For a campaign (one transmitter fingerprint seen by two or more homes), the homes of this building in the order
          they first saw it. Step through it, or press play: tiles light up in that order.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {sightings.length === 0 || !selected ? (
          <p className="rounded-2xl bg-muted py-8 text-center text-muted-foreground">
            No campaign has touched this building in the stored events.
          </p>
        ) : (
          <>
            {sightings.length > 1 ? (
              <ToggleGroup
                size="sm"
                value={[selected.campaign_id]}
                onValueChange={(v) => v[0] && onSelect(v[0])}
                aria-label="Campaign"
                className="flex-wrap"
              >
                {sightings.map((s) => (
                  <ToggleGroupItem key={s.campaign_id} value={s.campaign_id} className="font-mono">
                    {s.campaign_id}
                  </ToggleGroupItem>
                ))}
              </ToggleGroup>
            ) : null}
            <div className="flex flex-wrap items-center gap-1.5 text-[12.5px] text-muted-foreground">
              <Link to={`/campaigns#${selected.campaign_id}`} className="font-mono text-foreground hover:underline">
                {selected.campaign_id}
              </Link>
              {selected.confirmed ? <Badge variant="critical">Confirmed</Badge> : <Badge variant="notice">Unconfirmed</Badge>}
              <Badge variant={selected.active ? "outline" : "secondary"}>{selected.active ? "Active" : "Ended"}</Badge>
              <span>
                {selected.homes_in_building} {selected.homes_in_building === 1 ? "home" : "homes"} here
                {selected.homes_elsewhere ? `, ${selected.homes_elsewhere} in other buildings or stand-alone` : ""}
              </span>
            </div>
            <div className="flex items-center gap-3">
              <PlayButton playing={playing} onClick={toggle} disabled={order.length === 0} />
              <Slider
                value={[step]}
                min={0}
                max={order.length}
                step={1}
                onValueChange={(v) => seek(Array.isArray(v) ? v[0] : v)}
                aria-label="Step through the order of sightings"
                className="flex-1"
              />
              <span className="w-14 text-right font-mono text-[12px] text-muted-foreground">
                {step}/{order.length}
              </span>
            </div>
            <p className="min-h-[2.5em] text-[13px]" aria-live="polite">
              {current ? (
                <>
                  Sighting {current.rank}: <Mono className="font-medium">{current.home_id}</Mono> first saw it at{" "}
                  {fmtTime(current.first_seen)} UTC ({fmtOffset(current.offset_s)} after the first home here,{" "}
                  {ago(current.first_seen, clock)}).
                </>
              ) : (
                <span className="text-muted-foreground">Before the first sighting in this building.</span>
              )}
            </p>
            <ol className="flex flex-col">
              {order.map((h, i) => (
                <li key={h.home_id}>
                  <button
                    type="button"
                    onClick={() => seek(i + 1)}
                    className={cn(
                      "flex w-full items-center gap-3 rounded-xl px-2 py-1.5 text-left text-[13px] outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50",
                      i < step ? "text-foreground" : "text-muted-foreground",
                      i === step - 1 && "bg-accent"
                    )}
                  >
                    <span className="w-5 font-mono text-[12px]">{h.rank}</span>
                    <Mono className="flex-1 whitespace-nowrap">{h.home_id}</Mono>
                    {h.notice_only ? (
                      <Badge variant="notice" className="hidden sm:inline-flex">
                        Notice only
                      </Badge>
                    ) : (
                      <StatusBadge status={h.max_severity} className="hidden sm:inline-flex" />
                    )}
                    <span className="font-mono text-[12px] whitespace-nowrap">{fmtTime(h.first_seen)}</span>
                    <span className="w-24 text-right font-mono text-[12px] whitespace-nowrap">{fmtOffset(h.offset_s)}</span>
                  </button>
                </li>
              ))}
            </ol>
          </>
        )}
      </CardContent>
    </Card>
  )
}

function BuildingDetailView({ buildingId }: { buildingId: string }) {
  usePageTitle(`Building ${buildingId}`)
  const clock = useFleetClock()
  const data = useApi<BuildingDetail>(`/v1/buildings/${encodeURIComponent(buildingId)}`, { live: true })
  const [picked, setPicked] = React.useState<string | null>(null)
  const sightings = React.useMemo(() => data.data?.sightings ?? [], [data.data])
  const selected = sightings.find((s) => s.campaign_id === picked) ?? sightings[0]
  const order = React.useMemo(() => (selected ? sightingOrder(selected.order) : []), [selected])
  const stepper = useStepper(order.length)
  const marks = marksAt(order, stepper.step)
  const rankOf = new Map(order.map((h) => [h.home_id, h.rank]))
  const roster = rosterOrder(data.data?.roster ?? [])
  const s = data.data?.summary

  return (
    <div className="flex flex-col gap-4">
      <Link
        to="/buildings"
        className="inline-flex w-fit items-center gap-1 pt-3 text-[13px] text-muted-foreground hover:text-foreground"
      >
        <HugeiconsIcon icon={ArrowLeft01Icon} strokeWidth={2} className="size-3.5" />
        All buildings
      </Link>
      <PageHeader
        title={<span className="font-mono">{buildingId}</span>}
        description={
          s
            ? `${s.homes} homes · ${s.alarms_7d} alarms and ${s.notices_7d} notices in 7 days · ${s.campaigns_total} ${s.campaigns_total === 1 ? "campaign" : "campaigns"} seen here`
            : undefined
        }
      >
        <ReportButton buildingId={buildingId} />
      </PageHeader>
      {data.error ? (
        <ApiError error={data.error} />
      ) : !data.data || !s ? (
        <PageSkeleton />
      ) : (
        <>
          <SourceLine simulated={data.data.simulated} note={data.data.note} />
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
            <Card className="min-w-0 xl:col-span-7">
              <CardHeader>
                <CardTitle>Homes</CardTitle>
                <CardDescription>
                  Coloured by status as on the fleet page. Witnesses: online now of installed. Select a tile to open the
                  home.
                </CardDescription>
                <CardAction>
                  <span className="flex flex-wrap justify-end gap-1">
                    {(["critical", "warning", "notice", "ok"] as const).map((k) =>
                      s.status[k] ? (
                        <Badge key={k} variant={k === "ok" ? "ok" : k} className="font-mono">
                          {s.status[k]} {STATUS_LABEL[k]}
                        </Badge>
                      ) : null
                    )}
                  </span>
                </CardAction>
              </CardHeader>
              <CardContent className="flex flex-col gap-3">
                <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4">
                  {roster.map((h) => (
                    <HomeTile
                      key={h.home_id}
                      h={h}
                      mark={marks.get(h.home_id)}
                      rank={marks.has(h.home_id) ? rankOf.get(h.home_id) : undefined}
                      dim={stepper.step > 0 && !rankOf.has(h.home_id)}
                    />
                  ))}
                </ul>
                <p className="text-[12px] text-muted-foreground">
                  Tiles are ordered by home id, not by position: the event contract carries a building id only.
                </p>
                <p className="text-[12px] text-muted-foreground">
                  Witness health: {s.health.healthy} {HEALTH_LABEL.healthy.toLowerCase()}, {s.health.degraded}{" "}
                  {HEALTH_LABEL.degraded.toLowerCase()}, {s.health.stale} {HEALTH_LABEL.stale.toLowerCase()}. Tiers
                  installed: {s.tiers_installed.gateway_only} gateway alone, {s.tiers_installed.one_node} with one node,{" "}
                  {s.tiers_installed.two_nodes} with two nodes.
                </p>
              </CardContent>
            </Card>
            <div className="min-w-0 xl:col-span-5">
              <SightingsPanel
                sightings={sightings}
                selected={selected}
                onSelect={(id) => {
                  setPicked(id)
                  stepper.reset()
                }}
                order={order}
                stepper={stepper}
                clock={clock}
              />
            </div>
          </div>
        </>
      )}
    </div>
  )
}

/** `/buildings` (all buildings) and `/buildings/:buildingId` (one building) share one route. */
export function BuildingsRoute() {
  const { buildingId } = useParams()
  return buildingId ? <BuildingDetailView key={buildingId} buildingId={buildingId} /> : <BuildingsPage />
}
