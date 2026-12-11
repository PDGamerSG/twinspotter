import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { Download01Icon } from "@hugeicons/core-free-icons"
import { AnimatePresence, motion, useReducedMotion } from "motion/react"
import { Link } from "react-router"
import { toast } from "sonner"

import { DeliveredLateBadge, fmtLag } from "@/components/delivery"
import { VerifyBundleCard } from "@/components/evidence"
import {
  ApiError,
  Eyebrow,
  KindBadge,
  Mono,
  PageHeader,
} from "@/components/status"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Skeleton } from "@/components/ui/skeleton"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import {
  downloadExport,
  exportPreview,
  getJSON,
  useApi,
  type DemoSinkReceipt,
  type ExportFormat,
  type FleetDelivery,
  type IncidentKind,
  type WebhookDelivery,
  type WebhookStatus,
} from "@/lib/api"
import { fmtTime, fmtTimeSec } from "@/lib/format"
import { usePageTitle } from "@/lib/use-page-title"
import { cn } from "@/lib/utils"

const FORMATS: {
  value: ExportFormat
  label: string
  source: string
  href: string
}[] = [
  {
    value: "ocsf",
    label: "OCSF",
    source:
      "OCSF 1.10.0 Detection Finding (class 2004), one JSON object per line",
    href: "https://schema.ocsf.io/1.10.0/classes/detection_finding",
  },
  {
    value: "cef",
    label: "CEF",
    source: "ArcSight Common Event Format, CEF:0 (implementation standard v27)",
    href: "https://www.microfocus.com/documentation/arcsight/arcsight-smartconnectors-25.1/pdfdoc/cef-implementation-standard/cef-implementation-standard.pdf",
  },
  {
    value: "syslog",
    label: "Syslog",
    source:
      "The CEF line in an RFC 5424 syslog message, facility 10 (security), one per line",
    href: "https://www.rfc-editor.org/rfc/rfc5424",
  },
  {
    value: "jsonl",
    label: "JSON Lines",
    source: "The incidents exactly as GET /v1/incidents returns them",
    href: "",
  },
]

const KINDS: { value: "all" | IncidentKind; label: string }[] = [
  { value: "all", label: "All" },
  { value: "alarm", label: "Alarms" },
  { value: "warning", label: "Warnings" },
  { value: "notice", label: "To confirm" },
]

const WINDOWS: { value: string; label: string }[] = [
  { value: "24", label: "24 h" },
  { value: "168", label: "7 days" },
  { value: "all", label: "All" },
]

const SINK_POLL_MS = 4000

function exportQuery(
  format: ExportFormat,
  kind: string,
  windowHours: string,
  limit: number,
  clock: string | null
) {
  const q = new URLSearchParams({ format, limit: String(limit) })
  if (kind !== "all") q.set("kind", kind)
  if (windowHours !== "all" && clock) {
    q.set(
      "since",
      new Date(new Date(clock).getTime() - Number(windowHours) * 3600_000)
        .toISOString()
        .replace(/\.\d+Z$/, "Z")
    )
  }
  return q.toString()
}

/** Pretty-print OCSF and JSON Lines previews; CEF and syslog stay as raw lines (the BOM is shown as a marker). */
function previewText(format: ExportFormat, raw: string): string {
  const lines = raw.split("\n").filter(Boolean)
  if (format === "ocsf" || format === "jsonl") {
    return lines
      .slice(0, 1)
      .map((l) => JSON.stringify(JSON.parse(l), null, 2))
      .join("\n")
  }
  return lines.map((l) => l.replace("﻿", "⟨BOM⟩")).join("\n\n")
}

function ExportCard({ clock }: { clock: string | null }) {
  const [format, setFormat] = React.useState<ExportFormat>("ocsf")
  const [kind, setKind] = React.useState<"all" | IncidentKind>("all")
  const [windowHours, setWindowHours] = React.useState("168")
  const [preview, setPreview] = React.useState<{
    text: string
    error?: string
  } | null>(null)
  const [busy, setBusy] = React.useState(false)
  const meta = FORMATS.find((f) => f.value === format)!

  React.useEffect(() => {
    const ctrl = new AbortController()
    exportPreview(
      exportQuery(
        format,
        kind,
        windowHours,
        format === "ocsf" || format === "jsonl" ? 1 : 3,
        clock
      ),
      ctrl.signal
    )
      .then((raw) =>
        setPreview({ text: raw.trim() ? previewText(format, raw) : "" })
      )
      .catch((e: Error) => {
        if (!ctrl.signal.aborted) setPreview({ text: "", error: e.message })
      })
    return () => ctrl.abort()
  }, [format, kind, windowHours, clock])

  const download = async () => {
    setBusy(true)
    try {
      const n = await downloadExport(
        exportQuery(format, kind, windowHours, 10_000, clock)
      )
      toast.success(
        `Exported ${n} incident${n === 1 ? "" : "s"} as ${meta.label}`,
        {
          description:
            "Simulated data. Your triage in this browser is reflected in the status fields.",
        }
      )
    } catch (e) {
      toast.error(`Export failed: ${(e as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Export for a SIEM</CardTitle>
        <CardDescription>
          Incidents in formats security teams already ingest. Read-only, newest
          first, streamed. A notice is exported as a notice (low severity, "not
          an attack"), never as a detection.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <ToggleGroup
            size="sm"
            value={[format]}
            onValueChange={(v) => v[0] && setFormat(v[0] as ExportFormat)}
            aria-label="Export format"
          >
            {FORMATS.map((f) => (
              <ToggleGroupItem key={f.value} value={f.value}>
                {f.label}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          <ToggleGroup
            size="sm"
            value={[kind]}
            onValueChange={(v) => v[0] && setKind(v[0] as "all" | IncidentKind)}
            aria-label="Filter by kind"
          >
            {KINDS.map((k) => (
              <ToggleGroupItem key={k.value} value={k.value}>
                {k.label}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          <ToggleGroup
            size="sm"
            value={[windowHours]}
            onValueChange={(v) => v[0] && setWindowHours(v[0])}
            aria-label="Time window before the fleet clock"
          >
            {WINDOWS.map((w) => (
              <ToggleGroupItem key={w.value} value={w.value}>
                {w.label}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          <Button onClick={download} disabled={busy} className="ml-auto">
            <HugeiconsIcon
              icon={Download01Icon}
              strokeWidth={2}
              data-icon="inline-start"
            />
            {busy ? "Exporting…" : `Download ${meta.label}`}
          </Button>
        </div>
        <p className="text-[12px] text-muted-foreground">
          {meta.source}
          {meta.href ? (
            <>
              {" · "}
              <a
                href={meta.href}
                target="_blank"
                rel="noreferrer"
                className="underline underline-offset-2 hover:text-foreground"
              >
                specification
              </a>
            </>
          ) : null}
        </p>
        <div className="flex flex-col gap-1.5">
          <Eyebrow>
            {format === "ocsf" || format === "jsonl"
              ? "First record"
              : "First lines"}
          </Eyebrow>
          {preview === null ? (
            <Skeleton className="h-40 rounded-2xl" />
          ) : preview.error ? (
            <span className="text-critical">{preview.error}</span>
          ) : !preview.text ? (
            <p className="rounded-2xl bg-muted py-8 text-center text-muted-foreground">
              No incidents for these filters.
            </p>
          ) : (
            <pre className="max-h-80 overflow-auto rounded-2xl bg-muted p-4 font-mono text-[11.5px] leading-relaxed break-all whitespace-pre-wrap">
              {preview.text}
            </pre>
          )}
        </div>
        <p className="text-[12px] text-muted-foreground">
          API:{" "}
          <Mono>GET /v1/incidents/export?format=ocsf|cef|syslog|jsonl</Mono>{" "}
          with the filters of <Mono>/v1/incidents</Mono> (kind, since, until,
          home_id, building_id, limit); <Mono>framing=octet</Mono> gives RFC
          6587 octet-counted syslog frames.
        </p>
      </CardContent>
    </Card>
  )
}

function statusVariant(status: WebhookDelivery["status"]) {
  return (
    {
      delivered: "ok",
      retrying: "warning",
      pending: "secondary",
      failed: "critical",
    } as const
  )[status]
}

function attemptsText(d: WebhookDelivery): string {
  return d.attempts
    .map((a) =>
      a.ok
        ? `${a.status}`
        : a.status
          ? `${a.status}${a.error?.startsWith("simulated") ? " (simulated)" : ""}`
          : "no answer"
    )
    .join(" → ")
}

function DeliveryRow({
  d,
  receipt,
}: {
  d: WebhookDelivery
  receipt: DemoSinkReceipt | undefined
}) {
  const lastSig = d.attempts[d.attempts.length - 1]?.signature
  return (
    <div className="grid grid-cols-[auto_1fr_auto] items-start gap-x-3 gap-y-1 rounded-xl px-2 py-2.5 hover:bg-muted/60">
      <span className="pt-0.5 font-mono text-[12px] text-muted-foreground">
        {fmtTimeSec(d.created_at)}
      </span>
      <span className="flex min-w-0 flex-col gap-1">
        <span className="flex flex-wrap items-center gap-1.5">
          <Link
            to={`/homes/${d.home_id}?event=${d.event_id}`}
            className="truncate font-medium underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring/50"
          >
            {d.title}
          </Link>
          <KindBadge kind={d.kind} />
          <DeliveredLateBadge
            item={{
              ts: d.ts,
              delayed: d.delayed,
              delivery_lag_s: d.delivery_lag_s,
              received_at: null,
            }}
          />
        </span>
        <span className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[12px] text-muted-foreground">
          <Mono>{d.home_id}</Mono>
          <span>{d.building_id ?? "stand-alone"}</span>
          <span>→ {d.destination}</span>
          {lastSig ? (
            <Mono className="text-[11px]">webhook-signature: {lastSig}</Mono>
          ) : null}
          {d.attempts.length ? <span>attempts: {attemptsText(d)}</span> : null}
        </span>
      </span>
      <span className="flex flex-col items-end gap-1">
        <Badge variant={statusVariant(d.status)}>
          {d.status === "retrying"
            ? `Retry at ${fmtTimeSec(d.next_attempt_at ?? d.created_at)}`
            : { delivered: "Delivered", pending: "Sending", failed: "Failed" }[
                d.status
              ]}
        </Badge>
        {d.demo && d.status === "delivered" ? (
          receipt?.verified ? (
            <Badge
              variant="info"
              title={`${receipt.verification}; ${receipt.body_bytes} bytes; attempt ${receipt.attempt}`}
            >
              Signature valid
            </Badge>
          ) : (
            <Badge variant="outline">Receipt rotated out</Badge>
          )
        ) : null}
      </span>
    </div>
  )
}

function WebhooksCard() {
  const reduce = useReducedMotion()
  const [tick, setTick] = React.useState(0)
  const [state, setState] = React.useState<{
    data?: WebhookStatus
    error?: Error
  }>({})
  React.useEffect(() => {
    const id = window.setInterval(
      () => !document.hidden && setTick((t) => t + 1),
      SINK_POLL_MS
    )
    return () => window.clearInterval(id)
  }, [])
  React.useEffect(() => {
    const ctrl = new AbortController()
    getJSON<WebhookStatus>("/v1/webhooks?limit=30", ctrl.signal)
      .then((data) => setState({ data }))
      .catch((error: Error) => {
        if (!ctrl.signal.aborted)
          setState((prev) => (prev.data ? prev : { error }))
      })
    return () => ctrl.abort()
  }, [tick])
  const data = state.data
  const receipts = new Map(
    (data?.demo_sink?.received ?? []).map((r) => [r.webhook_id, r])
  )

  return (
    <Card>
      <CardHeader>
        <CardTitle>Alert routing: signed webhooks</CardTitle>
        <CardDescription>
          New alarms, warnings and notices are pushed to the destinations below,
          signed with HMAC-SHA256 (Standard Webhooks v1) and retried with
          backoff. Destinations come from server configuration only: visitors
          cannot add a URL, so the demo cannot be used to send requests
          elsewhere.
        </CardDescription>
        <CardAction>
          {data ? (
            <span className="flex items-center gap-1.5">
              <Badge variant="ok" className="font-mono">
                {data.stats.delivered} delivered
              </Badge>
              {data.stats.pending ? (
                <Badge variant="warning" className="font-mono">
                  {data.stats.pending} pending
                </Badge>
              ) : null}
              {data.stats.failed ? (
                <Badge variant="critical" className="font-mono">
                  {data.stats.failed} failed
                </Badge>
              ) : null}
            </span>
          ) : null}
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-5">
        {state.error ? <ApiError error={state.error} /> : null}
        {!data && !state.error ? (
          <Skeleton className="h-48 rounded-2xl" />
        ) : null}
        {data ? (
          <>
            <div className="grid gap-3 md:grid-cols-2">
              <div className="flex flex-col gap-2 rounded-2xl bg-muted p-4">
                <Eyebrow>Destinations</Eyebrow>
                {data.destinations.length === 0 ? (
                  <span className="text-muted-foreground">
                    None configured.
                  </span>
                ) : (
                  data.destinations.map((d) => (
                    <div key={d.name} className="flex flex-col gap-1">
                      <span className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold">{d.name}</span>
                        {d.demo ? (
                          <Badge variant="notice">Built-in demo sink</Badge>
                        ) : null}
                        <Mono className="text-muted-foreground">
                          {d.target}
                        </Mono>
                      </span>
                      <span className="text-[12px] text-muted-foreground">
                        Kinds {d.filters.kinds?.join(", ") ?? "all"}
                        {d.filters.min_severity
                          ? ` · severity ≥ ${d.filters.min_severity}`
                          : ""}
                        {d.filters.buildings
                          ? ` · buildings ${d.filters.buildings.join(", ")}`
                          : ""}{" "}
                        · secret <Mono className="text-[11px]">{d.secret}</Mono>{" "}
                        · retries after{" "}
                        {d.backoff_s.map((s) => fmtLag(s)).join(", ")}
                      </span>
                    </div>
                  ))
                )}
                {data.config_errors.length ? (
                  <span className="text-[12px] text-critical">
                    {data.config_errors.length} configured destination(s)
                    refused: {data.config_errors.join("; ")}
                  </span>
                ) : null}
              </div>
              <div className="flex flex-col gap-2 rounded-2xl bg-muted p-4">
                <Eyebrow>How a receiver checks a request</Eyebrow>
                <span className="text-[13px]">
                  Headers <Mono>{data.signature.headers.join(", ")}</Mono>.
                  Recompute{" "}
                  <Mono>
                    v1,base64(HMAC-SHA256(key, "{data.signature.signed_content}
                    "))
                  </Mono>{" "}
                  over the raw body, compare in constant time, and reject
                  timestamps more than {data.signature.tolerance_s / 60} minutes
                  off. The id stays the same on retries, so duplicates can be
                  dropped.
                </span>
                <a
                  href={data.signature.spec}
                  target="_blank"
                  rel="noreferrer"
                  className="text-[12px] text-muted-foreground underline underline-offset-2 hover:text-foreground"
                >
                  Standard Webhooks specification
                </a>
              </div>
            </div>
            <div className="flex flex-col">
              <div className="mb-1 flex flex-wrap items-baseline justify-between gap-2">
                <Eyebrow>
                  Recent deliveries
                  {data.simulated ? " · simulated incidents" : ""}
                </Eyebrow>
                <span className="text-[12px] text-muted-foreground">
                  Refreshes every {SINK_POLL_MS / 1000} s · last{" "}
                  {data.stats.log_size} kept
                </span>
              </div>
              {data.demo_sink ? (
                <p className="mb-2 text-[12px] text-muted-foreground">
                  {data.demo_sink.note}
                </p>
              ) : null}
              {data.deliveries.length === 0 ? (
                <p className="rounded-2xl bg-muted py-8 text-center text-muted-foreground">
                  Nothing sent yet. New incidents from the live replay are
                  routed as they arrive (history is not re-sent).
                </p>
              ) : (
                <div
                  className="flex flex-col"
                  aria-live="polite"
                  aria-relevant="additions"
                >
                  <AnimatePresence initial={false}>
                    {data.deliveries.map((d) => (
                      <motion.div
                        key={d.webhook_id}
                        layout={!reduce}
                        initial={reduce ? false : { opacity: 0, y: -6 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={{ duration: 0.3, ease: [0.22, 1, 0.36, 1] }}
                      >
                        <DeliveryRow
                          d={d}
                          receipt={receipts.get(d.webhook_id)}
                        />
                      </motion.div>
                    ))}
                  </AnimatePresence>
                </div>
              )}
            </div>
          </>
        ) : null}
      </CardContent>
    </Card>
  )
}

function DeliveryLagCard() {
  const d = useApi<FleetDelivery>("/v1/fleet/delivery", { live: true })
  const data = d.data
  return (
    <Card>
      <CardHeader>
        <CardTitle>Delivered late</CardTitle>
        <CardDescription>
          Gateways keep events while their WAN link is down and send them, with
          the original detection time, when it returns. Events that arrive more
          than {data ? fmtLag(data.threshold_s) : "5 min"} after detection are
          marked.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {d.error ? <ApiError error={d.error} /> : null}
        {!data && !d.error ? <Skeleton className="h-32 rounded-2xl" /> : null}
        {data ? (
          <>
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              {[
                { label: "Delayed events", value: data.delayed_events },
                { label: "Delayed incidents", value: data.delayed_incidents },
                { label: "Homes affected", value: data.homes_with_delayed },
                { label: "Largest lag", value: fmtLag(data.max_lag_s) },
              ].map((s) => (
                <div
                  key={s.label}
                  className="flex flex-col gap-1 rounded-2xl bg-muted p-3"
                >
                  <Eyebrow>{s.label}</Eyebrow>
                  <span className="font-display text-[28px] leading-none">
                    {s.value}
                  </span>
                </div>
              ))}
            </div>
            {data.simulated_outages.length ? (
              <p className="text-[12px] text-muted-foreground">
                Simulated WAN outages in this replay (40 minutes each, repeated
                every simulated week):{" "}
                {data.simulated_outages.map((o, idx) => (
                  <React.Fragment key={o.home_id}>
                    {idx ? ", " : ""}
                    <Link
                      to={`/homes/${o.home_id}`}
                      className="underline underline-offset-2 hover:text-foreground"
                    >
                      <Mono className="text-[11px]">{o.home_id}</Mono>
                    </Link>{" "}
                    ({o.building_id ?? "stand-alone"})
                  </React.Fragment>
                ))}
                . Their events arrive in one burst when the link returns.
              </p>
            ) : null}
            {data.recent_delayed_incidents.length === 0 ? (
              <p className="rounded-2xl bg-muted py-6 text-center text-muted-foreground">
                No incident arrived late.
              </p>
            ) : (
              <div className="flex flex-col">
                {data.recent_delayed_incidents.map((i) => (
                  <Link
                    key={i.event_id}
                    to={`/homes/${i.home_id}?event=${i.event_id}`}
                    className={cn(
                      "flex flex-wrap items-center gap-x-3 gap-y-1 rounded-xl px-2 py-2 outline-none hover:bg-muted/60",
                      "focus-visible:ring-2 focus-visible:ring-ring/50"
                    )}
                  >
                    <KindBadge kind={i.kind} />
                    <Mono>{i.home_id}</Mono>
                    <span className="text-[12px] text-muted-foreground">
                      detected {fmtTime(i.ts)} · delivered{" "}
                      {fmtTime(i.received_at)} UTC
                    </span>
                    <DeliveredLateBadge item={i} className="ml-auto" />
                  </Link>
                ))}
              </div>
            )}
          </>
        ) : null}
      </CardContent>
    </Card>
  )
}

export function IntegrationsPage() {
  usePageTitle("Integrations")
  const summary = useApi<{ fleet_clock: string | null }>("/v1/fleet/summary")
  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Integrations"
        description="Hand incidents to the tools a security operations team already runs: files for a SIEM, signed webhooks for alert routing, and a check on events that reached the fleet late. Everything here reads simulated data."
      />
      <ExportCard clock={summary.data?.fleet_clock ?? null} />
      <div className="grid gap-4 xl:grid-cols-[3fr_2fr]">
        <WebhooksCard />
        <DeliveryLagCard />
      </div>
      <VerifyBundleCard />
    </div>
  )
}
