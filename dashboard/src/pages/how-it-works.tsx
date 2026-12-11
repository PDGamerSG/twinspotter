import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { ArrowRight02Icon, ArrowUpRight01Icon } from "@hugeicons/core-free-icons"
import { Link } from "react-router"

import { ArchitectureDiagram } from "@/components/architecture-diagram"
import { Brand } from "@/components/brand"
import { Button } from "@/components/ui/button"
import {
  ALARM_TABLE,
  BENIGN_POOLED,
  EVIDENCE,
  NOTICE_TABLE,
  REPORT_URL,
  RESULTS_SOURCE,
  STANDING,
  type ResultTable,
} from "@/lib/how-it-works"
import { usePageTitle } from "@/lib/use-page-title"
import { cn } from "@/lib/utils"

function SimLabel({ children = "Simulation", className }: { children?: React.ReactNode; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex h-7 w-fit items-center rounded-full border border-dashed border-foreground/30 px-3 text-[12px] font-medium",
        className
      )}
    >
      {children}
    </span>
  )
}

function SectionHead({ id, title, lead, label }: { id: string; title: string; lead?: React.ReactNode; label?: boolean }) {
  return (
    <div className="mb-6 flex flex-col gap-2 px-1">
      {label ? <SimLabel /> : null}
      <h2 id={id} className="font-display text-[30px] leading-none sm:text-[40px]">
        {title}
      </h2>
      {lead ? <p className="max-w-2xl text-[15px] leading-relaxed text-muted-foreground sm:text-[16px]">{lead}</p> : null}
    </div>
  )
}

const PARTS = [
  {
    name: "Witnesses",
    body: "The edge engine runs on the home gateway and on each mesh node. It reads 802.11 management frames and checks the home's own access points for evil twins and WPA3 downgrades. Nothing in TwinSpotter transmits a frame.",
  },
  {
    name: "Spool",
    body: "Each event is written to a SQLite spool on the gateway before it is sent, and sent oldest first. While the WAN link is down the gateway keeps detecting and its events wait on disk.",
  },
  {
    name: "Fleet cloud API",
    body: "FastAPI and SQLite. It checks every event against a frozen contract and joins them across homes and buildings: incidents, notices, campaigns, readiness, witness health.",
  },
  {
    name: "What reads from it",
    body: "The operator dashboard; an MCP server with 12 read-only tools; signed webhooks and exports in OCSF, CEF and syslog for a security team; and an operator controller, which can supply TR-181 snapshots and is offered a TR-369 USP migration plan as a dry run that is never sent.",
  },
]

function Parts() {
  return (
    <ol className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      {PARTS.map((p, i) => (
        <li key={p.name} className="flex flex-col gap-2 rounded-3xl bg-card p-5">
          <span className="font-display text-[14px] text-muted-foreground">0{i + 1}</span>
          <span className="text-[16px] font-semibold">{p.name}</span>
          <p className="text-[14px] leading-relaxed text-muted-foreground">{p.body}</p>
        </li>
      ))}
    </ol>
  )
}

function Tiers() {
  return (
    <section aria-labelledby="tiers-title" className="mx-auto max-w-6xl scroll-mt-20 px-4 pt-20 sm:px-6">
      <SectionHead
        id="tiers-title"
        title="Two tiers: notice and alarm"
        lead="A same-name network is not proof of an attack: a new neighbour can use the same name. So the engine asks a question first and raises an alarm only on evidence of harm."
      />
      <div className="grid gap-4 md:grid-cols-2">
        <div className="flex flex-col gap-3 rounded-3xl border-[1.5px] border-dashed border-foreground/25 p-6">
          <span className="flex items-center gap-2 text-[16px] font-semibold">
            <span className="size-2.5 rounded-full border-[1.5px] border-dashed border-foreground/60" aria-hidden />
            Notice: to confirm
          </span>
          <p className="text-[14px] leading-relaxed text-muted-foreground">
            A BSSID that is not the home&apos;s, was not heard while learning, is not a configured known neighbour and
            advertises the home&apos;s network name above a fixed signal level raises one notice, once per BSSID per
            home. It asks the operator or
            the household to confirm it. It is never shown as an alarm, and marking it a known neighbour puts it on the
            home&apos;s allowlist.
          </p>
        </div>
        <div className="flex flex-col gap-3 rounded-3xl bg-card p-6">
          <span className="flex items-center gap-2 text-[16px] font-semibold">
            <span className="size-2.5 rounded-full bg-critical" aria-hidden />
            Alarm: evidence of harm
          </span>
          <p className="text-[14px] leading-relaxed text-muted-foreground">
            On a BSSID of its own, an alarm needs one of these kinds of evidence. A twin that copies one of the
            home&apos;s own BSSIDs never raises a notice; it goes straight to the alarm checks.
          </p>
          <dl className="grid gap-2.5">
            {EVIDENCE.map((e) => (
              <div key={e.id} className="grid gap-0.5 rounded-2xl bg-muted px-3.5 py-2.5">
                <dt className="flex flex-wrap items-baseline gap-x-2 text-[14px] font-semibold">
                  {e.label}
                  <code className="font-mono text-[12px] font-normal text-muted-foreground">{e.id}</code>
                </dt>
                <dd className="text-[13px] leading-snug text-muted-foreground">{e.body}</dd>
              </div>
            ))}
          </dl>
        </div>
      </div>
    </section>
  )
}

function Table({ table }: { table: ResultTable }) {
  return (
    <div className="flex flex-col gap-3 rounded-3xl bg-card p-4 sm:p-6">
      <h3 id={`${table.id}-title`} className="px-1 text-[16px] font-semibold">
        {table.title} <span className="font-normal text-muted-foreground">(simulation)</span>
      </h3>
      <div className="overflow-x-auto">
        <table aria-labelledby={`${table.id}-title`} className="w-full min-w-[620px] border-collapse text-[13px]">
          <thead>
            <tr className="border-b border-foreground/10 text-left">
              {table.header.map((h, i) => (
                <th
                  key={h}
                  scope="col"
                  className={cn("px-2 py-2 font-medium text-muted-foreground", i > 0 && "text-right whitespace-nowrap")}
                >
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {table.rows.map(([scenario, ...cells]) => (
              <tr key={scenario} className="border-b border-foreground/5 last:border-0">
                <th scope="row" className="min-w-56 px-2 py-2.5 text-left font-normal leading-snug">
                  {scenario}
                </th>
                {cells.map((c, i) => (
                  <td key={i} className="px-2 py-2.5 text-right font-mono text-[12.5px] whitespace-nowrap tabular-nums">
                    {c}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="px-1 text-[12.5px] leading-snug text-muted-foreground">{table.note}</p>
    </div>
  )
}

function Results() {
  return (
    <section id="results" aria-labelledby="results-title" className="mx-auto max-w-6xl scroll-mt-20 px-4 pt-20 sm:px-6">
      <SectionHead id="results-title" title="Headline results" lead={RESULTS_SOURCE} label />
      <div className="flex flex-col gap-4">
        <Table table={ALARM_TABLE} />
        <Table table={NOTICE_TABLE} />
        <div className="rounded-3xl bg-card p-5 sm:p-6">
          <span className="text-[15px] font-semibold">
            Benign homes <span className="font-normal text-muted-foreground">(simulation, stress runs)</span>
          </span>
          <p className="mt-2 text-[14px] leading-relaxed text-muted-foreground">{BENIGN_POOLED}</p>
        </div>
      </div>
    </section>
  )
}

function Standing() {
  return (
    <section aria-labelledby="standing-title" className="mx-auto max-w-6xl px-4 pt-20 sm:px-6">
      <SectionHead
        id="standing-title"
        title="What is proven, and what is not"
        lead="All three statements are about the simulation above. No radio hardware has been tested."
        label
      />
      <dl className="grid gap-4 md:grid-cols-3">
        {STANDING.map((s) => (
          <div
            key={s.label}
            className={cn(
              "flex flex-col gap-2 rounded-3xl p-6",
              s.label === "Proven" ? "bg-card" : "border-[1.5px] border-dashed border-foreground/25"
            )}
          >
            <dt className="font-display text-[22px] leading-none">{s.label}</dt>
            <dd className="text-[14px] leading-relaxed text-muted-foreground">
              {s.body.charAt(0).toUpperCase() + s.body.slice(1)}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  )
}

function Next() {
  return (
    <section className="mx-auto max-w-6xl px-4 pt-20 sm:px-6">
      <div className="flex flex-col items-center gap-5 rounded-[32px] bg-card px-6 py-12 text-center">
        <h2 className="font-display max-w-2xl text-[30px] leading-none text-balance sm:text-[40px]">
          Read the report, or see the fleet
        </h2>
        <p className="max-w-xl text-[15px] text-muted-foreground">
          The full benchmark report has every scenario, interval, failure and limit. The fleet view shows a simulated
          week of homes as an operator would see it.
        </p>
        <div className="flex flex-wrap items-center justify-center gap-2.5">
          <Button size="lg" nativeButton={false} render={<Link to="/fleet" />}>
            Open the live fleet
            <HugeiconsIcon icon={ArrowRight02Icon} strokeWidth={2} data-icon="inline-end" />
          </Button>
          <Button
            size="lg"
            variant="secondary"
            nativeButton={false}
            render={<a href={REPORT_URL} target="_blank" rel="noreferrer" />}
          >
            Benchmark report
            <HugeiconsIcon icon={ArrowUpRight01Icon} strokeWidth={2} data-icon="inline-end" />
          </Button>
        </div>
      </div>
    </section>
  )
}

export function HowItWorksPage() {
  usePageTitle("How it works")
  React.useEffect(() => {
    window.scrollTo(0, 0)
  }, [])
  return (
    <div className="min-h-svh">
      <a
        href="#content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50 focus:rounded-full focus:bg-card focus:px-4 focus:py-2"
      >
        Skip to content
      </a>
      <header className="sticky top-0 z-20 bg-background/85 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl items-center gap-4 px-4 py-3 sm:px-6">
          <Brand />
          <nav aria-label="Sections" className="ml-6 hidden items-center gap-1 md:flex">
            {[
              ["#architecture", "Architecture"],
              ["#results", "Results"],
            ].map(([href, label]) => (
              <a
                key={href}
                href={href}
                className="rounded-full px-3 py-1.5 text-[13px] font-medium text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50"
              >
                {label}
              </a>
            ))}
          </nav>
          <div className="ml-auto">
            <Button nativeButton={false} render={<Link to="/fleet" />}>
              Open the live fleet
              <HugeiconsIcon icon={ArrowRight02Icon} strokeWidth={2} data-icon="inline-end" />
            </Button>
          </div>
        </div>
      </header>
      <main id="content">
        <section className="mx-auto flex max-w-4xl flex-col items-center px-5 pt-12 pb-8 text-center sm:pt-16">
          <h1 className="font-display text-[40px] leading-[0.95] tracking-[-0.04em] text-balance sm:text-[64px]">
            How TwinSpotter works
          </h1>
          <p className="mt-5 max-w-2xl text-[16px] leading-relaxed text-muted-foreground sm:text-[18px]">
            Software on the gateway and mesh nodes a home already has. They listen, they never transmit, and the
            operator sees every home in one place.
          </p>
        </section>
        <section
          id="architecture"
          aria-labelledby="architecture-title"
          className="mx-auto max-w-6xl scroll-mt-20 px-4 sm:px-6"
        >
          <h2 id="architecture-title" className="sr-only">
            Architecture
          </h2>
          <div className="rounded-[32px] bg-card/60 p-3 sm:p-6">
            <ArchitectureDiagram />
          </div>
          <Parts />
        </section>
        <Tiers />
        <Results />
        <Standing />
        <Next />
      </main>
      <footer className="mx-auto max-w-6xl px-4 py-10 text-[12px] text-muted-foreground sm:px-6">
        TwinSpotter is a prototype. All homes, events and results shown are simulated.
      </footer>
    </div>
  )
}
