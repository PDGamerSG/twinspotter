/**
 * Parity between the explorer's TypeScript radio model and the simulator it was ported from.
 * The fixture is written by scripts/make_radio_fixture.py, which calls the simulator's own functions.
 */
import { describe, expect, it } from "vitest"

import fixture from "./fixtures/radio-parity.json"
import {
  CHANNEL_MHZ,
  SENSITIVITY_DBM,
  makePlan,
  meanRxDbm,
  pathLoss,
  pl0Db,
  receiveProbability,
  wallLoss,
  type FloorPlan,
  type Point,
} from "@/lib/radio"

const DB_TOL = 0.01
const P_TOL = 0.001

type Case = (typeof fixture.cases)[number]

function planOf(c: Case): FloorPlan {
  return {
    width: c.plan.width,
    height: c.plan.height,
    roomW: c.plan.room_w,
    roomH: c.plan.room_h,
    wallDb: c.plan.wall_db,
    extWallDb: c.plan.ext_wall_db,
    maxWallDb: c.plan.max_wall_db,
  }
}

const results = fixture.cases.map((c) => {
  const plan = planOf(c)
  const tx = c.tx as unknown as Point
  const rx = c.rx as unknown as Point
  const rxDbm = meanRxDbm(plan, c.exponent, tx, rx, c.freq_mhz, c.power_dbm)
  return {
    c,
    plan,
    dWall: Math.abs(wallLoss(plan, tx, rx) - c.wall_loss_db),
    dPathLoss: Math.abs(pathLoss(plan, c.exponent, tx, rx, c.freq_mhz) - c.path_loss_db),
    dRx: Math.abs(rxDbm - c.rx_dbm),
    dP: Math.abs(receiveProbability(rxDbm, c.background_loss) - c.p_receive),
  }
})

describe("radio model parity with the simulator", () => {
  it("has the cases the generator wrote", () => {
    expect(fixture.cases.filter((c) => c.kind === "random")).toHaveLength(200)
    expect(fixture.sensitivity_dbm).toBe(SENSITIVITY_DBM)
  })

  it("uses the simulator's channel frequencies and 1 m loss", () => {
    for (const c of fixture.cases) {
      expect(CHANNEL_MHZ[c.channel]).toBe(c.freq_mhz)
      expect(Math.abs(pl0Db(c.freq_mhz) - c.pl0_db)).toBeLessThan(1e-9)
    }
  })

  it("builds the same room grid as the simulator", () => {
    for (const { c } of results) {
      const p = makePlan(c.plan.width, c.plan.height, c.plan.wall_db, c.plan.ext_wall_db, c.plan.max_wall_db)
      expect(p.roomW).toBe(c.plan.room_w)
      expect(p.roomH).toBe(c.plan.room_h)
    }
  })

  it(`matches wall loss, path loss and mean received power within ${DB_TOL} dB`, () => {
    for (const r of results) {
      expect(r.dWall, JSON.stringify(r.c)).toBeLessThan(DB_TOL)
      expect(r.dPathLoss, JSON.stringify(r.c)).toBeLessThan(DB_TOL)
      expect(r.dRx, JSON.stringify(r.c)).toBeLessThan(DB_TOL)
    }
  })

  it(`matches reception probability within ${P_TOL}`, () => {
    for (const r of results) expect(r.dP, JSON.stringify(r.c)).toBeLessThan(P_TOL)
  })

  it("reports the largest differences", () => {
    const max = (k: "dWall" | "dPathLoss" | "dRx" | "dP") => Math.max(...results.map((r) => r[k]))
    console.info(
      `radio parity over ${results.length} cases: max |d wall loss| ${max("dWall").toExponential(2)} dB, ` +
        `max |d path loss| ${max("dPathLoss").toExponential(2)} dB, max |d received| ${max("dRx").toExponential(2)} dB, ` +
        `max |d probability| ${max("dP").toExponential(2)}`
    )
    expect(max("dRx")).toBeLessThan(DB_TOL)
  })
})
