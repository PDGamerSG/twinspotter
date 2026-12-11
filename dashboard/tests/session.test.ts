/** The browser session id sent with every request (read-only demo: triage and household links are per session). */
import { describe, expect, it } from "vitest"

import { SESSION_HEADER, apiHeaders } from "@/lib/api"

describe("session header", () => {
  it("stays the same across requests when localStorage is unavailable", () => {
    // the test runs without a DOM, so localStorage is missing, as in a browser that blocks storage
    const a = apiHeaders()[SESSION_HEADER]
    const b = apiHeaders()[SESSION_HEADER]
    expect(a).toMatch(/^[A-Za-z0-9_-]{16,64}$/)
    expect(b).toBe(a)
  })
})
