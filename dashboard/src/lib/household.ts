import { apiHeaders, postJSON } from "@/lib/api"

/** Household confirmation of notices (`cloud/twinspotter_cloud/household.py`). */
export type HouseholdAnswer = "yes_known" | "no_not_ours" | "not_sure"
export type HouseholdOutcome = "allowlisted" | "alarm_overrides" | "flagged" | "recorded" | "already_closed"
export type HouseholdStatus = "awaiting" | "answered" | "expired"
export type HouseholdLang = "en" | "hi" | "ta"

export interface SmsMessage {
  lang: HouseholdLang
  text: string
  limit: number
  chars: number
  encoding: "GSM-7" | "UCS-2"
  segments: number
}

/** What issuing a link returns. The token is shown only here: the server keeps a hash. */
export interface HouseholdIssue {
  event_id: string
  home_id: string
  token: string
  path: string
  link: string
  issued_at: string
  expires_at: string
  expires_in_hours: number
  messages: Record<HouseholdLang, SmsMessage>
  sent: false
  sent_note: string
  scope: "session" | "global"
  session_scoped: boolean
  message?: string
}

export interface HouseholdPrompt {
  event_id: string
  home_id: string
  ssid: string
  status: HouseholdStatus
  answer: HouseholdAnswer | null
  answered_at: string | null
  outcome: HouseholdOutcome | null
  issued_at: string
  expires_at: string
  incident_state: string
  incident_actor: string | null
}

export interface HouseholdCounts {
  scope: "session" | "global"
  session_scoped: boolean
  awaiting: number
  answered: number
  expired: number
  by_answer: Record<HouseholdAnswer, number>
  alarm_overrides: number
  household_says_unknown: number
  queue: { event_id: string; home_id: string; ssid: string; answered_at: string; incident_state: string }[]
}

export interface HouseholdState extends HouseholdCounts {
  ttl_hours: number
  prompts: HouseholdPrompt[]
}

/** Strings for the household page in one language, from the server's fixed templates. */
export interface HouseholdTexts {
  title: string
  question?: string
  context: string
  safety_title: string
  safety: string[]
  expires: string
  you_answered: string | null
  privacy: string
  demo: string
  language: string
  alarm_note: string
  error?: string
  [key: string]: unknown
}

export interface HouseholdPage {
  lang: HouseholdLang
  languages: { code: HouseholdLang; name: string }[]
  status: HouseholdStatus
  answer: HouseholdAnswer | null
  answered_at: string | null
  outcome: HouseholdOutcome | null
  result: string | null
  expires_at: string
  alarm: boolean
  answers: { id: HouseholdAnswer; label: string }[]
  texts: HouseholdTexts
  demo: boolean
  sent: false
}

/** A 404 or 410 from the household endpoints still carries the page strings for the chosen language. */
export interface HouseholdError {
  status: number
  detail: string
  lang: HouseholdLang
  languages: { code: HouseholdLang; name: string }[]
  texts: HouseholdTexts
}

const BASE = import.meta.env.VITE_API_BASE ?? ""

export const ANSWER_LABEL: Record<HouseholdAnswer, string> = {
  yes_known: "Ours or a neighbour's",
  no_not_ours: "Household says unknown",
  not_sure: "Not sure",
}

export function issueHouseholdLink(eventId: string): Promise<HouseholdIssue> {
  return postJSON<HouseholdIssue>(`/v1/incidents/${encodeURIComponent(eventId)}/household`, {})
}

async function householdCall(path: string, init?: RequestInit): Promise<HouseholdPage | HouseholdError> {
  const r = await fetch(`${BASE}${path}`, {
    ...init,
    headers: apiHeaders(init?.body ? { "Content-Type": "application/json" } : undefined),
  })
  let body: Record<string, unknown> = {}
  try {
    body = await r.json()
  } catch {
    /* no body */
  }
  // 409: already answered; the body is the page as it now stands
  if (r.ok || r.status === 409) return body as unknown as HouseholdPage
  if (body.texts) return { status: r.status, ...(body as object) } as HouseholdError
  throw new Error(typeof body.detail === "string" ? body.detail : `${r.status} ${r.statusText}`)
}

export function getHouseholdPage(token: string, lang: HouseholdLang, signal?: AbortSignal) {
  return householdCall(`/v1/household/${encodeURIComponent(token)}?lang=${lang}`, { signal })
}

export function answerHousehold(token: string, answer: HouseholdAnswer, lang: HouseholdLang) {
  return householdCall(`/v1/household/${encodeURIComponent(token)}/answer`, {
    method: "POST",
    body: JSON.stringify({ answer, lang }),
  })
}

export const isHouseholdError = (x: HouseholdPage | HouseholdError): x is HouseholdError => "status" in x && typeof x.status === "number"
