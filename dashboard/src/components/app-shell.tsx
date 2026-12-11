import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { Moon02Icon, Sun03Icon } from "@hugeicons/core-free-icons"
import { Link, Outlet, useLocation } from "react-router"

import { AssistantPanel } from "@/components/assistant-panel"
import { useTheme } from "@/components/theme-provider"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Separator } from "@/components/ui/separator"
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip"
import { useApi, type AssistantStatus, type FleetSummary } from "@/lib/api"
import { fmtTime } from "@/lib/format"

export const FleetClockContext = React.createContext<string | null>(null)
export const useFleetClock = () => React.useContext(FleetClockContext)

const NAV = [
  { to: "/fleet", label: "Fleet", match: "/fleet" },
  { to: "/homes", label: "Home", match: "/homes" },
  { to: "/campaigns", label: "Campaigns", match: "/campaigns" },
]

function Mark() {
  return (
    <svg viewBox="0 0 32 32" aria-hidden className="size-6">
      <rect width="32" height="32" rx="4" className="fill-primary" />
      <circle cx="12" cy="16" r="4.5" fill="none" strokeWidth="2.2" className="stroke-primary-foreground" />
      <circle cx="20" cy="16" r="4.5" fill="none" strokeWidth="2.2" className="stroke-primary-foreground/60" />
    </svg>
  )
}

function ThemeToggle() {
  const { theme, setTheme } = useTheme()
  const dark =
    theme === "dark" || (theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches)
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <Button variant="ghost" size="icon" aria-label="Toggle colour theme" onClick={() => setTheme(dark ? "light" : "dark")} />
        }
      >
        <HugeiconsIcon icon={dark ? Sun03Icon : Moon02Icon} strokeWidth={2} />
      </TooltipTrigger>
      <TooltipContent>Switch to {dark ? "light" : "dark"} mode (D)</TooltipContent>
    </Tooltip>
  )
}

export function AppShell() {
  const { pathname } = useLocation()
  const summary = useApi<FleetSummary>("/v1/fleet/summary")
  const assistant = useApi<AssistantStatus>("/v1/assistant/status")
  const clock = summary.data?.fleet_clock ?? null

  return (
    <FleetClockContext.Provider value={clock}>
      <div className="flex min-h-svh flex-col">
        <header className="sticky top-0 z-20 border-b bg-background/95 backdrop-blur">
          <div className="mx-auto flex h-12 max-w-[1560px] items-center gap-4 px-6">
            <Link to="/fleet" className="flex items-center gap-2">
              <Mark />
              <span className="text-sm font-semibold tracking-tight">TwinSpotter</span>
              <span className="text-sm text-muted-foreground">Fleet</span>
            </Link>
            <Separator orientation="vertical" className="h-5" />
            <nav className="flex items-center gap-1">
              {NAV.map((n) => {
                const active = pathname.startsWith(n.match)
                return (
                  <Button
                    key={n.to}
                    size="sm"
                    variant={active ? "secondary" : "ghost"}
                    nativeButton={false}
                    render={<Link to={n.to} aria-current={active ? "page" : undefined} />}
                  >
                    {n.label}
                  </Button>
                )
              })}
            </nav>
            <div className="ml-auto flex items-center gap-3">
              {assistant.data?.enabled ? <AssistantPanel status={assistant.data} /> : null}
              <Badge variant="outline" className="font-mono uppercase tracking-wide">
                Simulated data
              </Badge>
              <span className="text-xs text-muted-foreground">
                Fleet clock <span className="font-mono text-foreground">{fmtTime(clock)} UTC</span>
              </span>
              <ThemeToggle />
            </div>
          </div>
        </header>
        <main className="mx-auto w-full max-w-[1560px] flex-1 px-6 py-5">
          <Outlet />
        </main>
        <footer className="border-t">
          <div className="mx-auto max-w-[1560px] px-6 py-3 text-[0.625rem] text-muted-foreground">
            All events shown come from simulated homes, not from radio hardware. Times are UTC. "Open" and "active"
            are counted over the {summary.data?.open_window_hours ?? 24} h before the fleet clock (newest event received).
          </div>
        </footer>
      </div>
    </FleetClockContext.Provider>
  )
}
