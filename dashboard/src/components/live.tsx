import * as React from "react"
import { useNavigate } from "react-router"
import { toast } from "sonner"

import { useApi, useFeed, type FeedItem, type Health } from "@/lib/api"
import { LiveTickContext, POLL_MS } from "@/lib/live-context"
import { fmtTime, incidentLabel, TYPE_LABEL } from "@/lib/format"
import { cn } from "@/lib/utils"

/** Ticks every POLL_MS while the tab is visible, and once more when it becomes visible again. */
export function LiveProvider({ children }: { children: React.ReactNode }) {
  const [tick, setTick] = React.useState(0)
  React.useEffect(() => {
    let id: number | undefined
    const start = () => {
      if (id === undefined) id = window.setInterval(() => setTick((t) => t + 1), POLL_MS)
    }
    const stop = () => {
      if (id !== undefined) window.clearInterval(id)
      id = undefined
    }
    const onVisibility = () => {
      if (document.hidden) stop()
      else {
        setTick((t) => t + 1)
        start()
      }
    }
    if (!document.hidden) start()
    document.addEventListener("visibilitychange", onVisibility)
    return () => {
      stop()
      document.removeEventListener("visibilitychange", onVisibility)
    }
  }, [])
  return <LiveTickContext.Provider value={tick}>{children}</LiveTickContext.Provider>
}

interface LiveData {
  /** True when the API reports a server-side replay that keeps adding simulated events. */
  replay: boolean
  feed: FeedItem[] | undefined
  feedError: Error | undefined
}

const LiveDataContext = React.createContext<LiveData>({ replay: false, feed: undefined, feedError: undefined })
export const useLiveData = () => React.useContext(LiveDataContext)

export const FEED_LIMIT = 12

export function feedLabel(item: FeedItem): string {
  if (item.kind) return incidentLabel({ type: item.type as "twin_detected", kind: item.kind })
  return TYPE_LABEL[item.type] ?? item.type
}

/** Polls health and the feed for every dashboard page, and raises a toast for each new alarm. */
export function LiveDataProvider({ children }: { children: React.ReactNode }) {
  const health = useApi<Health>("/v1/health", { live: true })
  const source = health.data ? ("replay" in health.data ? "feed" : "incidents") : health.error ? "incidents" : null
  const { items, error } = useFeed(FEED_LIMIT, source)
  const navigate = useNavigate()
  const seen = React.useRef<Set<string> | null>(null)

  React.useEffect(() => {
    if (!items) return
    if (seen.current === null) {
      seen.current = new Set(items.map((i) => i.event_id))
      return
    }
    const fresh = items.filter((i) => !seen.current!.has(i.event_id))
    fresh.forEach((i) => seen.current!.add(i.event_id))
    fresh
      .filter((i) => i.kind === "alarm")
      .slice(0, 3)
      .forEach((i) =>
        toast.error(`Alarm: ${feedLabel(i).toLowerCase()} in ${i.home_id}`, {
          id: i.event_id,
          description: `${i.building_id ?? "Stand-alone home"} · ${fmtTime(i.ts)} UTC · simulated`,
          action: { label: "Open", onClick: () => navigate(`/homes/${i.home_id}?event=${i.event_id}`) },
        })
      )
  }, [items, navigate])

  const value = React.useMemo(
    () => ({ replay: !!health.data?.replay, feed: items, feedError: error }),
    [health.data?.replay, items, error]
  )
  return <LiveDataContext.Provider value={value}>{children}</LiveDataContext.Provider>
}

/** "Live · simulated replay" while the API replays events, otherwise "Snapshot". */
export function LiveIndicator({ className }: { className?: string }) {
  const { replay } = useLiveData()
  return (
    <span
      className={cn(
        "inline-flex h-7 items-center gap-2 rounded-full bg-card px-3 text-[12px] font-medium whitespace-nowrap",
        className
      )}
      title={
        replay
          ? `The API keeps adding simulated events; this page refreshes every ${POLL_MS / 1000} s.`
          : `A fixed set of simulated events; this page still checks for new ones every ${POLL_MS / 1000} s.`
      }
    >
      {replay ? (
        <span className="relative flex size-2" aria-hidden>
          <span className="absolute inline-flex size-full rounded-full bg-signal opacity-60 motion-safe:animate-ping" />
          <span className="relative inline-flex size-2 rounded-full bg-signal" />
        </span>
      ) : (
        <span className="size-2 rounded-full bg-muted-foreground/50" aria-hidden />
      )}
      {replay ? "Live · simulated replay" : "Snapshot"}
    </span>
  )
}
