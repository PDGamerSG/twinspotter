/** Fleet search for the command menu: types of `GET /v1/search` and the pure helpers the menu uses. */

export type SearchKind = "home" | "building" | "campaign" | "event" | "bssid" | "ssid" | "check"

export interface SearchResult {
  kind: SearchKind
  id: string
  label: string
  /** A dashboard route, for example /homes/home-0042 or /campaigns#cmp-1a2b3c4d. */
  href: string
  detail: string
  match: "exact" | "prefix" | "substring"
  last_seen: string | null
}

export interface SearchResponse {
  query: string
  count: number
  results: SearchResult[]
}

export const MIN_QUERY = 2
export const MAX_QUERY = 64
export const SEARCH_DEBOUNCE_MS = 150

export const KIND_HEADING: Record<SearchKind, string> = {
  home: "Homes",
  building: "Buildings",
  campaign: "Campaigns",
  event: "Events",
  bssid: "Access points (BSSID)",
  ssid: "Network names",
  check: "Evidence checks",
}

/** The text the server will search for, or "" when it is too short to send. */
export function searchQuery(text: string): string {
  const q = text.trim().slice(0, MAX_QUERY).trim()
  return q.length >= MIN_QUERY ? q : ""
}

export function searchPath(q: string, limit = 20): string {
  return `/v1/search?q=${encodeURIComponent(q)}&limit=${limit}`
}

export interface ResultGroup {
  kind: SearchKind
  heading: string
  items: SearchResult[]
}

/** Server results grouped by kind. Groups come in the order of their best result, items keep the server's rank. */
export function groupResults(results: SearchResult[]): ResultGroup[] {
  const groups = new Map<SearchKind, ResultGroup>()
  for (const r of results) {
    let g = groups.get(r.kind)
    if (!g) {
      g = { kind: r.kind, heading: KIND_HEADING[r.kind] ?? r.kind, items: [] }
      groups.set(r.kind, g)
    }
    g.items.push(r)
  }
  return [...groups.values()]
}

export interface PageLink {
  to: string
  label: string
}

/** Navigation pages whose label or path contains the text (all of them for empty text). */
export function filterPages<T extends PageLink>(pages: readonly T[], text: string): T[] {
  const q = text.trim().toLowerCase()
  if (!q) return [...pages]
  return pages.filter((p) => p.label.toLowerCase().includes(q) || p.to.toLowerCase().includes(q))
}

/** Only in-app paths are followed: a result's href must start with a single "/". */
export function isAppPath(href: string): boolean {
  return href.startsWith("/") && !href.startsWith("//") && !href.startsWith("/\\")
}

export function isApplePlatform(platform: string | undefined | null): boolean {
  return /mac|iphone|ipad|ipod/i.test(platform ?? "")
}

/** The shortcut as the keyboard shows it: ⌘K on Apple platforms, Ctrl K elsewhere. */
export function shortcutLabel(platform: string | undefined | null): string {
  return isApplePlatform(platform) ? "⌘K" : "Ctrl K"
}

/** The browser's platform string, or "" outside a browser. */
export function currentPlatform(): string {
  if (typeof navigator === "undefined") return ""
  const nav = navigator as Navigator & { userAgentData?: { platform?: string } }
  return nav.userAgentData?.platform || nav.platform || nav.userAgent || ""
}

/** Cmd+K or Ctrl+K, without Shift or Alt. */
export function isSearchShortcut(e: Pick<KeyboardEvent, "key" | "metaKey" | "ctrlKey" | "shiftKey" | "altKey">): boolean {
  return e.key.toLowerCase() === "k" && (e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey
}

export interface DebouncedSearch<T> {
  /** Run `fetcher(q)` after the delay; any earlier pending or in-flight run is cancelled first. */
  run(q: string, onResult: (value: T) => void, onError?: (error: unknown) => void): void
  /** Drop the pending run and abort the request in flight. */
  cancel(): void
}

/**
 * Debounce plus abort: only the last `run` within `delayMs` fetches, and starting a new run (or `cancel`) aborts the
 * request of the previous one, so a slow answer to an old query can never overwrite a newer one.
 */
export function debouncedSearch<T>(
  fetcher: (q: string, signal: AbortSignal) => Promise<T>,
  delayMs = SEARCH_DEBOUNCE_MS
): DebouncedSearch<T> {
  let timer: ReturnType<typeof setTimeout> | undefined
  let ctrl: AbortController | undefined

  const cancel = () => {
    if (timer !== undefined) clearTimeout(timer)
    timer = undefined
    ctrl?.abort()
    ctrl = undefined
  }

  const run: DebouncedSearch<T>["run"] = (q, onResult, onError) => {
    cancel()
    timer = setTimeout(() => {
      timer = undefined
      const c = new AbortController()
      ctrl = c
      fetcher(q, c.signal).then(
        (value) => {
          if (c.signal.aborted) return
          if (ctrl === c) ctrl = undefined
          onResult(value)
        },
        (error: unknown) => {
          if (c.signal.aborted) return
          if (ctrl === c) ctrl = undefined
          onError?.(error)
        }
      )
    }, delayMs)
  }

  return { run, cancel }
}

export interface SearchError {
  /** The API's limit for this connection was reached (429); the menu waits and searches again by itself. */
  limited: boolean
  /** Seconds until the menu searches again (limited only). */
  retryAfter: number | null
  /** Shown where results would be. */
  message: string
  /** Shown in the status line under the list. */
  status: string
}

const RETRY_IN = /retry in (\d+) s/

/** How the command menu reports a failed search. A 429 is a pause, not a failure: the wait comes from Retry-After,
 * else from the API's "retry in N s" message (a cross-origin page cannot read Retry-After), else 10 s. */
export function describeSearchError(e: unknown): SearchError {
  const err = e as { status?: unknown; retryAfter?: unknown; message?: unknown } | null
  const message = typeof err?.message === "string" ? err.message : String(e)
  if (err?.status === 429) {
    const header = typeof err.retryAfter === "number" && err.retryAfter > 0 ? err.retryAfter : null
    const fromText = Number(RETRY_IN.exec(message)?.[1])
    const wait = Math.min(120, Math.ceil(header ?? (fromText > 0 ? fromText : 10)))
    return {
      limited: true,
      retryAfter: wait,
      message: `Too many searches from this connection. Searching again in ${wait} s.`,
      status: `Search paused for ${wait} s.`,
    }
  }
  return { limited: false, retryAfter: null, message: `Search is unavailable: ${message}`, status: "Search is unavailable." }
}
