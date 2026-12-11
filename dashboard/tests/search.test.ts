/** Command menu helpers: debounce and abort, grouping of server results, the shortcut label per platform. */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import {
  debouncedSearch,
  describeSearchError,
  filterPages,
  groupResults,
  isAppPath,
  isSearchShortcut,
  searchPath,
  searchQuery,
  shortcutLabel,
  type SearchResult,
} from "@/lib/search"

function result(kind: SearchResult["kind"], id: string): SearchResult {
  return { kind, id, label: id, href: `/${kind}/${id}`, detail: "", match: "prefix", last_seen: null }
}

describe("debouncedSearch", () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it("fetches once, for the last query typed within the delay", async () => {
    const fetcher = vi.fn((q: string) => Promise.resolve(`answer ${q}`))
    const s = debouncedSearch(fetcher, 150)
    const seen: string[] = []
    s.run("ho", (v) => seen.push(v))
    await vi.advanceTimersByTimeAsync(100)
    s.run("hom", (v) => seen.push(v))
    await vi.advanceTimersByTimeAsync(100)
    s.run("home", (v) => seen.push(v))
    expect(fetcher).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(149)
    expect(fetcher).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(1)
    expect(fetcher).toHaveBeenCalledTimes(1)
    expect(fetcher.mock.calls[0][0]).toBe("home")
    await vi.runAllTimersAsync()
    expect(seen).toEqual(["answer home"])
  })

  it("aborts the request in flight when a new query starts, and drops its late answer", async () => {
    const signals: AbortSignal[] = []
    const resolvers: Array<(v: string) => void> = []
    const fetcher = (_q: string, signal: AbortSignal) => {
      signals.push(signal)
      return new Promise<string>((resolve) => resolvers.push(resolve))
    }
    const s = debouncedSearch(fetcher, 150)
    const seen: string[] = []
    s.run("home-1", (v) => seen.push(v))
    await vi.advanceTimersByTimeAsync(150)
    expect(signals).toHaveLength(1)
    s.run("home-2", (v) => seen.push(v))
    expect(signals[0].aborted).toBe(true)
    await vi.advanceTimersByTimeAsync(150)
    expect(signals).toHaveLength(2)
    resolvers[0]("old")
    resolvers[1]("new")
    await vi.runAllTimersAsync()
    expect(seen).toEqual(["new"])
    expect(signals[1].aborted).toBe(false)
  })

  it("cancel drops a pending run and aborts one in flight; errors of live requests are reported", async () => {
    const fetcher = vi.fn((_q: string, signal: AbortSignal) =>
      new Promise<string>((_resolve, reject) => {
        signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")))
      })
    )
    const s = debouncedSearch(fetcher, 150)
    const onResult = vi.fn()
    const onError = vi.fn()
    s.run("ab", onResult, onError)
    s.cancel()
    await vi.advanceTimersByTimeAsync(500)
    expect(fetcher).not.toHaveBeenCalled()

    s.run("ab", onResult, onError)
    await vi.advanceTimersByTimeAsync(150)
    expect(fetcher).toHaveBeenCalledTimes(1)
    s.cancel()
    expect(fetcher.mock.calls[0][1].aborted).toBe(true)
    await vi.runAllTimersAsync()
    expect(onResult).not.toHaveBeenCalled()
    expect(onError).not.toHaveBeenCalled() // an abort we caused is not an error

    const failing = debouncedSearch(() => Promise.reject(new Error("503")), 150)
    failing.run("ab", onResult, onError)
    await vi.runAllTimersAsync()
    expect(onError).toHaveBeenCalledTimes(1)
  })
})

describe("groupResults", () => {
  it("groups by kind in the order of each kind's best result and keeps the rank inside a group", () => {
    const groups = groupResults([
      result("ssid", "home"),
      result("home", "home-0003"),
      result("home", "home-0002"),
      result("ssid", "Sharma_Home"),
      result("check", "rsn_downgrade"),
    ])
    expect(groups.map((g) => g.kind)).toEqual(["ssid", "home", "check"])
    expect(groups.map((g) => g.heading)).toEqual(["Network names", "Homes", "Evidence checks"])
    expect(groups[0].items.map((r) => r.id)).toEqual(["home", "Sharma_Home"])
    expect(groups[1].items.map((r) => r.id)).toEqual(["home-0003", "home-0002"])
  })

  it("returns no groups for no results", () => {
    expect(groupResults([])).toEqual([])
  })
})

describe("shortcut label", () => {
  it.each([
    ["MacIntel", "⌘K"],
    ["macOS", "⌘K"],
    ["iPhone", "⌘K"],
    ["iPad", "⌘K"],
    ["Win32", "Ctrl K"],
    ["Windows", "Ctrl K"],
    ["Linux x86_64", "Ctrl K"],
    ["Android", "Ctrl K"],
    ["", "Ctrl K"],
    [undefined, "Ctrl K"],
  ])("%s shows %s", (platform, label) => {
    expect(shortcutLabel(platform)).toBe(label)
  })

  it("opens on Cmd+K and Ctrl+K only", () => {
    const key = (over: Partial<KeyboardEvent>) => ({ key: "k", metaKey: false, ctrlKey: false, shiftKey: false, altKey: false, ...over })
    expect(isSearchShortcut(key({ metaKey: true }))).toBe(true)
    expect(isSearchShortcut(key({ ctrlKey: true, key: "K" }))).toBe(true)
    expect(isSearchShortcut(key({}))).toBe(false)
    expect(isSearchShortcut(key({ metaKey: true, shiftKey: true }))).toBe(false)
    expect(isSearchShortcut(key({ ctrlKey: true, key: "j" }))).toBe(false)
  })
})

describe("query and pages", () => {
  it("sends only queries of 2 or more characters, cut to 64", () => {
    expect(searchQuery(" h ")).toBe("")
    expect(searchQuery(" ho ")).toBe("ho")
    expect(searchQuery("x".repeat(100))).toHaveLength(64)
    expect(searchPath("a4:91 %_")).toBe("/v1/search?q=a4%3A91%20%25_&limit=20")
  })

  it("filters navigation pages by label or path", () => {
    const pages = [
      { to: "/fleet", label: "Fleet" },
      { to: "/homes", label: "Home" },
      { to: "/health", label: "Health" },
    ]
    expect(filterPages(pages, "")).toEqual(pages)
    expect(filterPages(pages, "HE").map((p) => p.to)).toEqual(["/health"])
    expect(filterPages(pages, "homes").map((p) => p.to)).toEqual(["/homes"])
  })

  it("follows only in-app paths", () => {
    expect(isAppPath("/homes/home-0001?event=x")).toBe(true)
    expect(isAppPath("//evil.example")).toBe(false)
    expect(isAppPath("https://evil.example")).toBe(false)
    expect(isAppPath("/\\evil.example")).toBe(false)
  })
})

describe("describeSearchError", () => {
  const apiError = (status: number, message: string, retryAfter: number | null = null) =>
    Object.assign(new Error(message), { status, retryAfter })

  it("treats a 429 as a pause and waits for Retry-After", () => {
    const e = describeSearchError(apiError(429, "at most 240 searches per minute per client; retry in 7 s", 12))
    expect(e.limited).toBe(true)
    expect(e.retryAfter).toBe(12)
    expect(e.message).toBe("Too many searches from this connection. Searching again in 12 s.")
    expect(e.status).toBe("Search paused for 12 s.")
    expect(e.message).not.toMatch(/unavailable/)
  })

  it("reads the wait from the message when the header is not readable", () => {
    expect(describeSearchError(apiError(429, "at most 240 searches per minute per client; retry in 7 s")).retryAfter).toBe(7)
    expect(describeSearchError(apiError(429, "Too Many Requests")).retryAfter).toBe(10)
    expect(describeSearchError(apiError(429, "retry in 9999 s")).retryAfter).toBe(120)
  })

  it("reports other failures as unavailable, without retrying", () => {
    const e = describeSearchError(apiError(500, "500 Internal Server Error"))
    expect(e).toEqual({
      limited: false,
      retryAfter: null,
      message: "Search is unavailable: 500 Internal Server Error",
      status: "Search is unavailable.",
    })
    expect(describeSearchError(new TypeError("Failed to fetch")).message).toBe("Search is unavailable: Failed to fetch")
  })
})
