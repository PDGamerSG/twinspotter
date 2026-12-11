import { apiHeaders, postJSON } from "@/lib/api"

/** Types of the privacy endpoints (`cloud/twinspotter_cloud/privacy.py`). */

export type EventType = "twin_detected" | "downgrade_attempt" | "readiness_report" | "heartbeat"
export type PersonalData = "pseudonymous" | "clear_identifier" | "household_attribute" | "technical"

export interface ManifestField {
  field: string
  type: string
  category: string
  personal_data: PersonalData
  leaves_home_as: "clear" | "hashed"
  purpose: string
  visible_to: string[]
}

export interface RetentionRule {
  days: number
  keeps_latest_per_home: boolean
  env: string
  reason: string
}

export interface StoredTable {
  table: string
  described: boolean
  purpose: string
  retention: string
  columns: { name: string; description: string | null }[]
}

export interface Recipient {
  who: string
  how: string
  enabled: boolean
}

export interface Manifest {
  wording: string
  read_only: boolean
  categories: Record<string, string>
  personal_data: Record<PersonalData, string>
  event_types: { type: EventType; retention: RetentionRule; fields: ManifestField[] }[]
  stored_tables: StoredTable[]
  recipients: Recipient[]
  never_sent: string[]
  limits: string[]
}

export interface RetentionRun {
  ran_at: string
  reference: string | null
  deleted: Record<string, number>
  total: number
}

export interface RetentionStatus {
  wording: string
  policy: { heartbeat_days: number; incident_days: number; readiness_days: number; interval_s: number }
  event_types: Record<EventType, RetentionRule>
  reference: string
  runs: number
  last_run: RetentionRun | null
  replay: { retention_hours: number; max_events: number; note: string } | null
}

export interface EraseCounts {
  events: number
  events_by_type: Record<string, number>
  triage: number
  allowlist_entries: number
  translations: number
  /** Household confirmation links of the home (older APIs leave it out). */
  household_prompts?: number
}

export interface EraseReceipt {
  receipt_id: string
  home_id: string
  erased_at: string
  actor: string
  counts: EraseCounts
}

export interface EraseResult {
  home_id: string
  dry_run: boolean
  erased: boolean
  read_only: boolean
  counts: EraseCounts
  receipt: EraseReceipt | null
  message: string
  not_covered: string
}

const BASE = import.meta.env.VITE_API_BASE ?? ""

/** Download everything the fleet holds for a home as a JSON file. */
export async function downloadExport(homeId: string): Promise<number> {
  const r = await fetch(`${BASE}/v1/homes/${encodeURIComponent(homeId)}/export`, { headers: apiHeaders() })
  if (!r.ok) {
    let detail = `${r.status} ${r.statusText}`
    try {
      const b = await r.json()
      if (b?.detail) detail = String(b.detail)
    } catch {
      /* keep status text */
    }
    throw new Error(detail)
  }
  const blob = await r.blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement("a")
  a.href = url
  a.download = `${homeId}-export.json`
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
  return blob.size
}

export function postErase(homeId: string, dryRun: boolean): Promise<EraseResult> {
  const q = dryRun ? "?dry_run=true" : ""
  return postJSON<EraseResult>(`/v1/homes/${encodeURIComponent(homeId)}/erase${q}`, { confirm: homeId })
}

export const TYPE_TITLE: Record<EventType, string> = {
  twin_detected: "Evil twin",
  downgrade_attempt: "Downgrade attempt",
  readiness_report: "Readiness report",
  heartbeat: "Heartbeat",
}

export const PERSONAL_LABEL: Record<PersonalData, string> = {
  pseudonymous: "Pseudonym",
  clear_identifier: "Identifier in clear",
  household_attribute: "Describes household",
  technical: "Technical",
}

export const CATEGORY_LABEL: Record<string, string> = {
  event_metadata: "Event metadata",
  home_identifier: "Home identifier",
  device_pseudonym: "Device pseudonym",
  network_identifier: "Network identifier",
  measurement: "Measurement",
  capability: "Capability",
  gateway_health: "Gateway health",
}
