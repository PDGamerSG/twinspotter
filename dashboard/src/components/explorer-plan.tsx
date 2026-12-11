import * as React from "react"

import {
  DEVICE_LABEL,
  EDGE_DBM,
  FLAT,
  OUTSIDE,
  ROOMS,
  VIEW,
  clampPosition,
  type DeviceId,
  type Hearing,
  type Positions,
  type WitnessId,
  type WitnessResult,
} from "@/lib/explorer"
import {
  SHADOW_SIGMA_DB,
  contourSegments,
  regionRuns,
  type Grid,
  type Point,
  type RadioParams,
} from "@/lib/radio"
import {
  ROOM_LABEL,
  WALL,
  coveredLabels,
  placeLabels,
  textBox,
  type Box,
  type LabelDevice,
  type Obstacle,
  type Spot,
} from "@/lib/plan-labels"
import { cn } from "@/lib/utils"

/** Pixels per metre in the SVG's own units. */
const S = 32
const W = (VIEW.x1 - VIEW.x0) * S
const H = (VIEW.y1 - VIEW.y0) * S
const px = (x: number) => (x - VIEW.x0) * S
const py = (y: number) => (y - VIEW.y0) * S

export interface WitnessRegion {
  id: WitnessId
  grid: Grid
}

function segmentsPath(grid: Grid, level: number): string {
  return contourSegments(grid, level)
    .map(
      ([a, b, c, d]) =>
        `M${px(a).toFixed(1)} ${py(b).toFixed(1)}L${px(c).toFixed(1)} ${py(d).toFixed(1)}`
    )
    .join("")
}

function runsPath(grid: Grid, level: number): string {
  return regionRuns(grid, level)
    .map(
      (r) =>
        `M${px(r.x).toFixed(1)} ${py(r.y).toFixed(1)}h${(r.w * S).toFixed(1)}v${(r.h * S).toFixed(1)}h${(-r.w * S).toFixed(1)}z`
    )
    .join("")
}

/**
 * Region shading. Grey: a twin there reaches the gateway at the sensitivity or above. Blue: the gateway misses it
 * and at least one mesh node hears it (the blind spot the nodes cover). Unshaded: no witness hears it.
 */
const Coverage = React.memo(function Coverage({
  regions,
}: {
  regions: WitnessRegion[]
}) {
  const paths = React.useMemo(() => {
    if (!regions.length) return { gw: "", nodes: "" }
    const g = regions[0].grid
    const gwField = g.values
    // per-sample class grids, as level-like fields for regionRuns: 1 = in, -1 = out
    const n = gwField.length
    const gwIn = new Float64Array(n)
    const nodeOnly = new Float64Array(n)
    for (let k = 0; k < n; k++) {
      const gwHears = gwField[k] >= EDGE_DBM
      gwIn[k] = gwHears ? 1 : -1
      let node = false
      for (let r = 1; r < regions.length; r++)
        if (regions[r].grid.values[k] >= EDGE_DBM) node = true
      nodeOnly[k] = !gwHears && node ? 1 : -1
    }
    return {
      gw: runsPath({ ...g, values: gwIn }, 0),
      nodes: runsPath({ ...g, values: nodeOnly }, 0),
    }
  }, [regions])
  return (
    <g pointerEvents="none" shapeRendering="crispEdges">
      <path d={paths.gw} fill="var(--foreground)" fillOpacity={0.045} />
      <path d={paths.nodes} fill="var(--signal)" fillOpacity={0.16} />
    </g>
  )
})

/** Edge of one witness's hearing region, and with variation the same edge shifted by one shadowing sigma. */
const Edge = React.memo(function Edge({
  id,
  grid,
  variation,
}: {
  id: WitnessId
  grid: Grid
  variation: boolean
}) {
  const gw = id === "gateway"
  const colour = gw ? "var(--foreground)" : "var(--signal)"
  const paths = React.useMemo(
    () => ({
      edge: segmentsPath(grid, EDGE_DBM),
      outer: variation ? segmentsPath(grid, EDGE_DBM - SHADOW_SIGMA_DB) : "",
      inner: variation ? segmentsPath(grid, EDGE_DBM + SHADOW_SIGMA_DB) : "",
    }),
    [grid, variation]
  )
  return (
    <g
      data-edge={id}
      fill="none"
      stroke={colour}
      strokeLinecap="round"
      pointerEvents="none"
    >
      {variation ? (
        <>
          <path
            d={paths.outer}
            strokeOpacity={0.4}
            strokeWidth={1.25}
            strokeDasharray="1 4"
          />
          <path
            d={paths.inner}
            strokeOpacity={0.4}
            strokeWidth={1.25}
            strokeDasharray="1 4"
          />
        </>
      ) : null}
      <path
        d={paths.edge}
        strokeOpacity={gw ? 0.5 : 0.9}
        strokeWidth={gw ? 1.75 : 2}
        strokeDasharray={gw ? "6 6" : undefined}
      />
    </g>
  )
})

/** The model's walls: the room grid inside the flat, the outer wall, and the grid continued outside (faint). */
function Walls({ params }: { params: RadioParams }) {
  const { roomW, roomH } = params.plan
  const outsideLines: string[] = []
  for (let k = Math.ceil(VIEW.x0 / roomW); k * roomW <= VIEW.x1; k++) {
    const x = k * roomW
    if (x >= 0 && x <= FLAT.width) {
      outsideLines.push(
        `M${px(x)} ${py(VIEW.y0)}V${py(0)}M${px(x)} ${py(FLAT.height)}V${py(VIEW.y1)}`
      )
    } else outsideLines.push(`M${px(x)} ${py(VIEW.y0)}V${py(VIEW.y1)}`)
  }
  for (let k = Math.ceil(VIEW.y0 / roomH); k * roomH <= VIEW.y1; k++) {
    const y = k * roomH
    if (y >= 0 && y <= FLAT.height) {
      outsideLines.push(
        `M${px(VIEW.x0)} ${py(y)}H${px(0)}M${px(FLAT.width)} ${py(y)}H${px(VIEW.x1)}`
      )
    } else outsideLines.push(`M${px(VIEW.x0)} ${py(y)}H${px(VIEW.x1)}`)
  }
  const inner: string[] = []
  for (let k = 1; k * roomW < FLAT.width - 1e-9; k++)
    inner.push(`M${px(k * roomW)} ${py(0)}V${py(FLAT.height)}`)
  for (let k = 1; k * roomH < FLAT.height - 1e-9; k++)
    inner.push(`M${px(0)} ${py(k * roomH)}H${px(FLAT.width)}`)
  return (
    <g fill="none" strokeLinecap="round" pointerEvents="none">
      <path
        d={outsideLines.join("")}
        stroke="var(--foreground)"
        strokeOpacity={0.14}
        strokeWidth={1.5}
        strokeDasharray="6 6"
      />
      <path d={inner.join("")} stroke="var(--foreground)" strokeWidth={3} />
      <rect
        x={px(0)}
        y={py(0)}
        width={FLAT.width * S}
        height={FLAT.height * S}
        stroke="var(--foreground)"
        strokeWidth={5.5}
      />
    </g>
  )
}

/** Where the room and outside labels sit, so device labels can avoid them and cover them knowingly. */
function roomLabels(params: RadioParams, narrow: boolean) {
  const { roomW, roomH } = params.plan
  const rooms = ROOMS.flatMap((row, j) =>
    row.map((name, i) => ({
      key: `${i}-${j}`,
      text: name,
      x: px(i * roomW) + 10,
      y: py(j * roomH) + 22,
      anchor: "start" as const,
      size: 14,
      room: true,
    }))
  )
  const outside = OUTSIDE.map((o) => ({
    key: `${o.label}-${o.x}-${o.y}`,
    text: o.label,
    x: px(o.x),
    y: py(o.y),
    anchor: "middle" as const,
    size: narrow ? 19 : 15,
    room: false,
  }))
  // room names are hidden on narrow screens
  return [...(narrow ? [] : rooms), ...outside].map((l) => ({
    ...l,
    box: textBox(l.x, l.y, l.anchor, l.text, l.size),
  }))
}

function Labels({
  labels,
  faded,
}: {
  labels: ReturnType<typeof roomLabels>
  faded: Set<number>
}) {
  return (
    <g
      pointerEvents="none"
      className="fill-muted-foreground"
      fontSize={14}
      fontWeight={500}
    >
      {labels.map((l, i) => (
        <text
          key={l.key}
          x={l.x}
          y={l.y}
          textAnchor={l.anchor}
          fontSize={l.room ? undefined : 15}
          className={cn(
            "transition-opacity duration-200",
            l.room ? "max-sm:hidden" : "max-sm:[font-size:19px]"
          )}
          opacity={faded.has(i) ? 0.2 : 1}
        >
          {l.text}
        </text>
      ))}
    </g>
  )
}

/** The walls as thin boxes; a device label crossing one is hard to read. */
function wallObstacles(params: RadioParams): Obstacle[] {
  const { roomW, roomH } = params.plan
  const out: Obstacle[] = []
  const v = (x: number, h: number) =>
    out.push({
      box: {
        x0: px(x) - h,
        y0: py(0) - h,
        x1: px(x) + h,
        y1: py(FLAT.height) + h,
      },
      weight: WALL,
    })
  const hz = (y: number, h: number) =>
    out.push({
      box: {
        x0: px(0) - h,
        y0: py(y) - h,
        x1: px(FLAT.width) + h,
        y1: py(y) + h,
      },
      weight: WALL,
    })
  for (let k = 1; k * roomW < FLAT.width - 1e-9; k++) v(k * roomW, 2)
  for (let k = 1; k * roomH < FLAT.height - 1e-9; k++) hz(k * roomH, 2)
  v(0, 3)
  v(FLAT.width, 3)
  hz(0, 3)
  hz(FLAT.height, 3)
  return out
}

/** True below Tailwind's `sm` breakpoint, where device glyphs and labels are drawn half as large again. */
function useNarrow(): boolean {
  const query = "(width < 40rem)"
  return React.useSyncExternalStore(
    (cb) => {
      const m = window.matchMedia(query)
      m.addEventListener("change", cb)
      return () => m.removeEventListener("change", cb)
    },
    () => window.matchMedia(query).matches,
    () => false
  )
}

const STATE_STROKE: Record<
  Hearing,
  { stroke: string; opacity: number; dash?: string; width: number }
> = {
  hears: { stroke: "var(--signal)", opacity: 0.9, width: 2 },
  some: { stroke: "var(--foreground)", opacity: 0.4, dash: "4 5", width: 1.5 },
  none: { stroke: "var(--foreground)", opacity: 0.14, dash: "1 6", width: 1.5 },
}

function DeviceGlyph({ id, state }: { id: DeviceId; state?: Hearing }) {
  switch (id) {
    case "gateway":
      return (
        <>
          <rect
            x={-20}
            y={-13}
            width={40}
            height={26}
            rx={9}
            className="fill-foreground"
          />
          <circle cx={-8} cy={0} r={2.5} className="fill-background" />
          <circle cx={0} cy={0} r={2.5} className="fill-background/60" />
        </>
      )
    case "node1":
    case "node2":
      return (
        <>
          <circle
            r={15}
            fill="var(--card)"
            stroke="var(--foreground)"
            strokeWidth={3}
          />
          <circle
            r={5}
            fill={
              state === "hears" ? "var(--signal)" : "var(--muted-foreground)"
            }
          />
        </>
      )
    case "victim":
      return (
        <>
          <rect
            x={-10}
            y={-15}
            width={20}
            height={30}
            rx={5}
            fill="var(--card)"
            stroke="var(--foreground)"
            strokeWidth={2.5}
          />
          <line
            x1={-3}
            y1={10}
            x2={3}
            y2={10}
            stroke="var(--foreground)"
            strokeWidth={2}
            strokeLinecap="round"
          />
        </>
      )
    case "twin":
      return (
        <>
          <rect
            x={-19}
            y={-13}
            width={38}
            height={26}
            rx={9}
            fill="var(--foreground)"
          />
          <text
            y={4.5}
            textAnchor="middle"
            fontSize={13}
            fontWeight={800}
            fill="var(--background)"
          >
            ?
          </text>
        </>
      )
  }
}

const LABEL_DY: Record<DeviceId, number> = {
  gateway: 33,
  node1: 35,
  node2: 35,
  victim: 34,
  twin: 33,
}

const LABEL_SIZE = 16
const NARROW_SCALE = 1.5

/** Each glyph's extent around its centre (see DeviceGlyph). */
const GLYPH: Record<DeviceId, Box> = {
  gateway: { x0: -20, y0: -13, x1: 20, y1: 13 },
  node1: { x0: -15, y0: -15, x1: 15, y1: 15 },
  node2: { x0: -15, y0: -15, x1: 15, y1: 15 },
  victim: { x0: -10, y0: -15, x1: 10, y1: 15 },
  twin: { x0: -19, y0: -13, x1: 19, y1: 13 },
}

/** The hearing chip above a witness (see HearingChip). */
const CHIP: Box = { x0: -27, y0: -48, x1: 27, y1: -24 }

/** Label spots in order of preference: below, right, left, above (above the chip for a witness). */
function spots(id: DeviceId, witness: boolean): Spot[] {
  const g = GLYPH[id]
  return [
    { x: 0, y: LABEL_DY[id], anchor: "middle" },
    { x: g.x1 + 7, y: 5.5, anchor: "start" },
    { x: g.x0 - 7, y: 5.5, anchor: "end" },
    { x: 0, y: witness ? CHIP.y0 - 6 : g.y0 - 8, anchor: "middle" },
  ]
}

export function ExplorerPlan({
  params,
  positions,
  results,
  regions,
  variation,
  selected,
  onSelect,
  onMove,
  className,
}: {
  params: RadioParams
  positions: Positions
  results: WitnessResult[]
  regions: WitnessRegion[]
  variation: boolean
  selected: DeviceId
  onSelect: (id: DeviceId) => void
  onMove: (id: DeviceId, p: Point) => void
  className?: string
}) {
  const svgRef = React.useRef<SVGSVGElement>(null)
  const drag = React.useRef<{ id: DeviceId; dx: number; dy: number } | null>(
    null
  )
  const [dragging, setDragging] = React.useState<DeviceId | null>(null)

  const toMetres = React.useCallback(
    (clientX: number, clientY: number): Point => {
      const svg = svgRef.current
      const m = svg?.getScreenCTM()
      if (!svg || !m) return [0, 0]
      const pt = new DOMPoint(clientX, clientY).matrixTransform(m.inverse())
      return [pt.x / S + VIEW.x0, pt.y / S + VIEW.y0]
    },
    []
  )

  const devices: DeviceId[] = ["victim", ...results.map((r) => r.id), "twin"]
  const byId = new Map(results.map((r) => [r.id, r]))

  const narrow = useNarrow()
  const k = narrow ? NARROW_SCALE : 1
  const rooms = React.useMemo(
    () => roomLabels(params, narrow),
    [params, narrow]
  )
  const walls = React.useMemo(() => wallObstacles(params), [params])
  // Witnesses claim their label spots first, then the victim, then the twin.
  const { labels, faded } = React.useMemo(() => {
    const order: DeviceId[] = [...results.map((r) => r.id), "victim", "twin"]
    const items: LabelDevice[] = order.map((id) => {
      const witness = id !== "victim" && id !== "twin"
      return {
        id,
        cx: px(positions[id][0]),
        cy: py(positions[id][1]),
        text: DEVICE_LABEL[id],
        glyph: GLYPH[id],
        chip: witness ? CHIP : undefined,
        spots: spots(id, witness),
      }
    })
    const placed = placeLabels(items, {
      scale: k,
      fontSize: LABEL_SIZE,
      bounds: { x0: 0, y0: 0, x1: W, y1: H },
      obstacles: [
        ...walls,
        ...rooms.map((r) => ({ box: r.box, weight: ROOM_LABEL })),
      ],
    })
    return {
      labels: placed,
      faded: coveredLabels(
        rooms.map((r) => r.box),
        items,
        placed,
        k
      ),
    }
  }, [positions, results, k, rooms, walls])

  const onKey = (id: DeviceId) => (e: React.KeyboardEvent) => {
    const step = e.shiftKey ? 1 : 0.25
    const d: Record<string, [number, number]> = {
      ArrowLeft: [-step, 0],
      ArrowRight: [step, 0],
      ArrowUp: [0, -step],
      ArrowDown: [0, step],
    }
    const v = d[e.key]
    if (!v) return
    e.preventDefault()
    const p = positions[id]
    onMove(id, clampPosition(id, [p[0] + v[0], p[1] + v[1]]))
  }

  return (
    <svg
      ref={svgRef}
      viewBox={`0 0 ${W} ${H}`}
      role="group"
      aria-label="Floor plan of the simulated flat. Each device is a button: focus it, then use the arrow keys to move it."
      className={cn("h-auto w-full select-none", className)}
    >
      <defs>
        <pattern
          id="xp-outside"
          width="10"
          height="10"
          patternUnits="userSpaceOnUse"
          patternTransform="rotate(45)"
        >
          <line
            x1="0"
            y1="0"
            x2="0"
            y2="10"
            stroke="oklch(0 0 0 / 5%)"
            strokeWidth="4"
          />
        </pattern>
        <clipPath id="xp-clip">
          <rect width={W} height={H} rx={20} />
        </clipPath>
      </defs>
      <g clipPath="url(#xp-clip)">
        {/* background: tapping or clicking it moves the selected device there */}
        <rect
          width={W}
          height={H}
          fill="url(#xp-outside)"
          onClick={(e) =>
            onMove(
              selected,
              clampPosition(selected, toMetres(e.clientX, e.clientY))
            )
          }
        />
        <rect
          x={px(0)}
          y={py(0)}
          width={FLAT.width * S}
          height={FLAT.height * S}
          fill="var(--card)"
          pointerEvents="none"
        />

        <Coverage regions={regions} />
        {regions.map((r) => (
          <Edge key={r.id} id={r.id} grid={r.grid} variation={variation} />
        ))}

        <Walls params={params} />
        <Labels labels={rooms} faded={faded} />

        {/* the twin's link to each witness, drawn by whether the witness hears it */}
        <g pointerEvents="none">
          {results.map((r) => {
            const st = STATE_STROKE[r.state]
            return (
              <line
                key={r.id}
                x1={px(positions.twin[0])}
                y1={py(positions.twin[1])}
                x2={px(positions[r.id][0])}
                y2={py(positions[r.id][1])}
                stroke={st.stroke}
                strokeOpacity={st.opacity}
                strokeWidth={st.width}
                strokeDasharray={st.dash}
                strokeLinecap="round"
              />
            )
          })}
        </g>

        {devices.map((id) => {
          const [x, y] = positions[id]
          const r =
            id === "gateway" || id === "node1" || id === "node2"
              ? byId.get(id)
              : undefined
          const isSel = selected === id
          return (
            <g
              key={id}
              transform={`translate(${px(x)} ${py(y)})`}
              tabIndex={0}
              role="button"
              aria-label={`${DEVICE_LABEL[id]}, ${x.toFixed(2)} m across and ${y.toFixed(2)} m down from the flat's top-left corner${r ? `, hears the twin at ${r.rxDbm.toFixed(1)} dBm` : ""}. Arrow keys move it by 25 cm, Shift and arrow by 1 m.`}
              aria-pressed={isSel}
              className="cursor-grab outline-none active:cursor-grabbing"
              style={{ touchAction: "none" }}
              onFocus={() => onSelect(id)}
              onKeyDown={onKey(id)}
              onPointerDown={(e) => {
                e.preventDefault()
                ;(e.currentTarget as SVGGElement).focus({ preventScroll: true })
                e.currentTarget.setPointerCapture(e.pointerId)
                const [mx, my] = toMetres(e.clientX, e.clientY)
                drag.current = { id, dx: x - mx, dy: y - my }
                setDragging(id)
                onSelect(id)
              }}
              onPointerMove={(e) => {
                const d = drag.current
                if (!d || d.id !== id) return
                const [mx, my] = toMetres(e.clientX, e.clientY)
                onMove(id, clampPosition(id, [mx + d.dx, my + d.dy]))
              }}
              onPointerUp={(e) => {
                drag.current = null
                setDragging(null)
                if (e.currentTarget.hasPointerCapture(e.pointerId))
                  e.currentTarget.releasePointerCapture(e.pointerId)
              }}
              onPointerCancel={() => {
                drag.current = null
                setDragging(null)
              }}
            >
              {/* drawn half as large again on narrow screens, so glyphs, labels and touch targets stay usable */}
              <g className="max-sm:scale-150">
                {/* touch target, larger than the glyph */}
                <circle r={34} fill="transparent" />
                {isSel ? (
                  <circle
                    r={27}
                    fill="var(--signal)"
                    fillOpacity={dragging === id ? 0.16 : 0.1}
                    stroke="var(--signal)"
                    strokeWidth={2}
                  />
                ) : null}
                <DeviceGlyph id={id} state={r?.state} />
                <text
                  x={labels.get(id)?.spot.x ?? 0}
                  y={labels.get(id)?.spot.y ?? LABEL_DY[id]}
                  textAnchor={labels.get(id)?.spot.anchor ?? "middle"}
                  fontSize={LABEL_SIZE}
                  fontWeight={650}
                  className="fill-foreground"
                  paintOrder="stroke"
                  stroke="var(--card)"
                  strokeWidth={4}
                  strokeLinejoin="round"
                >
                  {DEVICE_LABEL[id]}
                </text>
                {r ? <HearingChip result={r} /> : null}
              </g>
            </g>
          )
        })}
      </g>
    </svg>
  )
}

function HearingChip({ result }: { result: WitnessResult }) {
  const pct =
    result.p < 0.0005
      ? "0%"
      : result.p < 0.01
        ? "<1%"
        : `${Math.round(result.p * 100)}%`
  const w = 54
  const y = -48
  if (result.state === "hears") {
    return (
      <g pointerEvents="none">
        <rect
          x={-w / 2}
          y={y}
          width={w}
          height={24}
          rx={12}
          fill="var(--signal)"
        />
        <text
          y={y + 17}
          textAnchor="middle"
          fontSize={14}
          fontWeight={650}
          fill="var(--card)"
          className="font-mono"
        >
          {pct}
        </text>
      </g>
    )
  }
  return (
    <g pointerEvents="none">
      <rect
        x={-w / 2}
        y={y}
        width={w}
        height={24}
        rx={12}
        fill="var(--card)"
        stroke="var(--foreground)"
        strokeOpacity={result.state === "some" ? 0.45 : 0.18}
        strokeDasharray={result.state === "some" ? "3 3" : undefined}
      />
      <text
        y={y + 17}
        textAnchor="middle"
        fontSize={14}
        fontWeight={600}
        className="fill-muted-foreground font-mono"
      >
        {pct}
      </text>
    </g>
  )
}
