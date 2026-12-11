/** Device labels on the explorer's plan move out of each other's way, and covered room labels fade. */
import { describe, expect, it } from "vitest"

import {
  WALL,
  coveredLabels,
  overlap,
  placeLabels,
  textBox,
  type LabelDevice,
  type Spot,
} from "@/lib/plan-labels"

const GLYPH = { x0: -20, y0: -13, x1: 20, y1: 13 }
const SPOTS: Spot[] = [
  { x: 0, y: 33, anchor: "middle" },
  { x: 27, y: 5.5, anchor: "start" },
  { x: -27, y: 5.5, anchor: "end" },
  { x: 0, y: -21, anchor: "middle" },
]
const BOUNDS = { x0: 0, y0: 0, x1: 800, y1: 600 }

function device(id: string, cx: number, cy: number, text = id): LabelDevice {
  return { id, cx, cy, text, glyph: GLYPH, spots: SPOTS }
}

describe("placeLabels", () => {
  it("keeps the label below when nothing is in the way", () => {
    const placed = placeLabels([device("a", 200, 200)], {
      scale: 1,
      fontSize: 16,
      bounds: BOUNDS,
      obstacles: [],
    })
    expect(placed.get("a")!.spot).toBe(SPOTS[0])
  })

  it("moves a label that would cover another device or its label", () => {
    // The twin sits just under the gateway, where the gateway's label would go.
    for (const scale of [1, 1.5]) {
      const devices = [device("Gateway", 300, 300), device("Twin", 290, 330)]
      const placed = placeLabels(devices, {
        scale,
        fontSize: 16,
        bounds: BOUNDS,
        obstacles: [],
      })
      const g = placed.get("Gateway")!
      const t = placed.get("Twin")!
      expect(overlap(g.box, t.box)).toBe(0)
      expect(g.spot).not.toBe(SPOTS[0])
      // neither label covers the other device's glyph
      expect(
        overlap(t.box, {
          x0: 300 - 20 * scale,
          y0: 300 - 13 * scale,
          x1: 300 + 20 * scale,
          y1: 300 + 13 * scale,
        })
      ).toBe(0)
    }
  })

  it("stays inside the plan and avoids walls when it can", () => {
    const edge = placeLabels([device("Twin", 400, 590)], {
      scale: 1,
      fontSize: 16,
      bounds: BOUNDS,
      obstacles: [],
    })
    expect(edge.get("Twin")!.spot).not.toBe(SPOTS[0])
    const wall = { x0: 0, y0: 222, x1: 800, y1: 226 }
    const walled = placeLabels([device("Victim", 400, 200)], {
      scale: 1,
      fontSize: 16,
      bounds: BOUNDS,
      obstacles: [{ box: wall, weight: WALL }],
    })
    expect(overlap(walled.get("Victim")!.box, wall)).toBe(0)
  })
})

describe("coveredLabels", () => {
  it("reports the room labels a device label or glyph covers", () => {
    const devices = [device("Node 1", 200, 200)]
    const placed = placeLabels(devices, {
      scale: 1,
      fontSize: 16,
      bounds: BOUNDS,
      obstacles: [],
    })
    const rooms = [
      textBox(190, 236, "start", "Bath", 14), // under the label
      textBox(600, 100, "start", "Kitchen", 14), // far away
    ]
    expect([...coveredLabels(rooms, devices, placed, 1)]).toEqual([0])
  })
})
