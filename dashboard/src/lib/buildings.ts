/** Buildings view (`GET /v1/buildings`, `GET /v1/buildings/{id}`) and the weekly report link: types and the pure
 * helpers the buildings page uses. The contract has a building id only, never a position inside the building, so
 * nothing here places a home anywhere: tiles follow home id, and the scrubber follows the order of sightings. */

import type { HomeStatus, Severity } from "@/lib/api"
import type { HealthStatus, Tier } from "@/lib/health"

export interface BuildingRow {
  building_id: string
  homes: number
  status: Record<HomeStatus, number>
  homes_with_open_alarm_or_warning: number
  homes_to_confirm: number
  alarms_24h: number
  alarms_7d: number
  notices_24h: number
  notices_7d: number
  campaigns_active: number
  campaign_ids_active: string[]
  campaigns_total: number
  tiers_installed: Record<Tier | "unknown", number>
  tiers_online: Record<Tier | "not_reporting", number>
  health: Record<HealthStatus, number>
  last_event: string | null
}

interface Source {
  simulated: boolean
  data_source: "simulation" | "ingested"
  note: string
  fleet_clock: string | null
}

export interface BuildingList extends Source {
  homes_without_building: number
  buildings: BuildingRow[]
}

export interface RosterHome {
  home_id: string
  status: HomeStatus
  health_status: HealthStatus | null
  tier_installed: Tier | null
  tier_online: Tier | null
  witnesses_online: number | null
  witnesses_total: number | null
  last_event_ts: string | null
  last_event_type: string | null
  last_event_kind: string | null
  last_incident_ts: string | null
  last_incident_kind: string | null
  open_alarms: number
  open_incidents: number
  open_notices: number
  open_acknowledged: number
  campaign_ids: string[]
}

export interface SightingHome {
  rank: number
  home_id: string
  first_seen: string
  last_seen: string
  /** Seconds after the building's first sighting of this campaign. */
  offset_s: number
  events: number
  max_severity: Severity
  notice_only: boolean
}

export interface Sighting {
  campaign_id: string
  attacker_fp: string
  active: boolean
  confirmed: boolean
  max_severity: Severity
  first_seen: string
  last_seen: string
  home_count: number
  homes_in_building: number
  homes_elsewhere: number
  order: SightingHome[]
}

export interface BuildingDetail extends Source {
  building_id: string
  summary: BuildingRow
  roster_order: "home_id"
  roster: RosterHome[]
  sightings: Sighting[]
}

// ---- status colouring ------------------------------------------------------------------------------------------

/** Tile colour of a home. "info" reads as OK, as the fleet page's "OK" filter does. A notice stays neutral. */
export type Tone = "critical" | "warning" | "notice" | "ok"

export function toneOf(status: HomeStatus): Tone {
  switch (status) {
    case "critical":
      return "critical"
    case "warning":
      return "warning"
    case "notice":
      return "notice"
    default:
      return "ok"
  }
}

export const TONE_TILE: Record<Tone, string> = {
  critical: "border-critical/35 bg-critical/10",
  warning: "border-warning/45 bg-warning/15",
  notice: "border-dashed border-foreground/35 bg-card",
  ok: "border-border bg-card",
}

export const TONE_BAR: Record<Tone, string> = {
  critical: "bg-critical",
  warning: "bg-warning",
  notice: "bg-foreground/25",
  ok: "bg-ok/45",
}

export const TONE_ORDER: Tone[] = ["critical", "warning", "notice", "ok"]

/** Segments of a building's status bar: homes per tone, worst first, empty tones left out. `pct` sums to 100. */
export function statusSegments(status: Partial<Record<HomeStatus, number>>): { tone: Tone; count: number; pct: number }[] {
  const counts: Record<Tone, number> = { critical: 0, warning: 0, notice: 0, ok: 0 }
  for (const [s, n] of Object.entries(status) as [HomeStatus, number][]) counts[toneOf(s)] += n ?? 0
  const total = TONE_ORDER.reduce((a, t) => a + counts[t], 0)
  if (!total) return []
  return TONE_ORDER.filter((t) => counts[t] > 0).map((t) => ({ tone: t, count: counts[t], pct: (counts[t] / total) * 100 }))
}

// ---- roster and order of sightings -----------------------------------------------------------------------------

/** Roster tiles follow home id (numeric parts compared as numbers), never a position. */
export function rosterOrder<T extends { home_id: string }>(homes: T[]): T[] {
  return [...homes].sort((a, b) => a.home_id.localeCompare(b.home_id, "en", { numeric: true }))
}

/** The homes of one campaign in the order they first saw it: first_seen, then home id. Ranks are renumbered 1..n. */
export function sightingOrder(order: SightingHome[]): SightingHome[] {
  return [...order]
    .sort((a, b) => {
      const ta = Date.parse(a.first_seen)
      const tb = Date.parse(b.first_seen)
      return ta !== tb ? ta - tb : a.home_id.localeCompare(b.home_id, "en", { numeric: true })
    })
    .map((h, i) => ({ ...h, rank: i + 1 }))
}

export type Mark = "current" | "seen"

/** Which homes are lit at scrubber `step` (0 = before the first sighting, n = all n homes have seen it).
 * The step-th home is "current"; the ones before it "seen"; homes not in the map are not lit. */
export function marksAt(order: SightingHome[], step: number): Map<string, Mark> {
  const k = clampStep(step, order.length)
  const out = new Map<string, Mark>()
  order.slice(0, k).forEach((h, i) => out.set(h.home_id, i === k - 1 ? "current" : "seen"))
  return out
}

/** Keeps a step inside 0..total (whole numbers). */
export function clampStep(step: number, total: number): number {
  if (!Number.isFinite(step)) return 0
  return Math.min(Math.max(0, Math.round(step)), Math.max(0, total))
}

/** The step after `step` while playing, or null when the last home has been reached (playback stops there). */
export function nextStep(step: number, total: number): number | null {
  const s = clampStep(step, total)
  return s >= total ? null : s + 1
}

/** Where play starts: from the current step, or from the beginning when the scrubber is already at the end. */
export function playFrom(step: number, total: number): number {
  const s = clampStep(step, total)
  return s >= total ? 0 : s
}

/** "+0 min", "+12 min", "+1 h 5 min", "+2 d 3 h" after the building's first sighting. */
export function fmtOffset(seconds: number): string {
  const m = Math.round(Math.max(0, seconds) / 60)
  if (m < 60) return `+${m} min`
  const h = Math.floor(m / 60)
  if (h < 48) return `+${h} h${m % 60 ? ` ${m % 60} min` : ""}`
  return `+${Math.floor(h / 24)} d${h % 24 ? ` ${h % 24} h` : ""}`
}

// ---- weekly report ---------------------------------------------------------------------------------------------

const BASE: string = import.meta.env.VITE_API_BASE ?? ""

/** Link to the weekly report as a CSV download, for every building or one. */
export function weeklyReportUrl(buildingId?: string | null, base: string = BASE): string {
  const q = new URLSearchParams({ format: "csv" })
  if (buildingId) q.set("building_id", buildingId)
  return `${base}/v1/reports/weekly?${q.toString()}`
}
