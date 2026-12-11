import { Link } from "react-router"

import { cn } from "@/lib/utils"

/** Two overlapping rings on a black tile: the home's network and its twin. */
export function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 32 32" aria-hidden className={cn("size-7", className)}>
      <rect width="32" height="32" rx="10" className="fill-foreground" />
      <circle cx="12.5" cy="16" r="5" fill="none" strokeWidth="2.4" className="stroke-background" />
      <circle cx="19.5" cy="16" r="5" fill="none" strokeWidth="2.4" className="stroke-background/55" />
    </svg>
  )
}

export function Brand({ to = "/", suffix }: { to?: string; suffix?: string }) {
  return (
    <Link
      to={to}
      className="flex items-center gap-2 rounded-full outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
    >
      <Mark />
      <span className="font-display text-[19px] leading-none">TwinSpotter</span>
      {suffix ? <span className="text-[13px] font-medium text-muted-foreground">{suffix}</span> : null}
    </Link>
  )
}
