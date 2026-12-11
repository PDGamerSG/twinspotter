/** Sorting and labels of the witness-health table. */
import { describe, expect, it } from "vitest"

import { issueSince, rate1, scalePct, sortRows, type HomeHealthRow } from "@/lib/health"

function row(over: Partial<HomeHealthRow>): HomeHealthRow {
  return {
    home_id: "home-1",
    building_id: null,
    status: "degraded",
    reasons: [],
    last_heartbeat: null,
    since_last_heartbeat_s: null,
    witnesses_online: 3,
    witnesses_installed: 3,
    tier_installed: "two_nodes",
    tier_online: "two_nodes",
    reference_alarm_rate_installed: 0.987,
    reference_alarm_rate_online: 0.987,
    cpu_pct: 0.2,
    mem_mb: 100,
    frames_processed: 1000,
    heartbeats_received: 8,
    heartbeats_expected: 8,
    delivery_rate: 1,
    delayed_events: 0,
    max_lag_s: 0,
    recent_incidents_24h: 0,
    ...over,
  }
}

const rows = [
  row({ home_id: "home-b", status: "degraded", cpu_pct: 3.1 }),
  row({ home_id: "home-a", status: "stale", delivery_rate: 0.62, cpu_pct: null }),
  row({ home_id: "home-c", status: "degraded", witnesses_online: 2 }),
  row({ home_id: "home-d", status: "healthy", delivery_rate: null }),
]

describe("sortRows", () => {
  it("puts stale homes first, then degraded, ties by home ID", () => {
    expect(sortRows(rows, "status", "asc").map((r) => r.home_id)).toEqual(["home-a", "home-b", "home-c", "home-d"])
  })
  it("keeps nulls last in both directions", () => {
    expect(sortRows(rows, "cpu", "desc").map((r) => r.home_id)).toEqual(["home-b", "home-c", "home-d", "home-a"])
    expect(sortRows(rows, "delivery", "asc").at(-1)?.home_id).toBe("home-d")
    expect(sortRows(rows, "delivery", "desc").at(-1)?.home_id).toBe("home-d")
  })
  it("sorts by missing witnesses", () => {
    expect(sortRows(rows, "witnesses", "desc")[0].home_id).toBe("home-c")
  })
  it("does not modify its input", () => {
    const copy = rows.map((r) => r.home_id)
    sortRows(rows, "home", "desc")
    expect(rows.map((r) => r.home_id)).toEqual(copy)
  })
})

describe("helpers", () => {
  it("formats benchmark rates with one decimal", () => {
    expect(rate1(0.853)).toBe("85.3%")
    expect(rate1(0.987)).toBe("98.7%")
    expect(rate1(null)).toBe("—")
  })
  it("finds the oldest issue", () => {
    const r = row({
      reasons: [
        { code: "witness_offline", detail: "", since: "2026-12-11T05:00:00Z" },
        { code: "cpu_over_budget", detail: "", since: "2026-12-10T08:00:00Z" },
        { code: "low_delivery", detail: "", since: null },
      ],
    })
    expect(issueSince(r)).toBe("2026-12-10T08:00:00Z")
    expect(issueSince(row({}))).toBeNull()
  })
  it("clamps scale positions", () => {
    expect(scalePct(1, 4)).toBe(25)
    expect(scalePct(9, 4)).toBe(100)
    expect(scalePct(1, 0)).toBe(0)
  })
})
