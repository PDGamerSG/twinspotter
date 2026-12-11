import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { ArrowDown01Icon, Copy01Icon, SourceCodeIcon, Tick02Icon } from "@hugeicons/core-free-icons"
import { toast } from "sonner"

import { Eyebrow, Mono } from "@/components/status"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible"
import { Progress } from "@/components/ui/progress"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { useApi } from "@/lib/api"
import { CAP_LABEL } from "@/lib/format"
import { cn } from "@/lib/utils"
import type {
  FleetWhatIf,
  HomeWhatIf,
  UspPlan,
  WhatIfDevice,
  WhatIfStatus,
  WhatIfTarget,
  WhatIfTargetResult,
} from "@/lib/whatif"

const STATUS_LABEL: Record<WhatIfStatus, string> = { fine: "Fine", degraded: "Degraded", blocked: "Blocked" }
const STATUS_VARIANT = { fine: "ok", degraded: "warning", blocked: "critical" } as const
const STATUS_ORDER: Record<WhatIfStatus, number> = { blocked: 0, degraded: 1, fine: 2 }
const TAB_LABEL: Record<WhatIfTarget, string> = {
  current: "Current",
  wpa3_transition: "Transition",
  wpa3_compatibility: "Compatibility Mode",
  wpa3_only: "WPA3-only",
  wifi7_mlo: "Wi-Fi 7 (MLO)",
}

function WhatIfStatusBadge({ status }: { status: WhatIfStatus }) {
  return <Badge variant={STATUS_VARIANT[status]}>{STATUS_LABEL[status]}</Badge>
}

function DeviceRow({ d }: { d: WhatIfDevice }) {
  return (
    <TableRow>
      <TableCell className="align-top">
        <div className="flex flex-col">
          <span>
            <span className="font-medium">{d.vendor}</span> <span className="text-muted-foreground">{d.model_hint}</span>
          </span>
          <Mono className="text-[11px] text-muted-foreground">{d.device_id}</Mono>
        </div>
      </TableCell>
      <TableCell className="text-center align-top font-mono">{d.wifi_gen}</TableCell>
      <TableCell className="align-top">
        <div className="flex flex-col items-start gap-1">
          <WhatIfStatusBadge status={d.status} />
          {d.confidence !== "high" ? (
            <Badge variant="notice" title="How sure this result is: see the note">
              {d.confidence} confidence
            </Badge>
          ) : null}
        </div>
      </TableCell>
      <TableCell className="align-top whitespace-normal">
        <div className="flex flex-col gap-1">
          <span>{d.reason}</span>
          {d.missing.length ? (
            <span className="flex flex-wrap gap-1">
              {d.missing.map((c) => (
                <Badge key={c} variant="outline" className="font-mono">
                  no {CAP_LABEL[c] ?? c}
                </Badge>
              ))}
            </span>
          ) : null}
          {d.notes.map((n) => (
            <span key={n} className="text-[12px] text-muted-foreground">
              {n}
            </span>
          ))}
        </div>
      </TableCell>
    </TableRow>
  )
}

function TargetPanel({ t }: { t: WhatIfTargetResult }) {
  const devices = [...t.devices].sort((a, b) => STATUS_ORDER[a.status] - STATUS_ORDER[b.status])
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2">
        <div className="flex flex-col gap-1">
          <Eyebrow>TR-181 ModeEnabled</Eyebrow>
          <Mono className="text-[13px]">{t.tr181_mode_enabled ?? "—"}</Mono>
        </div>
        {(["fine", "degraded", "blocked"] as const).map((s) => (
          <div key={s} className="flex flex-col gap-1">
            <Eyebrow>{STATUS_LABEL[s]}</Eyebrow>
            <span className="font-mono text-[14px]">{t.summary[s]}</span>
          </div>
        ))}
        <div className="flex flex-wrap items-center gap-2 xl:ml-auto">
          {t.is_current ? <Badge variant="secondary">Current mode</Badge> : null}
          {t.can_move ? (
            <Badge variant="ok">No device blocked</Badge>
          ) : (
            <Badge variant="critical">
              {t.summary.blocked} device{t.summary.blocked === 1 ? "" : "s"} blocked
            </Badge>
          )}
          {t.summary.uncertain ? <Badge variant="notice">{t.summary.uncertain} uncertain</Badge> : null}
        </div>
      </div>
      {t.rule ? <p className="text-[12px] text-muted-foreground">Rule: {t.rule}</p> : null}
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Device</TableHead>
            <TableHead className="w-14 text-center">Wi-Fi</TableHead>
            <TableHead className="w-36">Result</TableHead>
            <TableHead>Why</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {devices.map((d) => (
            <DeviceRow key={d.device_id} d={d} />
          ))}
        </TableBody>
      </Table>
    </div>
  )
}

function UspExport({ homeId, target }: { homeId: string; target: WhatIfTarget }) {
  const [open, setOpen] = React.useState(false)
  const [source, setSource] = React.useState<"plan" | "target">("plan")
  const [copied, setCopied] = React.useState(false)
  const t = source === "plan" ? "plan" : target
  const plan = useApi<UspPlan>(open ? `/v1/homes/${encodeURIComponent(homeId)}/plan/usp?target=${t}` : null)
  const json = plan.data ? JSON.stringify(plan.data, null, 2) : ""

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(json)
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1500)
      toast.success("USP plan copied", { description: "Dry run: nothing was sent to the gateway." })
    } catch {
      toast.error("Could not copy", { description: "Select the JSON and copy it by hand." })
    }
  }

  return (
    <Collapsible open={open} onOpenChange={setOpen} className="flex flex-col gap-3">
      <CollapsibleTrigger render={<Button variant="secondary" size="sm" className="w-fit" />}>
        <HugeiconsIcon icon={SourceCodeIcon} strokeWidth={2} data-icon="inline-start" />
        Export USP plan
        <HugeiconsIcon
          icon={ArrowDown01Icon}
          strokeWidth={2}
          data-icon="inline-end"
          className={cn("transition-transform", open && "rotate-180")}
        />
      </CollapsibleTrigger>
      <CollapsibleContent className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <ToggleGroup
            size="sm"
            value={[source]}
            onValueChange={(v) => v[0] && setSource(v[0] as "plan" | "target")}
            aria-label="What to render as USP operations"
          >
            <ToggleGroupItem value="plan">Migration plan</ToggleGroupItem>
            <ToggleGroupItem value="target">This target: {TAB_LABEL[target]}</ToggleGroupItem>
          </ToggleGroup>
          <Button size="sm" variant="outline" onClick={copy} disabled={!plan.data} className="ml-auto">
            <HugeiconsIcon icon={copied ? Tick02Icon : Copy01Icon} strokeWidth={2} data-icon="inline-start" />
            {copied ? "Copied" : "Copy JSON"}
          </Button>
        </div>
        <p className="text-[12px] text-muted-foreground">
          Dry run. TR-369 USP <Mono className="text-[11px]">Set</Mono> operations on TR-181{" "}
          <Mono className="text-[11px]">Device.WiFi.AccessPoint.{"{i}"}.Security.</Mono> that a controller would send.
          Nothing is sent to any device, and this has not been tested against a USP agent.
        </p>
        {plan.error ? (
          <span className="text-critical">{plan.error.message}</span>
        ) : !plan.data ? (
          <Skeleton className="h-40" />
        ) : (
          <>
            {plan.data.operations?.length ? (
              <ul className="flex flex-col gap-1">
                {plan.data.operations.map((o) => (
                  <li key={o.seq} className="flex flex-wrap items-baseline gap-x-2 rounded-xl bg-muted/60 px-3 py-1.5">
                    <Badge variant="secondary" className="font-mono">
                      {o.step !== null ? `step ${o.step}` : "Set"}
                    </Badge>
                    <Mono>
                      {o.obj_path}
                      <span className="font-semibold">{o.param}</span> = {o.value}
                    </Mono>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-muted-foreground">No data-model change for this choice.</p>
            )}
            {plan.data.manual_actions?.map((m) => (
              <p key={m.action} className="border-l-2 border-foreground/15 pl-3 text-[12px] text-muted-foreground">
                <span className="font-medium text-foreground">Manual{m.step !== null ? `, step ${m.step}` : ""}:</span>{" "}
                {m.note}
              </p>
            ))}
            <pre
              className="max-h-80 overflow-auto rounded-xl bg-muted px-3 py-2 font-mono text-[11.5px] leading-relaxed"
              aria-label="USP plan as JSON"
            >
              {json}
            </pre>
          </>
        )}
      </CollapsibleContent>
    </Collapsible>
  )
}

/** Home view: for each target configuration, which devices are fine, degraded or blocked, and the USP export. */
export function MigrationWhatIfCard({ homeId, className }: { homeId: string; className?: string }) {
  const w = useApi<HomeWhatIf>(`/v1/homes/${encodeURIComponent(homeId)}/whatif`, { live: true })
  const [target, setTarget] = React.useState<WhatIfTarget>("wpa3_only")
  const data = w.data?.home_id === homeId ? w.data : undefined
  const current = data?.targets?.find((t) => t.target === target)
  return (
    <Card className={cn("min-w-0", className)}>
      <CardHeader>
        <CardTitle>Migration what-if</CardTitle>
        <CardDescription>
          If this home's main network moved to another security configuration, what happens to each device. Derived from
          the capabilities devices announced in simulated association requests; real devices sometimes mishandle them, so
          test before a fleet change.
        </CardDescription>
        <CardAction>
          <Badge variant="outline">Simulated data</Badge>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {w.error ? (
          <span className="text-critical">{w.error.message}</span>
        ) : !data ? (
          <Skeleton className="h-48" />
        ) : !data.available || !data.targets ? (
          <span className="text-muted-foreground">{data.reason ?? "No readiness report yet."}</span>
        ) : (
          <>
            <ToggleGroup
              size="sm"
              value={[target]}
              onValueChange={(v) => v[0] && setTarget(v[0] as WhatIfTarget)}
              aria-label="Target configuration"
            >
              {data.targets.map((t) => (
                <ToggleGroupItem key={t.target} value={t.target} aria-label={t.label}>
                  {t.target === "current" ? `Current (${data.security_mode})` : TAB_LABEL[t.target]}
                  <span
                    className={cn(
                      "ml-1 font-mono text-[11px]",
                      t.summary.blocked ? "text-critical" : "text-muted-foreground"
                    )}
                  >
                    {t.summary.blocked ? `${t.summary.blocked} blocked` : "ok"}
                  </span>
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
            {current ? <TargetPanel t={current} /> : null}
            <UspExport homeId={homeId} target={target} />
          </>
        )}
      </CardContent>
    </Card>
  )
}

/** Fleet view: homes that could move to each target today with no device blocked, and what blocks the rest. */
export function FleetWhatIfCard({ className }: { className?: string }) {
  const w = useApi<FleetWhatIf>("/v1/fleet/whatif?limit=3", { live: true })
  const data = w.data
  return (
    <Card className={cn("min-w-0", className)}>
      <CardHeader>
        <CardTitle>Ready for each target</CardTitle>
        <CardDescription>
          Homes that could switch their main network today with no device blocked, from each home's latest readiness
          report. Simulated data. Here a device that announced SAE and PMF counts as able to join WPA3-only, so the
          WPA3-only figure can be higher than "Ready for WPA3-only" above, which needs every device WPA3 ready.
        </CardDescription>
      </CardHeader>
      <CardContent>
        {w.error ? (
          <span className="text-critical">{w.error.message}</span>
        ) : !data ? (
          <Skeleton className="h-48" />
        ) : (
          <ul className="flex flex-col gap-3.5">
            {data.targets
              .filter((t) => t.target !== "current")
              .map((t) => {
                const top = t.blocking_models.slice(0, 2)
                return (
                  <li key={t.target} className="flex flex-col gap-1">
                    <span className="flex flex-wrap items-baseline gap-x-2">
                      <span className="font-medium">{TAB_LABEL[t.target]}</span>
                      <Mono className="text-[11px] text-muted-foreground">{t.tr181_mode_enabled}</Mono>
                      <span className="ml-auto font-mono">
                        {t.homes_ready}
                        <span className="text-muted-foreground"> / {data.homes_evaluated}</span>
                      </span>
                    </span>
                    <Progress
                      value={data.homes_evaluated ? (100 * t.homes_ready) / data.homes_evaluated : 0}
                      aria-label={`Homes ready for ${TAB_LABEL[t.target]}`}
                    />
                    <span className="text-[12px] text-muted-foreground">
                      {top.length
                        ? `Blocked by ${top.map((m) => `${m.vendor} ${m.model_hint} (${m.homes})`).join(", ")}`
                        : "No device model blocks it."}
                      {t.homes_one_blocker ? ` · ${t.homes_one_blocker} homes have a single blocker` : ""}
                      {t.homes_blocked_low_confidence_only
                        ? ` · ${t.homes_blocked_low_confidence_only} blocked only where SAE support is not visible (WPA2 homes)`
                        : ""}
                      {t.target === "wpa3_compatibility" && t.devices_low_confidence
                        ? ` · ${t.devices_low_confidence} WPA3-capable devices get WPA3 only if they support RSN Override (not visible); the rest stay on WPA2`
                        : ""}
                      {t.target === "wifi7_mlo" && t.devices.degraded
                        ? ` · ${t.devices.degraded} Wi-Fi 7 devices join without multi-link`
                        : ""}
                    </span>
                  </li>
                )
              })}
          </ul>
        )}
      </CardContent>
    </Card>
  )
}
