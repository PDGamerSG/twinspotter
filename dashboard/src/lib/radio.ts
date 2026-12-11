/**
 * Mean path loss and reception probability, ported from the TwinSpotter simulator.
 *
 * Source: `sim/twinspotter_sim/radio.py` (FloorPlan, pl0_db, RadioEnv.path_loss, RadioEnv.receive) and the
 * floor-plan set-up in `sim/twinspotter_sim/simulate.py` (build_run). Line numbers refer to commit 7b3c9a9.
 *
 *   P_rx = P_tx - PL0(f) - 10 n log10(max(0.5 m, d)) - walls                      radio.py:88-90
 *   p    = 1 / (1 + exp(-(P_rx - sensitivity) / 1.2)) * (1 - background loss)    radio.py:161-163
 *
 * Only the static mean is ported. The simulator also adds static log-normal shadowing (sigma 3.5 dB per link,
 * radio.py:70, 92-103), a slow AR(1) term, body-shadowing events, per-frame fading and a per-receiver calibration
 * offset (radio.py:105-159). None of those are here; `SHADOW_SIGMA_DB` is exported so a page can draw the
 * shadowing spread as a band around the mean.
 *
 * This model answers "would a receiver here hear a transmitter there". It says nothing about where a transmitter
 * is, and nothing in this file should be used to estimate a position.
 */

/** Speed of light, m/s. radio.py:32 */
export const C = 299_792_458.0

/** Receiver sensitivity: the level at which half the frames are received, dBm. radio.py:70 */
export const SENSITIVITY_DBM = -91.0

/** Width of the logistic reception curve, dB. radio.py:162 */
export const RX_SLOPE_DB = 1.2

/** Static shadowing standard deviation per link, dB. radio.py:70 */
export const SHADOW_SIGMA_DB = 3.5

/** Minimum distance in the log-distance term, m. radio.py:89 */
export const MIN_DISTANCE_M = 0.5

/** Cap on the total wall loss of one link, dB. simulate.py:184-185 (max_wall_db=50.0; the class default is 45). */
export const MAX_WALL_DB = 50.0

/** Channel centre frequencies, MHz. devices.py:20 (CH_FREQ) */
export const CHANNEL_MHZ: Record<number, number> = {
  36: 5180,
  40: 5200,
  44: 5220,
  48: 5240,
  149: 5745,
  153: 5765,
  157: 5785,
  161: 5805,
}

/**
 * Wall loss per crossing at 5 GHz, dB: [interior low, interior high, exterior low, exterior high].
 * simulate.py:40-43 (CONSTRUCTION). Each simulated home draws a value uniformly in the range.
 */
export const CONSTRUCTION = {
  brick: [6.0, 10.0, 12.0, 20.0],
  light: [4.0, 8.0, 10.0, 16.0],
} as const

export type Construction = keyof typeof CONSTRUCTION

/** Path-loss exponent range for the open-space part, drawn per home. simulate.py:186 */
export const EXPONENT_RANGE = [1.8, 2.4] as const

/** Background frame loss range, drawn per home (outside the dense scenario B1). simulate.py:187 */
export const BACKGROUND_LOSS_RANGE = [0.01, 0.04] as const

/** Transmit power range the simulator gives an attacker, dBm. simulate.py:648 (clip to 0..20) */
export const ATTACKER_POWER_RANGE = [0, 20] as const

/** Transmit power range of the home's own access points, dBm. simulate.py:216 */
export const HOME_AP_POWER_RANGE = [17, 20] as const

export type Point = readonly [number, number]

export interface FloorPlan {
  /** Home width and height, m. */
  width: number
  height: number
  /** Room grid spacing, m. The grid continues outside the home (neighbouring flats, corridor). */
  roomW: number
  roomH: number
  /** Loss per interior wall crossing and per crossing of the home's outer wall, dB. */
  wallDb: number
  extWallDb: number
  /** Cap on the total wall loss of one link, dB. */
  maxWallDb: number
}

/**
 * The simulator's floor plan for a home of `width` by `height` metres: rooms of about 4.5 m on a grid
 * (simulate.py:181-185, nx = max(2, round(W / 4.5))).
 */
export function makePlan(
  width: number,
  height: number,
  wallDb: number,
  extWallDb: number,
  maxWallDb: number = MAX_WALL_DB
): FloorPlan {
  const nx = Math.max(2, pyRound(width / 4.5))
  const ny = Math.max(2, pyRound(height / 4.5))
  return { width, height, roomW: width / nx, roomH: height / ny, wallDb, extWallDb, maxWallDb }
}

/** Python's round(): halves go to the nearest even integer. */
function pyRound(x: number): number {
  const r = Math.round(x)
  return Math.abs(x % 1) === 0.5 && r % 2 !== 0 ? r - 1 : r
}

/** Midpoints of the simulator's wall-loss ranges for a construction. */
export function constructionMidpoints(c: Construction): { wallDb: number; extWallDb: number } {
  const [lo, hi, elo, ehi] = CONSTRUCTION[c]
  return { wallDb: (lo + hi) / 2, extWallDb: (elo + ehi) / 2 }
}

/**
 * (interior, boundary) grid lines strictly between a and b; boundary lines are lo and hi.
 * radio.py:48-55 (FloorPlan._crossings)
 */
export function crossings(a: number, b: number, step: number, lo: number, hi: number): [number, number] {
  const x0 = Math.min(a, b)
  const x1 = Math.max(a, b)
  const k0 = Math.floor(x0 / step) + 1
  const k1 = Math.ceil(x1 / step) - 1
  const total = Math.max(0, k1 - k0 + 1)
  let boundary = 0
  for (const v of [lo, hi]) if (x0 < v && v < x1) boundary += 1
  return [total - boundary, boundary]
}

/** Wall loss between two points, dB. radio.py:57-61 (FloorPlan.wall_loss) */
export function wallLoss(plan: FloorPlan, p: Point, q: Point): number {
  const [iv, bv] = crossings(p[0], q[0], plan.roomW, 0.0, plan.width)
  const [ih, bh] = crossings(p[1], q[1], plan.roomH, 0.0, plan.height)
  const loss = (iv + ih) * plan.wallDb + (bv + bh) * plan.extWallDb
  return Math.min(loss, plan.maxWallDb)
}

/** Free-space loss at 1 m for a frequency in MHz, dB. radio.py:64-65 */
export function pl0Db(freqMhz: number): number {
  return 20.0 * Math.log10((4.0 * Math.PI * freqMhz * 1e6) / C)
}

/** Mean path loss between two points, dB. radio.py:88-90 (RadioEnv.path_loss) */
export function pathLoss(plan: FloorPlan, exponent: number, p: Point, q: Point, freqMhz: number): number {
  const d = Math.max(MIN_DISTANCE_M, Math.hypot(p[0] - q[0], p[1] - q[1]))
  return pl0Db(freqMhz) + 10.0 * exponent * Math.log10(d) + wallLoss(plan, p, q)
}

/**
 * Mean received level, dBm: transmit power minus mean path loss. This is RadioEnv.mean_rssi (radio.py:111-114)
 * without the shadowing and calibration terms, which are random per link and per receiver.
 */
export function meanRxDbm(
  plan: FloorPlan,
  exponent: number,
  tx: Point,
  rx: Point,
  freqMhz: number,
  powerDbm: number
): number {
  return powerDbm - pathLoss(plan, exponent, tx, rx, freqMhz)
}

/**
 * Probability that one frame at this level is received. radio.py:161-163 (RadioEnv.receive, before the random
 * draw), with `extraLoss` 0.
 */
export function receiveProbability(
  rxDbm: number,
  backgroundLoss: number,
  sensitivityDbm: number = SENSITIVITY_DBM,
  extraLoss = 0
): number {
  const p = 1.0 / (1.0 + Math.exp(-(rxDbm - sensitivityDbm) / RX_SLOPE_DB))
  return p * (1.0 - backgroundLoss - extraLoss)
}

/** Everything the explorer needs to evaluate one link. */
export interface RadioParams {
  plan: FloorPlan
  exponent: number
  freqMhz: number
  backgroundLoss: number
}

export interface LinkResult {
  /** Mean received level, dBm. */
  rxDbm: number
  /** Probability that one frame is received at the mean level. */
  p: number
  /** With the shadowing band on: level and probability one shadowing sigma below and above the mean. */
  low: { rxDbm: number; p: number }
  high: { rxDbm: number; p: number }
}

export function link(params: RadioParams, tx: Point, rx: Point, powerDbm: number): LinkResult {
  const rxDbm = meanRxDbm(params.plan, params.exponent, tx, rx, params.freqMhz, powerDbm)
  const at = (v: number) => ({ rxDbm: v, p: receiveProbability(v, params.backgroundLoss) })
  return {
    rxDbm,
    p: receiveProbability(rxDbm, params.backgroundLoss),
    low: at(rxDbm - SHADOW_SIGMA_DB),
    high: at(rxDbm + SHADOW_SIGMA_DB),
  }
}

export interface Grid {
  x0: number
  y0: number
  step: number
  nx: number
  ny: number
  /** Row-major values, ny rows of nx samples; sample (i, j) sits at (x0 + i step, y0 + j step). */
  values: Float64Array
}

/**
 * Mean level at a receiver from a transmitter placed at every grid sample, dBm. Path loss is symmetric in the
 * model, so this is also the level the receiver would produce at each sample.
 */
export function levelGrid(
  params: RadioParams,
  rx: Point,
  powerDbm: number,
  bounds: { x0: number; y0: number; x1: number; y1: number },
  step: number
): Grid {
  const nx = Math.floor((bounds.x1 - bounds.x0) / step) + 1
  const ny = Math.floor((bounds.y1 - bounds.y0) / step) + 1
  const values = new Float64Array(nx * ny)
  for (let j = 0; j < ny; j++) {
    const y = bounds.y0 + j * step
    for (let i = 0; i < nx; i++) {
      values[j * nx + i] = meanRxDbm(params.plan, params.exponent, [bounds.x0 + i * step, y], rx, params.freqMhz, powerDbm)
    }
  }
  return { x0: bounds.x0, y0: bounds.y0, step, nx, ny, values }
}

/**
 * Line segments of the iso-line `level` through a grid (marching squares, linear interpolation along cell edges).
 * Saddle cells are split by the cell-centre average.
 */
export function contourSegments(grid: Grid, level: number): Array<[number, number, number, number]> {
  const { x0, y0, step, nx, ny, values } = grid
  const out: Array<[number, number, number, number]> = []
  const v = (i: number, j: number) => values[j * nx + i]
  const lerp = (a: number, b: number) => (a === b ? 0.5 : (level - a) / (b - a))
  for (let j = 0; j < ny - 1; j++) {
    for (let i = 0; i < nx - 1; i++) {
      const a = v(i, j) // top-left
      const b = v(i + 1, j) // top-right
      const c = v(i + 1, j + 1) // bottom-right
      const d = v(i, j + 1) // bottom-left
      const code = (a >= level ? 8 : 0) | (b >= level ? 4 : 0) | (c >= level ? 2 : 0) | (d >= level ? 1 : 0)
      if (code === 0 || code === 15) continue
      const x = x0 + i * step
      const y = y0 + j * step
      const top: [number, number] = [x + lerp(a, b) * step, y]
      const right: [number, number] = [x + step, y + lerp(b, c) * step]
      const bottom: [number, number] = [x + lerp(d, c) * step, y + step]
      const left: [number, number] = [x, y + lerp(a, d) * step]
      const seg = (p: [number, number], q: [number, number]) => out.push([p[0], p[1], q[0], q[1]])
      switch (code) {
        case 1:
        case 14:
          seg(left, bottom)
          break
        case 2:
        case 13:
          seg(bottom, right)
          break
        case 3:
        case 12:
          seg(left, right)
          break
        case 4:
        case 11:
          seg(top, right)
          break
        case 6:
        case 9:
          seg(top, bottom)
          break
        case 7:
        case 8:
          seg(left, top)
          break
        case 5:
        case 10: {
          const centreAbove = (a + b + c + d) / 4 >= level
          // 5: b and d above; 10: a and c above
          if ((code === 5) === centreAbove) {
            seg(left, top)
            seg(bottom, right)
          } else {
            seg(left, bottom)
            seg(top, right)
          }
          break
        }
      }
    }
  }
  return out
}

/**
 * Horizontal runs of grid cells whose centre value is at or above `level`, for filling a region with few
 * rectangles. Cell (i, j) spans [x0 + i step, x0 + (i + 1) step) and uses the mean of its four corners.
 */
export function regionRuns(grid: Grid, level: number): Array<{ x: number; y: number; w: number; h: number }> {
  const { x0, y0, step, nx, ny, values } = grid
  const runs: Array<{ x: number; y: number; w: number; h: number }> = []
  for (let j = 0; j < ny - 1; j++) {
    let start = -1
    for (let i = 0; i <= nx - 1; i++) {
      const inside =
        i < nx - 1 &&
        (values[j * nx + i] + values[j * nx + i + 1] + values[(j + 1) * nx + i] + values[(j + 1) * nx + i + 1]) / 4 >=
          level
      if (inside && start < 0) start = i
      if (!inside && start >= 0) {
        runs.push({ x: x0 + start * step, y: y0 + j * step, w: (i - start) * step, h: step })
        start = -1
      }
    }
  }
  return runs
}
