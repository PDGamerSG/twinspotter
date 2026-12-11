import { Link } from "react-router"

import { Eyebrow } from "@/components/status"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent } from "@/components/ui/card"
import { useApi } from "@/lib/api"
import { fmtTime } from "@/lib/format"
import { HEALTH_LABEL, REASON_LABEL, TIER_LABEL, healthVariant, rate1, scalePct, type HomeHealth } from "@/lib/health"
import { cn } from "@/lib/utils"

/** One line of witness health on the home page: status and reasons, the week of heartbeats as ticks (gaps left
 * empty, a witness short in amber, over budget in red), and the home's deployment tier with the benchmark's A4
 * alarm rate (simulation). */
export function HomeHealthStrip({ homeId }: { homeId: string }) {
  const res = useApi<HomeHealth>(`/v1/homes/${encodeURIComponent(homeId)}/health`, { live: true })
  const h = res.data
  if (!h || h.home_id !== homeId || !h.fleet_clock) return null
  const end = new Date(h.fleet_clock).getTime()
  const span = h.window_hours * 3600_000
  const start = end - span
  const installed = h.witnesses_installed ?? 0
  const scripted = h.simulated_issues.length > 0
  return (
    <Card size="sm">
      <CardContent className="flex flex-col gap-3 lg:flex-row lg:items-center lg:gap-6">
        <div className="flex shrink-0 flex-wrap items-center gap-2">
          <Eyebrow>Witness health</Eyebrow>
          <Badge variant={healthVariant(h.status)}>{HEALTH_LABEL[h.status]}</Badge>
          {h.reasons.filter((r) => r.code !== "stale").map((r) => (
            <Badge key={r.code} variant="outline" title={r.detail}>
              {REASON_LABEL[r.code]}
            </Badge>
          ))}
          {scripted ? (
            <Badge variant="notice" title={h.simulated_issues.map((i) => `${i.detail} (${i.note})`).join("; ")}>
              Scripted
            </Badge>
          ) : null}
        </div>
        <div className="flex min-w-0 flex-1 flex-col gap-1">
          <div
            className="relative h-5 overflow-hidden rounded-full bg-muted"
            role="img"
            aria-label={`${h.series.length} heartbeats in the last ${h.window_hours / 24} days, ${h.gaps.length} gaps`}
          >
            {h.gaps.map((g) => {
              const a = scalePct(new Date(g.from).getTime() - start, span)
              const b = g.to ? scalePct(new Date(g.to).getTime() - start, span) : 100
              return (
                <span
                  key={g.from}
                  className="absolute inset-y-0.5 rounded-full border-[1.5px] border-dashed border-critical/60"
                  style={{ left: `${a}%`, width: `${Math.max(0.5, b - a)}%` }}
                  title={`No heartbeat for ${g.hours} h from ${fmtTime(g.from)} UTC`}
                />
              )
            })}
            {h.series.map((p) => {
              const short = p.witnesses_online < installed
              const over = p.cpu_pct > h.settings.budget_cpu_pct || p.mem_mb > h.settings.budget_mem_mb
              return (
                <span
                  key={p.ts}
                  className={cn(
                    "absolute inset-y-1 w-[3px] -translate-x-1/2 rounded-full",
                    over ? "bg-critical" : short ? "bg-warning" : "bg-foreground/35"
                  )}
                  style={{ left: `${scalePct(new Date(p.ts).getTime() - start, span)}%` }}
                  title={`${fmtTime(p.ts)} UTC: ${p.witnesses_online} of ${installed} witnesses, CPU ${p.cpu_pct}%, ${p.mem_mb} MB`}
                />
              )
            })}
          </div>
          <div className="flex justify-between text-[11px] text-muted-foreground">
            <span>{h.window_hours / 24} days ago</span>
            <span>
              {h.delivery_window
                ? `${h.delivery_window.received} of ${h.delivery_window.expected} heartbeats received`
                : "No heartbeat received"}
            </span>
            <span>now</span>
          </div>
        </div>
        <div className="flex shrink-0 flex-col gap-0.5 text-[12px] lg:max-w-72 lg:text-right">
          <span>
            {h.tier_installed ? TIER_LABEL[h.tier_installed] : "Deployment unknown"}
            {h.tier_online && h.tier_online !== h.tier_installed ? (
              <span className="text-critical"> · {TIER_LABEL[h.tier_online].toLowerCase()} now</span>
            ) : null}
          </span>
          <span className="text-muted-foreground">
            A4 alarm rate <span className="font-mono text-foreground">{rate1(h.reference_alarm_rate_online ?? h.reference_alarm_rate_installed)}</span>{" "}
            in simulation
            {h.next_tier ? (
              <>
                ; one more node: <span className="font-mono text-foreground">{rate1(h.reference_alarm_rate_next)}</span>
              </>
            ) : null}
            .{" "}
            <Link to="/health" className="whitespace-nowrap underline-offset-2 hover:underline">
              Fleet health
            </Link>
          </span>
        </div>
      </CardContent>
    </Card>
  )
}
