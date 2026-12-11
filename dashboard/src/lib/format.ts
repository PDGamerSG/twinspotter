import type { HomeStatus, Incident, IncidentKind, Severity, Verdict } from "@/lib/api"

const pad = (n: number) => String(n).padStart(2, "0")

/** "11 Dec 10:15 UTC" — operators work in UTC, so every time is shown in UTC. */
export function fmtTime(ts: string | null | undefined, withDate = true): string {
  if (!ts) return "—"
  const d = new Date(ts)
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
  const hm = `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`
  return withDate ? `${d.getUTCDate()} ${months[d.getUTCMonth()]} ${hm}` : hm
}

export function fmtTimeSec(ts: string): string {
  const d = new Date(ts)
  return `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`
}

/** Age relative to the fleet clock, e.g. "3 h 20 min before". */
export function ago(ts: string | null | undefined, clock: string | null | undefined): string {
  if (!ts || !clock) return "—"
  const mins = Math.round((new Date(clock).getTime() - new Date(ts).getTime()) / 60000)
  if (mins < 1) return "now"
  if (mins < 60) return `${mins} min ago`
  const h = Math.floor(mins / 60)
  if (h < 48) return `${h} h ${mins % 60 ? `${mins % 60} min ` : ""}ago`
  return `${Math.floor(h / 24)} d ago`
}

export function fmtDuration(minutes: number): string {
  if (minutes < 60) return `${minutes.toFixed(minutes < 10 ? 1 : 0)} min`
  const h = Math.floor(minutes / 60)
  const m = Math.round(minutes % 60)
  return m ? `${h} h ${m} min` : `${h} h`
}

export const pct = (x: number) => `${Math.round(x * 100)}%`

export const severityVariant = (s: Severity | HomeStatus) =>
  (({ critical: "critical", warning: "warning", notice: "notice", info: "info", ok: "ok" }) as const)[s]

export const STATUS_LABEL: Record<HomeStatus, string> = {
  critical: "Critical",
  warning: "Warning",
  notice: "To confirm",
  info: "Info",
  ok: "OK",
}

/** Sort order for home status: a notice ranks below a real warning. */
export const STATUS_ORDER: Record<HomeStatus, number> = { critical: 0, warning: 1, notice: 2, info: 3, ok: 4 }

export const KIND_LABEL: Record<IncidentKind, string> = {
  alarm: "Alarm",
  warning: "Warning",
  notice: "To confirm",
  info: "Info",
}

export const kindVariant = (k: IncidentKind) =>
  (({ alarm: "critical", warning: "warning", notice: "notice", info: "info" }) as const)[k]

/** "Evil twin" would overstate a notice: it is a same-name network that nobody has confirmed yet. */
export const incidentLabel = (i: Pick<Incident, "type" | "kind">) =>
  i.kind === "notice" ? "Same-name network" : TYPE_LABEL[i.type]

export const TYPE_LABEL: Record<string, string> = {
  twin_detected: "Evil twin",
  downgrade_attempt: "Downgrade attempt",
  readiness_report: "Readiness report",
  heartbeat: "Heartbeat",
}

export const VERDICT_LABEL: Record<Verdict, string> = {
  wpa3_ready: "WPA3 ready",
  needs_transition: "Needs transition",
  legacy: "Legacy",
}

export const verdictVariant = (v: Verdict) =>
  (({ wpa3_ready: "ok", needs_transition: "warning", legacy: "critical" }) as const)[v]

export const CHECK_LABEL: Record<string, string> = {
  self_bssid: "Own BSSID from foreign transmitter",
  seq_interleave: "Interleaved sequence counters",
  skew_bimodal: "Two clock-skew populations",
  ie_mismatch: "Beacon element fingerprint",
  rssi_geometry: "Signal geometry",
  ssid_impersonation: "SSID impersonation",
  rsn_downgrade: "RSN downgrade",
  client_downgrade: "Client downgrade",
  new_same_ssid_bssid: "New BSSID with the home SSID",
  spoofed_deauth: "Spoofed deauthentication",
  client_capture: "Home client captured",
  element_copy: "Beacon elements copied",
  stronger_than_neighbours: "Stronger than neighbours",
}

export const CAP_LABEL: Record<string, string> = {
  pmf_capable: "PMF",
  pmf_required: "PMF req",
  sae: "SAE",
  sae_ext_key: "SAE-EXT",
  h2e: "H2E",
  gcmp256: "GCMP-256",
  beacon_protection: "BP",
  mlo: "MLO",
}

export const ACTION_LABEL: Record<string, string> = {
  move_to_iot_network: "Move to IoT network",
  require_pmf: "Require PMF",
  set_wpa3_only: "Set WPA3-only",
  enable_transition_disable: "Turn on Transition Disable",
}
