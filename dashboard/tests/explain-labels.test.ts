/** Headings and labels of the home page's explanation panel: every key in every template language, English for the
 * rest. */
import { describe, expect, it } from "vitest"

import {
  EXPLAIN_LABELS,
  LABEL_KEYS,
  LABEL_LANGS,
  explainLabels,
  kindLabelKey,
  labelLang,
  severityLabelKey,
} from "@/lib/explain-labels"

describe("EXPLAIN_LABELS", () => {
  it("has exactly the template languages", () => {
    expect(Object.keys(EXPLAIN_LABELS).sort()).toEqual(["en", "hi", "ta"])
    expect([...LABEL_LANGS].sort()).toEqual(["en", "hi", "ta"])
  })

  it.each(LABEL_LANGS)("%s has every key, each a non-empty string, and nothing else", (lang) => {
    const table = EXPLAIN_LABELS[lang]
    expect(Object.keys(table).sort()).toEqual([...LABEL_KEYS].sort())
    for (const key of LABEL_KEYS) expect(table[key].trim().length, `${lang} ${key}`).toBeGreaterThan(0)
  })

  it("covers every incident kind and severity the panel shows", () => {
    for (const k of ["alarm", "warning", "notice", "info"] as const) expect(LABEL_KEYS).toContain(kindLabelKey(k))
    for (const s of ["critical", "warning", "info"] as const) expect(LABEL_KEYS).toContain(severityLabelKey(s))
  })

  it("writes Hindi in Devanagari and Tamil in Tamil script", () => {
    for (const key of LABEL_KEYS) {
      expect(EXPLAIN_LABELS.hi[key], key).toMatch(/[ऀ-ॿ]/)
      expect(EXPLAIN_LABELS.ta[key], key).toMatch(/[஀-௿]/)
      expect(EXPLAIN_LABELS.hi[key], key).not.toBe(EXPLAIN_LABELS.en[key])
    }
  })
})

describe("explainLabels", () => {
  it("uses the explanation's own language for en, hi and ta", () => {
    expect(explainLabels("hi")).toEqual({ lang: "hi", t: EXPLAIN_LABELS.hi })
    expect(explainLabels("ta").t.what_happened).toBe(EXPLAIN_LABELS.ta.what_happened)
    expect(explainLabels("en").t.urgency).toBe("How urgent")
  })

  it("falls back to English for machine-translated and unknown languages", () => {
    for (const lang of ["bn", "te", "mr", "kn", "ml", "gu", "pa", "or", "fr", "", "HI", null, undefined]) {
      expect(labelLang(lang)).toBe("en")
      expect(explainLabels(lang)).toEqual({ lang: "en", t: EXPLAIN_LABELS.en })
    }
  })
})
