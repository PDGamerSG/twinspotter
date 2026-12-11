/** The explorer's presets tell the story their labels promise, under the simulator's mean model. */
import { describe, expect, it } from "vitest"

import {
  DEFAULT_SETTINGS,
  PRESETS,
  atVictim,
  evaluate,
  radioParams,
  summarise,
  type Settings,
} from "@/lib/explorer"

function run(id: string, over: Partial<Settings> = {}) {
  const preset = PRESETS.find((p) => p.id === id)!
  const s: Settings = { ...DEFAULT_SETTINGS, ...preset.settings, ...over }
  const params = radioParams(s)
  const results = evaluate(params, preset.positions, s)
  console.info(
    id,
    JSON.stringify(over),
    results
      .map((r) => `${r.id} ${r.rxDbm.toFixed(1)} dBm p=${r.p.toFixed(3)}`)
      .join(", "),
    JSON.stringify(atVictim(params, preset.positions, s)),
    summarise(results).heard,
    summarise(results).verdict
  )
  return results
}

describe("explorer presets", () => {
  it("bedroom: the gateway does not hear the twin, a node does", () => {
    const [gw, n1] = run("bedroom")
    expect(gw.state).toBe("none")
    expect(n1.state).toBe("hears")
    run("bedroom", { construction: "light" })
  })

  it("corridor: the gateway does not hear the twin, a node does", () => {
    const [gw, ...nodes] = run("corridor")
    expect(gw.state).not.toBe("hears")
    expect(nodes.some((n) => n.state === "hears")).toBe(true)
  })

  it("next to the gateway: the gateway hears it alone", () => {
    const [gw] = run("gateway")
    expect(gw.state).toBe("hears")
    expect(summarise(run("gateway", { nodes: 0 })).verdict).toMatch(
      /gateway alone/
    )
  })
})
