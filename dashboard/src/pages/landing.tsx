import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { ArrowRight02Icon, ArrowUpRight01Icon } from "@hugeicons/core-free-icons"
import { Link } from "react-router"

import { Brand } from "@/components/brand"
import { FLOOR_STEPS, FloorPlan, useFloorPlanStep } from "@/components/floor-plan"
import { Button } from "@/components/ui/button"
import { usePageTitle } from "@/lib/use-page-title"
import { cn } from "@/lib/utils"

const REPORT_URL = "/benchmark-summary.txt"

function SimLabel({ className }: { className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex h-7 items-center rounded-full border border-dashed border-foreground/30 px-3 text-[12px] font-medium",
        className
      )}
    >
      Simulation
    </span>
  )
}

function LiveFleetButton({ size = "lg", className }: { size?: "lg" | "default"; className?: string }) {
  return (
    <Button size={size} nativeButton={false} render={<Link to="/fleet" />} className={className}>
      Open the live fleet
      <HugeiconsIcon icon={ArrowRight02Icon} strokeWidth={2} data-icon="inline-end" />
    </Button>
  )
}

function Hero() {
  return (
    <section className="mx-auto flex max-w-4xl flex-col items-center px-5 pt-14 pb-10 text-center sm:pt-20">
      <span className="mb-6 inline-flex h-8 items-center rounded-full bg-card px-4 text-[13px] font-medium text-muted-foreground">
        Radio-layer security for home Wi-Fi gateways
      </span>
      <h1 className="font-display text-[44px] leading-[0.95] tracking-[-0.045em] text-balance sm:text-[72px] lg:text-[84px]">
        The twin your router can’t hear, a mesh node can.
      </h1>
      <p className="mt-6 max-w-2xl text-[16px] leading-relaxed text-muted-foreground sm:text-[18px]">
        TwinSpotter turns the gateway and mesh nodes already in a home into witnesses. Together they spot evil-twin
        access points and WPA3 downgrades, and the operator sees every home in one fleet view.
      </p>
      <div className="mt-8 flex flex-wrap items-center justify-center gap-2.5">
        <LiveFleetButton />
        <Button size="lg" variant="secondary" nativeButton={false} render={<a href="#method" />}>
          How it was measured
        </Button>
      </div>
      <p className="mt-5 text-[13px] text-muted-foreground">
        Every result here comes from simulation. No radio hardware has been tested yet.{" "}
        <Link to="/how-it-works" className="font-medium text-foreground underline underline-offset-2">
          See the architecture and results on one page
        </Link>
        .
      </p>
    </section>
  )
}

function Story() {
  const step = useFloorPlanStep()
  return (
    <section aria-labelledby="story-title" className="mx-auto max-w-6xl px-4 sm:px-6">
      <div className="grid gap-4 rounded-[32px] bg-card p-4 sm:p-6 lg:grid-cols-[1.6fr_1fr] lg:gap-8 lg:p-8">
        <div className="overflow-hidden rounded-3xl bg-background/60 p-2 sm:p-4">
          <FloorPlan step={step} />
        </div>
        <div className="flex flex-col justify-center gap-1 py-2">
          <h2 id="story-title" className="font-display mb-3 text-[28px] leading-none sm:text-[32px]">
            More than one place to listen
          </h2>
          <ol className="flex flex-col gap-1">
            {FLOOR_STEPS.map((s, i) => {
              const on = step >= i + 1
              return (
                <li
                  key={s.title}
                  className={cn(
                    "grid grid-cols-[1.75rem_1fr] gap-x-3 rounded-2xl p-3 transition-colors duration-300",
                    step === i + 1 || (step === FLOOR_STEPS.length && i === FLOOR_STEPS.length - 1)
                      ? "bg-muted"
                      : ""
                  )}
                >
                  <span
                    className={cn(
                      "flex size-7 items-center justify-center rounded-full font-display text-[14px] transition-colors duration-300",
                      on ? "bg-foreground text-background" : "bg-secondary text-muted-foreground"
                    )}
                  >
                    {i + 1}
                  </span>
                  <span className="flex flex-col gap-0.5">
                    <span className={cn("text-[15px] font-semibold", !on && "text-muted-foreground")}>{s.title}</span>
                    <span className="text-[13px] leading-snug text-muted-foreground">{s.body}</span>
                  </span>
                </li>
              )
            })}
          </ol>
          <p className="mt-3 px-3 text-[12px] text-muted-foreground">Illustration, not to scale. <Link to="/explorer" className="font-medium text-foreground underline underline-offset-2">Place a twin yourself in the blind-spot explorer</Link>.</p>
        </div>
      </div>
    </section>
  )
}

const STEPS = [
  {
    name: "Witness",
    where: "On the gateway and each mesh node",
    body: "Each access point learns the home's own radios: their hardware addresses, clocks, sequence counters and beacon contents. A transmitter that copies the home's network name, disconnects a home device or offers weaker security is checked against that profile, and the witnesses compare what they heard.",
  },
  {
    name: "Ready",
    where: "On the gateway",
    body: "Reads the capabilities each device announces when it joins, scores how close the home is to WPA3-only, and writes a migration plan that ends with Transition Disable, so devices refuse a WPA2 copy of the network.",
  },
  {
    name: "Fleet",
    where: "In the operator's cloud",
    body: "Collects events from every home: alarms, notices to confirm, campaigns where one transmitter reaches several homes, and the device models that hold homes back. Every event is explained in plain English, Hindi or Tamil.",
  },
]

function HowItWorks() {
  return (
    <section id="how" aria-labelledby="how-title" className="mx-auto max-w-6xl scroll-mt-20 px-4 pt-24 sm:px-6">
      <div className="mb-8 flex flex-col gap-2 px-1">
        <h2 id="how-title" className="font-display text-[36px] leading-none sm:text-[48px]">
          How it works
        </h2>
        <p className="max-w-2xl text-[16px] text-muted-foreground">
          Software on equipment the home already has. No extra sensor, no new box.
        </p>
      </div>
      <ol className="grid gap-4 md:grid-cols-3">
        {STEPS.map((s, i) => (
          <li key={s.name} className="flex flex-col gap-3 rounded-3xl bg-card p-6">
            <span className="font-display text-[15px] text-muted-foreground">0{i + 1}</span>
            <span className="font-display text-[32px] leading-none">{s.name}</span>
            <span className="text-[13px] font-medium text-muted-foreground">{s.where}</span>
            <p className="text-[14px] leading-relaxed">{s.body}</p>
          </li>
        ))}
      </ol>
      <div className="mt-4 grid gap-4 md:grid-cols-2">
        <div className="flex flex-col gap-2 rounded-3xl bg-card p-6">
          <span className="flex items-center gap-2 text-[15px] font-semibold">
            <span className="size-2.5 rounded-full bg-critical" aria-hidden />
            Alarm
          </span>
          <p className="text-[14px] leading-relaxed text-muted-foreground">
            Evidence of harm: a transmitter using the home’s own hardware address, a spoofed disconnect, a home device
            captured by a stranger, or a downgrade to weaker security.
          </p>
        </div>
        <div className="flex flex-col gap-2 rounded-3xl border-[1.5px] border-dashed border-foreground/25 p-6">
          <span className="flex items-center gap-2 text-[15px] font-semibold">
            <span className="size-2.5 rounded-full border-[1.5px] border-dashed border-foreground/60" aria-hidden />
            To confirm
          </span>
          <p className="text-[14px] leading-relaxed text-muted-foreground">
            A new network with the home’s name and no sign of harm. A genuine new neighbour looks exactly the same, so
            it asks someone to confirm it. It is never shown as an alarm.
          </p>
        </div>
      </div>
    </section>
  )
}

function Result({
  title,
  figure,
  caption,
  tone,
}: {
  title: string
  figure: React.ReactNode
  caption: React.ReactNode
  tone?: "notice"
}) {
  return (
    <div
      className={cn(
        "flex flex-col gap-3 rounded-3xl p-6",
        tone === "notice" ? "border-[1.5px] border-dashed border-foreground/25" : "bg-card"
      )}
    >
      <span className="text-[14px] font-semibold leading-snug">{title}</span>
      <span className="font-display text-[36px] leading-none sm:text-[52px]">{figure}</span>
      <span className="text-[13px] leading-snug text-muted-foreground">{caption}</span>
    </div>
  )
}

function Arrow() {
  return <span className="mx-1 text-muted-foreground/60">→</span>
}

function Results() {
  return (
    <section id="results" aria-labelledby="results-title" className="mx-auto max-w-6xl scroll-mt-20 px-4 pt-24 sm:px-6">
      <div className="mb-8 flex flex-col gap-3 px-1">
        <SimLabel className="w-fit" />
        <h2 id="results-title" className="font-display text-[36px] leading-none sm:text-[48px]">
          What the simulation shows
        </h2>
        <p className="max-w-2xl text-[16px] text-muted-foreground">
          One mesh node next to the gateway catches twins the gateway alone misses, at the cost of a few false alarms in stress runs.
        </p>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <Result
          title="Careful attacker that clones the home’s hardware address"
          figure={
            <>
              85.3%
              <Arrow />
              96.7%
            </>
          }
          caption="Detected with the gateway alone, then with one mesh node."
        />
        <Result
          title="Active twin with its own address: spoofed disconnect, then capture"
          figure={
            <>
              92.0%
              <Arrow />
              99.3%
            </>
          }
          caption="Alarm with the gateway alone, then with one mesh node."
        />
        <Result
          tone="notice"
          title="Passive twin with its own address, beacons only"
          figure="75.3 · 92.0 · 95.3%"
          caption="Raises a notice to confirm (gateway alone, + 1 node, + 2 nodes). Never an alarm: from the radio alone it looks like a neighbour."
        />
        <Result
          title="False alarms in benign stress runs"
          figure="0 · 3 · 4"
          caption="In 6.67 simulated days each, for the gateway alone, + 1 node and + 2 nodes."
        />
      </div>
      <div className="mt-4 rounded-3xl bg-card p-6">
        <span className="text-[15px] font-semibold">What these results do not show</span>
        <ul className="mt-3 grid gap-3 text-[14px] leading-relaxed text-muted-foreground md:grid-cols-3">
          <li>
            <span className="font-medium text-foreground">Simulation only.</span> Synthetic captures from the project’s
            own simulator. No radio hardware has been tested.
          </li>
          <li>
            <span className="font-medium text-foreground">Signal geometry is unproven.</span> Comparing signal levels
            across witnesses also fires on benign homes and caused some of the false alarms.
          </li>
          <li>
            <span className="font-medium text-foreground">Quiet twins stay notices.</span> A twin with its own address
            that only waits raises a notice, and one that lures a device without disconnecting it is mostly missed.
          </li>
        </ul>
      </div>
    </section>
  )
}

const METHOD = [
  {
    title: "Tuned, then frozen",
    body: "Thresholds were tuned on development seeds 0-39 only, and frozen before any evaluation run was simulated.",
  },
  {
    title: "Fresh seeds, run once",
    body: "Evaluation seeds 4000-4149: 150 simulated runs per scenario, run once after freezing. Earlier seeds were not reused.",
  },
  {
    title: "Same run, three deployments",
    body: "Each run is scored for the gateway alone, the gateway with one mesh node, and with two, so the comparison is paired.",
  },
]

function Method() {
  return (
    <section id="method" aria-labelledby="method-title" className="mx-auto max-w-6xl scroll-mt-20 px-4 pt-24 sm:px-6">
      <div className="mb-8 flex flex-col gap-2 px-1">
        <h2 id="method-title" className="font-display text-[36px] leading-none sm:text-[48px]">
          How it was measured
        </h2>
        <p className="max-w-2xl text-[16px] text-muted-foreground">
          Simulated homes with a gateway and two mesh nodes, eight attack scenarios and eight benign ones such as a
          reboot, a channel switch or a new neighbour with the same network name.
        </p>
      </div>
      <ol className="grid gap-4 md:grid-cols-3">
        {METHOD.map((m, i) => (
          <li key={m.title} className="flex flex-col gap-2 rounded-3xl bg-card p-6">
            <span className="font-display text-[15px] text-muted-foreground">0{i + 1}</span>
            <span className="text-[16px] font-semibold">{m.title}</span>
            <p className="text-[14px] leading-relaxed text-muted-foreground">{m.body}</p>
          </li>
        ))}
      </ol>
      <div className="mt-5 px-1">
        <Button variant="secondary" nativeButton={false} render={<a href={REPORT_URL} target="_blank" rel="noreferrer" />}>
          Read the full report
          <HugeiconsIcon icon={ArrowUpRight01Icon} strokeWidth={2} data-icon="inline-end" />
        </Button>
      </div>
    </section>
  )
}

function Closing() {
  return (
    <section className="mx-auto max-w-6xl px-4 pt-24 sm:px-6">
      <div className="flex flex-col items-center gap-5 rounded-[32px] bg-card px-6 py-14 text-center">
        <h2 className="font-display max-w-2xl text-[34px] leading-none text-balance sm:text-[48px]">
          See it on a fleet of simulated homes
        </h2>
        <p className="max-w-xl text-[15px] text-muted-foreground">
          Incidents, notices to confirm, campaigns across buildings and WPA3 readiness, as an operator would see them.
        </p>
        <LiveFleetButton />
      </div>
    </section>
  )
}

export function LandingPage() {
  usePageTitle(null)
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
              ["#how", "How it works"],
              ["#results", "Results"],
              ["#method", "Method"],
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
            <LiveFleetButton size="default" />
          </div>
        </div>
      </header>
      <main id="content">
        <Hero />
        <Story />
        <HowItWorks />
        <Results />
        <Method />
        <Closing />
      </main>
      <footer className="mx-auto max-w-6xl px-4 py-10 text-[12px] text-muted-foreground sm:px-6">
        TwinSpotter is a prototype. All homes, events and results shown are simulated.
      </footer>
    </div>
  )
}
