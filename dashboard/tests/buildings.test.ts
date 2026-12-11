/** Status colouring, order of sightings and scrubber steps of the buildings page. */
import { describe, expect, it } from "vitest"

import {
  clampStep,
  fmtOffset,
  marksAt,
  nextStep,
  playFrom,
  rosterOrder,
  sightingOrder,
  statusSegments,
  toneOf,
  weeklyReportUrl,
  type SightingHome,
} from "@/lib/buildings"

function seen(home_id: string, first_seen: string, rank = 0): SightingHome {
  return {
    rank,
    home_id,
    first_seen,
    last_seen: first_seen,
    offset_s: 0,
    events: 1,
    max_severity: "critical",
    notice_only: false,
  }
}

describe("status colouring", () => {
  it("maps every home status to a tile tone; info reads as OK and a notice stays neutral", () => {
    expect(toneOf("critical")).toBe("critical")
    expect(toneOf("warning")).toBe("warning")
    expect(toneOf("notice")).toBe("notice")
    expect(toneOf("info")).toBe("ok")
    expect(toneOf("ok")).toBe("ok")
  })

  it("builds the status bar worst first, merging info into OK and dropping empty tones", () => {
    const segs = statusSegments({ critical: 1, warning: 0, notice: 1, info: 1, ok: 1 })
    expect(segs.map((s) => [s.tone, s.count])).toEqual([
      ["critical", 1],
      ["notice", 1],
      ["ok", 2],
    ])
    expect(segs.reduce((a, s) => a + s.pct, 0)).toBeCloseTo(100)
    expect(statusSegments({ ok: 0 })).toEqual([])
  })
})

describe("roster and order of sightings", () => {
  it("orders roster tiles by home id, numeric parts as numbers", () => {
    const homes = [{ home_id: "home-10" }, { home_id: "home-9" }, { home_id: "home-100" }]
    expect(rosterOrder(homes).map((h) => h.home_id)).toEqual(["home-9", "home-10", "home-100"])
    expect(homes[0].home_id).toBe("home-10") // the input is not changed
  })

  it("orders sightings by first-seen time, then home id, and renumbers the ranks", () => {
    const order = sightingOrder([
      seen("home-3", "2026-12-11T10:05:00Z", 1),
      seen("home-2", "2026-12-11T10:00:00Z", 2),
      seen("home-1", "2026-12-11T10:05:00Z", 3),
    ])
    expect(order.map((h) => [h.rank, h.home_id])).toEqual([
      [1, "home-2"],
      [2, "home-1"],
      [3, "home-3"],
    ])
  })

  it("formats the time after the building's first sighting", () => {
    expect(fmtOffset(0)).toBe("+0 min")
    expect(fmtOffset(12 * 60)).toBe("+12 min")
    expect(fmtOffset(65 * 60)).toBe("+1 h 5 min")
    expect(fmtOffset(3 * 3600)).toBe("+3 h")
    expect(fmtOffset(51 * 3600)).toBe("+2 d 3 h")
  })
})

describe("scrubber steps", () => {
  const order = sightingOrder([
    seen("home-a", "2026-12-11T10:00:00Z"),
    seen("home-b", "2026-12-11T10:10:00Z"),
    seen("home-c", "2026-12-11T10:20:00Z"),
  ])

  it("lights nothing at step 0 and the first k homes at step k, the k-th as current", () => {
    expect(marksAt(order, 0).size).toBe(0)
    expect([...marksAt(order, 2)]).toEqual([
      ["home-a", "seen"],
      ["home-b", "current"],
    ])
    expect(marksAt(order, 3).get("home-c")).toBe("current")
    expect(marksAt(order, 99).size).toBe(3) // clamped
  })

  it("clamps steps to 0..total", () => {
    expect(clampStep(-1, 3)).toBe(0)
    expect(clampStep(1.6, 3)).toBe(2)
    expect(clampStep(7, 3)).toBe(3)
    expect(clampStep(Number.NaN, 3)).toBe(0)
    expect(clampStep(2, 0)).toBe(0)
  })

  it("advances one home per tick and stops at the end", () => {
    expect(nextStep(0, 3)).toBe(1)
    expect(nextStep(2, 3)).toBe(3)
    expect(nextStep(3, 3)).toBeNull()
    expect(nextStep(0, 0)).toBeNull()
  })

  it("plays from the current step, or from the start when already at the end", () => {
    expect(playFrom(1, 3)).toBe(1)
    expect(playFrom(3, 3)).toBe(0)
  })
})

describe("weekly report link", () => {
  it("asks for CSV, for every building or one", () => {
    expect(weeklyReportUrl(null, "")).toBe("/v1/reports/weekly?format=csv")
    expect(weeklyReportUrl("bldg 01&x", "https://api.example")).toBe(
      "https://api.example/v1/reports/weekly?format=csv&building_id=bldg+01%26x"
    )
  })
})
