/** The public "How it works" page renders, and its figures are exactly those of bench/results/summary.md. */
import { readFileSync } from "node:fs"
import { fileURLToPath } from "node:url"

import { renderToString } from "react-dom/server"
import { MemoryRouter } from "react-router"
import { describe, expect, it } from "vitest"

import { ALARM_TABLE, BENIGN_POOLED, NOTICE_TABLE, type ResultTable } from "@/lib/how-it-works"
import { HowItWorksPage } from "@/pages/how-it-works"

const SUMMARY = readFileSync(fileURLToPath(new URL("../../bench/results/summary.md", import.meta.url)), "utf8")

/** The first markdown table after the heading that starts with `heading`, as rows of cells (separator row left out). */
function tableAfter(heading: string): string[][] {
  const lines = SUMMARY.split("\n")
  const start = lines.findIndex((l) => l.startsWith(heading))
  expect(start).toBeGreaterThanOrEqual(0)
  const rows: string[][] = []
  for (const line of lines.slice(start + 1)) {
    if (line.startsWith("|")) {
      rows.push(line.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim()))
    } else if (rows.length) {
      break
    }
  }
  return rows.filter((r) => !r.every((c) => /^-+$/.test(c)))
}

function decode(html: string): string {
  return html
    .replace(/<!-- -->/g, "")
    .replace(/&amp;/g, "&")
    .replace(/&#x27;|&apos;|&#39;/g, "'")
    .replace(/&quot;/g, '"')
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
}

function render(): string {
  return decode(
    renderToString(
      <MemoryRouter initialEntries={["/how-it-works"]}>
        <HowItWorksPage />
      </MemoryRouter>
    )
  )
}

describe("how it works: figures match the benchmark report", () => {
  it.each([
    ["## 2. Alarms per attack scenario", ALARM_TABLE],
    ["## 3. Notices per attack scenario", NOTICE_TABLE],
  ] as [string, ResultTable][])("%s", (heading, table) => {
    const [header, ...rows] = tableAfter(heading)
    expect(table.header).toEqual(header)
    expect(table.rows).toEqual(rows)
    expect(SUMMARY).toContain(table.note)
  })

  it("the pooled benign line is in the report as written", () => {
    expect(SUMMARY.split("\n")).toContain(BENIGN_POOLED)
  })

  it("the report is the fresh-seed run", () => {
    expect(SUMMARY).toContain("evaluation seeds 4000-4149")
  })
})

describe("how it works page", () => {
  const html = render()

  it("mounts with its sections", () => {
    expect(html).toContain("How TwinSpotter works")
    expect(html).toContain("TwinSpotter architecture")
    expect(html).toContain("Two tiers: notice and alarm")
    expect(html).toContain("What is proven, and what is not")
  })

  it("contains the results table headings and every row", () => {
    for (const h of ["Scenario", "gateway alone", "gateway + 1 node", "gateway + 2 nodes"]) {
      expect(html).toContain(`>${h}</th>`)
    }
    expect(html).toContain("Alarms per attack scenario")
    expect(html).toContain("Notices per attack scenario")
    for (const [scenario, ...cells] of [...ALARM_TABLE.rows, ...NOTICE_TABLE.rows]) {
      expect(html).toContain(scenario)
      for (const c of cells) expect(html).toContain(c)
    }
    expect(html).toContain(BENIGN_POOLED)
  })

  it("names the evidence kinds and labels the numbers as simulation", () => {
    for (const id of ["spoofed_deauth", "client_capture", "rsn_downgrade", "element_copy"]) {
      expect(html).toContain(id)
    }
    expect(html).toContain("Simulation")
    expect(html).toContain("4000-4149")
    expect(html).toContain("12 read-only tools")
  })

  it("gives the same MCP tool count in the text and in both diagrams (wide and narrow)", () => {
    const counts = [...html.matchAll(/(\d+) read-only/g)].map((m) => m[1])
    expect(counts.length).toBeGreaterThanOrEqual(4)
    expect(new Set(counts)).toEqual(new Set(["12"]))
  })

  it("links to the report and the fleet", () => {
    expect(html).toContain('href="/benchmark-summary.txt"')
    expect(html).toContain('href="/fleet"')
  })
})
