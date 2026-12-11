/**
 * The simulated flat, devices and presets of the blind-spot explorer, and the words it uses for a result.
 * All radio numbers come from `./radio` (the simulator's mean path-loss model).
 */
import {
  BACKGROUND_LOSS_RANGE,
  CHANNEL_MHZ,
  EXPONENT_RANGE,
  HOME_AP_POWER_RANGE,
  SENSITIVITY_DBM,
  constructionMidpoints,
  link,
  makePlan,
  meanRxDbm,
  type Construction,
  type LinkResult,
  type Point,
  type RadioParams,
} from "@/lib/radio"

/** A 14 m by 12 m flat: inside the simulator's range (9-18 m by 8-14 m), so 3 by 3 rooms of 4.67 m by 4 m. */
export const FLAT = { width: 14, height: 12 } as const

/** What the plan shows around the flat, m. */
export const VIEW = { x0: -5, y0: -4, x1: 19, y1: 16 } as const

/** Room names, row by row from the top. The walls are the simulator's room grid; the names are decoration. */
export const ROOMS = [
  ["Study", "Kitchen", "Bedroom 1"],
  ["Dining", "Hall", "Bath"],
  ["Living room", "Kids' room", "Bedroom 2"],
] as const

/** Areas outside the outer wall. The model continues the room grid there (neighbouring flats, corridor). */
export const OUTSIDE = [
  { label: "Building corridor", x: FLAT.width / 2, y: -2.4 },
  { label: "Street side", x: FLAT.width + 2.6, y: FLAT.height / 2 },
  { label: "Neighbour's flat", x: -2.6, y: FLAT.height / 2 },
  { label: "Neighbour's flat", x: FLAT.width / 2, y: FLAT.height + 2.6 },
] as const

export type DeviceId = "twin" | "victim" | "gateway" | "node1" | "node2"
export type WitnessId = "gateway" | "node1" | "node2"
export type Positions = Record<DeviceId, Point>

export const DEVICE_LABEL: Record<DeviceId, string> = {
  twin: "Twin",
  victim: "Victim",
  gateway: "Gateway",
  node1: "Node 1",
  node2: "Node 2",
}

/** Witnesses must stay inside the flat; the twin and the victim may go anywhere on the plan. */
export const INSIDE_ONLY: Record<DeviceId, boolean> = {
  twin: false,
  victim: true,
  gateway: true,
  node1: true,
  node2: true,
}

export function clampPosition(id: DeviceId, p: Point): Point {
  const m = INSIDE_ONLY[id] ? 0.2 : 0.8
  const [x0, y0, x1, y1] = INSIDE_ONLY[id]
    ? [m, m, FLAT.width - m, FLAT.height - m]
    : [VIEW.x0 + m, VIEW.y0 + m, VIEW.x1 - m, VIEW.y1 - m]
  const r = (v: number) => Math.round(v * 20) / 20
  return [
    r(Math.min(x1, Math.max(x0, p[0]))),
    r(Math.min(y1, Math.max(y0, p[1]))),
  ]
}

export interface Settings {
  construction: Construction
  channel: 36 | 149
  exponent: number
  twinPowerDbm: number
  nodes: 0 | 1 | 2
  variation: boolean
}

/**
 * The mesh layout sits where the simulator puts its access points (simulate.py:210-212): the gateway in the left
 * 30 % of the flat, node 1 in the right part of the upper half, node 2 in the lower half.
 */
const BASE: Omit<Positions, "twin" | "victim"> = {
  gateway: [2.6, 10.5],
  node1: [10.8, 2.4],
  node2: [7.2, 10.2],
}

export interface Preset {
  id: string
  label: string
  note: string
  positions: Positions
  settings: Partial<Settings>
}

export const PRESETS: Preset[] = [
  {
    id: "bedroom",
    label: "Twin outside the bedroom wall",
    note: "On the street side of bedroom 1, far from the gateway in the living room.",
    positions: { ...BASE, twin: [15.4, 1.6], victim: [13.4, 3.7] },
    settings: { twinPowerDbm: 15, nodes: 2 },
  },
  {
    id: "corridor",
    label: "Twin in the corridor",
    note: "In the building corridor outside the kitchen, at low power.",
    positions: { ...BASE, twin: [6.6, -1.4], victim: [6.4, 2.2] },
    settings: { twinPowerDbm: 10, nodes: 2 },
  },
  {
    id: "gateway",
    label: "Twin next to the gateway",
    note: "Inside the living room, two metres from the gateway.",
    positions: { ...BASE, twin: [4.0, 11.0], victim: [3.0, 7.0] },
    settings: { twinPowerDbm: 15, nodes: 2 },
  },
]

export const DEFAULT_SETTINGS: Settings = {
  construction: "brick",
  channel: 36,
  exponent: (EXPONENT_RANGE[0] + EXPONENT_RANGE[1]) / 2,
  twinPowerDbm: 15,
  nodes: 2,
  variation: false,
}

/** Background frame loss: the midpoint of the simulator's per-home range (simulate.py:187). */
export const BACKGROUND_LOSS =
  (BACKGROUND_LOSS_RANGE[0] + BACKGROUND_LOSS_RANGE[1]) / 2

/** Transmit power of the home's own access points: the midpoint of the simulator's range (simulate.py:216). */
export const HOME_AP_POWER_DBM =
  (HOME_AP_POWER_RANGE[0] + HOME_AP_POWER_RANGE[1]) / 2

export function radioParams(s: Settings): RadioParams {
  const walls = constructionMidpoints(s.construction)
  return {
    plan: makePlan(FLAT.width, FLAT.height, walls.wallDb, walls.extWallDb),
    exponent: s.exponent,
    freqMhz: CHANNEL_MHZ[s.channel],
    backgroundLoss: BACKGROUND_LOSS,
  }
}

export function activeWitnesses(nodes: 0 | 1 | 2): WitnessId[] {
  return (["gateway", "node1", "node2"] as const).slice(0, nodes + 1)
}

/** Hearing states. "Hears" when the mean level clears the sensitivity (at least half the beacons). */
export type Hearing = "hears" | "some" | "none"

/** Below this share of beacons a witness is said not to hear the twin. */
export const SOME_BEACONS = 0.01

export function hearing(p: number): Hearing {
  const half = 0.5 * (1 - BACKGROUND_LOSS)
  if (p >= half) return "hears"
  if (p >= SOME_BEACONS) return "some"
  return "none"
}

export function fmtPct(p: number): string {
  if (p < 0.0005) return "0%"
  if (p < 0.01) return "under 1%"
  if (p > 0.995) return `${Math.floor(p * 100)}%`
  return `${Math.round(p * 100)}%`
}

export function fmtDbm(v: number): string {
  return `${v < 0 ? "−" : ""}${Math.abs(v).toFixed(1)} dBm`
}

export interface WitnessResult extends LinkResult {
  id: WitnessId
  state: Hearing
}

export function evaluate(
  params: RadioParams,
  pos: Positions,
  s: Settings
): WitnessResult[] {
  return activeWitnesses(s.nodes).map((id) => {
    const r = link(params, pos.twin, pos[id], s.twinPowerDbm)
    return { ...r, id, state: hearing(r.p) }
  })
}

/** What the victim receives: the twin, and the strongest of the home's access points that are switched on. */
export function atVictim(params: RadioParams, pos: Positions, s: Settings) {
  const twin = meanRxDbm(
    params.plan,
    params.exponent,
    pos.twin,
    pos.victim,
    params.freqMhz,
    s.twinPowerDbm
  )
  const home = Math.max(
    ...activeWitnesses(s.nodes).map((id) =>
      meanRxDbm(
        params.plan,
        params.exponent,
        pos[id],
        pos.victim,
        params.freqMhz,
        HOME_AP_POWER_DBM
      )
    )
  )
  return { twin, home }
}

function names(ids: WitnessId[]): string {
  const n = ids.map((id) => DEVICE_LABEL[id].toLowerCase())
  if (n.length <= 1) return n.join("")
  return `${n.slice(0, -1).join(", ")} and ${n[n.length - 1]}`
}

/** The plain sentence under the plan. Never says where the twin is; only who hears it. */
export function summarise(results: WitnessResult[]): {
  heard: string
  verdict: string
} {
  const heard =
    results
      .map((r, i) =>
        i === 0
          ? `The ${DEVICE_LABEL[r.id].toLowerCase()} hears ${fmtPct(r.p)} of the twin's beacons`
          : `${DEVICE_LABEL[r.id].toLowerCase()} hears ${fmtPct(r.p)}`
      )
      .join("; ") + "."
  const gw = results[0]
  const nodes = results.slice(1)
  const hearingNodes = nodes.filter((r) => r.state === "hears").map((r) => r.id)
  const someNodes = nodes.filter((r) => r.state === "some").map((r) => r.id)
  let verdict: string
  if (gw.state === "hears") {
    verdict = "The gateway alone would see this twin."
  } else if (hearingNodes.length) {
    verdict = `A deployment with ${names(hearingNodes)} would see this twin; the gateway alone would ${gw.state === "some" ? "catch only some of its beacons" : "not"}.`
  } else if (gw.state === "some" || someNodes.length) {
    verdict =
      "Only some beacons get through. Whether a witness sees this twin depends on fading that the mean model leaves out."
  } else if (!nodes.length) {
    verdict = "No witness hears this twin. Add a mesh node."
  } else {
    verdict = "No witness hears this twin. Move a node closer to it."
  }
  return { heard, verdict }
}

/** Mean level at the sensitivity: the edge of a witness's hearing region. */
export const EDGE_DBM = SENSITIVITY_DBM
