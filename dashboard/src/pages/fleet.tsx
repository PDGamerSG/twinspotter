import NumberFlow from "@number-flow/react"
import * as React from "react"
import { Link, useNavigate } from "react-router"
import { Bar, BarChart, CartesianGrid, Cell, LabelList, XAxis, YAxis } from "recharts"

import { useFleetClock } from "@/components/app-shell"
import { ApiError, Mono, PageHeader, PageSkeleton, StatusBadge } from "@/components/status"
import { Badge } from "@/components/ui/badge"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ChartContainer, ChartTooltip, ChartTooltipContent, type ChartConfig } from "@/components/ui/chart"
import { Progress } from "@/components/ui/progress"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import {
  useApi,
  type CampaignList,
  type FleetReadiness,
  type FleetSummary,
  type HomeRow,
  type Incident,
} from "@/lib/api"
import { CAP_LABEL, TYPE_LABEL, ago, fmtTime, pct } from "@/lib/format"

const STATUS_ORDER = { critical: 0, warning: 1, info: 2, ok: 3 } as const

/** The page's one animated moment: headline figures count up once when the data arrives. */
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
  tone?: "critical" | "ok"
}) {
  const [shown, setShown] = React.useState(0)
  React.useEffect(() => {
    const id = requestAnimationFrame(() => setShown(value))
    return () => cancelAnimationFrame(id)
  }, [value])
  return (
    <Card size="sm">
      <CardHeader>
        <CardDescription className="uppercase tracking-wide text-[0.625rem]">{label}</CardDescription>
      </CardHeader>
      <CardContent className="flex items-baseline gap-1.5">
        <NumberFlow
          value={shown}
          className={
            tone === "critical" && value > 0
              ? "text-3xl font-semibold text-critical"
              : tone === "ok"
                ? "text-3xl font-semibold text-ok"
                : "text-3xl font-semibold"
          }
        />
        {of !== undefined ? <span className="text-sm text-muted-foreground">/ {of}</span> : null}
      </CardContent>
      {hint ? <CardContent className="text-[0.6875rem] text-muted-foreground">{hint}</CardContent> : null}
    </Card>
  )
}

const distConfig = {
  homes: { label: "Homes", color: "var(--chart-3)" },
} satisfies ChartConfig

function ReadinessChart({ data }: { data: FleetReadiness }) {
  const fills = ["var(--chart-1)", "var(--chart-2)", "var(--chart-3)", "var(--chart-4)", "var(--chart-5)"]
  return (
    <Card className="col-span-5">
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
            <CartesianGrid vertical={false} />
            <XAxis dataKey="range" tickLine={false} axisLine={false} tickMargin={8} />
            <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={40} />
            <ChartTooltip cursor={false} content={<ChartTooltipContent hideIndicator labelFormatter={(l) => `Score ${l}`} />} />
            <Bar dataKey="homes" radius={[2, 2, 0, 0]} isAnimationActive={false}>
              {data.distribution.map((_, i) => (
                <Cell key={i} fill={fills[i]} />
              ))}
              <LabelList dataKey="homes" position="top" className="fill-foreground" fontSize={11} />
            </Bar>
          </BarChart>
        </ChartContainer>
        <div className="mt-3 grid grid-cols-3 gap-2 text-[0.6875rem]">
          {Object.entries(data.security_modes).map(([mode, n]) => (
            <div key={mode} className="flex items-center justify-between rounded-md bg-muted px-2 py-1">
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
    <Card className="col-span-7">
      <CardHeader>
        <CardTitle>Device models blocking WPA3-only</CardTitle>
        <CardDescription>
          Ranked by homes blocked. "Sole blocker" counts homes that could switch to WPA3-only if only this model
          were fixed or moved.
        </CardDescription>
      </CardHeader>
      <CardContent>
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
                  <span className="font-medium">{m.vendor}</span> <span className="text-muted-foreground">{m.model_hint}</span>
                  <span className="ml-1.5 font-mono text-[0.625rem] text-muted-foreground">Wi-Fi {m.wifi_gens.join("/")}</span>
                </TableCell>
                <TableCell>
                  <div className="flex items-center gap-2">
                    <Progress value={m.share_of_homes * 100} className="w-24" aria-label="Share of homes" />
                    <span className="font-mono">
                      {m.homes_blocked} <span className="text-muted-foreground">({pct(m.share_of_homes)})</span>
                    </span>
                  </div>
                </TableCell>
                <TableCell className="text-right font-mono">{m.sole_blocker_homes}</TableCell>
                <TableCell className="text-right font-mono">{m.devices}</TableCell>
                <TableCell>
                  {m.legacy ? <Badge variant="critical">Legacy {m.legacy}</Badge> : null}{" "}
                  {m.needs_transition ? <Badge variant="warning">Transition {m.needs_transition}</Badge> : null}
                </TableCell>
                <TableCell className="text-muted-foreground">{missingSummary(m.missing_caps)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  )
}

function HomesTable({ homes, clock }: { homes: HomeRow[]; clock: string | null }) {
  const navigate = useNavigate()
  const rows = [...homes].sort(
    (a, b) =>
      STATUS_ORDER[a.status] - STATUS_ORDER[b.status] ||
      b.open_incidents - a.open_incidents ||
      (a.readiness_score ?? 101) - (b.readiness_score ?? 101)
  )
  return (
    <Card className="col-span-8">
      <CardHeader>
        <CardTitle>Homes</CardTitle>
        <CardDescription>Sorted by status, then open incidents, then readiness. Select a row to open the home.</CardDescription>
      </CardHeader>
      <CardContent>
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Home</TableHead>
              <TableHead>Building</TableHead>
              <TableHead>Status</TableHead>
              <TableHead className="text-right">Open incidents</TableHead>
              <TableHead className="w-40">Readiness</TableHead>
              <TableHead>Mode</TableHead>
              <TableHead className="text-right">Witnesses</TableHead>
              <TableHead>Campaign</TableHead>
              <TableHead className="text-right">Last report</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((h) => (
              <TableRow
                key={h.home_id}
                className="cursor-pointer"
                onClick={() => navigate(`/homes/${h.home_id}`)}
              >
                <TableCell>
                  <Link to={`/homes/${h.home_id}`} className="font-mono font-medium hover:underline" onClick={(e) => e.stopPropagation()}>
                    {h.home_id}
                  </Link>
                </TableCell>
                <TableCell className="font-mono text-muted-foreground">{h.building_id ?? "—"}</TableCell>
                <TableCell>
                  {h.protected ? <StatusBadge status={h.status} /> : <Badge variant="outline">Silent</Badge>}
                </TableCell>
                <TableCell className="text-right font-mono">{h.open_incidents || "—"}</TableCell>
                <TableCell>
                  {h.readiness_score === null ? (
                    <span className="text-muted-foreground">No report</span>
                  ) : (
                    <div className="flex items-center gap-2">
                      <Progress value={h.readiness_score} className="w-20" aria-label="Readiness score" />
                      <span className="font-mono">{h.readiness_score}</span>
                    </div>
                  )}
                </TableCell>
                <TableCell className="text-muted-foreground">{h.security_mode ?? "—"}</TableCell>
                <TableCell className="text-right font-mono">{h.witnesses_online ?? "—"}</TableCell>
                <TableCell>
                  {h.campaign_ids.length ? <Badge variant="info">{h.campaign_ids.length} linked</Badge> : <span className="text-muted-foreground">—</span>}
                </TableCell>
                <TableCell className={h.protected ? "text-right text-muted-foreground" : "text-right text-critical"}>
                  {h.protected ? ago(h.last_seen, clock) : `Silent ${ago(h.last_seen, clock)}`}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  )
}

function RecentIncidents({ incidents }: { incidents: Incident[] }) {
  return (
    <Card className="col-span-4">
      <CardHeader>
        <CardTitle>Latest incidents</CardTitle>
        <CardDescription>Evil twins and downgrade attempts, newest first.</CardDescription>
        <CardAction>
          <Badge variant="outline">{incidents.length}</Badge>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col">
        {incidents.map((i) => (
          <Link
            key={i.event_id}
            to={`/homes/${i.home_id}?event=${i.event_id}`}
            className="grid grid-cols-[auto_1fr_auto] items-center gap-x-3 gap-y-0.5 border-b py-2 last:border-b-0 hover:bg-muted/50"
          >
            <span className="font-mono text-muted-foreground">{fmtTime(i.ts)}</span>
            <span className="truncate">
              <span className="font-medium">{TYPE_LABEL[i.type]}</span> <Mono className="text-muted-foreground">{i.home_id}</Mono>
            </span>
            <StatusBadge status={i.severity} />
            <span />
            <span className="truncate text-[0.6875rem] text-muted-foreground">
              "{i.ssid}" · score {pct(i.score)} · heard by {i.witnesses_heard.length}/{i.witnesses_total} · <Mono>{i.attacker_fp}</Mono>
            </span>
            <span />
          </Link>
        ))}
      </CardContent>
    </Card>
  )
}

export function FleetPage() {
  const clock = useFleetClock()
  const summary = useApi<FleetSummary>("/v1/fleet/summary")
  const readiness = useApi<FleetReadiness>("/v1/fleet/readiness")
  const homes = useApi<{ homes: HomeRow[] }>("/v1/homes")
  const incidents = useApi<{ incidents: Incident[] }>("/v1/incidents?limit=10")
  const campaigns = useApi<CampaignList>("/v1/fleet/campaigns")

  const error = summary.error ?? readiness.error ?? homes.error ?? incidents.error ?? campaigns.error
  if (error) return <ApiError error={error} />
  if (!summary.data || !readiness.data || !homes.data || !incidents.data || !campaigns.data) return <PageSkeleton />
  const s = summary.data
  const active = campaigns.data.campaigns.filter((c) => c.active)

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Fleet overview"
        description={`${s.homes_total} homes in ${s.buildings} buildings and stand-alone, ${s.events_total} events received.`}
      />
      <div className="grid grid-cols-5 gap-4">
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
          hint={`${s.open_critical} critical, ${s.open_warning} warning, in ${s.homes_with_open_incidents} homes`}
        />
        <Kpi
          label="Active campaigns"
          value={s.active_campaigns}
          tone="critical"
          hint={
            active.length ? (
              <Link to="/campaigns" className="hover:underline">
                {active[0].home_count} homes in {active[0].buildings.join(", ") || "no building"} share{" "}
                <Mono>{active[0].attacker_fp}</Mono>
              </Link>
            ) : (
              `${s.campaigns_total} campaigns on record`
            )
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
      <div className="grid grid-cols-12 gap-4">
        <ReadinessChart data={readiness.data} />
        <BlockingModels data={readiness.data} />
      </div>
      <div className="grid grid-cols-12 items-start gap-4">
        <HomesTable homes={homes.data.homes} clock={clock} />
        <RecentIncidents incidents={incidents.data.incidents} />
      </div>
    </div>
  )
}
