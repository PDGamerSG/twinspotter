/** Witness health and coverage posture (`GET /v1/fleet/health`, `GET /v1/homes/{id}/health`): types and the pure
 * helpers the health page and the home strip share. */

export type HealthStatus = "healthy" | "degraded" | "stale"
export type Tier = "gateway_only" | "one_node" | "two_nodes"
export type ReasonCode =
  | "no_heartbeat"
  | "stale"
  | "witness_offline"
  | "cpu_over_budget"
  | "mem_over_budget"
  | "low_delivery"
  | "delayed_delivery"

export interface HealthReason {
  code: ReasonCode
  detail: string
  since: string | null
}

export interface HomeHealthRow {
  home_id: string
  building_id: string | null
  status: HealthStatus
  reasons: HealthReason[]
  last_heartbeat: string | null
  since_last_heartbeat_s: number | null
  witnesses_online: number | null
  witnesses_installed: number | null
  tier_installed: Tier | null
  tier_online: Tier | null
  reference_alarm_rate_installed: number | null
  reference_alarm_rate_online: number | null
  cpu_pct: number | null
  mem_mb: number | null
  frames_processed: number | null
  heartbeats_received: number
  heartbeats_expected: number | null
  delivery_rate: number | null
  delayed_events: number
  max_lag_s: number
  recent_incidents_24h: number
}

export interface HealthSettings {
  expected_heartbeat_s: number
  stale_after_intervals: number
  stale_after_s: number
  budget_cpu_pct: number
  budget_mem_mb: number
  min_delivery: number
  delay_threshold_s: number
}

/** A health issue the replay scripted into the simulated heartbeats (not produced by the engine). */
export interface ScriptedIssue {
  kind: "witness_offline" | "heartbeat_gap" | "cpu_over_budget"
  home_id: string
  building_id: string | null
  starts_after_h: number
  hours: number
  detail: string
  simulated: true
  note: string
}

export interface Dist {
  p50: number | null
  p95: number | null
  max: number | null
}

export interface PostureTier {
  tier: Tier
  label: string
  witnesses: number
  reference_alarm_rate: number
  homes_installed: number
  homes_online: number
}

export interface PostureUpgrade {
  from_tier: Tier
  to_tier: Tier
  homes: number
  home_ids: string[]
  from_rate: number
  to_rate: number
}

export interface PostureRestore {
  home_id: string
  building_id: string | null
  tier_installed: Tier
  tier_online: Tier
  from_rate: number
  to_rate: number
}

export interface FleetHealth {
  simulated: boolean
  fleet_clock: string | null
  window_hours: number
  settings: HealthSettings
  simulated_issues: ScriptedIssue[]
  homes: { total: number; healthy: number; degraded: number; stale: number; reporting: number }
  /** Degraded homes per reason (a home can have several). Older APIs leave it out. */
  degraded_reasons?: Partial<Record<"witness_offline" | "cpu_over_budget" | "mem_over_budget" | "low_delivery", number>>
  witnesses: { online: number; installed: number; homes_with_witness_offline: number }
  heartbeat_delivery: {
    window_hours: number
    received: number
    expected: number
    rate: number | null
    rate_7d: { received: number; expected: number; rate: number | null }
    homes_below_min: number
  }
  resources: {
    measurement_basis: string
    budget_cpu_pct: number
    budget_mem_mb: number
    homes_reporting: number
    cpu_pct: Dist
    mem_mb: Dist
    homes_over_cpu: number
    homes_over_mem: number
    homes_over_budget: number
    homes: { home_id: string; cpu_pct: number; mem_mb: number | null }[]
  }
  delivery: { threshold_s: number; homes_with_delayed: number; delayed_events: number; max_lag_s: number }
  posture: {
    source: string
    simulated: true
    attacker: string
    tiers: PostureTier[]
    homes_not_reporting: number
    upgrade: PostureUpgrade[]
    homes_that_would_gain: number
    restore: PostureRestore[]
  }
  issues_total: number
  issues: HomeHealthRow[]
}

export interface HeartbeatPoint {
  ts: string
  witnesses_online: number
  cpu_pct: number
  mem_mb: number
  frames_processed: number
  gap_before: boolean
}

export interface HeartbeatGap {
  from: string
  to: string | null
  hours: number
  open: boolean
}

export interface HomeHealth extends HomeHealthRow {
  simulated: boolean
  simulated_issues: ScriptedIssue[]
  fleet_clock: string | null
  window_hours: number
  delivery_window: { received: number; expected: number; rate: number } | null
  settings: HealthSettings
  measurement_basis: string
  posture_source: string
  next_tier: Tier | null
  reference_alarm_rate_next: number | null
  gaps: HeartbeatGap[]
  series: HeartbeatPoint[]
}

export const TIER_LABEL: Record<Tier, string> = {
  gateway_only: "Gateway alone",
  one_node: "Gateway + 1 node",
  two_nodes: "Gateway + 2 nodes",
}

export const HEALTH_LABEL: Record<HealthStatus, string> = {
  healthy: "Healthy",
  degraded: "Degraded",
  stale: "Stale",
}

export const healthVariant = (s: HealthStatus) =>
  (({ healthy: "ok", degraded: "warning", stale: "critical" }) as const)[s]

export const REASON_LABEL: Record<ReasonCode, string> = {
  no_heartbeat: "No heartbeat",
  stale: "Stale",
  witness_offline: "Witness offline",
  cpu_over_budget: "CPU over budget",
  mem_over_budget: "Memory over budget",
  low_delivery: "Heartbeats missing",
  delayed_delivery: "Delivered late",
}

/** "98.7%": one decimal, as the benchmark publishes its rates. */
export const rate1 = (x: number | null | undefined) => (x === null || x === undefined ? "—" : `${(x * 100).toFixed(1)}%`)

export type SortKey = "status" | "home" | "witnesses" | "delivery" | "cpu" | "since"
export type SortDir = "asc" | "desc"

const STATUS_RANK: Record<HealthStatus, number> = { stale: 0, degraded: 1, healthy: 2 }

/** Earliest `since` of a row's reasons (the oldest open issue), or null. */
export function issueSince(r: HomeHealthRow): string | null {
  const s = r.reasons.map((x) => x.since).filter((x): x is string => !!x)
  return s.length ? s.sort()[0] : null
}

/** Missing witnesses: installed minus online (0 when unknown). */
const missing = (r: HomeHealthRow) =>
  r.witnesses_installed !== null && r.witnesses_online !== null ? r.witnesses_installed - r.witnesses_online : 0

/** Sorts a copy of the rows. "asc" on status puts stale first; nulls always sort last; ties fall back to home ID. */
export function sortRows(rows: HomeHealthRow[], key: SortKey, dir: SortDir): HomeHealthRow[] {
  const val = (r: HomeHealthRow): number | string | null => {
    switch (key) {
      case "status":
        return STATUS_RANK[r.status]
      case "home":
        return r.home_id
      case "witnesses":
        return missing(r)
      case "delivery":
        return r.delivery_rate
      case "cpu":
        return r.cpu_pct
      case "since":
        return issueSince(r)
    }
  }
  const sign = dir === "asc" ? 1 : -1
  return [...rows].sort((a, b) => {
    const va = val(a)
    const vb = val(b)
    if (va === null && vb !== null) return 1
    if (vb === null && va !== null) return -1
    if (va !== null && vb !== null && va !== vb) return (va < vb ? -1 : 1) * sign
    return a.home_id < b.home_id ? -1 : a.home_id > b.home_id ? 1 : 0
  })
}

/** Position of a value on a 0..max scale as a percentage, clamped to [0, 100]. */
export function scalePct(value: number, max: number): number {
  if (!(max > 0)) return 0
  return Math.min(100, Math.max(0, (value / max) * 100))
}
