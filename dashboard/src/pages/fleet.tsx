import NumberFlow from "@number-flow/react"
import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { ArrowLeft01Icon, ArrowRight01Icon, Search01Icon } from "@hugeicons/core-free-icons"
import { AnimatePresence, motion, useReducedMotion } from "motion/react"
import { Link, useNavigate } from "react-router"
import { Bar, BarChart, CartesianGrid, Cell, LabelList, XAxis, YAxis } from "recharts"

import { HouseholdFleetCard } from "@/components/household"
import { FleetWhatIfCard } from "@/components/migration-whatif"
import { useFleetClock } from "@/components/app-shell"
import { DeliveredLateBadge } from "@/components/delivery"
import { FEED_LIMIT, LiveIndicator, feedLabel, useLiveData } from "@/components/live"
import { ApiError, Eyebrow, KindBadge, Mono, PageHeader, PageSkeleton, StatusBadge } from "@/components/status"
import { TriageActions } from "@/components/triage"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group"
import { Progress } from "@/components/ui/progress"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import {
  useApi,
  type CampaignList,
  type FeedItem,
  type FleetReadiness,
  type FleetSummary,
  type HomeRow,
  type Incident,
  type IncidentKind,
} from "@/lib/api"
import { POLL_MS } from "@/lib/live-context"
import { CAP_LABEL, STATUS_ORDER, ago, fmtTime, fmtTimeSec, incidentLabel, pct } from "@/lib/format"
import { usePageTitle } from "@/lib/use-page-title"
import { cn } from "@/lib/utils"

const KIND_FILTERS: { value: "all" | IncidentKind; label: string }[] = [
  { value: "all", label: "All" },
  { value: "alarm", label: "Alarms" },
  { value: "warning", label: "Warnings" },
  { value: "notice", label: "To confirm" },
]

/** Headline figure. NumberFlow counts up once on arrival and rolls when a poll brings a new value. */
function Kpi({
  label,
  value,
  of,
  hint,
  tone,
}: {
  label: string
  value: number
  of?: number
  hint?: React.ReactNode
  tone?: "critical" | "ok" | "notice"
}) {
  const [shown, setShown] = React.useState(0)
  React.useEffect(() => {
    const id = requestAnimationFrame(() => setShown(value))
    return () => cancelAnimationFrame(id)
  }, [value])
  return (
    <Card
      size="sm"
      className={cn("gap-2", tone === "notice" && "border-[1.5px] border-dashed border-foreground/25 bg-card/50 shadow-none")}
    >
      <CardHeader>
        <Eyebrow className="flex items-center gap-1.5">
          {tone === "ok" ? <span className="size-1.5 rounded-full bg-ok" aria-hidden /> : null}
          {tone === "critical" && value > 0 ? <span className="size-1.5 rounded-full bg-critical" aria-hidden /> : null}
          {label}
        </Eyebrow>
      </CardHeader>
      <CardContent className="flex items-baseline gap-1.5">
        <NumberFlow
          value={shown}
          className={cn(
            "font-display text-[40px] leading-none sm:text-[44px]",
            tone === "critical" && value > 0 && "text-critical"
          )}
        />
        {of !== undefined ? <span className="font-display text-[18px] text-muted-foreground">/ {of}</span> : null}
      </CardContent>
      {hint ? <CardContent className="text-[12px] leading-snug text-muted-foreground">{hint}</CardContent> : null}
    </Card>
  )
}

const distConfig = {
  homes: { label: "Homes", color: "var(--chart-3)" },
} satisfies ChartConfig

function ReadinessChart({ data }: { data: FleetReadiness }) {
  const fills = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)", "var(--chart-5)"]
  return (
    <Card className="min-w-0">
      <CardHeader>
        <CardTitle>WPA3 readiness across homes</CardTitle>
        <CardDescription>
          Latest readiness score per home (0 to 100). {data.homes_with_report} homes reporting, median{" "}
          {data.median_score ?? "—"}.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ChartContainer config={distConfig} className="aspect-auto h-56 w-full">
          <BarChart data={data.distribution} margin={{ top: 18, right: 4, left: -18, bottom: 0 }}>
            <CartesianGrid vertical={false} strokeDasharray="3 4" />
            <XAxis dataKey="range" tickLine={false} axisLine={false} tickMargin={8} />
            <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={40} />
            <ChartTooltip
              cursor={false}
              content={<ChartTooltipContent hideIndicator labelFormatter={(l) => `Score ${l}`} />}
            />
            <Bar dataKey="homes" radius={[10, 10, 4, 4]} isAnimationActive={false}>
              {data.distribution.map((_, i) => (
                <Cell key={i} fill={fills[i]} />
              ))}
              <LabelList dataKey="homes" position="top" className="fill-foreground" fontSize={12} />
            </Bar>
          </BarChart>
        </ChartContainer>
        <div className="mt-3 grid grid-cols-1 gap-2 text-[12px] sm:grid-cols-3">
          {Object.entries(data.security_modes).map(([mode, n]) => (
            <div key={mode} className="flex items-center justify-between rounded-full bg-muted px-3 py-1.5">
              <span className="text-muted-foreground">{mode}</span>
              <span className="font-mono font-medium">{n}</span>
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  )
}

function missingSummary(caps: string[]): string {
  if (caps.includes("sae") && caps.includes("pmf_capable")) return "No SAE, no PMF"
  if (caps.includes("sae")) return "No SAE"
  const key = caps.filter((c) => ["pmf_required", "h2e", "pmf_capable"].includes(c))
  return key.length ? `No ${key.map((c) => CAP_LABEL[c]).join(", ")}` : "—"
}

function BlockingModels({ data }: { data: FleetReadiness }) {
  return (
    <Card className="min-w-0">
      <CardHeader>
        <CardTitle>Device models blocking WPA3-only</CardTitle>
        <CardDescription>
          Ranked by homes blocked. "Sole blocker" counts homes that could switch to WPA3-only if only this model were
          fixed or moved.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {data.blocking_models.length === 0 ? (
          <p className="py-6 text-center text-muted-foreground">No device model blocks WPA3-only in any home.</p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-8">#</TableHead>
                <TableHead>Model</TableHead>
                <TableHead className="w-44">Homes blocked</TableHead>
                <TableHead className="text-right">Sole blocker</TableHead>
                <TableHead className="text-right">Devices</TableHead>
                <TableHead>Verdict</TableHead>
                <TableHead>Gap</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.blocking_models.slice(0, 8).map((m) => (
                <TableRow key={`${m.vendor}-${m.model_hint}`}>
                  <TableCell className="font-mono text-muted-foreground">{m.rank}</TableCell>
                  <TableCell>
                    <span className="font-medium">{m.vendor}</span>{" "}
                    <span className="text-muted-foreground">{m.model_hint}</span>
                    <span className="ml-1.5 font-mono text-[11px] text-muted-foreground">Wi-Fi {m.wifi_gens.join("/")}</span>
                  </TableCell>
                  <TableCell>
                    <div className="flex items-center gap-2">
                      <Progress value={m.share_of_homes * 100} className="w-20" aria-label="Share of homes" />
                      <span className="font-mono">
                        {m.homes_blocked} <span className="text-muted-foreground">({pct(m.share_of_homes)})</span>
                      </span>
                    </div>
                  </TableCell>
                  <TableCell className="text-right font-mono">{m.sole_blocker_homes}</TableCell>
                  <TableCell className="text-right font-mono">{m.devices}</TableCell>
                  <TableCell>
                    <span className="flex gap-1">
                      {m.legacy ? <Badge variant="critical">Legacy {m.legacy}</Badge> : null}
                      {m.needs_transition ? <Badge variant="warning">Transition {m.needs_transition}</Badge> : null}
                    </span>
                  </TableCell>
                  <TableCell className="text-muted-foreground">{missingSummary(m.missing_caps)}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  )
}

type HomeFilter = "all" | "critical" | "warning" | "notice" | "ok" | "silent"
const HOME_FILTERS: { value: HomeFilter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "critical", label: "Critical" },
  { value: "warning", label: "Warning" },
  { value: "notice", label: "To confirm" },
  { value: "ok", label: "OK" },
  { value: "silent", label: "Silent" },
]
const PAGE_SIZE = 12

function matchesFilter(h: HomeRow, f: HomeFilter): boolean {
  if (f === "all") return true
  if (f === "silent") return !h.protected
  if (!h.protected) return false
  if (f === "ok") return h.status === "ok" || h.status === "info"
  return h.status === f
}

function HomesTable({ homes, clock }: { homes: HomeRow[]; clock: string | null }) {
  const navigate = useNavigate()
  const [query, setQuery] = React.useState("")
  const [filter, setFilter] = React.useState<HomeFilter>("all")
  const [page, setPage] = React.useState(0)

  const sorted = React.useMemo(
    () =>
      [...homes].sort(
        (a, b) =>
          STATUS_ORDER[a.status] - STATUS_ORDER[b.status] ||
          b.open_incidents - a.open_incidents ||
          b.open_notices - a.open_notices ||
          (a.readiness_score ?? 101) - (b.readiness_score ?? 101)
      ),
    [homes]
  )
  const q = query.trim().toLowerCase()
  const rows = sorted.filter(
    (h) =>
      matchesFilter(h, filter) &&
      (!q || h.home_id.toLowerCase().includes(q) || (h.building_id ?? "stand-alone").toLowerCase().includes(q))
  )
  const counts = Object.fromEntries(HOME_FILTERS.map((f) => [f.value, homes.filter((h) => matchesFilter(h, f.value)).length]))
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE))
  const current = Math.min(page, pages - 1)
  const shown = rows.slice(current * PAGE_SIZE, current * PAGE_SIZE + PAGE_SIZE)

  return (
    <Card className="min-w-0">
      <CardHeader>
        <CardTitle>Homes</CardTitle>
        <CardDescription>
          Sorted by status, then open incidents, then readiness. "To confirm" is a new network with the home's name and no
          sign of harm, not an attack. Select a row to open the home.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <InputGroup className="w-full sm:w-64">
            <InputGroupAddon>
              <HugeiconsIcon icon={Search01Icon} strokeWidth={2} />
            </InputGroupAddon>
            <InputGroupInput
              value={query}
              onChange={(e) => {
                setQuery(e.target.value)
                setPage(0)
              }}
              placeholder="Search home or building"
              aria-label="Search homes by home or building"
            />
          </InputGroup>
          <ToggleGroup
            size="sm"
            value={[filter]}
            onValueChange={(v) => {
              if (v[0]) {
                setFilter(v[0] as HomeFilter)
                setPage(0)
              }
            }}
            aria-label="Filter homes by status"
          >
            {HOME_FILTERS.map((f) => (
              <ToggleGroupItem key={f.value} value={f.value}>
                {f.label}
                <span className="font-mono text-[11px] text-muted-foreground">{counts[f.value]}</span>
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        </div>
        {shown.length === 0 ? (
          <p className="rounded-2xl bg-muted py-10 text-center text-muted-foreground">
            No home matches {q ? `"${query.trim()}"` : "this filter"}.
          </p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Home</TableHead>
                <TableHead>Building</TableHead>
                <TableHead>Status</TableHead>
                <TableHead className="text-right" title="Open incidents: alarms and warnings">
                  Open
                </TableHead>
                <TableHead className="text-right">To confirm</TableHead>
                <TableHead>Readiness · mode</TableHead>
                <TableHead className="text-right">Witnesses</TableHead>
                <TableHead>Campaign</TableHead>
                <TableHead className="text-right">Last report</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {shown.map((h) => (
                <TableRow key={h.home_id} className="cursor-pointer" onClick={() => navigate(`/homes/${h.home_id}`)}>
                  <TableCell>
                    <Link
                      to={`/homes/${h.home_id}`}
                      className="rounded-sm font-mono font-medium outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring/50"
                      onClick={(e) => e.stopPropagation()}
                    >
                      {h.home_id}
                    </Link>
                  </TableCell>
                  <TableCell className="font-mono text-muted-foreground">{h.building_id ?? "—"}</TableCell>
                  <TableCell>
                    {h.protected ? <StatusBadge status={h.status} /> : <Badge variant="outline">Silent</Badge>}
                  </TableCell>
                  <TableCell className="text-right font-mono">{h.open_incidents || "—"}</TableCell>
                  <TableCell className="text-right font-mono">{h.open_notices || "—"}</TableCell>
                  <TableCell>
                    {h.readiness_score === null ? (
                      <span className="text-muted-foreground">No report</span>
                    ) : (
                      <div className="flex items-center gap-2">
                        <Progress value={h.readiness_score} className="w-12" aria-label="Readiness score" />
                        <span className="w-7 font-mono">{h.readiness_score}</span>
                        <span className="text-[12px] text-muted-foreground">{h.security_mode ?? "—"}</span>
                      </div>
                    )}
                  </TableCell>
                  <TableCell className="text-right font-mono">{h.witnesses_online ?? "—"}</TableCell>
                  <TableCell>
                    {h.campaign_ids.length ? (
                      <Badge variant="secondary">{h.campaign_ids.length} linked</Badge>
                    ) : (
                      <span className="text-muted-foreground">—</span>
                    )}
                  </TableCell>
                  <TableCell className={h.protected ? "text-right text-muted-foreground" : "text-right text-critical"}>
                    {h.protected ? ago(h.last_seen, clock) : `Silent ${ago(h.last_seen, clock)}`}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
        <div className="flex flex-wrap items-center justify-between gap-2 text-[12px] text-muted-foreground">
          <span>
            {rows.length === 0
              ? `0 of ${homes.length} homes`
              : `${current * PAGE_SIZE + 1}–${current * PAGE_SIZE + shown.length} of ${rows.length}${
                  rows.length !== homes.length ? ` (${homes.length} in all)` : ""
                } homes`}
          </span>
          {pages > 1 ? (
            <div className="flex items-center gap-1.5">
              <Button
                size="icon-sm"
                variant="secondary"
                aria-label="Previous page"
                disabled={current === 0}
                onClick={() => setPage(current - 1)}
              >
                <HugeiconsIcon icon={ArrowLeft01Icon} strokeWidth={2} />
              </Button>
              <span className="min-w-16 text-center font-mono text-foreground">
                {current + 1} / {pages}
              </span>
              <Button
                size="icon-sm"
                variant="secondary"
                aria-label="Next page"
                disabled={current >= pages - 1}
                onClick={() => setPage(current + 1)}
              >
                <HugeiconsIcon icon={ArrowRight01Icon} strokeWidth={2} />
              </Button>
            </div>
          ) : null}
        </div>
      </CardContent>
    </Card>
  )
}

function KindDot({ kind }: { kind: IncidentKind | null }) {
  return (
    <span
      aria-hidden
      className={cn(
        "size-2.5 shrink-0 rounded-full",
        kind === "alarm"
          ? "bg-critical"
          : kind === "warning"
            ? "bg-warning"
            : kind === "notice"
              ? "border-[1.5px] border-dashed border-foreground/50"
              : "bg-foreground/20"
      )}
    />
  )
}

/** Newest events from the feed. Rows that arrive with a poll slide in; the first load does not animate. */
function RecentEvents() {
  const { feed, feedError } = useLiveData()
  const reduce = useReducedMotion()
  return (
    <Card>
      <CardHeader>
        <CardTitle>Recent events</CardTitle>
        <CardDescription>Newest first, every simulated home. Checks for new ones every {POLL_MS / 1000} s.</CardDescription>
      </CardHeader>
      <CardContent>
        {feedError && !feed ? (
          <p className="text-critical">{feedError.message}</p>
        ) : !feed ? (
          <div className="flex flex-col gap-2">
            {Array.from({ length: 5 }).map((_, i) => (
              <Skeleton key={i} className="h-9 rounded-2xl" />
            ))}
          </div>
        ) : feed.length === 0 ? (
          <p className="py-4 text-muted-foreground">No events yet.</p>
        ) : (
          <ul className="flex flex-col" aria-live="polite" aria-relevant="additions">
            <AnimatePresence initial={false}>
              {feed.slice(0, FEED_LIMIT).map((i: FeedItem) => (
                <motion.li
                  key={i.event_id}
                  layout={!reduce}
                  initial={reduce ? false : { opacity: 0, y: -8, backgroundColor: "oklch(0.955 0.02 255)" }}
                  animate={{ opacity: 1, y: 0, backgroundColor: "oklch(1 0 0 / 0)" }}
                  exit={{ opacity: 0 }}
                  transition={{ duration: 0.35, ease: [0.22, 1, 0.36, 1], backgroundColor: { duration: 1.6 } }}
                  className="rounded-xl"
                >
                  <Link
                    to={`/homes/${i.home_id}${i.kind ? `?event=${i.event_id}` : ""}`}
                    className="flex items-center gap-3 rounded-xl px-2 py-2 outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50"
                  >
                    <KindDot kind={i.kind} />
                    <span className="flex min-w-0 flex-1 flex-col">
                      <span className="truncate font-medium">{feedLabel(i)}</span>
                      <span className="truncate text-[12px] text-muted-foreground">
                        <Mono>{i.home_id}</Mono> · {i.building_id ?? "stand-alone"}
                      </span>
                    </span>
                    <DeliveredLateBadge item={i} className="hidden sm:inline-flex" />
                    <span className="font-mono text-[12px] text-muted-foreground">{fmtTimeSec(i.ts)}</span>
                  </Link>
                </motion.li>
              ))}
            </AnimatePresence>
          </ul>
        )}
      </CardContent>
    </Card>
  )
}

function RecentIncidents() {
  const [kind, setKind] = React.useState<"all" | IncidentKind>("all")
  const data = useApi<{ count: number; incidents: Incident[] }>(
    `/v1/incidents?limit=10${kind === "all" ? "" : `&kind=${kind}`}`,
    { live: true }
  )
  const incidents = data.data?.incidents
  return (
    <Card>
      <CardHeader>
        <CardTitle>Latest incidents</CardTitle>
        <CardDescription>
          Alarms, warnings and same-name networks to confirm, newest first. Triage them here or on the home page.
        </CardDescription>
        <CardAction>
          <Badge variant="secondary" className="font-mono">
            {incidents?.length ?? "…"}
          </Badge>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col">
        <ToggleGroup
          size="sm"
          value={[kind]}
          onValueChange={(v) => v[0] && setKind(v[0] as "all" | IncidentKind)}
          aria-label="Filter incidents by kind"
          className="mb-2"
        >
          {KIND_FILTERS.map((f) => (
            <ToggleGroupItem key={f.value} value={f.value}>
              {f.label}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        {data.error ? (
          <span className="py-2 text-critical">{data.error.message}</span>
        ) : !incidents ? (
          <div className="flex flex-col gap-2 pt-1">
            {Array.from({ length: 4 }).map((_, i) => (
              <Skeleton key={i} className="h-12 rounded-2xl" />
            ))}
          </div>
        ) : incidents.length === 0 ? (
          <span className="py-4 text-muted-foreground">No incidents of this kind.</span>
        ) : null}
        {(incidents ?? []).map((i) => (
          <div key={i.event_id} className="flex flex-col gap-1.5 rounded-xl px-2 py-2 hover:bg-muted/60">
            <Link
              to={`/homes/${i.home_id}?event=${i.event_id}`}
              className="grid grid-cols-[1fr_auto] items-center gap-x-3 gap-y-0.5 rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
            >
              <span className="flex min-w-0 items-baseline gap-2">
                <span className="truncate font-medium">{incidentLabel(i)}</span>
                <Mono className="text-muted-foreground">{i.home_id}</Mono>
              </span>
              <span className="flex items-center gap-1">
                {i.escalated ? <Badge variant="critical">Escalated</Badge> : null}
                <DeliveredLateBadge item={i} />
                <KindBadge kind={i.kind} />
              </span>
              <span className="col-span-2 truncate text-[12px] text-muted-foreground">
                {fmtTime(i.ts)} · "{i.ssid}" · <Mono className="text-[11px]">{i.subject_bssid}</Mono> · score {pct(i.score)} ·
                heard by {i.witnesses_heard.length}/{i.witnesses_total}
              </span>
            </Link>
            <TriageActions incident={i} size="xs" showBadge />
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

export function FleetPage() {
  usePageTitle("Fleet")
  const clock = useFleetClock()
  const summary = useApi<FleetSummary>("/v1/fleet/summary", { live: true })
  const readiness = useApi<FleetReadiness>("/v1/fleet/readiness", { live: true })
  const homes = useApi<{ homes: HomeRow[] }>("/v1/homes", { live: true })
  const campaigns = useApi<CampaignList>("/v1/fleet/campaigns", { live: true })

  const error = summary.error ?? readiness.error ?? homes.error ?? campaigns.error
  if (error) return <ApiError error={error} />
  if (!summary.data || !readiness.data || !homes.data || !campaigns.data) return <PageSkeleton />
  const s = summary.data
  const active = campaigns.data.campaigns.filter((c) => c.active && c.confirmed)

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Fleet"
        description={`${s.homes_total} simulated homes in ${s.buildings} buildings and stand-alone, ${s.events_total.toLocaleString("en-US")} events received.`}
      >
        <LiveIndicator className="sm:hidden" />
      </PageHeader>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Kpi
          label="Homes protected"
          value={s.homes_protected}
          of={s.homes_total}
          hint={`${s.witnesses_online} witnesses online. Protected = reported in the last ${s.open_window_hours} h.`}
        />
        <Kpi
          label="Open incidents"
          value={s.open_incidents}
          tone="critical"
          hint={`Alarms and warnings: ${s.open_critical} critical, ${s.open_warning} warning, in ${s.homes_with_open_incidents} ${s.homes_with_open_incidents === 1 ? "home" : "homes"}${s.open_acknowledged ? `; ${s.open_acknowledged} acknowledged` : ""}`}
        />
        <Kpi
          label="To confirm"
          value={s.open_notices}
          tone="notice"
          hint={`New same-name networks in the last ${s.open_window_hours} h, in ${s.homes_to_confirm} ${s.homes_to_confirm === 1 ? "home" : "homes"}. Not attacks: ask whether they are neighbours'.`}
        />
        <Kpi
          label="Active campaigns"
          value={s.active_campaigns}
          tone="critical"
          hint={
            <>
              {active.length ? (
                <Link to="/campaigns" className="hover:underline">
                  {active[0].home_count} homes in {active[0].buildings.join(", ") || "no building"} share{" "}
                  <Mono className="text-[11px]">{active[0].attacker_fp}</Mono>.
                </Link>
              ) : (
                `${s.campaigns_total} campaigns on record.`
              )}
              {s.active_unconfirmed_campaigns ? ` ${s.active_unconfirmed_campaigns} more unconfirmed (notices only).` : null}
            </>
          }
        />
        <Kpi
          label="Ready for WPA3-only"
          value={s.homes_ready_for_wpa3_only}
          of={s.homes_with_report}
          tone="ok"
          hint="Homes whose every device is WPA3 ready"
        />
        <Kpi
          label="Median readiness"
          value={Math.round(s.median_readiness ?? 0)}
          hint={`Score out of 100, across ${s.homes_with_report} homes`}
        />
      </div>
      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-12">
        <div className="flex min-w-0 flex-col gap-4 xl:col-span-8">
          <HomesTable homes={homes.data.homes} clock={clock} />
          <BlockingModels data={readiness.data} />
          <FleetWhatIfCard />
          <ReadinessChart data={readiness.data} />
        </div>
        <div className="flex min-w-0 flex-col gap-4 xl:col-span-4">
          <HouseholdFleetCard />
          <RecentEvents />
          <RecentIncidents />
        </div>
      </div>
    </div>
  )
}
