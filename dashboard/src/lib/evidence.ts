import { apiHeaders, ApiError, type Evidence, type Heartbeat, type IncidentKind, type TriageInfo } from "@/lib/api"
import type { HouseholdAnswer, HouseholdOutcome } from "@/lib/household"

/** Incident evidence bundle and its integrity manifest (`cloud/twinspotter_cloud/evidence.py`). */

const BASE = import.meta.env.VITE_API_BASE ?? ""

/** Largest bundle the verify endpoint accepts. */
export const MAX_BUNDLE_BYTES = 2 * 1024 * 1024

export interface ManifestFile {
  name: string
  sha256: string
  bytes: number
  description: string
}

export type BundleSignature =
  | { status: "unsigned" }
  | { status: "signed"; algorithm: string; over: string; key_id: string; value: string }

export interface BundleManifest {
  format: string
  bundle_version: number
  title: string
  wording: string
  producer: { name: string; version: string }
  event_id: string
  home_id: string
  event_type: string
  event_ts: string
  simulated: boolean
  hash_algorithm: string
  files: ManifestFile[]
  canonical_form: string
  privacy: {
    device_addresses: string
    device_pseudonym_fields: string[]
    home_identifier_fields: string[]
    clear_identifier_fields: string[]
    clear_identifier_note: string
  }
  limits: string[]
  bundle_sha256: string
  signature: BundleSignature
}

export interface BundleEvent {
  event_id: string
  home_id: string
  building_id: string | null
  ts: string
  type: "twin_detected" | "downgrade_attempt"
  severity: string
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
}

export interface BundleContext {
  event_id: string
  home_id: string
  building_id: string | null
  kind: IncidentKind
  escalated: boolean
  simulated: boolean
  witnesses: {
    total: number
    heard: string[]
    tier: "gateway_only" | "one_node" | "two_nodes" | null
    label: string | null
    reference_alarm_rate: number | null
    reference_source: string
  }
  heartbeats_window_s: number
  heartbeats: Heartbeat[]
  triage: { state: string; action: TriageInfo | null; note: string; scope: "session" | "global" }
  household: {
    issued_at: string
    expires_at: string
    answer: HouseholdAnswer | null
    answered_at: string | null
    outcome: HouseholdOutcome | null
  } | null
  household_note: string
  delivery: { received_at: string | null; delivery_lag_s: number | null; delayed: boolean }
}

export interface BundleExplanation {
  title: string
  what_happened: string
  what_it_means: string
  what_to_do: string
  urgency: string
  steps: string[]
  evidence: string[]
  template_version: string
}

export interface BundleContents {
  manifest: BundleManifest
  files: {
    "event.json": BundleEvent
    "context.json": BundleContext
    "explanation.en.json": BundleExplanation
    "evidence.json": { checks: Evidence[]; kind: IncidentKind; score: number }
    "ocsf.json": Record<string, unknown>
  }
}

export type FileStatus = "ok" | "mismatch" | "missing" | "unexpected" | "duplicate"

export interface VerifyFile {
  name: string
  status: FileStatus
  expected_sha256: string | null
  actual_sha256: string | null
  expected_bytes: number | null
  actual_bytes: number | null
}

export interface VerifyResult {
  ok: boolean
  readable: boolean
  error: string | null
  event_id: string | null
  home_id?: string | null
  files: VerifyFile[]
  files_ok?: number
  files_bad?: number
  bundle_hash: { expected: string | null; actual: string; match: boolean } | null
  signature: { status: "unsigned" | "not_checked" | "valid" | "invalid"; key_id?: string | null } | null
  server_copy?: { available: boolean; match: boolean | null; bundle_sha256?: string; note: string }
  wording?: string
}

export const bundlePath = (eventId: string) => `/v1/incidents/${encodeURIComponent(eventId)}/bundle`
export const reportPath = (eventId: string) => `/incidents/${encodeURIComponent(eventId)}/report`

/** "3f2a9c1b…e07d": enough of a SHA-256 to compare by eye; the full value is in the manifest. */
export function shortHash(hex: string | null | undefined, head = 8, tail = 4): string {
  if (!hex) return "—"
  return hex.length <= head + tail + 1 ? hex : `${hex.slice(0, head)}…${hex.slice(-tail)}`
}

/** A SHA-256 in groups of eight, so a printed value can be read aloud or compared line by line. */
export function groupHash(hex: string, size = 8): string {
  return hex.match(new RegExp(`.{1,${size}}`, "g"))?.join(" ") ?? hex
}

export function fmtBytes(n: number | null | undefined): string {
  if (n === null || n === undefined) return "—"
  if (n < 1024) return `${n} B`
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`
  return `${(n / (1024 * 1024)).toFixed(2)} MB`
}

export const FILE_STATUS_LABEL: Record<FileStatus, string> = {
  ok: "Matches",
  mismatch: "Changed",
  missing: "Missing",
  unexpected: "Not in manifest",
  duplicate: "Appears twice",
}

export function signatureLabel(sig: VerifyResult["signature"] | BundleSignature | null | undefined): string {
  switch (sig?.status) {
    case "signed":
      return `Signed (HMAC-SHA256, key ${sig.key_id})`
    case "valid":
      return "Signature valid"
    case "invalid":
      return "Signature does not match"
    case "not_checked":
      return "Signed, not checked here (no key on this server)"
    case "unsigned":
      return "Unsigned"
    default:
      return "—"
  }
}

export type VerifyTone = "ok" | "bad" | "unreadable"

/** One-line reading of a verification result for the operator. */
export function verifySummary(r: VerifyResult): { tone: VerifyTone; title: string; detail: string } {
  if (!r.readable) {
    return { tone: "unreadable", title: "Not a TwinSpotter bundle", detail: r.error ?? "The file could not be read." }
  }
  const bad = r.files.filter((f) => f.status !== "ok")
  const parts: string[] = []
  if (bad.length) {
    parts.push(
      bad.length === 1
        ? `${FILE_STATUS_LABEL[bad[0].status]}: ${bad[0].name}`
        : `${bad.length} files differ from the manifest`
    )
  }
  if (r.bundle_hash && !r.bundle_hash.match) parts.push("the manifest's own hash does not match")
  if (r.signature?.status === "invalid") parts.push("the signature does not match")
  if (r.ok) {
    const files = r.files.length
    const sig = r.signature?.status === "valid" ? " and the signature is valid" : ""
    return {
      tone: "ok",
      title: "Every file matches its manifest",
      detail: `${files} file${files === 1 ? "" : "s"} and the bundle hash match${sig}.`,
    }
  }
  return { tone: "bad", title: "This bundle was changed", detail: capitalise(parts.join("; ")) + "." }
}

function capitalise(s: string): string {
  return s ? s[0].toUpperCase() + s.slice(1) : s
}

/** Fetch the bundle (with the session header, so this browser's triage is in it) and save it. Returns its hash. */
export async function downloadBundle(eventId: string): Promise<string> {
  const r = await fetch(`${BASE}${bundlePath(eventId)}`, { headers: apiHeaders() })
  if (!r.ok) throw new ApiError(r.status, await detailOf(r))
  const blob = await r.blob()
  const name =
    /filename="?([^";]+)"?/.exec(r.headers.get("content-disposition") ?? "")?.[1] ?? `twinspotter-incident-${eventId}.zip`
  const url = URL.createObjectURL(blob)
  const a = document.createElement("a")
  a.href = url
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  window.setTimeout(() => URL.revokeObjectURL(url), 1000)
  return r.headers.get("x-twinspotter-bundle-sha256") ?? ""
}

/** Upload a bundle to the verify endpoint. Nothing is stored. */
export async function verifyBundleFile(file: Blob, name = "bundle.zip"): Promise<VerifyResult> {
  if (file.size > MAX_BUNDLE_BYTES) throw new Error("A bundle is at most 2 MB")
  const form = new FormData()
  form.append("file", file, name)
  const r = await fetch(`${BASE}/v1/bundles/verify`, { method: "POST", headers: apiHeaders(), body: form })
  if (!r.ok) throw new ApiError(r.status, await detailOf(r))
  return (await r.json()) as VerifyResult
}

async function detailOf(r: Response): Promise<string> {
  try {
    const b = await r.json()
    if (b?.detail) return typeof b.detail === "string" ? b.detail : JSON.stringify(b.detail)
  } catch {
    /* keep status text */
  }
  return `${r.status} ${r.statusText}`
}

const TRIAGE_LABEL: Record<string, string> = {
  open: "Open: no operator action yet",
  acknowledged: "Acknowledged: being looked at",
  resolved: "Resolved",
  known_neighbour: "Known neighbour: on the home's allowlist",
}

const OUTCOME_LABEL: Record<HouseholdOutcome, string> = {
  allowlisted: "the network was put on the home's allowlist",
  alarm_overrides: "not allowlisted, because this transmitter raised an alarm in the home",
  flagged: "flagged for the operator",
  recorded: "recorded, nothing changed",
  already_closed: "recorded; the notice was already closed",
}

const ANSWER_TEXT: Record<HouseholdAnswer, string> = {
  yes_known: "it is theirs or a neighbour's",
  no_not_ours: "they do not know this network",
  not_sure: "not sure",
}

/** The triage line of the case report: state, who, when, note. */
export function triageText(t: BundleContext["triage"]): string {
  const base = TRIAGE_LABEL[t.state] ?? t.state
  const a = t.action
  if (!a) return base
  const who = a.suppressed ? `by an earlier allowlist entry (${a.actor})` : `by ${a.actor}`
  const scope = a.scope === "session" ? ", this browser session only" : ""
  return `${base}, ${who}, ${a.updated_at.replace("T", " ").replace("Z", " UTC")}${scope}${a.note ? `. Note: "${a.note}"` : ""}`
}

/** The household line of the case report. */
export function householdText(h: BundleContext["household"], kind: IncidentKind): string {
  if (!h) return kind === "notice" ? "Not asked." : "Not applicable: only notices are put to the household."
  if (!h.answer) return `Link issued ${h.issued_at.replace("T", " ").replace("Z", " UTC")}; no answer yet.`
  const outcome = h.outcome ? `; ${OUTCOME_LABEL[h.outcome]}` : ""
  return `Answered ${(h.answered_at ?? "").replace("T", " ").replace("Z", " UTC")}: ${ANSWER_TEXT[h.answer]}${outcome}.`
}
