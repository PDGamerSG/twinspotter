import NumberFlow from "@number-flow/react"
import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { ArrowDown01Icon, ArrowUp01Icon } from "@hugeicons/core-free-icons"
import { Link, useNavigate } from "react-router"

import { useFleetClock } from "@/components/app-shell"
import { fmtLag } from "@/components/delivery"
import { ApiError, Eyebrow, Mono, PageHeader, PageSkeleton } from "@/components/status"
import { Badge } from "@/components/ui/badge"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { useApi } from "@/lib/api"
import { ago } from "@/lib/format"
import {
  HEALTH_LABEL,
  REASON_LABEL,
  TIER_LABEL,
  healthVariant,
  issueSince,
  rate1,
  scalePct,
  sortRows,
  type FleetHealth,
  type HomeHealthRow,
  type ScriptedIssue,
  type SortDir,
  type SortKey,
} from "@/lib/health"
import { usePageTitle } from "@/lib/use-page-title"
import { cn } from "@/lib/utils"

const SCRIPTED_LABEL: Record<ScriptedIssue["kind"], string> = {
  witness_offline: "Witness offline",
  heartbeat_gap: "No heartbeat",
  cpu_over_budget: "CPU over budget",
}

/** Headline figure, as on the fleet page: NumberFlow counts up once on arrival and rolls when a poll brings a new value. */
function Tile({
  label,
  value,
  of,
  hint,
  tone,
  percent,
}: {
  label: string
  value: number
  of?: number
  hint?: React.ReactNode
  tone?: "ok" | "warning" | "critical"
  percent?: boolean
}) {
  const [shown, setShown] = React.useState(0)
  React.useEffect(() => {
    const id = requestAnimationFrame(() => setShown(value))
    return () => cancelAnimationFrame(id)
  }, [value])
  const lit = tone && value > 0
  return (
    <Card size="sm" className="gap-2">
      <CardHeader>
        <Eyebrow className="flex items-center gap-1.5">
          {lit ? (
            <span
              className={cn(
                "size-1.5 rounded-full",
                tone === "ok" ? "bg-ok" : tone === "warning" ? "bg-warning" : "bg-critical"
              )}
              aria-hidden
            />
          ) : null}
          {label}
        </Eyebrow>
      </CardHeader>
      <CardContent className="flex items-baseline gap-1.5">
        <NumberFlow
          value={shown}
          format={percent ? { style: "percent", maximumFractionDigits: 1 } : undefined}
          className={cn(
            "font-display text-[40px] leading-none sm:text-[44px]",
            lit && tone === "critical" && "text-critical",
            lit && tone === "warning" && "text-[oklch(0.5_0.12_65)]"
          )}
        />
        {of !== undefined ? <span className="font-display text-[18px] text-muted-foreground">/ {of}</span> : null}
      </CardContent>
      {hint ? <CardContent className="text-[12px] leading-snug text-muted-foreground">{hint}</CardContent> : null}
    </Card>
  )
}

function HealthBadge({ status }: { status: HomeHealthRow["status"] }) {
  return <Badge variant={healthVariant(status)}>{HEALTH_LABEL[status]}</Badge>
}

const COLUMNS: { key: SortKey; label: string; align?: "right"; first: SortDir }[] = [
  { key: "home", label: "Home", first: "asc" },
  { key: "status", label: "Health", first: "asc" },
  { key: "witnesses", label: "Witnesses", align: "right", first: "desc" },
  { key: "delivery", label: "Heartbeats 24 h", align: "right", first: "asc" },
  { key: "cpu", label: "CPU · memory", align: "right", first: "desc" },
  { key: "since", label: "Since", align: "right", first: "asc" },
]

function IssuesTable({ data, clock }: { data: FleetHealth; clock: string | null }) {
  const navigate = useNavigate()
  const [sort, setSort] = React.useState<{ key: SortKey; dir: SortDir }>({ key: "status", dir: "asc" })
  const rows = sortRows(data.issues, sort.key, sort.dir)
  const s = data.settings
  return (
    <Card className="min-w-0">
      <CardHeader>
        <CardTitle>Homes with an issue</CardTitle>
        <CardDescription>
          Stale: no heartbeat for more than {s.stale_after_intervals} intervals of {s.expected_heartbeat_s / 3600} h.
          Degraded: a witness offline, CPU or memory over budget, or fewer than {Math.round(s.min_delivery * 100)}% of
          expected heartbeats in 24 h. "Delivered late" alone does not degrade a home: its detections arrived, only
          later. Select a column to sort, a row to open the home.
        </CardDescription>
        <CardAction>
          <Badge variant="secondary" className="font-mono">
            {data.issues_total}
          </Badge>
        </CardAction>
      </CardHeader>
      <CardContent>
        {rows.length === 0 ? (
          <p className="rounded-2xl bg-muted py-10 text-center text-muted-foreground">
            Every home reports on time, with every witness online and within budget.
          </p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                {COLUMNS.map((c) => {
                  const active = sort.key === c.key
                  return (
                    <TableHead
                      key={c.key}
                      className={c.align === "right" ? "text-right" : undefined}
                      aria-sort={active ? (sort.dir === "asc" ? "ascending" : "descending") : "none"}
                    >
                      <button
                        type="button"
                        onClick={() =>
                          setSort(
                            active ? { key: c.key, dir: sort.dir === "asc" ? "desc" : "asc" } : { key: c.key, dir: c.first }
                          )
                        }
                        className={cn(
                          "inline-flex items-center gap-1 rounded-sm outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50",
                          active && "text-foreground"
                        )}
                      >
                        {c.label}
                        {active ? (
                          <HugeiconsIcon
                            icon={sort.dir === "asc" ? ArrowUp01Icon : ArrowDown01Icon}
                            strokeWidth={2}
                            className="size-3.5"
                          />
                        ) : null}
                      </button>
                    </TableHead>
                  )
                })}
                <TableHead>Reasons</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {rows.map((r) => {
                const short = (r.witnesses_installed ?? 0) - (r.witnesses_online ?? 0)
                return (
                  <TableRow key={r.home_id} className="cursor-pointer" onClick={() => navigate(`/homes/${r.home_id}`)}>
                    <TableCell>
                      <Link
                        to={`/homes/${r.home_id}`}
                        className="rounded-sm font-mono font-medium outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring/50"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {r.home_id}
                      </Link>
                      <span className="block text-[11px] text-muted-foreground">{r.building_id ?? "stand-alone"}</span>
                    </TableCell>
                    <TableCell>
                      <HealthBadge status={r.status} />
                    </TableCell>
                    <TableCell className={cn("text-right font-mono", short > 0 && r.status !== "stale" && "text-critical")}>
                      {r.witnesses_online ?? "—"}
                      <span className="text-muted-foreground"> / {r.witnesses_installed ?? "—"}</span>
                    </TableCell>
                    <TableCell className="text-right font-mono">
                      {r.heartbeats_expected ? (
                        <>
                          {r.heartbeats_received}
                          <span className="text-muted-foreground"> / {r.heartbeats_expected}</span>
                        </>
                      ) : (
                        "—"
                      )}
                    </TableCell>
                    <TableCell className="text-right font-mono">
                      <span className={cn(r.cpu_pct !== null && r.cpu_pct > data.settings.budget_cpu_pct && "text-critical")}>
                        {r.cpu_pct ?? "—"}%
                      </span>
                      <span className="text-muted-foreground"> · </span>
                      <span className={cn(r.mem_mb !== null && r.mem_mb > data.settings.budget_mem_mb && "text-critical")}>
                        {r.mem_mb ?? "—"} MB
                      </span>
                    </TableCell>
                    <TableCell className="text-right text-muted-foreground">{ago(issueSince(r), clock)}</TableCell>
                    <TableCell>
                      <span className="flex flex-wrap gap-1">
                        {r.reasons.map((x) => (
                          <Badge
                            key={x.code}
                            variant={
                              x.code === "delayed_delivery"
                                ? "outline"
                                : x.code === "stale" || x.code === "no_heartbeat"
                                  ? "critical"
                                  : "warning"
                            }
                            className={cn(x.code === "delayed_delivery" && "border-dashed border-warning/70")}
                            title={x.detail}
                          >
                            {REASON_LABEL[x.code]}
                            {x.code === "delayed_delivery" ? ` · ${fmtLag(r.max_lag_s)}` : null}
                          </Badge>
                        ))}
                      </span>
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        )}
        {data.issues_total > data.issues.length ? (
          <p className="mt-2 text-[12px] text-muted-foreground">
            Showing {data.issues.length} of {data.issues_total} homes with an issue.
          </p>
        ) : null}
      </CardContent>
    </Card>
  )
}

/** Homes per deployment tier with the benchmark's A4 alarm rate under each bar (simulation), and the upgrade argument. */
function PosturePanel({ data }: { data: FleetHealth }) {
  const p = data.posture
  const top = Math.max(1, ...p.tiers.map((t) => t.homes_installed))
  return (
    <Card className="min-w-0">
      <CardHeader>
        <CardTitle>Coverage posture</CardTitle>
        <CardDescription>
          Homes per deployment, as installed. Under each bar: the share of careful-attacker (A4) twins the benchmark
          alarmed on with that deployment. A benchmark figure from simulation, not a measurement of these homes.
        </CardDescription>
        <CardAction>
          <Badge variant="notice">Simulation</Badge>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <div className="grid grid-cols-3 items-start gap-3" role="list" aria-label="Homes per deployment tier">
          {p.tiers.map((t, i) => (
            <div key={t.tier} role="listitem" className="flex min-w-0 flex-col items-center gap-1.5 text-center">
              <div className="flex h-32 w-full flex-col items-center justify-end gap-1.5">
                <span className="font-display text-[22px] leading-none">{t.homes_installed}</span>
                <div
                  className="w-full max-w-16 rounded-t-[10px] rounded-b-[4px]"
                  style={{
                    height: `${Math.max(4, Math.round(scalePct(t.homes_installed, top) * 0.96))}px`,
                    background: ["var(--chart-2)", "var(--chart-3)", "var(--chart-4)"][i],
                  }}
                  aria-hidden
                />
              </div>
              <span className="text-[12px] font-medium">{t.label}</span>
              <span className="font-mono text-[15px] font-medium">{rate1(t.reference_alarm_rate)}</span>
              <Eyebrow className="text-[11px]">A4 alarm rate · simulation</Eyebrow>
              <span className="text-[11px] text-muted-foreground">
                {t.homes_online} at this tier now
              </span>
            </div>
          ))}
        </div>
        <div className="flex flex-col gap-2 rounded-2xl bg-muted p-3.5">
          <div className="flex items-baseline justify-between gap-2">
            <span className="font-medium">Homes that would gain coverage with one more node</span>
            <span className="font-display text-[28px] leading-none">{p.homes_that_would_gain}</span>
          </div>
          {p.upgrade.map((u) => (
            <Collapsible key={u.from_tier}>
              <CollapsibleTrigger className="flex w-full items-center justify-between gap-2 rounded-lg py-1 text-left text-[12.5px] outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50">
                <span>
                  <span className="font-mono font-medium">{u.homes}</span> {TIER_LABEL[u.from_tier].toLowerCase()}:{" "}
                  <span className="font-mono">{rate1(u.from_rate)}</span> →{" "}
                  <span className="font-mono">{rate1(u.to_rate)}</span>
                </span>
                <span className="text-[11px] text-muted-foreground">List</span>
              </CollapsibleTrigger>
              <CollapsibleContent>
                <div className="flex flex-wrap gap-1 pt-1 pb-2">
                  {u.home_ids.map((id) => (
                    <Badge key={id} variant="outline" render={<Link to={`/homes/${id}`} />} className="font-mono">
                      {id}
                    </Badge>
                  ))}
                </div>
              </CollapsibleContent>
            </Collapsible>
          ))}
          <p className="text-[11.5px] leading-snug text-muted-foreground">
            Rates from the benchmark's simulated homes (evaluation seeds 4000-4149). One more node raises the reference
            rate of the next tier; it does not promise that rate for a given home.
          </p>
        </div>
        {p.restore.length ? (
          <div className="flex flex-col gap-1.5">
            <Eyebrow>Below their installed tier now (a witness to bring back)</Eyebrow>
            {p.restore.map((r) => (
              <Link
                key={r.home_id}
                to={`/homes/${r.home_id}`}
                className="flex items-center justify-between gap-2 rounded-xl px-2 py-1.5 text-[12.5px] outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50"
              >
                <Mono className="font-medium">{r.home_id}</Mono>
                <span className="text-muted-foreground">
                  {TIER_LABEL[r.tier_online]} now · <span className="font-mono">{rate1(r.from_rate)}</span> instead of{" "}
                  <span className="font-mono">{rate1(r.to_rate)}</span>
                </span>
              </Link>
            ))}
          </div>
        ) : null}
      </CardContent>
    </Card>
  )
}

/** One dot per home on a 0..max scale, with the budget as a dashed line. */
function DotStrip({
  label,
  unit,
  values,
  budget,
}: {
  label: string
  unit: string
  values: { home_id: string; v: number }[]
  budget: number
}) {
  const max = Math.max(budget * 1.6, ...values.map((x) => x.v)) || 1
  const over = values.filter((x) => x.v > budget).length
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-baseline justify-between gap-2">
        <Eyebrow>{label}</Eyebrow>
        <span className={cn("text-[12px]", over ? "text-critical" : "text-muted-foreground")}>
          {over} over the {budget}
          {unit} budget
        </span>
      </div>
      <div className="relative h-9 rounded-full bg-muted" role="img" aria-label={`${label}: ${values.length} homes, ${over} over budget`}>
        {values.map((x) => (
          <span
            key={x.home_id}
            title={`${x.home_id}: ${x.v}${unit}`}
            className={cn(
              "absolute top-1/2 size-2 -translate-x-1/2 -translate-y-1/2 rounded-full",
              x.v > budget ? "bg-critical" : "bg-foreground/30"
            )}
            style={{ left: `${scalePct(x.v, max)}%` }}
          />
        ))}
        <span
          className="absolute inset-y-1 border-l-[1.5px] border-dashed border-foreground/60"
          style={{ left: `${scalePct(budget, max)}%` }}
          aria-hidden
        />
      </div>
      <div className="relative h-4 font-mono text-[11px] text-muted-foreground">
        <span className="absolute left-0">0{unit}</span>
        <span className="absolute -translate-x-1/2 whitespace-nowrap" style={{ left: `${scalePct(budget, max)}%` }}>
          budget {budget}
          {unit}
        </span>
        <span className="absolute right-0">
          {Math.round(max * 10) / 10}
          {unit}
        </span>
      </div>
    </div>
  )
}

function ResourcesCard({ data }: { data: FleetHealth }) {
  const r = data.resources
  return (
    <Card className="min-w-0">
      <CardHeader>
        <CardTitle>Cost of the witness on each gateway</CardTitle>
        <CardDescription>
          CPU and memory from each home's latest heartbeat against the operator's budget. Median CPU{" "}
          <span className="font-mono">{r.cpu_pct.p50 ?? "—"}%</span> (95th percentile{" "}
          <span className="font-mono">{r.cpu_pct.p95 ?? "—"}%</span>), median memory{" "}
          <span className="font-mono">{r.mem_mb.p50 ?? "—"} MB</span>.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        <DotStrip
          label="CPU"
          unit="%"
          budget={r.budget_cpu_pct}
          values={r.homes.map((h) => ({ home_id: h.home_id, v: h.cpu_pct }))}
        />
        <DotStrip
          label="Memory"
          unit=" MB"
          budget={r.budget_mem_mb}
          values={r.homes.filter((h) => h.mem_mb !== null).map((h) => ({ home_id: h.home_id, v: h.mem_mb as number }))}
        />
        <p className="rounded-2xl border-[1.5px] border-dashed border-foreground/20 px-3.5 py-2.5 text-[12px] leading-snug text-muted-foreground">
          {r.measurement_basis} Budgets are operator settings (TWINSPOTTER_BUDGET_CPU_PCT, TWINSPOTTER_BUDGET_MEM_MB).
        </p>
      </CardContent>
    </Card>
  )
}

function ScriptedIssues({ issues }: { issues: ScriptedIssue[] }) {
  if (!issues.length) return null
  return (
    <Card size="sm" className="border-[1.5px] border-dashed border-foreground/25 bg-card/50 shadow-none">
      <CardHeader>
        <CardTitle>Scripted issues in this demo</CardTitle>
        <CardDescription>
          The simulated week repeats each home's heartbeat unchanged, so the replay scripts these into it. They are not
          produced by the engine.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-1">
        {issues.map((i) => (
          <Link
            key={`${i.kind}-${i.home_id}`}
            to={`/homes/${i.home_id}`}
            className="flex items-center justify-between gap-2 rounded-xl px-2 py-1.5 text-[12.5px] outline-none hover:bg-muted focus-visible:ring-2 focus-visible:ring-ring/50"
          >
            <span className="flex items-center gap-2">
              <Badge variant="notice">{SCRIPTED_LABEL[i.kind]}</Badge>
              <Mono className="font-medium">{i.home_id}</Mono>
            </span>
            <span className="text-muted-foreground">{i.hours} h per simulated week</span>
          </Link>
        ))}
      </CardContent>
    </Card>
  )
}

/** Why the degraded homes are degraded. Stale homes miss heartbeats too, but they have their own tile. */
function degradedHint(d: FleetHealth): string {
  const r = d.degraded_reasons
  if (!r) {
    return `${d.witnesses.homes_with_witness_offline} with a witness offline, ${d.resources.homes_over_budget} over budget`
  }
  const overBudget = (r.cpu_over_budget ?? 0) + (r.mem_over_budget ?? 0)
  return `${r.witness_offline ?? 0} with a witness offline, ${overBudget} over budget, ${r.low_delivery ?? 0} missing heartbeats. A home can have more than one reason.`
}

export function HealthPage() {
  usePageTitle("Health")
  const clock = useFleetClock()
  const health = useApi<FleetHealth>("/v1/fleet/health", { live: true })
  if (health.error) return <ApiError error={health.error} />
  if (!health.data) return <PageSkeleton />
  const d = health.data
  const s = d.settings
  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Witness health"
        description={`Is the detection software alive and light on every gateway, and how much of the benchmark's detection does each home have now? From the heartbeats ${d.homes.total} simulated homes send every ${s.expected_heartbeat_s / 3600} h.`}
      />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Tile label="Healthy" value={d.homes.healthy} of={d.homes.total} tone="ok" hint="Reporting on time, every witness online, within budget" />
        <Tile
          label="Degraded"
          value={d.homes.degraded}
          tone="warning"
          hint={degradedHint(d)}
        />
        <Tile
          label="Stale"
          value={d.homes.stale}
          tone="critical"
          hint={`No heartbeat for more than ${(s.stale_after_s / 3600).toFixed(0)} h`}
        />
        <Tile
          label="Heartbeat delivery"
          value={d.heartbeat_delivery.rate ?? 0}
          percent
          hint={`${d.heartbeat_delivery.received} of ${d.heartbeat_delivery.expected} expected in 24 h; ${rate1(d.heartbeat_delivery.rate_7d.rate)} over 7 days`}
        />
        <Tile
          label="Witnesses online"
          value={d.witnesses.online}
          of={d.witnesses.installed}
          hint={`Gateways and mesh nodes running the witness, of those installed. A stale home's witnesses are not counted as online${d.homes.stale ? ` (${d.homes.stale} stale now)` : ""}, so this can be below the Fleet page's figure.`}
        />
        <Tile
          label="Over budget"
          value={d.resources.homes_over_budget}
          tone="critical"
          hint={`CPU above ${s.budget_cpu_pct}% or memory above ${s.budget_mem_mb} MB. ${d.delivery.homes_with_delayed} homes delivered late in 24 h.`}
        />
      </div>
      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-12">
        <div className="flex min-w-0 flex-col gap-4 xl:col-span-8">
          <IssuesTable data={d} clock={clock} />
          <ResourcesCard data={d} />
        </div>
        <div className="flex min-w-0 flex-col gap-4 xl:col-span-4">
          <PosturePanel data={d} />
          <ScriptedIssues issues={d.simulated_issues} />
        </div>
      </div>
    </div>
  )
}
