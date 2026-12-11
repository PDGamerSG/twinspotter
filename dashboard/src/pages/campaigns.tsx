import * as React from "react"
import { Link, useLocation } from "react-router"
import { CartesianGrid, Scatter, ScatterChart, XAxis, YAxis, ZAxis } from "recharts"

import { useFleetClock } from "@/components/app-shell"
import { ApiError, Eyebrow, KindBadge, Mono, PageHeader, PageSkeleton, StatusBadge } from "@/components/status"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ChartContainer, ChartLegend, ChartLegendContent, ChartTooltip, type ChartConfig } from "@/components/ui/chart"
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { useApi, type Campaign, type CampaignList, type Incident } from "@/lib/api"
import { TYPE_LABEL, ago, fmtDuration, fmtTime, fmtTimeSec, pct } from "@/lib/format"
import { usePageTitle } from "@/lib/use-page-title"
import { cn } from "@/lib/utils"

const WINDOWS = ["6", "24", "72"]

const timelineConfig = {
  twin_detected: { label: "Evil twin", color: "var(--foreground)" },
  downgrade_attempt: { label: "Downgrade attempt", color: "var(--critical)" },
  notice: { label: "Same-name network (to confirm)", color: "var(--muted-foreground)" },
} satisfies ChartConfig

/** This page's one animated moment: a slow pulse on campaigns that are still active. */
function LiveDot() {
  return (
    <span className="relative flex size-2">
      <span className="absolute inline-flex size-full rounded-full bg-critical opacity-60 motion-safe:animate-ping" />
      <span className="relative inline-flex size-2 rounded-full bg-critical" />
    </span>
  )
}

function CampaignTimeline({ campaign }: { campaign: Campaign }) {
  const q = new URLSearchParams({
    attacker_fp: campaign.attacker_fp,
    since: campaign.first_seen,
    until: campaign.last_seen,
    limit: "1000",
  })
  const inc = useApi<{ incidents: Incident[] }>(`/v1/incidents?${q}`, { live: true })
  const homes = campaign.homes.map((h) => h.home_id)
  const first = new Date(campaign.first_seen).getTime()
  const last = new Date(campaign.last_seen).getTime()
  const pad = Math.max(5 * 60_000, (last - first) * 0.06)
  const series = (type: string) =>
    (inc.data?.incidents ?? [])
      .filter((i) => (type === "notice" ? i.kind === "notice" : i.type === type && i.kind !== "notice"))
      .filter((i) => homes.includes(i.home_id))
      .map((i) => ({
        t: new Date(i.ts).getTime(),
        row: homes.indexOf(i.home_id),
        home: i.home_id,
        score: i.score,
        ts: i.ts,
        severity: i.severity,
      }))

  return (
    <ChartContainer config={timelineConfig} className="aspect-auto w-full" style={{ height: 56 + homes.length * 30 }}>
      <ScatterChart margin={{ top: 8, right: 16, bottom: 4, left: 8 }}>
        <CartesianGrid horizontal={false} />
        <XAxis
          type="number"
          dataKey="t"
          domain={[first - pad, last + pad]}
          tickFormatter={(v: number) => fmtTime(new Date(v).toISOString(), false)}
          tickLine={false}
          axisLine={false}
          tickCount={7}
        />
        {/* One row per home, in first-seen order. A numeric row index keeps the order fixed whatever
            the mix of series (twins, downgrades, notices). */}
        <YAxis
          type="number"
          dataKey="row"
          reversed
          domain={[-0.5, homes.length - 0.5]}
          ticks={homes.map((_, k) => k)}
          interval={0}
          tickFormatter={(k: number) => homes[k] ?? ""}
          width={76}
          tickLine={false}
          axisLine={false}
          tick={{ fontFamily: "var(--font-mono)", fontSize: 11 }}
        />
        <ZAxis type="number" dataKey="score" range={[60, 140]} />
        <ChartTooltip
          cursor={false}
          content={({ payload }) => {
            const p = payload?.[0]?.payload as { home: string; ts: string; score: number } | undefined
            if (!p) return null
            return (
              <div className="rounded-xl border bg-popover px-3 py-2 text-xs shadow-lg">
                <div className="font-mono">{p.home}</div>
                <div className="text-muted-foreground">
                  {fmtTimeSec(p.ts)} UTC · score {pct(p.score)}
                </div>
              </div>
            )
          }}
        />
        <Scatter name="twin_detected" data={series("twin_detected")} fill="var(--color-twin_detected)" isAnimationActive={false} />
        {campaign.notice_events ? (
          <Scatter name="notice" data={series("notice")} fill="var(--color-notice)" shape="square" isAnimationActive={false} />
        ) : null}
        <Scatter
          name="downgrade_attempt"
          data={series("downgrade_attempt")}
          fill="var(--color-downgrade_attempt)"
          shape="diamond"
          isAnimationActive={false}
        />
        <ChartLegend content={<ChartLegendContent nameKey="name" />} />
      </ScatterChart>
    </ChartContainer>
  )
}

/** "7 evil twin, 2 downgrade attempt, 2 same-name notice": notices are not counted as evil twins. */
function eventMix(c: Campaign): string {
  const parts = Object.entries(c.event_types)
    .map(([t, n]) => [t, t === "twin_detected" ? n - c.notice_events : n] as const)
    .filter(([, n]) => n > 0)
    .map(([t, n]) => `${n} ${TYPE_LABEL[t].toLowerCase()}`)
  if (c.notice_events) parts.push(`${c.notice_events} same-name notice${c.notice_events > 1 ? "s" : ""}`)
  return parts.join(", ")
}

/** Homes that saw this transmitter only as a same-name notice (no alarm or warning there). */
function noticeOnlyHomes(c: Campaign): number {
  return c.homes.filter((h) => h.notice_only).length
}

function CampaignCard({ c, highlighted }: { c: Campaign; highlighted: boolean }) {
  const clock = useFleetClock()
  return (
    <Card
      id={c.campaign_id}
      className={cn(
        "scroll-mt-28",
        highlighted && "ring-2 ring-signal",
        !c.confirmed && "border-[1.5px] border-dashed border-foreground/25 bg-card/60 shadow-none"
      )}
    >
      <CardHeader className="gap-2 border-b border-border/70">
        <CardTitle className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
          {c.active && c.confirmed ? <LiveDot /> : null}
          <span>Transmitter</span>
          <Mono className="font-sans text-[15px] font-semibold">{c.attacker_fp}</Mono>
          <span className="text-muted-foreground">seen by {c.home_count} homes</span>
        </CardTitle>
        <CardDescription className="flex flex-wrap gap-x-4 gap-y-1">
          <span>
            Campaign <Mono>{c.campaign_id}</Mono>
          </span>
          <span>
            {fmtTime(c.first_seen)} to {fmtTime(c.last_seen, false)} UTC ({fmtDuration(c.span_minutes)})
          </span>
          <span>Last seen {ago(c.last_seen, clock)}</span>
          <span>
            {c.event_count} events: {eventMix(c)}
          </span>
          <span>Advertised {c.advertised_security.join(", ")}</span>
          {c.distinct_ssids > 1 ? <span>{c.distinct_ssids} different network names</span> : null}
          {c.confirmed ? (
            noticeOnlyHomes(c) ? (
              <span>
                {noticeOnlyHomes(c)} {noticeOnlyHomes(c) === 1 ? "home" : "homes"} it has not attacked saw only same-name
                notices
              </span>
            ) : null
          ) : (
            <span>Every sighting is a notice: no alarm or warning yet</span>
          )}
        </CardDescription>
        <div className="flex flex-wrap items-center gap-1.5 pt-1">
          {c.buildings.map((b) => (
            <Badge key={b} variant="outline" className="font-mono" render={<Link to={`/buildings/${encodeURIComponent(b)}`} />}>
              {b}
            </Badge>
          ))}
          {c.homes_without_building ? <Badge variant="outline">{c.homes_without_building} stand-alone</Badge> : null}
          {c.confirmed ? <Badge variant="critical">Confirmed</Badge> : <Badge variant="notice">Unconfirmed: to confirm</Badge>}
          {c.confirmed ? <StatusBadge status={c.max_severity} /> : null}
          <Badge variant={c.active ? (c.confirmed ? "critical" : "outline") : "secondary"}>{c.active ? "Active" : "Ended"}</Badge>
        </div>
      </CardHeader>
      <CardContent className="grid grid-cols-1 gap-6 min-[1800px]:grid-cols-12">
        <div className="flex min-w-0 flex-col gap-1 min-[1800px]:col-span-5">
          <Eyebrow>When each home saw it</Eyebrow>
          <CampaignTimeline campaign={c} />
        </div>
        <div className="min-w-0 min-[1800px]:col-span-7">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Home</TableHead>
                <TableHead>Building</TableHead>
                <TableHead>First seen</TableHead>
                <TableHead className="text-right">Events</TableHead>
                <TableHead>Kind</TableHead>
                <TableHead>SSID shown</TableHead>
                <TableHead>Heard by</TableHead>
                <TableHead className="text-right">Max score</TableHead>
                <TableHead>Severity</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {c.homes.map((h) => (
                <TableRow key={h.home_id}>
                  <TableCell>
                    <Link to={`/homes/${h.home_id}?event=${h.event_ids[h.event_ids.length - 1]}`} className="font-mono font-medium hover:underline">
                      {h.home_id}
                    </Link>
                  </TableCell>
                  <TableCell className="font-mono text-muted-foreground">{h.building_id ?? "—"}</TableCell>
                  <TableCell className="font-mono">{fmtTimeSec(h.first_seen)}</TableCell>
                  <TableCell className="text-right font-mono">{h.events}</TableCell>
                  <TableCell>
                    <div className="flex flex-wrap gap-1">
                      {h.notice_only
                        ? null
                        : h.types.map((t) => (
                            <Badge key={t} variant={t === "downgrade_attempt" ? "critical" : "secondary"}>
                              {TYPE_LABEL[t]}
                            </Badge>
                          ))}
                      {h.notice_events ? <Badge variant="notice">Same-name network{h.notice_events > 1 ? ` ×${h.notice_events}` : ""}</Badge> : null}
                      {h.bssid_cloned ? <Badge variant="outline">BSSID cloned</Badge> : null}
                    </div>
                  </TableCell>
                  <TableCell>{h.ssids.join(", ")}</TableCell>
                  <TableCell className="font-mono text-muted-foreground">{h.witnesses_heard.join(", ")}</TableCell>
                  <TableCell className="text-right font-mono">{pct(h.max_score)}</TableCell>
                  <TableCell>
                    {h.notice_only ? <KindBadge kind="notice" /> : <StatusBadge status={h.max_severity} />}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      </CardContent>
    </Card>
  )
}

export function CampaignsPage() {
  usePageTitle("Campaigns")
  const [windowHours, setWindowHours] = React.useState("24")
  const data = useApi<CampaignList>(`/v1/fleet/campaigns?window_hours=${windowHours}`, { live: true })
  const { hash } = useLocation()
  const target = hash.replace("#", "")

  React.useEffect(() => {
    if (target && data.data) document.getElementById(target)?.scrollIntoView({ block: "start" })
  }, [target, data.data])

  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Campaigns"
        description="Homes that saw the same transmitter. One radio fingerprint seen by two or more homes, with consecutive sightings no more than the window apart, is one campaign. A campaign is confirmed once any home raised an alarm or warning; one made only of same-name notices is unconfirmed."
      >
        <div className="flex items-center gap-2">
          <Eyebrow>Window</Eyebrow>
          <ToggleGroup
            size="sm"
           
            value={[windowHours]}
            onValueChange={(v) => v[0] && setWindowHours(v[0])}
            aria-label="Correlation window"
          >
            {WINDOWS.map((w) => (
              <ToggleGroupItem key={w} value={w} className="font-mono">
                {w} h
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        </div>
      </PageHeader>
      {data.error ? (
        <ApiError error={data.error} />
      ) : !data.data ? (
        <PageSkeleton />
      ) : data.data.campaigns.length === 0 ? (
        <Card>
          <CardContent>
            <Empty>
              <EmptyHeader>
                <EmptyTitle>No campaigns in a {windowHours} h window</EmptyTitle>
                <EmptyDescription>No transmitter fingerprint was seen by two or more homes inside the window.</EmptyDescription>
              </EmptyHeader>
            </Empty>
          </CardContent>
        </Card>
      ) : (
        <>
          <div className="flex flex-wrap gap-2 text-[12.5px] text-muted-foreground [&>span]:rounded-full [&>span]:bg-card [&>span]:px-3 [&>span]:py-1.5">
            <span>
              <span className="font-mono text-foreground">{data.data.count}</span> campaigns
            </span>
            <span>
              <span className="font-mono text-foreground">{data.data.campaigns.filter((c) => c.active).length}</span> active
            </span>
            <span>
              <span className="font-mono text-foreground">{data.data.campaigns.filter((c) => c.confirmed).length}</span>{" "}
              confirmed
            </span>
            <span>
              <span className="font-mono text-foreground">{data.data.campaigns.filter((c) => !c.confirmed).length}</span>{" "}
              unconfirmed (notices only)
            </span>
            <span>
              <span className="font-mono text-foreground">
                {new Set(data.data.campaigns.flatMap((c) => c.homes.map((h) => h.home_id))).size}
              </span>{" "}
              homes involved
            </span>
          </div>
          {data.data.campaigns.map((c) => (
            <CampaignCard key={c.campaign_id} c={c} highlighted={c.campaign_id === target} />
          ))}
        </>
      )}
    </div>
  )
}
