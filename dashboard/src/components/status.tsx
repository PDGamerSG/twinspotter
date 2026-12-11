import { HugeiconsIcon } from "@hugeicons/react"
import { Link } from "react-router"
import { Alert02Icon } from "@hugeicons/core-free-icons"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Skeleton } from "@/components/ui/skeleton"
import type { HomeStatus, IncidentKind, Severity, Verdict } from "@/lib/api"
import { KIND_LABEL, STATUS_LABEL, VERDICT_LABEL, kindVariant, severityVariant, verdictVariant } from "@/lib/format"
import { cn } from "@/lib/utils"

export function StatusBadge({ status, className, label }: { status: Severity | HomeStatus; className?: string; label?: string }) {
  return (
    <Badge variant={severityVariant(status)} className={className}>
      {label ?? STATUS_LABEL[status]}
    </Badge>
  )
}

/** Alarm, warning or "To confirm" (a notice). A notice is a question, not an attack, so it never uses the alarm colour. */
export function KindBadge({ kind, className, label }: { kind: IncidentKind; className?: string; label?: string }) {
  return (
    <Badge variant={kindVariant(kind)} className={className}>
      {label ?? KIND_LABEL[kind]}
    </Badge>
  )
}

export function VerdictBadge({ verdict }: { verdict: Verdict }) {
  return <Badge variant={verdictVariant(verdict)}>{VERDICT_LABEL[verdict]}</Badge>
}

/** Identifiers (BSSIDs, fingerprints, home IDs) are set in mono so they can be compared by eye. */
export function Mono({ children, className }: { children: React.ReactNode; className?: string }) {
  return <span className={cn("font-mono text-[12px]", className)}>{children}</span>
}

export function ApiError({ error }: { error: Error }) {
  // The API answered with a client error (an unknown home, a bad link): it is reachable, so say what it said.
  const status = (error as Error & { status?: number }).status
  if (status !== undefined && status >= 400 && status < 500) {
    return (
      <Alert variant="destructive">
        <HugeiconsIcon icon={Alert02Icon} strokeWidth={2} />
        <AlertTitle>{status === 404 ? "Not found" : "The Fleet API refused this request"}</AlertTitle>
        <AlertDescription>
          {error.message}.{" "}
          {status === 404 ? (
            <>
              Check the address, or pick one from the{" "}
              <Link to="/homes" className="underline">
                homes list
              </Link>
              .
            </>
          ) : null}
        </AlertDescription>
      </Alert>
    )
  }
  return (
    <Alert variant="destructive">
      <HugeiconsIcon icon={Alert02Icon} strokeWidth={2} />
      <AlertTitle>Cannot reach the Fleet API</AlertTitle>
      <AlertDescription>
        {error.message}. The hosted demo sleeps when idle, so the first load can take up to a minute: reload the page.
        Running locally? Start it with <code className="font-mono">python -m twinspotter_cloud serve</code> on port 8787.
      </AlertDescription>
    </Alert>
  )
}

export function PageSkeleton() {
  return (
    <div className="flex flex-col gap-4" aria-busy="true" aria-label="Loading">
      <Skeleton className="h-12 w-64" />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {Array.from({ length: 6 }).map((_, i) => (
          <Skeleton key={i} className="h-32" />
        ))}
      </div>
      <Skeleton className="h-72" />
      <Skeleton className="h-72" />
    </div>
  )
}

export function PageHeader({
  title,
  description,
  children,
}: {
  title: React.ReactNode
  description?: React.ReactNode
  children?: React.ReactNode
}) {
  return (
    <div className="mb-5 flex flex-wrap items-end justify-between gap-4 pt-4">
      <div className="flex max-w-3xl flex-col gap-1.5">
        <h1 className="font-display text-[34px] leading-none sm:text-[44px]">{title}</h1>
        {description ? <p className="text-[14px] text-muted-foreground">{description}</p> : null}
      </div>
      {children}
    </div>
  )
}

/** Small grey label above a value or a block, as in the reference's property panels. */
export function Eyebrow({ children, className }: { children: React.ReactNode; className?: string }) {
  return <span className={cn("text-[12px] font-medium text-muted-foreground", className)}>{children}</span>
}
