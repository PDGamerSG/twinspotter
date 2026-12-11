import * as React from "react"

import { LiveTickContext, RefreshContext } from "@/lib/live-context"

export type Severity = "info" | "warning" | "critical"
/** How the fleet reads a twin or downgrade event. A notice is a new same-name network to confirm, not an attack. */
export type IncidentKind = "alarm" | "warning" | "notice" | "info"
/** Home status: "notice" (a same-name network to confirm) ranks below a real warning. */
export type HomeStatus = Severity | "notice" | "ok"
/** Explanation language code: en, hi, ta (templates) or a machine-translated one such as bn. */
export type Lang = string
export type Verdict = "wpa3_ready" | "needs_transition" | "legacy"

export interface Evidence {
  check: string
  witness_id: string
  observed: string
  expected: string
  weight: number
}

export interface Incident {
  event_id: string
  home_id: string
  building_id: string | null
  ts: string
  type: "twin_detected" | "downgrade_attempt"
  severity: Severity
  ssid: string
  subject_bssid: string
  bssid_cloned: boolean
  score: number
  witnesses_total: number
  witnesses_heard: string[]
  evidence: Evidence[]
  attacker_fp: string
  time_to_detect_ms: number
  advertised_security: string
  client_id: string | null
  kind: IncidentKind
  /** A notice whose BSSID later raised an alarm in the same home. */
  escalated: boolean
  /** Operator triage state. Acknowledged incidents stay open; resolved and known-neighbour ones are closed. */
  state: TriageState
  /** The operator action behind `state`, or null for an untouched incident. */
  triage: TriageInfo | null
}

export type TriageState = "open" | "acknowledged" | "resolved" | "known_neighbour"

export interface TriageInfo {
  state: TriageState
  note: string | null
  actor: string
  updated_at: string
  /** "session" when the action is kept only for this browser (read-only demo), "global" otherwise. */
  scope: "session" | "global"
  /** True for a notice from a BSSID that an earlier action put on the home's allowlist. */
  suppressed: boolean
  allowlisted_by: string | null
}

export interface AllowlistEntry {
  bssid: string
  event_id: string
  note: string | null
  actor: string
  added_at: string
  updated_at: string
  scope: "session" | "global"
  /** An alarm from this BSSID in the home overrides the allowlist. */
  revoked: boolean
  revoked_by: string | null
}

/** A home's allowlist. `known_neighbours` is the key the edge home configuration reads. */
export interface Allowlist {
  home_id: string
  known_neighbours: string[]
  version: string
  updated_at: string | null
  entries: AllowlistEntry[]
}

export interface TriageResult {
  event_id: string
  home_id: string
  kind: IncidentKind
  state: TriageState
  note: string | null
  actor: string
  updated_at: string
  scope: "session" | "global"
  session_scoped: boolean
  session_id?: string
  message: string
  incident: Incident | null
  home: { status: HomeStatus; open_incidents: number; open_notices: number; open_acknowledged: number }
  allowlist: Allowlist
}

export interface TriageStatus {
  mode: "session" | "global"
  session_scoped: boolean
  session_ttl_s: number | null
  writes_per_minute: number
}

export interface Device {
  device_id: string
  vendor: string
  model_hint: string
  wifi_gen: number
  caps: Record<string, boolean>
  verdict: Verdict
}

export interface PlanStep {
  step: number
  action: string
  detail: string
}

export interface ReadinessReport {
  event_id: string
  ts: string
  home_score: number
  security_mode: "WPA2" | "WPA3-transition" | "WPA3"
  devices: Device[]
  plan: PlanStep[]
}

export interface Heartbeat {
  event_id: string
  ts: string
  witnesses_online: number
  frames_processed: number
  cpu_pct: number
  mem_mb: number
}

export interface HomeRow {
  home_id: string
  building_id: string | null
  last_seen: string
  events: number
  protected: boolean
  status: HomeStatus
  incident_count: number
  /** Open alarms and warnings; notices are counted apart. */
  open_incidents: number
  /** Open notices that have not escalated: same-name networks to confirm. */
  open_notices: number
  notice_count: number
  notice_in_confirmed_campaign: boolean
  /** Open incidents and notices that an operator has acknowledged. */
  open_acknowledged: number
  last_incident: string | null
  readiness_score: number | null
  security_mode: string | null
  blocking_devices: number | null
  device_count: number | null
  witnesses_online: number | null
  heartbeat_ts: string | null
  campaign_ids: string[]
}

export interface HomeDetail extends HomeRow {
  readiness: ReadinessReport | null
  readiness_history: { ts: string; home_score: number }[]
  heartbeat: Heartbeat | null
  heartbeat_history: { ts: string; witnesses_online: number; cpu_pct: number; mem_mb: number }[]
  incidents: Incident[]
  allowlist: Allowlist
  witnesses_seen: string[]
  witnesses_total: number | null
}

export interface FleetSummary {
  fleet_clock: string | null
  open_window_hours: number
  events_total: number
  homes_total: number
  homes_protected: number
  buildings: number
  witnesses_online: number
  open_incidents: number
  open_critical: number
  open_warning: number
  homes_with_open_incidents: number
  open_by_type: Record<string, number>
  open_notices: number
  open_acknowledged: number
  homes_to_confirm: number
  campaigns_total: number
  /** Active campaigns with at least one alarm or warning. */
  active_campaigns: number
  /** Active campaigns made only of notices. */
  active_unconfirmed_campaigns: number
  homes_with_report: number
  median_readiness: number | null
  homes_ready_for_wpa3_only: number
}

export interface BlockingModel {
  rank: number
  vendor: string
  model_hint: string
  homes_blocked: number
  share_of_homes: number
  sole_blocker_homes: number
  devices: number
  legacy: number
  needs_transition: number
  wifi_gens: number[]
  missing_caps: string[]
  home_ids: string[]
}

export interface FleetReadiness {
  homes_with_report: number
  distribution: { range: string; min: number; max: number; homes: number }[]
  median_score: number | null
  mean_score: number | null
  homes_ready_for_wpa3_only: number
  security_modes: Record<string, number>
  device_verdicts: Record<Verdict, number>
  blocking_models: BlockingModel[]
}

export interface CampaignHome {
  home_id: string
  building_id: string | null
  first_seen: string
  last_seen: string
  events: number
  event_ids: string[]
  types: string[]
  max_severity: Severity
  max_score: number
  ssids: string[]
  bssid_cloned: boolean
  witnesses_heard: string[]
  notice_events: number
  notice_only: boolean
}

export interface Campaign {
  campaign_id: string
  attacker_fp: string
  home_count: number
  homes: CampaignHome[]
  buildings: string[]
  homes_without_building: number
  first_seen: string
  last_seen: string
  span_minutes: number
  event_count: number
  event_types: Record<string, number>
  max_severity: Severity
  max_score: number
  subject_bssids: string[]
  advertised_security: string[]
  distinct_ssids: number
  notice_events: number
  /** False when every sighting is a notice: no alarm or warning yet. */
  confirmed: boolean
  active: boolean
}

export interface CampaignList {
  window_hours: number
  min_homes: number
  count: number
  campaigns: Campaign[]
}

export interface Explanation {
  event_id: string
  event_type: string
  home_id: string
  ts: string
  severity: Severity
  kind: IncidentKind | null
  lang: Lang
  title: string
  what_happened: string
  what_it_means: string
  what_to_do: string
  urgency: string
  evidence: string[]
  /** One plain-language note per newer evidence check in this event. */
  check_notes: string[]
  steps: string[]
  fields_used: string[]
  requested_lang: string
  source: "template" | "machine_translation"
  translation_withheld: boolean
  withheld_reason: string | null
}

export interface ExplainLanguage {
  code: string
  name: string
  native_name: string
  source: "template" | "machine_translation"
}

export interface ExplainLanguages {
  machine_translation_enabled: boolean
  languages: ExplainLanguage[]
}

export interface AssistantStatus {
  enabled: boolean
  reason: string | null
  model: string
  daily_limit: number
  used_today: number
  remaining_today: number
  per_client_per_minute: number
  max_question_chars: number
  languages: { code: string; name: string }[]
  suggested_questions: string[]
}

export interface AssistantToolCall {
  name: string
  arguments: Record<string, unknown>
  summary: string
  is_error: boolean
}

export interface AssistantAnswer {
  answer: string
  tool_calls: AssistantToolCall[]
  model: string
  lang: string
  turns: number
  turn_limit_reached: boolean
  truncated: boolean
  refused: boolean
  data_note: string
}

export interface AssistantTurn {
  role: "user" | "assistant"
  content: string
}

const BASE = import.meta.env.VITE_API_BASE ?? ""

/** On a read-only deployment, triage is kept per browser session: every request names the session. */
export const SESSION_HEADER = "X-TwinSpotter-Session"
const SESSION_KEY = "twinspotter.session"

// Used when the browser blocks storage: one id for the life of the page, so the session still holds together.
let memorySessionId: string | null = null

function sessionId(): string {
  try {
    let id = localStorage.getItem(SESSION_KEY)
    if (!id || !/^[A-Za-z0-9_-]{16,64}$/.test(id)) {
      id = crypto.randomUUID()
      localStorage.setItem(SESSION_KEY, id)
    }
    return id
  } catch {
    memorySessionId ??= "nostorage-" + Math.random().toString(36).slice(2, 14).padEnd(12, "0")
    return memorySessionId
  }
}

export function apiHeaders(extra?: Record<string, string>): Record<string, string> {
  return { [SESSION_HEADER]: sessionId(), ...extra }
}

/** An HTTP error answer from the Fleet API (as opposed to the API being unreachable). */
export class ApiError extends Error {
  status: number
  /** Seconds from the Retry-After header of a 429 or 503, when the browser lets the page read it. */
  retryAfter: number | null
  constructor(status: number, message: string, retryAfter: number | null = null) {
    super(message)
    this.status = status
    this.retryAfter = retryAfter
  }
}

export async function getJSON<T>(path: string, signal?: AbortSignal): Promise<T> {
  const r = await fetch(`${BASE}${path}`, { signal, headers: apiHeaders() })
  if (!r.ok) {
    let detail = `${r.status} ${r.statusText}`
    try {
      const body = await r.json()
      if (body?.detail) detail = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail)
    } catch {
      /* keep status text */
    }
    const wait = Number(r.headers.get("Retry-After"))
    throw new ApiError(r.status, detail, Number.isFinite(wait) && wait > 0 ? wait : null)
  }
  return (await r.json()) as T
}

export async function postJSON<T>(path: string, body: unknown, signal?: AbortSignal): Promise<T> {
  const r = await fetch(`${BASE}${path}`, {
    method: "POST",
    headers: apiHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(body),
    signal,
  })
  if (!r.ok) {
    let detail = `${r.status} ${r.statusText}`
    try {
      const b = await r.json()
      if (b?.detail) detail = typeof b.detail === "string" ? b.detail : JSON.stringify(b.detail)
    } catch {
      /* keep status text */
    }
    throw new ApiError(r.status, detail)
  }
  return (await r.json()) as T
}

export interface ApiState<T> {
  data: T | undefined
  error: Error | undefined
  loading: boolean
}

/** Fetch a GET endpoint; refetches when `path` changes. Pass null to skip.
 * While a new path loads, the previous data stays visible (no flash of empty content).
 * With `live`, it also refetches on every poll tick (see LiveProvider); a failed poll keeps the last data. */
export function useApi<T>(path: string | null, opts?: { live?: boolean }): ApiState<T> {
  const tick = React.useContext(LiveTickContext)
  // a triage action refetches every mounted query at once, live or not
  const refresh = React.useContext(RefreshContext)
  const pollTick = opts?.live ? tick : 0
  const [state, setState] = React.useState<{ path: string | null; data: T | undefined; error: Error | undefined }>({
    path: null,
    data: undefined,
    error: undefined,
  })
  React.useEffect(() => {
    if (!path) return
    const ctrl = new AbortController()
    getJSON<T>(path, ctrl.signal)
      .then((data) => setState({ path, data, error: undefined }))
      .catch((error: Error) => {
        if (ctrl.signal.aborted) return
        setState((prev) => (prev.path === path && prev.data !== undefined ? prev : { path, data: undefined, error }))
      })
    return () => ctrl.abort()
  }, [path, pollTick, refresh])
  const current = state.path === path
  return { data: state.data, error: current ? state.error : undefined, loading: !!path && !current }
}

/** One line of the live event feed (`GET /v1/feed`), or an incident when the API has no feed. */
export interface FeedItem {
  event_id: string
  home_id: string
  building_id: string | null
  ts: string
  type: string
  severity: Severity
  kind: IncidentKind | null
  subject_bssid: string | null
}

export interface Health {
  status: string
  events: number
  /** True when the API keeps adding simulated events (server-side replay). */
  replay?: boolean
}

function feedItems(body: unknown): FeedItem[] {
  if (Array.isArray(body)) return body as FeedItem[]
  if (body && typeof body === "object") {
    for (const key of ["items", "events", "feed", "incidents"]) {
      const v = (body as Record<string, unknown>)[key]
      if (Array.isArray(v)) return v as FeedItem[]
    }
  }
  return []
}

/** Newest events first, polled with the live tick. Uses `/v1/feed`; on a 404 it falls back to `/v1/incidents`.
 * `source` comes from the health check: an API without the replay flag has no feed, so asking would only log a 404.
 * Pass null until the health check has answered. */
export function useFeed(
  limit: number,
  source: "feed" | "incidents" | null
): { items: FeedItem[] | undefined; error: Error | undefined } {
  const tick = React.useContext(LiveTickContext)
  const [noFeed, setNoFeed] = React.useState(false)
  const fallback = noFeed || source === "incidents"
  const [state, setState] = React.useState<{ items: FeedItem[] | undefined; error: Error | undefined }>({
    items: undefined,
    error: undefined,
  })
  React.useEffect(() => {
    if (source === null) return
    const ctrl = new AbortController()
    const run = async () => {
      if (!fallback) {
        const r = await fetch(`${BASE}/v1/feed?limit=${limit}`, { signal: ctrl.signal, headers: apiHeaders() })
        if (r.status === 404 || !(r.headers.get("content-type") ?? "").includes("json")) {
          setNoFeed(true)
          return
        }
        if (!r.ok) throw new Error(`${r.status} ${r.statusText}`)
        setState({ items: feedItems(await r.json()), error: undefined })
      } else {
        const body = await getJSON<{ incidents: Incident[] }>(`/v1/incidents?limit=${limit}`, ctrl.signal)
        setState({ items: body.incidents, error: undefined })
      }
    }
    run().catch((error: Error) => {
      if (ctrl.signal.aborted) return
      setState((prev) => (prev.items ? prev : { items: undefined, error }))
    })
    return () => ctrl.abort()
  }, [tick, fallback, limit, source])
  return state
}

/** Triage one incident: acknowledged, resolved, known_neighbour (notices only) or open (reopen / undo). */
export function postTriage(eventId: string, state: TriageState, note?: string | null): Promise<TriageResult> {
  return postJSON<TriageResult>(`/v1/incidents/${encodeURIComponent(eventId)}/triage`, {
    state,
    ...(note ? { note } : {}),
  })
}

/* ---- delivery lag, export and webhooks (Integrations page) ---------------------------------------------- */

/** Delivery fields the API adds to incidents and feed items: how long after detection the event reached the
 * Fleet service. `delayed` is true above the server's threshold (300 s by default), e.g. after a WAN outage. */
export interface DeliveryInfo {
  received_at?: string | null
  delivery_lag_s?: number | null
  delayed?: boolean
}
// Interface merging: incidents and feed items carry the delivery fields.
// eslint-disable-next-line @typescript-eslint/no-empty-object-type
export interface Incident extends DeliveryInfo {}
// eslint-disable-next-line @typescript-eslint/no-empty-object-type
export interface FeedItem extends DeliveryInfo {}

export type ExportFormat = "ocsf" | "cef" | "syslog" | "jsonl"

/** Fetch an export (with the session header, so this browser's triage is reflected) and save it as a file. */
export async function downloadExport(query: string): Promise<number> {
  const r = await fetch(`${BASE}/v1/incidents/export?${query}`, { headers: apiHeaders() })
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`)
  const blob = await r.blob()
  const name = /filename="([^"]+)"/.exec(r.headers.get("content-disposition") ?? "")?.[1] ?? "twinspotter-incidents.txt"
  const url = URL.createObjectURL(blob)
  const a = document.createElement("a")
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  return Number(r.headers.get("x-twinspotter-count") ?? 0)
}

/** The first lines of an export, for a preview. */
export async function exportPreview(query: string, signal?: AbortSignal): Promise<string> {
  const r = await fetch(`${BASE}/v1/incidents/export?${query}&download=false`, { headers: apiHeaders(), signal })
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`)
  return r.text()
}

export interface WebhookDestination {
  name: string
  target: string
  demo: boolean
  secret: string
  filters: { kinds: IncidentKind[] | null; min_severity: Severity | null; buildings: string[] | null }
  payload: "twinspotter" | "ocsf"
  backoff_s: number[]
}

export interface WebhookAttempt {
  attempt: number
  at: string
  status: number | null
  ok: boolean
  error: string | null
  ms: number
  signature: string
}

export interface WebhookDelivery {
  webhook_id: string
  destination: string
  demo: boolean
  event_id: string
  home_id: string
  building_id: string | null
  kind: IncidentKind
  severity: Severity
  type: string
  ts: string
  title: string
  delivery_lag_s: number | null
  delayed: boolean
  created_at: string
  status: "pending" | "retrying" | "delivered" | "failed"
  next_attempt_at: string | null
  attempts: WebhookAttempt[]
}

export interface DemoSinkReceipt {
  webhook_id: string
  received_at: string
  attempt: number
  signature: string
  timestamp: number
  verified: boolean
  verification: string
  body_bytes: number
  payload: { type: string; id: string; source: string; data: Record<string, unknown> }
}

export interface WebhookStatus {
  simulated: boolean
  signature: { scheme: string; spec: string; headers: string[]; signed_content: string; tolerance_s: number }
  configured_by: string
  destinations: WebhookDestination[]
  config_errors: string[]
  stats: { pending: number; delivered: number; failed: number; dropped: number; log_size: number }
  deliveries: WebhookDelivery[]
  demo_sink: { enabled: boolean; note: string; received: DemoSinkReceipt[] } | null
}

export interface DelayedIncident extends DeliveryInfo {
  event_id: string
  home_id: string
  building_id: string | null
  ts: string
  type: string
  severity: Severity
  kind: IncidentKind
  subject_bssid: string | null
}

export interface FleetDelivery {
  threshold_s: number
  delayed_events: number
  delayed_incidents: number
  homes_with_delayed: number
  max_lag_s: number
  window_hours: number | null
  recent_delayed_incidents: DelayedIncident[]
  simulated_outages: { home_id: string; building_id: string | null; starts_after_h: number; minutes: number; simulated: boolean }[]
}
