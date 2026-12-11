import { HugeiconsIcon } from "@hugeicons/react"
import { Alert02Icon } from "@hugeicons/core-free-icons"

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Skeleton } from "@/components/ui/skeleton"
import type { HomeStatus, IncidentKind, Severity, Verdict } from "@/lib/api"
import { KIND_LABEL, STATUS_LABEL, VERDICT_LABEL, kindVariant, severityVariant, verdictVariant } from "@/lib/format"
import { cn } from "@/lib/utils"

export function StatusBadge({ status, className }: { status: Severity | HomeStatus; className?: string }) {
  return (
    <Badge variant={severityVariant(status)} className={className}>
      {STATUS_LABEL[status]}
    </Badge>
  )
}

/** Alarm, warning or "To confirm" (a notice). A notice is a question, not an attack, so it never uses the alarm colour. */
export function KindBadge({ kind, className }: { kind: IncidentKind; className?: string }) {
  return (
    <Badge variant={kindVariant(kind)} className={className}>
      {KIND_LABEL[kind]}
    </Badge>
  )
}

export function VerdictBadge({ verdict }: { verdict: Verdict }) {
  return <Badge variant={verdictVariant(verdict)}>{VERDICT_LABEL[verdict]}</Badge>
}

/** Identifiers (BSSIDs, fingerprints, home IDs) are set in mono so they can be compared by eye. */
export function Mono({ children, className }: { children: React.ReactNode; className?: string }) {
  return <span className={cn("font-mono text-[0.6875rem]", className)}>{children}</span>
}

export function ApiError({ error }: { error: Error }) {
  return (
    <Alert variant="destructive">
      <HugeiconsIcon icon={Alert02Icon} strokeWidth={2} />
      <AlertTitle>Cannot reach the Fleet API</AlertTitle>
      <AlertDescription>
        {error.message}. Start it with <code className="font-mono">python -m twinspotter_cloud serve</code> on port 8787.
      </AlertDescription>
    </Alert>
  )
}

export function PageSkeleton() {
  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-5 gap-4">
        {Array.from({ length: 5 }).map((_, i) => (
          <Skeleton key={i} className="h-24" />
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
    <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div className="flex flex-col gap-0.5">
        <h1 className="text-lg font-semibold tracking-tight">{title}</h1>
        {description ? <p className="text-xs text-muted-foreground">{description}</p> : null}
      </div>
      {children}
    </div>
  )
}
