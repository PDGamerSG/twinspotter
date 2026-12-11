import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { ArrowLeft01Icon, PrinterIcon } from "@hugeicons/core-free-icons"
import { Link, useParams } from "react-router"

import { Mark } from "@/components/brand"
import { EvidenceActions } from "@/components/evidence"
import { ApiError, KindBadge, PageSkeleton } from "@/components/status"
import { Button } from "@/components/ui/button"
import { useApi } from "@/lib/api"
import {
  fmtBytes,
  groupHash,
  householdText,
  signatureLabel,
  triageText,
  type BundleContents,
} from "@/lib/evidence"
import { CHECK_LABEL, incidentLabel, pct } from "@/lib/format"
import { usePageTitle } from "@/lib/use-page-title"
import { cn } from "@/lib/utils"

// One A4 page: white paper, no shadows, nothing interactive.
const PRINT_CSS = `
@media print {
  @page { size: A4; margin: 11mm 12mm; }
  html, body { background: #fff !important; }
  body { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
}
`

const utc = (ts: string | null | undefined) => (ts ? ts.replace("T", " ").replace("Z", " UTC") : "—")

function Section({ title, children, className }: { title: string; children: React.ReactNode; className?: string }) {
  return (
    <section className={cn("flex break-inside-avoid flex-col gap-1.5", className)}>
      <h2 className="border-b border-foreground/15 pb-1 font-display text-[14px] leading-none print:text-[12.5px]">
        {title}
      </h2>
      {children}
    </section>
  )
}

function Field({ label, children, mono }: { label: string; children: React.ReactNode; mono?: boolean }) {
  return (
    <div className="flex flex-col">
      <dt className="text-[10.5px] font-medium text-muted-foreground uppercase">{label}</dt>
      <dd className={cn("text-[12.5px] print:text-[11px]", mono && "font-mono")}>{children}</dd>
    </div>
  )
}

/** One-page case report for an incident, printable on A4: what was seen, the checks that fired and their evidence,
 * witnesses, triage and household outcome, and the integrity manifest of its evidence bundle. */
export function IncidentReportPage() {
  const { eventId = "" } = useParams()
  usePageTitle(eventId ? `Case report ${eventId.slice(0, 8)}` : "Case report")
  const res = useApi<BundleContents>(eventId ? `/v1/incidents/${encodeURIComponent(eventId)}/bundle/contents` : null)

  return (
    <div className="min-h-svh bg-background print:bg-white">
      <style>{PRINT_CSS}</style>
      <div className="mx-auto flex max-w-[900px] flex-col gap-3 px-4 py-5 sm:px-6 print:max-w-none print:p-0">
        <div className="flex flex-wrap items-center gap-2 print:hidden">
          {res.data ? (
            <Button
              size="sm"
              variant="ghost"
              nativeButton={false}
              render={<Link to={`/homes/${res.data.manifest.home_id}?event=${encodeURIComponent(eventId)}`} />}
            >
              <HugeiconsIcon icon={ArrowLeft01Icon} strokeWidth={2} data-icon="inline-start" />
              Back to {res.data.manifest.home_id}
            </Button>
          ) : null}
          <div className="ml-auto flex flex-wrap items-center gap-2">
            {res.data ? <EvidenceActions eventId={eventId} report={false} /> : null}
            <Button size="sm" onClick={() => window.print()} disabled={!res.data}>
              <HugeiconsIcon icon={PrinterIcon} strokeWidth={2} data-icon="inline-start" />
              Print or save as PDF
            </Button>
          </div>
        </div>
        {res.error ? <ApiError error={res.error} /> : !res.data ? <PageSkeleton /> : <Report data={res.data} />}
      </div>
    </div>
  )
}

function Report({ data }: { data: BundleContents }) {
  const { manifest: m, files } = data
  const ev = files["event.json"]
  const ctx = files["context.json"]
  const ex = files["explanation.en.json"]
  const checks = files["evidence.json"].checks
  const kind = ctx.kind
  const heard = new Set(ctx.witnesses.heard)
  return (
    <article className="flex flex-col gap-3.5 rounded-3xl bg-card p-6 text-[12.5px] leading-snug shadow-[0_1px_2px_oklch(0_0_0/6%)] print:rounded-none print:p-0 print:text-[11px] print:shadow-none">
      <header className="flex flex-wrap items-start justify-between gap-3 border-b-2 border-foreground pb-3">
        <div className="flex items-center gap-2.5">
          <Mark className="size-8" />
          <div className="flex flex-col">
            <span className="text-[11px] font-medium text-muted-foreground">TwinSpotter Fleet · incident case report</span>
            <h1 className="font-display text-[22px] leading-tight print:text-[19px]">{ex.title}</h1>
          </div>
        </div>
        <div className="flex flex-col items-end gap-1 text-right">
          <KindBadge kind={kind} />
          <span className="font-mono text-[10.5px] break-all">{ev.event_id}</span>
        </div>
      </header>

      <Section title="What was seen">
        <dl className="grid grid-cols-2 gap-x-4 gap-y-1.5 sm:grid-cols-4">
          <Field label="Detected">{utc(ev.ts)}</Field>
          <Field label="Home" mono>{ev.home_id}</Field>
          <Field label="Building" mono>{ev.building_id ?? "stand-alone"}</Field>
          <Field label="Kind">{incidentLabel({ type: ev.type, kind })}{ctx.escalated ? " (escalated to alarm)" : ""}</Field>
          <Field label="Network name">"{ev.ssid}"</Field>
          <Field label="Radio address (BSSID)" mono>{ev.subject_bssid}</Field>
          <Field label="Home's own BSSID copied">{ev.bssid_cloned ? "Yes" : "No"}</Field>
          <Field label="Security offered">{ev.advertised_security}</Field>
          <Field label="Decision score">{pct(ev.score)}</Field>
          <Field label="Time to detect">{(ev.time_to_detect_ms / 1000).toFixed(1)} s</Field>
          <Field label="Transmitter fingerprint" mono>{ev.attacker_fp}</Field>
          <Field label="Client (pseudonym)" mono>{ev.client_id ?? "—"}</Field>
        </dl>
        <p>
          {ex.what_happened} {ex.what_it_means}
        </p>
        <p>
          <span className="font-semibold">What to do: </span>
          {ex.what_to_do}
          {ex.steps.length ? ` ${ex.steps.map((s, i) => `(${i + 1}) ${s}`).join(" ")}` : ""}
        </p>
      </Section>

      <Section title={`Checks that fired (${checks.length})`}>
        <table className="w-full border-collapse text-left">
          <thead>
            <tr className="text-[10.5px] text-muted-foreground uppercase">
              <th className="py-1 pr-2 font-medium">Witness</th>
              <th className="py-1 pr-2 font-medium">Check</th>
              <th className="py-1 pr-2 font-medium">Observed</th>
              <th className="py-1 pr-2 font-medium">Expected (learned profile)</th>
              <th className="py-1 text-right font-medium">Weight</th>
            </tr>
          </thead>
          <tbody>
            {checks.map((c, i) => (
              <tr key={i} className="border-t border-foreground/10 align-top">
                <td className="py-1 pr-2 font-mono">{c.witness_id}</td>
                <td className="py-1 pr-2">
                  {CHECK_LABEL[c.check] ?? c.check} <span className="font-mono text-[10px] text-muted-foreground">{c.check}</span>
                </td>
                <td className="py-1 pr-2 font-mono">{c.observed}</td>
                <td className="py-1 pr-2 font-mono text-muted-foreground">{c.expected}</td>
                <td className="py-1 text-right font-mono">{c.weight.toFixed(2)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>

      <div className="grid gap-3.5 sm:grid-cols-2 print:grid-cols-2">
        <Section title="Witnesses">
          <p>
            Heard by {ctx.witnesses.heard.length} of {ctx.witnesses.total}:{" "}
            {ctx.witnesses.heard.map((w, i) => (
              <React.Fragment key={w}>
                {i ? ", " : ""}
                <span className="font-mono">{w}</span>
              </React.Fragment>
            ))}
            {heard.size < ctx.witnesses.total ? ". The others did not hear it." : "."}
          </p>
          {ctx.witnesses.label ? (
            <p className="text-muted-foreground">
              Deployment: {ctx.witnesses.label}. Benchmark alarm rate for a careful attacker at this tier:{" "}
              {ctx.witnesses.reference_alarm_rate !== null ? pct(ctx.witnesses.reference_alarm_rate) : "—"} (simulation,
              not a measurement of this home).
            </p>
          ) : null}
          <p className="text-muted-foreground">
            Heartbeats within {ctx.heartbeats_window_s / 60} minutes of the event:{" "}
            {ctx.heartbeats.length
              ? ctx.heartbeats
                  .map((b) => `${utc(b.ts).slice(11, 16)} UTC, ${b.witnesses_online} witness${b.witnesses_online === 1 ? "" : "es"} online`)
                  .join("; ")
              : "none (heartbeats are periodic; none fell in this window)"}
            .
          </p>
        </Section>
        <Section title="Outcome">
          <p>
            <span className="font-semibold">Triage: </span>
            {triageText(ctx.triage)}.
          </p>
          <p>
            <span className="font-semibold">Household: </span>
            {householdText(ctx.household, kind)}
          </p>
          <p className="text-muted-foreground">
            Delivered to the Fleet service {utc(ctx.delivery.received_at)}
            {ctx.delivery.delivery_lag_s ? `, ${ctx.delivery.delivery_lag_s} s after detection` : ""}
            {ctx.delivery.delayed ? " (late: the gateway was offline and sent its queue when the link returned)" : ""}.
          </p>
        </Section>
      </div>

      <Section title="Integrity manifest of the evidence bundle">
        <table className="w-full border-collapse text-left">
          <thead>
            <tr className="text-[10.5px] text-muted-foreground uppercase">
              <th className="py-0.5 pr-2 font-medium">File</th>
              <th className="py-0.5 pr-2 font-medium">SHA-256</th>
              <th className="py-0.5 text-right font-medium">Size</th>
            </tr>
          </thead>
          <tbody className="font-mono text-[10.5px] print:text-[9.5px]">
            {m.files.map((f) => (
              <tr key={f.name} className="border-t border-foreground/10">
                <td className="py-0.5 pr-2 whitespace-nowrap">{f.name}</td>
                <td className="py-0.5 pr-2 break-all">{groupHash(f.sha256)}</td>
                <td className="py-0.5 text-right whitespace-nowrap">{fmtBytes(f.bytes)}</td>
              </tr>
            ))}
            <tr className="border-t-2 border-foreground/40 font-semibold">
              <td className="py-0.5 pr-2 whitespace-nowrap">bundle_sha256</td>
              <td className="py-0.5 pr-2 break-all">{groupHash(m.bundle_sha256)}</td>
              <td className="py-0.5 text-right whitespace-nowrap font-sans font-normal">{signatureLabel(m.signature)}</td>
            </tr>
          </tbody>
        </table>
        <p className="text-[11px] text-muted-foreground print:text-[9.5px]">
          {m.wording} The bundle hash is the SHA-256 of MANIFEST.json without its hash and signature (sorted keys,
          compact JSON). Keep it with the case: a bundle whose hash differs was changed. Device and client addresses appear
          only as the gateway's pseudonyms ({m.privacy.device_pseudonym_fields.join(", ") || "none in this event"}).
        </p>
      </Section>

      <footer className="flex flex-wrap justify-between gap-2 border-t border-foreground/15 pt-2 text-[10.5px] text-muted-foreground">
        <span>
          {m.simulated ? "Simulated data from the TwinSpotter showcase. " : ""}
          Designed to support incident reporting. Explanation from fixed English templates (version {ex.template_version}).
        </span>
        <span className="font-mono">
          {m.producer.name} {m.producer.version}
        </span>
      </footer>
    </article>
  )
}
