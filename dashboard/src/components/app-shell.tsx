import * as React from "react"
import { Link, Outlet, useLocation } from "react-router"

import { AssistantPanel } from "@/components/assistant-panel"
import { Brand } from "@/components/brand"
import { CommandMenu } from "@/components/command-menu"
import { LiveDataProvider, LiveIndicator } from "@/components/live"
import { useApi, type AssistantStatus, type FleetSummary } from "@/lib/api"
import { fmtTime } from "@/lib/format"
import { cn } from "@/lib/utils"

export const FleetClockContext = React.createContext<string | null>(null)
export const useFleetClock = () => React.useContext(FleetClockContext)

const NAV = [
  { to: "/fleet", label: "Fleet", match: "/fleet" },
  { to: "/homes", label: "Home", match: "/homes" },
  { to: "/campaigns", label: "Campaigns", match: "/campaigns" },
  { to: "/buildings", label: "Buildings", match: "/buildings" },
  { to: "/explorer", label: "Explorer", match: "/explorer" },
  { to: "/health", label: "Health", match: "/health" },
  { to: "/integrations", label: "Integrations", match: "/integrations" },
  { to: "/privacy", label: "Privacy", match: "/privacy" },
]

function Nav() {
  const { pathname } = useLocation()
  const ref = React.useRef<HTMLElement>(null)
  // On a narrow screen the nav scrolls sideways: keep the current page's tab in view.
  React.useEffect(() => {
    const nav = ref.current
    const current = nav?.querySelector<HTMLElement>('[aria-current="page"]')
    if (!nav || !current || nav.scrollWidth <= nav.clientWidth) return
    const box = nav.getBoundingClientRect()
    const tab = current.getBoundingClientRect()
    if (tab.left < box.left || tab.right > box.right) {
      nav.scrollLeft += tab.left - box.left - (box.width - tab.width) / 2
    }
  }, [pathname])
  return (
    <nav
      ref={ref}
      aria-label="Dashboard"
      className="flex max-w-full items-center gap-0.5 overflow-x-auto rounded-full bg-secondary p-0.5"
    >
      {NAV.map((n) => {
        const active = pathname.startsWith(n.match)
        return (
          <Link
            key={n.to}
            to={n.to}
            aria-current={active ? "page" : undefined}
            className={cn(
              "inline-flex h-8 shrink-0 items-center rounded-full px-3.5 text-[13px] font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring/50",
              active
                ? "bg-card text-foreground shadow-[0_1px_2px_oklch(0_0_0/10%)]"
                : "text-muted-foreground hover:text-foreground"
            )}
          >
            {n.label}
          </Link>
        )
      })}
    </nav>
  )
}

export function AppShell() {
  const summary = useApi<FleetSummary>("/v1/fleet/summary", { live: true })
  const assistant = useApi<AssistantStatus>("/v1/assistant/status")
  const clock = summary.data?.fleet_clock ?? null

  return (
    <FleetClockContext.Provider value={clock}>
      <LiveDataProvider>
        <div className="flex min-h-svh flex-col">
          <header className="sticky top-0 z-20 bg-background/85 backdrop-blur-md">
            <div className="mx-auto flex max-w-[1480px] flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3 sm:px-6">
              <Brand to="/" suffix="Fleet" />
              <div className="order-3 w-full sm:order-none sm:w-auto">
                <Nav />
              </div>
              <div className="ml-auto flex items-center gap-2">
                <CommandMenu pages={NAV} />
                <Link to="/how-it-works" className="hidden rounded-full px-2 text-[13px] font-medium text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50 xl:inline">How it works</Link>
                <LiveIndicator className="hidden sm:inline-flex" />
                <span
                  className="inline-flex h-7 items-center rounded-full border border-dashed border-foreground/30 px-3 text-[12px] font-medium whitespace-nowrap"
                  title="Every home, event and device on this dashboard is simulated. No radio hardware."
                >
                  Simulated data
                </span>
                {assistant.data?.enabled ? <AssistantPanel status={assistant.data} /> : null}
              </div>
            </div>
          </header>
          <main id="main" className="mx-auto w-full max-w-[1480px] flex-1 px-4 pt-2 pb-8 sm:px-6">
            <Outlet />
          </main>
          <footer>
            <div className="mx-auto flex max-w-[1480px] flex-wrap items-center justify-between gap-2 px-4 py-5 text-[12px] text-muted-foreground sm:px-6">
              <span>
                All events come from simulated homes, not from radio hardware. Times are UTC. "Open" and "active" are
                counted over the {summary.data?.open_window_hours ?? 24} h before the fleet clock (newest event received).
              </span>
              <span className="whitespace-nowrap">
                Fleet clock <span className="font-mono text-foreground">{fmtTime(clock)} UTC</span>
              </span>
            </div>
          </footer>
        </div>
      </LiveDataProvider>
    </FleetClockContext.Provider>
  )
}
