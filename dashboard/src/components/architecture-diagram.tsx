import * as React from "react"

import { cn } from "@/lib/utils"

/**
 * TwinSpotter's architecture as an inline SVG: witnesses in the home, the store-and-forward spool, the Fleet API, and
 * what reads from it. Two drawings of the same parts: a wide one from the lg breakpoint up, a stacked one below it, so
 * the text stays at about 12-15 px on a phone and on a laptop.
 */

type Variant = "plain" | "core" | "external"

type BoxProps = {
  x: number
  y: number
  w: number
  h: number
  title: string
  lines?: string[]
  variant?: Variant
}

const TITLE = 15
const LINE = 12.5
const LEAD = 17

function Box({ x, y, w, h, title, lines = [], variant = "plain" }: BoxProps) {
  const dark = variant === "core"
  return (
    <g>
      <rect
        x={x}
        y={y}
        width={w}
        height={h}
        rx={16}
        className={cn(
          dark ? "fill-foreground" : "fill-card",
          variant === "external" ? "stroke-foreground/45" : dark ? "stroke-none" : "stroke-foreground/12"
        )}
        strokeWidth={1.5}
        strokeDasharray={variant === "external" ? "5 4" : undefined}
      />
      <text
        x={x + 14}
        y={y + 26}
        fontSize={TITLE}
        fontWeight={700}
        className={cn("font-display", dark ? "fill-background" : "fill-foreground")}
      >
        {title}
      </text>
      {lines.map((line, i) => (
        <text
          key={line}
          x={x + 14}
          y={y + 26 + LEAD * (i + 1) + 2}
          fontSize={LINE}
          className={dark ? "fill-background/75" : "fill-muted-foreground"}
        >
          {line}
        </text>
      ))}
    </g>
  )
}

function Group({ x, y, w, h, label }: { x: number; y: number; w: number; h: number; label: string }) {
  return (
    <g>
      <rect
        x={x}
        y={y}
        width={w}
        height={h}
        rx={22}
        className="fill-foreground/[0.03] stroke-foreground/25"
        strokeWidth={1.5}
        strokeDasharray="6 5"
      />
      <text x={x + 16} y={y + 24} fontSize={11.5} fontWeight={600} letterSpacing="0.08em" className="fill-muted-foreground">
        {label}
      </text>
    </g>
  )
}

function Flow({ d, marker, dashed }: { d: string; marker: string; dashed?: boolean }) {
  return (
    <path
      d={d}
      fill="none"
      strokeWidth={1.75}
      strokeDasharray={dashed ? "5 4" : undefined}
      markerEnd={`url(#${marker})`}
      className="stroke-foreground/55"
    />
  )
}

function Label({ x, y, children, anchor = "middle" }: { x: number; y: number; children: string; anchor?: "start" | "middle" | "end" }) {
  return (
    <text x={x} y={y} fontSize={11.5} textAnchor={anchor} className="fill-muted-foreground">
      {children}
    </text>
  )
}

function Arrowhead({ id }: { id: string }) {
  return (
    <marker id={id} viewBox="0 0 10 10" refX={9} refY={5} markerWidth={7} markerHeight={7} orient="auto-start-reverse">
      <path d="M0 0 L10 5 L0 10 z" className="fill-foreground/60" />
    </marker>
  )
}

const DESCRIPTION =
  "In each home, the gateway and its mesh nodes run the edge engine. They only listen and never transmit. Their events go to a store-and-forward spool on the gateway, which sends them to the Fleet cloud API (FastAPI and SQLite) when the link is up. The API feeds the operator dashboard, an MCP server with 11 read-only tools, and webhooks and exports in OCSF, CEF and syslog. An operator controller can supply TR-181 snapshots to the edge, and receives a TR-369 USP migration plan from the API as a dry run that is never sent."

function Wide({ id }: { id: string }) {
  const marker = `${id}-arrow`
  const outputs = [
    { y: 40, title: "Operator dashboard", lines: ["Fleet, homes, campaigns,", "health, privacy"] },
    { y: 150, title: "MCP server", lines: ["11 read-only tools", "for assistants and scripts"] },
    { y: 260, title: "Webhooks and exports", lines: ["Signed webhooks", "OCSF, CEF, syslog"] },
  ]
  return (
    <svg
      viewBox="0 0 1040 500"
      role="img"
      aria-labelledby={`${id}-wide-title ${id}-wide-desc`}
      className="hidden h-auto w-full lg:block"
    >
      <title id={`${id}-wide-title`}>TwinSpotter architecture</title>
      <desc id={`${id}-wide-desc`}>{DESCRIPTION}</desc>
      <defs>
        <Arrowhead id={marker} />
      </defs>

      <Group x={12} y={20} w={292} h={468} label="IN THE HOME" />
      <Box x={32} y={56} w={252} h={98} title="Home gateway" lines={["Witness: edge engine", "Ready: WPA3 readiness"]} />
      <Box x={32} y={170} w={252} h={80} title="Mesh nodes" lines={["Witness: edge engine"]} />
      <text x={34} y={290} fontSize={LINE} className="fill-muted-foreground">
        <tspan x={34}>Every witness listens passively to</tspan>
        <tspan x={34} dy={LEAD}>802.11 management frames and</tspan>
        <tspan x={34} dy={LEAD} className="fill-foreground" fontWeight={600}>
          never transmits a frame.
        </tspan>
      </text>

      <Box
        x={340}
        y={150}
        w={196}
        h={116}
        title="Spool"
        lines={["Store and forward on", "the gateway: events wait", "while the WAN is down"]}
      />
      <Box
        x={572}
        y={150}
        w={196}
        h={116}
        variant="core"
        title="Fleet cloud API"
        lines={["FastAPI + SQLite", "Joins events across", "homes and buildings"]}
      />
      {outputs.map((o) => (
        <Box key={o.title} x={812} y={o.y} w={216} h={90} title={o.title} lines={o.lines} />
      ))}
      <Box
        x={340}
        y={392}
        w={428}
        h={96}
        variant="external"
        title="Operator controller (ACS)"
        lines={["TR-181 snapshots in: Ready and notices from data it", "already collects. TR-369 USP plan out: dry run, not sent."]}
      />

      {/* home -> spool -> API */}
      <Flow d="M284 105 H312 V208 H336" marker={marker} />
      <Flow d="M284 210 H336" marker={marker} />
      <Flow d="M536 208 H568" marker={marker} />
      <Label x={552} y={196}>POST</Label>
      {/* API -> outputs */}
      {outputs.map((o) => (
        <Flow key={o.title} d={`M768 208 H790 V${o.y + 45} H808`} marker={marker} />
      ))}
      {/* API -> controller (dry run), controller -> home (TR-181) */}
      <Flow d="M670 266 V388" marker={marker} dashed />
      <Label x={680} y={332} anchor="start">USP plan, dry run</Label>
      <Flow d="M340 440 H308" marker={marker} dashed />
    </svg>
  )
}

function Stacked({ id }: { id: string }) {
  const marker = `${id}-arrow-s`
  return (
    <svg
      viewBox="0 0 360 700"
      role="img"
      aria-labelledby={`${id}-stacked-title ${id}-stacked-desc`}
      className="mx-auto block h-auto w-full max-w-[440px] lg:hidden"
    >
      <title id={`${id}-stacked-title`}>TwinSpotter architecture</title>
      <desc id={`${id}-stacked-desc`}>{DESCRIPTION}</desc>
      <defs>
        <Arrowhead id={marker} />
      </defs>

      <Group x={4} y={4} w={352} h={168} label="IN THE HOME" />
      <Box x={16} y={38} w={160} h={82} title="Gateway" lines={["Witness + Ready"]} />
      <Box x={184} y={38} w={160} h={82} title="Mesh nodes" lines={["Witness"]} />
      <text x={20} y={146} fontSize={LINE} className="fill-muted-foreground">
        Edge engine. Listens only, never transmits.
      </text>

      <Flow d="M180 172 V198" marker={marker} />
      <Box x={30} y={202} w={300} h={80} title="Spool on the gateway" lines={["Store and forward while the WAN is down"]} />
      <Flow d="M180 282 V308" marker={marker} />
      <Box x={30} y={312} w={300} h={80} variant="core" title="Fleet cloud API" lines={["FastAPI + SQLite"]} />

      <Flow d="M180 392 V410 H94 V428" marker={marker} />
      <Flow d="M180 410 H266 V428" marker={marker} />
      <Box x={8} y={432} w={168} h={98} title="Dashboard" lines={["Fleet, homes,", "campaigns, health"]} />
      <Box x={184} y={432} w={168} h={98} title="MCP server" lines={["11 read-only", "tools"]} />
      <Flow d="M180 410 V545 H94 V556" marker={marker} />
      <Flow d="M180 545 H266 V556" marker={marker} />
      <Box x={8} y={560} w={168} h={98} title="Webhooks, exports" lines={["Signed webhooks", "OCSF, CEF, syslog"]} />
      <Box
        x={184}
        y={560}
        w={168}
        h={98}
        variant="external"
        title="Controller"
        lines={["TR-181 snapshots in", "USP plan: dry run,", "not sent"]}
      />
      <text x={180} y={690} fontSize={11.5} textAnchor="middle" className="fill-muted-foreground">
        Solid: event flow. Dashed: the operator&apos;s own systems.
      </text>
    </svg>
  )
}

export function ArchitectureDiagram({ className }: { className?: string }) {
  const id = React.useId().replace(/:/g, "")
  return (
    <figure className={cn("flex flex-col gap-3", className)}>
      <Wide id={id} />
      <Stacked id={id} />
      <figcaption className="hidden text-center text-[12px] text-muted-foreground lg:block">
        Solid: event flow. Dashed: the operator&apos;s own systems.
      </figcaption>
    </figure>
  )
}
