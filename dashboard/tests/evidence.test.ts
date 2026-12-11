/** Labels and summaries of the incident evidence bundle and its verification. */
import { describe, expect, it } from "vitest"

import {
  bundlePath,
  fmtBytes,
  groupHash,
  householdText,
  reportPath,
  shortHash,
  signatureLabel,
  triageText,
  verifySummary,
  type VerifyFile,
  type VerifyResult,
} from "@/lib/evidence"

const H = "a".repeat(56) + "0123beef"

function file(name: string, status: VerifyFile["status"] = "ok"): VerifyFile {
  return { name, status, expected_sha256: H, actual_sha256: status === "ok" ? H : "b".repeat(64), expected_bytes: 10, actual_bytes: 10 }
}

function result(over: Partial<VerifyResult> = {}): VerifyResult {
  return {
    ok: true,
    readable: true,
    error: null,
    event_id: "e1",
    files: ["context.json", "event.json", "evidence.json", "explanation.en.json", "ocsf.json"].map((n) => file(n)),
    bundle_hash: { expected: H, actual: H, match: true },
    signature: { status: "unsigned" },
    ...over,
  }
}

describe("hash and size formatting", () => {
  it("shortens a SHA-256 and keeps short values whole", () => {
    expect(shortHash(H)).toBe("aaaaaaaa…beef")
    expect(shortHash("abc")).toBe("abc")
    expect(shortHash(null)).toBe("—")
  })
  it("groups a hash in eights for printing", () => {
    expect(groupHash("0123456789abcdef01")).toBe("01234567 89abcdef 01")
    expect(groupHash(H).split(" ")).toHaveLength(8)
  })
  it("formats byte counts", () => {
    expect(fmtBytes(512)).toBe("512 B")
    expect(fmtBytes(2048)).toBe("2.0 KB")
    expect(fmtBytes(3 * 1024 * 1024)).toBe("3.00 MB")
    expect(fmtBytes(undefined)).toBe("—")
  })
  it("builds API and report paths with the id escaped", () => {
    expect(bundlePath("a/b")).toBe("/v1/incidents/a%2Fb/bundle")
    expect(reportPath("e1")).toBe("/incidents/e1/report")
  })
})

describe("signatureLabel", () => {
  it("names every status", () => {
    expect(signatureLabel({ status: "unsigned" })).toBe("Unsigned")
    expect(signatureLabel({ status: "valid" })).toBe("Signature valid")
    expect(signatureLabel({ status: "invalid" })).toBe("Signature does not match")
    expect(signatureLabel({ status: "not_checked" })).toMatch(/not checked/)
    expect(
      signatureLabel({ status: "signed", algorithm: "HMAC-SHA256", over: "", key_id: "1a2b3c4d", value: "" })
    ).toBe("Signed (HMAC-SHA256, key 1a2b3c4d)")
    expect(signatureLabel(null)).toBe("—")
  })
})

describe("verifySummary", () => {
  it("reads a good bundle", () => {
    const s = verifySummary(result())
    expect(s.tone).toBe("ok")
    expect(s.detail).toBe("5 files and the bundle hash match.")
  })
  it("mentions a valid signature", () => {
    expect(verifySummary(result({ signature: { status: "valid" } })).detail).toMatch(/signature is valid/)
  })
  it("names the one changed file", () => {
    const files = result().files.map((f) => (f.name === "event.json" ? file("event.json", "mismatch") : f))
    const s = verifySummary(result({ ok: false, files }))
    expect(s.tone).toBe("bad")
    expect(s.detail).toBe("Changed: event.json.")
  })
  it("counts several bad files and a bad manifest hash and signature", () => {
    const files = [file("a", "missing"), file("b", "unexpected"), file("c")]
    const s = verifySummary(
      result({
        ok: false,
        files,
        bundle_hash: { expected: H, actual: "c".repeat(64), match: false },
        signature: { status: "invalid" },
      })
    )
    expect(s.detail).toBe(
      "2 files differ from the manifest; the manifest's own hash does not match; the signature does not match."
    )
  })
  it("reports an unreadable upload", () => {
    const s = verifySummary(result({ ok: false, readable: false, error: "not a ZIP file", files: [] }))
    expect(s).toEqual({ tone: "unreadable", title: "Not a TwinSpotter bundle", detail: "not a ZIP file" })
  })
})

describe("report lines", () => {
  const triage = { state: "open", action: null, note: "", scope: "global" as const }
  it("describes triage", () => {
    expect(triageText(triage)).toBe("Open: no operator action yet")
    expect(
      triageText({
        ...triage,
        state: "known_neighbour",
        action: {
          state: "known_neighbour",
          note: "flat 3B",
          actor: "operator",
          updated_at: "2026-12-11T10:00:00Z",
          scope: "session",
          suppressed: false,
          allowlisted_by: null,
        },
      })
    ).toBe(
      'Known neighbour: on the home\'s allowlist, by operator, 2026-12-11 10:00:00 UTC, this browser session only. Note: "flat 3B"'
    )
  })
  it("describes the household answer", () => {
    expect(householdText(null, "alarm")).toMatch(/Not applicable/)
    expect(householdText(null, "notice")).toBe("Not asked.")
    const h = { issued_at: "2026-12-11T10:00:00Z", expires_at: "x", answer: null, answered_at: null, outcome: null }
    expect(householdText(h, "notice")).toBe("Link issued 2026-12-11 10:00:00 UTC; no answer yet.")
    expect(
      householdText({ ...h, answer: "no_not_ours", answered_at: "2026-12-11T11:00:00Z", outcome: "flagged" }, "notice")
    ).toBe("Answered 2026-12-11 11:00:00 UTC: they do not know this network; flagged for the operator.")
  })
})
