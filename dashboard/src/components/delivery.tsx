import { Badge } from "@/components/ui/badge"
import type { DeliveryInfo } from "@/lib/api"
import { fmtTime } from "@/lib/format"
import { cn } from "@/lib/utils"

/** "36 min", "2 h 5 min", "45 s". */
export function fmtLag(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—"
  if (seconds < 90) return `${Math.round(seconds)} s`
  const mins = Math.round(seconds / 60)
  if (mins < 60) return `${mins} min`
  const h = Math.floor(mins / 60)
  return mins % 60 ? `${h} h ${mins % 60} min` : `${h} h`
}

/** Shown when an event reached the Fleet service well after the gateway recorded it (its WAN link was down and it
 * sent its queue later). The detection itself is unchanged; only its delivery was late. */
export function DeliveredLateBadge({
  item,
  className,
}: {
  item: DeliveryInfo & { ts: string }
  className?: string
}) {
  if (!item.delayed) return null
  return (
    <Badge
      variant="outline"
      className={cn(
        "border-dashed border-warning/70 text-[oklch(0.45_0.1_65)]",
        className
      )}
      title={`Detected ${fmtTime(item.ts)} UTC, delivered ${fmtTime(item.received_at)} UTC (${fmtLag(
        item.delivery_lag_s
      )} later): the gateway was offline and sent its queued events when the link returned.`}
    >
      Delivered late · {fmtLag(item.delivery_lag_s)}
    </Badge>
  )
}
