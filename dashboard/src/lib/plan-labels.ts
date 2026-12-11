/**
 * Label placement for the explorer's floor plan. Each device label tries a few spots around its
 * glyph (below, right, left, above) and takes the first that does not collide with another
 * device, a hearing chip, a label already placed, a wall or the edge of the plan. Room labels
 * never push a device label away for long: a room label that ends up covered is faded instead.
 *
 * Text size is estimated (0.6 em per character), which is close enough for short labels and keeps
 * the layout a pure function that can be tested.
 */

export interface Box {
  x0: number
  y0: number
  x1: number
  y1: number
}

export type Anchor = "start" | "middle" | "end"

/** A label position relative to the device centre, before the narrow-screen scale: text baseline and anchor. */
export interface Spot {
  x: number
  y: number
  anchor: Anchor
}

export interface LabelDevice {
  id: string
  /** device centre in SVG units */
  cx: number
  cy: number
  text: string
  /** glyph and hearing chip, relative to the centre, before scaling */
  glyph: Box
  chip?: Box
  /** candidate spots in order of preference */
  spots: Spot[]
}

export interface Obstacle {
  box: Box
  /** cost per square unit of overlap */
  weight: number
}

export interface Placed {
  spot: Spot
  box: Box
}

/** Cost weights. A collision with a device, chip, label or the plan edge outweighs everything else. */
export const HARD = 10
export const WALL = 3
export const ROOM_LABEL = 0.5
/** Extra cost for each step down the preference list, so a graze of a few units does not move a label. */
export const RANK = 40

export function textBox(
  x: number,
  y: number,
  anchor: Anchor,
  text: string,
  fontSize: number,
  pad = 2
): Box {
  const w = 0.6 * fontSize * text.length
  const left = anchor === "start" ? x : anchor === "end" ? x - w : x - w / 2
  return {
    x0: left - pad,
    y0: y - 0.75 * fontSize - pad,
    x1: left + w + pad,
    y1: y + 0.25 * fontSize + pad,
  }
}

export function overlap(a: Box, b: Box): number {
  const w = Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0)
  const h = Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0)
  return w > 0 && h > 0 ? w * h : 0
}

/** Area of `a` outside `bounds`. */
function outside(a: Box, bounds: Box): number {
  const area = (a.x1 - a.x0) * (a.y1 - a.y0)
  return area - overlap(a, bounds)
}

/** A local box scaled by k about the device centre and moved to it. */
export function place(b: Box, cx: number, cy: number, k: number): Box {
  return {
    x0: cx + b.x0 * k,
    y0: cy + b.y0 * k,
    x1: cx + b.x1 * k,
    y1: cy + b.y1 * k,
  }
}

/**
 * Choose a spot for each device label, in the order given. `scale` is the narrow-screen factor
 * applied to glyphs and labels; `fontSize` is the label size before it.
 */
export function placeLabels(
  devices: LabelDevice[],
  opts: { scale: number; fontSize: number; bounds: Box; obstacles: Obstacle[] }
): Map<string, Placed> {
  const { scale: k, fontSize, bounds, obstacles } = opts
  const fixed = devices.flatMap((d) =>
    [d.glyph, d.chip]
      .filter((b): b is Box => !!b)
      .map((b) => ({ id: d.id, box: place(b, d.cx, d.cy, k) }))
  )
  const placed = new Map<string, Placed>()
  for (const d of devices) {
    let best: Placed | null = null
    let bestCost = Infinity
    d.spots.forEach((spot, rank) => {
      const box = place(
        textBox(spot.x, spot.y, spot.anchor, d.text, fontSize),
        d.cx,
        d.cy,
        k
      )
      let cost = rank * RANK + HARD * outside(box, bounds)
      for (const f of fixed)
        if (f.id !== d.id) cost += HARD * overlap(box, f.box)
      for (const p of placed.values()) cost += HARD * overlap(box, p.box)
      for (const o of obstacles) cost += o.weight * overlap(box, o.box)
      if (cost < bestCost) {
        bestCost = cost
        best = { spot, box }
      }
    })
    if (best) placed.set(d.id, best)
  }
  return placed
}

/** Indices of the room labels that a device label, glyph or chip covers. */
export function coveredLabels(
  labels: Box[],
  devices: LabelDevice[],
  placed: Map<string, Placed>,
  scale: number
): Set<number> {
  const covers = [
    ...[...placed.values()].map((p) => p.box),
    ...devices.flatMap((d) =>
      [d.glyph, d.chip]
        .filter((b): b is Box => !!b)
        .map((b) => place(b, d.cx, d.cy, scale))
    ),
  ]
  const out = new Set<number>()
  labels.forEach((l, i) => {
    if (covers.some((c) => overlap(l, c) > 0)) out.add(i)
  })
  return out
}
