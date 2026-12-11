import * as React from "react"
import { motion, useReducedMotion } from "motion/react"

import { cn } from "@/lib/utils"

/** Steps of the story, in order. The floor plan and the caption list both follow `step`. */
export const FLOOR_STEPS = [
  { title: "A twin switches on outside the wall", body: "Same network name as the home, on the street side of the flat." },
  { title: "The gateway does not hear it", body: "The gateway sits in the living room. Walls weaken the twin's signal before it gets there." },
  { title: "A mesh node does", body: "The node in the far bedroom is close to the street. It hears the twin clearly." },
  { title: "The node raises the alarm", body: "Its evidence goes to the gateway and on to the operator's fleet view." },
] as const

// Time each step stays on screen, in ms. Step 0 is the empty plan; the last one holds the alarm.
const DURATIONS = [700, 1300, 1500, 1500, 3400]
const LAST = DURATIONS.length - 1

/** Advances through the steps in a loop; with reduced motion it stays on the final state. */
export function useFloorPlanStep(): number {
  const reduce = useReducedMotion()
  const [step, setStep] = React.useState(0)
  React.useEffect(() => {
    if (reduce) return
    const id = window.setTimeout(() => setStep((s) => (s + 1) % DURATIONS.length), DURATIONS[step])
    return () => window.clearTimeout(id)
  }, [step, reduce])
  return reduce ? LAST : step
}

const GW = { x: 150, y: 300 }
const NODE = { x: 420, y: 112 }
const TWIN = { x: 596, y: 84 }
const GW_R = 238
const NODE_R = 205

const ease = [0.22, 1, 0.36, 1] as const

/**
 * Illustration, not to scale: an evil twin outside the wall, the gateway's range that misses it and
 * the mesh node's range that catches it. The landing page's one animated moment.
 */
export function FloorPlan({ step, className }: { step: number; className?: string }) {
  const twin = step >= 1
  const gwRing = step >= 2
  const nodeRing = step >= 3
  const alarm = step >= 4
  return (
    <svg
      viewBox="0 0 680 420"
      role="img"
      aria-labelledby="fp-title fp-desc"
      className={cn("h-auto w-full select-none", className)}
    >
      <title id="fp-title">How a mesh node catches an evil twin the gateway misses</title>
      <desc id="fp-desc">
        Floor plan of a flat. A twin access point with the home's network name stands outside the right-hand wall.
        The gateway's range in the living room does not reach it; the range of a mesh node in the bedroom does, and
        the node raises an alarm. Illustration, not to scale.
      </desc>
      <defs>
        <clipPath id="fp-clip">
          <rect width="680" height="420" rx="20" />
        </clipPath>
        <pattern id="fp-street" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="10" stroke="oklch(0 0 0 / 5%)" strokeWidth="4" />
        </pattern>
      </defs>
      <g clipPath="url(#fp-clip)">
        {/* street outside the right-hand wall */}
        <rect x="520" y="0" width="160" height="420" fill="url(#fp-street)" />
        <text x="600" y="396" textAnchor="middle" className="fill-muted-foreground" fontSize="12" fontWeight="500">
          Street
        </text>

        {/* ranges sit under the walls */}
        <motion.circle
          cx={GW.x}
          cy={GW.y}
          fill="oklch(0 0 0 / 3%)"
          stroke="oklch(0 0 0 / 30%)"
          strokeWidth="1.5"
          strokeDasharray="5 6"
          initial={false}
          animate={{ r: gwRing ? GW_R : 0, opacity: gwRing ? 1 : 0 }}
          transition={{ duration: gwRing ? 1.1 : 0.4, ease }}
        />
        <motion.circle
          cx={NODE.x}
          cy={NODE.y}
          fill="var(--signal)"
          fillOpacity="0.09"
          stroke="var(--signal)"
          strokeWidth="1.75"
          initial={false}
          animate={{ r: nodeRing ? NODE_R : 0, opacity: nodeRing ? 1 : 0 }}
          transition={{ duration: nodeRing ? 1.1 : 0.4, ease }}
        />

        {/* flat outline and inner walls, with door gaps */}
        <g fill="none" stroke="var(--foreground)" strokeLinecap="round" strokeLinejoin="round">
          <rect x="40" y="36" width="480" height="348" rx="18" strokeWidth="5" />
          <path d="M290 36 V150 M290 196 V250 H360 M410 250 H520" strokeWidth="3.5" />
          <path d="M40 250 H120 M170 250 H200" strokeWidth="3.5" />
        </g>
        <g className="fill-muted-foreground" fontSize="12" fontWeight="500">
          <text x="62" y="66">Kitchen</text>
          <text x="312" y="66">Bedroom</text>
          <text x="62" y="282">Living room</text>
          <text x="382" y="282">Study</text>
        </g>

        {/* gateway */}
        <g transform={`translate(${GW.x} ${GW.y})`}>
          <rect x="-22" y="-14" width="44" height="28" rx="9" className="fill-foreground" />
          <circle cx="-9" cy="0" r="2.5" className="fill-background" />
          <circle cx="0" cy="0" r="2.5" className="fill-background/60" />
          <text y="34" textAnchor="middle" fontSize="13" fontWeight="650" className="fill-foreground">
            Gateway
          </text>
        </g>
        <motion.text
          x={GW.x}
          y={GW.y + 52}
          textAnchor="middle"
          fontSize="12"
          className="fill-muted-foreground"
          initial={false}
          animate={{ opacity: gwRing ? 1 : 0 }}
          transition={{ duration: 0.4, delay: gwRing ? 0.7 : 0 }}
        >
          does not hear it
        </motion.text>

        {/* mesh node */}
        <g transform={`translate(${NODE.x} ${NODE.y})`}>
          <circle r="16" fill="var(--card)" stroke="var(--foreground)" strokeWidth="3" />
          <circle r="5" fill="var(--signal)" />
          <text y="36" textAnchor="middle" fontSize="13" fontWeight="650" className="fill-foreground">
            Mesh node
          </text>
        </g>

        {/* evidence path from the node to the twin */}
        <motion.line
          x1={NODE.x + 18}
          y1={NODE.y - 4}
          x2={TWIN.x - 22}
          y2={TWIN.y + 4}
          stroke="var(--critical)"
          strokeWidth="2"
          strokeDasharray="4 5"
          initial={false}
          animate={{ pathLength: alarm ? 1 : 0, opacity: alarm ? 1 : 0 }}
          transition={{ duration: 0.5, ease }}
        />

        {/* the twin */}
        <motion.g
          initial={false}
          animate={{ opacity: twin ? 1 : 0, scale: twin ? 1 : 0.6 }}
          transition={{ duration: 0.45, ease }}
          style={{ originX: `${TWIN.x}px`, originY: `${TWIN.y}px` }}
        >
          <motion.circle
            cx={TWIN.x}
            cy={TWIN.y}
            fill="var(--critical)"
            initial={false}
            animate={{ r: alarm ? 34 : 20, opacity: alarm ? 0.14 : 0 }}
            transition={{ duration: 0.6, ease }}
          />
          <motion.rect
            x={TWIN.x - 20}
            y={TWIN.y - 13}
            width="40"
            height="26"
            rx="9"
            initial={false}
            animate={{ fill: alarm ? "var(--critical)" : "var(--foreground)" }}
            transition={{ duration: 0.4 }}
          />
          <text x={TWIN.x} y={TWIN.y + 4.5} textAnchor="middle" fontSize="13" fontWeight="800" fill="var(--background)">
            ?
          </text>
          <text x={TWIN.x} y={TWIN.y + 34} textAnchor="middle" fontSize="13" fontWeight="650" className="fill-foreground">
            Twin
          </text>
          <text x={TWIN.x} y={TWIN.y + 50} textAnchor="middle" fontSize="11.5" className="fill-muted-foreground">
            “HomeNet-5G”
          </text>
        </motion.g>

        {/* alarm chip */}
        <motion.g
          initial={false}
          animate={{ opacity: alarm ? 1 : 0, y: alarm ? 0 : 6 }}
          transition={{ duration: 0.4, ease, delay: alarm ? 0.25 : 0 }}
        >
          <rect x={TWIN.x - 52} y={TWIN.y + 66} width="104" height="28" rx="14" fill="var(--critical)" />
          <text
            x={TWIN.x}
            y={TWIN.y + 84.5}
            textAnchor="middle"
            fontSize="12.5"
            fontWeight="650"
            fill="var(--background)"
          >
            Alarm raised
          </text>
        </motion.g>
      </g>
    </svg>
  )
}
