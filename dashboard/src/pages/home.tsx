import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { CheckmarkCircle02Icon, MinusSignIcon, Wifi01Icon, WifiError01Icon } from "@hugeicons/core-free-icons"
import { Link, Navigate, useNavigate, useParams, useSearchParams } from "react-router"

import { useFleetClock } from "@/components/app-shell"
import { DeliveredLateBadge } from "@/components/delivery"
import { ApiError, Eyebrow, KindBadge, Mono, PageSkeleton, StatusBadge, VerdictBadge } from "@/components/status"
import { AllowlistCard, TriageActions, TriageBadge } from "@/components/triage"
import { MigrationWhatIfCard } from "@/components/migration-whatif"
import { HouseholdAsk, HouseholdBadge, HouseholdProvider } from "@/components/household"
import { HomeHealthStrip } from "@/components/home-health-strip"
import { EvidenceActions } from "@/components/evidence"
import {
  Combobox,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxItem,
  ComboboxList,
} from "@/components/ui/combobox"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty"
import { Progress } from "@/components/ui/progress"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Separator } from "@/components/ui/separator"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import {
  useApi,
  type Evidence,
  type ExplainLanguages,
  type Explanation,
  type HomeDetail,
  type HomeRow,
  type Incident,
  type Lang,
} from "@/lib/api"
import { explainLabels, kindLabelKey, severityLabelKey, type LabelLang } from "@/lib/explain-labels"
import { ACTION_LABEL, CAP_LABEL, CHECK_LABEL, STATUS_ORDER, ago, fmtTime, fmtTimeSec, incidentLabel, pct } from "@/lib/format"
import { usePageTitle } from "@/lib/use-page-title"
import { cn } from "@/lib/utils"

const LANGS: { value: Lang; label: string }[] = [
  { value: "en", label: "English" },
  { value: "hi", label: "हिन्दी" },
  { value: "ta", label: "தமிழ்" },
]

export function HomeIndex() {
  usePageTitle("Home")
  const homes = useApi<{ homes: HomeRow[] }>("/v1/homes")
  if (homes.error) return <ApiError error={homes.error} />
  if (!homes.data) return <PageSkeleton />
  const first = [...homes.data.homes].sort(
    (a, b) =>
      STATUS_ORDER[a.status] - STATUS_ORDER[b.status] ||
      b.open_incidents - a.open_incidents ||
      b.open_notices - a.open_notices
  )[0]
  return first ? <Navigate to={`/homes/${first.home_id}`} replace /> : <Navigate to="/fleet" replace />
}

/** Search by home or building; type to filter, arrow keys to move, Enter to open. */
function HomePicker({ homeId }: { homeId: string }) {
  const navigate = useNavigate()
  const homes = useApi<{ homes: HomeRow[] }>("/v1/homes")
  const items = React.useMemo(
    () => [...(homes.data?.homes ?? [])].sort((a, b) => a.home_id.localeCompare(b.home_id)),
    [homes.data]
  )
  const selected = items.find((h) => h.home_id === homeId) ?? null
  return (
    <Combobox
      items={items}
      value={selected}
      onValueChange={(h) => h && navigate(`/homes/${h.home_id}`)}
      itemToStringLabel={(h) => h.home_id}
      isItemEqualToValue={(a, b) => a.home_id === b.home_id}
      filter={(h, q) => {
        const t = q.trim().toLowerCase()
        return !t || h.home_id.toLowerCase().includes(t) || (h.building_id ?? "stand-alone").toLowerCase().includes(t)
      }}
    >
      <ComboboxInput
        placeholder="Search home or building"
        aria-label="Choose a home: search by home or building"
        className="w-full font-mono sm:w-64"
      />
      <ComboboxContent className="min-w-80">
        <ComboboxEmpty>No home matches.</ComboboxEmpty>
        <ComboboxList>
          {(h: HomeRow) => (
            <ComboboxItem key={h.home_id} value={h} className="whitespace-nowrap">
              <span className="font-mono">{h.home_id}</span>
              <span className="text-muted-foreground">{h.building_id ?? "stand-alone"}</span>
              {h.status !== "ok" && h.status !== "info" ? <StatusBadge status={h.status} className="mr-5 ml-auto" /> : null}
            </ComboboxItem>
          )}
        </ComboboxList>
      </ComboboxContent>
    </Combobox>
  )
}

function Stat({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1">
      <Eyebrow>{label}</Eyebrow>
      <span className="font-mono text-[14px]">{children}</span>
    </div>
  )
}

function HomeHeader({ home }: { home: HomeDetail }) {
  const clock = useFleetClock()
  const hb = home.heartbeat
  // A home that only saw notices from a transmitter is linked, not attacked, unless that campaign is confirmed.
  const onlyNotices = home.incidents.every((i) => i.kind === "notice")
  const campaignVariant = onlyNotices && !home.notice_in_confirmed_campaign ? "notice" : "critical"
  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-4 pt-4">
        <div className="flex flex-col gap-2">
          <Eyebrow>{home.building_id ? `Building ${home.building_id}` : "Stand-alone home"} · simulated</Eyebrow>
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="font-display text-[34px] leading-none sm:text-[44px]">{home.home_id}</h1>
            <StatusBadge status={home.status} className="h-7 px-3 text-[12.5px]" />
          </div>
        </div>
        <HomePicker homeId={home.home_id} />
      </div>
    <Card size="sm">
      <CardContent className="flex flex-wrap items-center gap-x-8 gap-y-4">
        <Stat label="Building">{home.building_id ?? "stand-alone"}</Stat>
        <Stat label="Open / all incidents">
          {home.open_incidents} / {home.incident_count - home.notice_count}
        </Stat>
        <Stat label="To confirm">
          {home.open_notices}
          {home.notice_count > home.open_notices ? (
            <span className="text-muted-foreground"> ({home.notice_count} in all)</span>
          ) : null}
        </Stat>
        <Stat label="Witnesses online">
          {hb ? `${hb.witnesses_online}${home.witnesses_total ? ` of ${home.witnesses_total}` : ""}` : "—"}
        </Stat>
        <Stat label="Frames (last heartbeat)">{hb ? hb.frames_processed.toLocaleString("en-US") : "—"}</Stat>
        <Stat label="CPU / memory">{hb ? `${hb.cpu_pct}% / ${hb.mem_mb} MB` : "—"}</Stat>
        <Stat label="Last report">{ago(home.last_seen, clock)}</Stat>
        <div className="flex flex-wrap items-center gap-2 xl:ml-auto">
          {home.campaign_ids.map((c) => (
            <Badge key={c} variant={campaignVariant} render={<Link to={`/campaigns#${c}`} />}>
              {campaignVariant === "notice" ? "Same transmitter as campaign" : "Part of campaign"}{" "}
              <span className="font-mono">{c}</span>
            </Badge>
          ))}
        </div>
      </CardContent>
    </Card>
    </div>
  )
}

function IncidentTimeline({
  incidents,
  selected,
  onSelect,
}: {
  incidents: Incident[]
  selected: string | null
  onSelect: (id: string) => void
}) {
  return (
    <div className="flex flex-col">
      {incidents.map((i, idx) => {
        const active = i.event_id === selected
        return (
          <div key={i.event_id} className={cn("rounded-2xl", active && "bg-accent")}>
          <button
            type="button"
            onClick={() => onSelect(i.event_id)}
            aria-pressed={active}
            className={cn(
              "grid grid-cols-[4.5rem_1rem_1fr] gap-x-2 rounded-2xl px-2.5 py-2.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/50",
              "w-full",
              active ? "" : "hover:bg-muted"
            )}
          >
            <span className="flex flex-col font-mono text-[12px]">
              <span>{fmtTimeSec(i.ts)}</span>
              <span className="text-muted-foreground">{fmtTime(i.ts).split(" ").slice(0, 2).join(" ")}</span>
            </span>
            <span className="relative flex justify-center">
              <span
                className={cn(
                  "mt-1 size-2.5 rounded-full ring-2 ring-card",
                  i.kind === "alarm"
                    ? "bg-critical"
                    : i.kind === "warning"
                      ? "bg-warning"
                      : i.kind === "notice"
                        ? "border-[1.5px] border-dashed border-foreground/60 bg-card"
                        : "bg-foreground/30"
                )}
              />
              {idx < incidents.length - 1 ? <span className="absolute top-4 bottom-[-0.75rem] w-px bg-border" /> : null}
            </span>
            <span className="flex min-w-0 flex-col gap-1">
              <span className="flex flex-wrap items-center gap-2">
                <span className="font-semibold">{incidentLabel(i)}</span>
                <KindBadge kind={i.kind} />
                {i.escalated ? <Badge variant="critical">Escalated to alarm</Badge> : null}
                <DeliveredLateBadge item={i} />
                <TriageBadge incident={i} />
                <HouseholdBadge incident={i} />
                <span className="ml-auto font-mono text-muted-foreground">score {pct(i.score)}</span>
              </span>
              <span className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[12px] text-muted-foreground">
                <span>"{i.ssid}"</span>
                <Mono>{i.subject_bssid}</Mono>
                {i.bssid_cloned ? <Badge variant="critical">BSSID cloned</Badge> : <Badge variant="outline">Different BSSID</Badge>}
                <span>
                  heard by {i.witnesses_heard.length}/{i.witnesses_total}
                </span>
                <span>{(i.time_to_detect_ms / 1000).toFixed(1)} s to detect</span>
                <span>{i.advertised_security}</span>
              </span>
            </span>
          </button>
          {active ? (
            <TriageActions incident={i} className="pr-2.5 pb-2.5 pl-[calc(4.5rem+1rem+1.75rem)]" />
          ) : null}
          {active ? <HouseholdAsk incident={i} className="pr-2.5 pb-2.5 pl-[calc(4.5rem+1rem+1.75rem)]" /> : null}
          </div>
        )
      })}
    </div>
  )
}

function WitnessRoster({ incident, known }: { incident: Incident; known: string[] }) {
  const heard = new Set(incident.witnesses_heard)
  const named = Array.from(new Set([...known, ...incident.witnesses_heard])).sort((a, b) =>
    a === "gw" ? -1 : b === "gw" ? 1 : a.localeCompare(b)
  )
  const unnamed = Math.max(0, incident.witnesses_total - named.length)
  return (
    <div className="flex flex-wrap gap-2">
      {named.map((w) => {
        const h = heard.has(w)
        return (
          <div
            key={w}
            className={cn(
              "flex items-center gap-1.5 rounded-full border px-3 py-1.5",
              h ? "border-transparent bg-signal/10 text-foreground" : "border-dashed border-foreground/20 text-muted-foreground"
            )}
          >
            <HugeiconsIcon icon={h ? Wifi01Icon : WifiError01Icon} strokeWidth={2} className={cn("size-3.5", h && "text-signal")} />
            <span className="font-mono">{w}</span>
            <span className="text-[12px] text-muted-foreground">{h ? "heard it" : "did not hear it"}</span>
          </div>
        )
      })}
      {Array.from({ length: unnamed }).map((_, k) => (
        <div key={k} className="flex items-center gap-1.5 rounded-full border border-dashed border-foreground/20 px-3 py-1.5 text-muted-foreground">
          <HugeiconsIcon icon={WifiError01Icon} strokeWidth={2} className="size-3.5" />
          <span className="text-[12px]">other witness, did not hear it</span>
        </div>
      ))}
    </div>
  )
}

function EvidenceTable({ evidence, notice }: { evidence: Evidence[]; notice: boolean }) {
  const byWitness = evidence.reduce<Record<string, Evidence[]>>((acc, e) => {
    ;(acc[e.witness_id] ??= []).push(e)
    return acc
  }, {})
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead className="w-20">Witness</TableHead>
          <TableHead>Check</TableHead>
          <TableHead>Observed</TableHead>
          <TableHead>Expected (learned profile)</TableHead>
          <TableHead className="w-32">Weight</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {Object.entries(byWitness).map(([w, items]) =>
          items.map((e, k) => (
            <TableRow key={`${w}-${k}`}>
              <TableCell className="align-top font-mono font-medium">{k === 0 ? w : ""}</TableCell>
              <TableCell className="align-top">
                <div className="flex flex-col">
                  <span>{CHECK_LABEL[e.check] ?? e.check}</span>
                  <Mono className="text-[11px] text-muted-foreground">{e.check}</Mono>
                </div>
              </TableCell>
              <TableCell className={cn("align-top font-mono whitespace-normal", notice ? "text-foreground" : "text-critical")}>
                {e.observed}
              </TableCell>
              <TableCell className="align-top font-mono whitespace-normal text-muted-foreground">{e.expected}</TableCell>
              <TableCell className="align-top">
                <div className="flex items-center gap-2">
                  <Progress value={e.weight * 100} className="w-16" aria-label="Evidence weight" />
                  <span className="font-mono">{e.weight.toFixed(2)}</span>
                </div>
              </TableCell>
            </TableRow>
          ))
        )}
      </TableBody>
    </Table>
  )
}

function ExplanationCard({ eventId, label }: { eventId: string | null; label: string }) {
  const [lang, setLang] = React.useState<Lang>("en")
  const ex = useApi<Explanation>(eventId ? `/v1/explain/${eventId}?lang=${lang}` : null)
  const langs = useApi<ExplainLanguages>("/v1/explain/languages")
  const machine = (langs.data?.languages ?? []).filter((l) => l.source === "machine_translation")
  const machineItems = machine.map((l) => ({ value: l.code, label: `${l.native_name} · ${l.name}` }))
  const isTemplate = LANGS.some((l) => l.value === lang)
  const e = ex.data
  // headings follow a template language (en, hi, ta); a machine-translated explanation keeps English headings
  const labels = explainLabels(e?.source === "template" ? e.lang : "en")
  const t = labels.t
  const local = labels.lang !== "en"
  return (
    <Card>
      <CardHeader>
        <CardTitle>Plain-language explanation</CardTitle>
        <CardDescription>
          Built from this event's own fields with fixed templates. {label}
        </CardDescription>
        <div className="flex flex-wrap items-center gap-2 pt-2">
            <ToggleGroup
              size="sm"
             
              value={isTemplate ? [lang] : []}
              onValueChange={(v) => v[0] && setLang(v[0] as Lang)}
              aria-label="Explanation language"
            >
              {LANGS.map((l) => (
                <ToggleGroupItem key={l.value} value={l.value} aria-label={l.label}>
                  {l.label}
                </ToggleGroupItem>
              ))}
            </ToggleGroup>
            {machine.length ? (
              <Select
                items={machineItems}
                value={isTemplate ? null : lang}
                onValueChange={(v) => v && setLang(v)}
              >
                <SelectTrigger size="sm" aria-label="Machine-translated languages">
                  <SelectValue placeholder="More languages" />
                </SelectTrigger>
                <SelectContent>
                  <SelectGroup>
                    <SelectLabel>Machine translated</SelectLabel>
                    {machineItems.map((l) => (
                      <SelectItem key={l.value} value={l.value}>
                        {l.label}
                      </SelectItem>
                    ))}
                  </SelectGroup>
                </SelectContent>
              </Select>
            ) : null}
        </div>
      </CardHeader>
      <CardContent>
        {!eventId ? (
          <span className="text-muted-foreground">No event to explain.</span>
        ) : ex.error ? (
          <span className="text-critical">{ex.error.message}</span>
        ) : !e ? (
          <div className="flex flex-col gap-2">
            <Skeleton className="h-5 w-1/2" />
            <Skeleton className="h-16" />
            <Skeleton className="h-16" />
          </div>
        ) : (
          <div lang={e.lang} className="flex flex-col gap-3.5 text-[14px] leading-relaxed">
            {e.translation_withheld ? (
              <Alert lang="en">
                <AlertTitle>Translation withheld, showing English</AlertTitle>
                <AlertDescription>{e.withheld_reason}</AlertDescription>
              </Alert>
            ) : null}
            <div className="flex flex-wrap items-center gap-2">
              {/* Nunito has no Devanagari or Tamil: Hindi and Tamil titles use the sans stack (IBM Plex Sans
                  Devanagari, Noto Sans Tamil) at a weight that is loaded */}
              <span className={cn("text-[20px] leading-tight", local ? "font-sans font-medium" : "font-display")}>
                {e.title}
              </span>
              <span lang={labels.lang} className="contents">
                {e.kind ? (
                  <KindBadge kind={e.kind} label={t[kindLabelKey(e.kind)]} />
                ) : (
                  <StatusBadge status={e.severity} label={t[severityLabelKey(e.severity)]} />
                )}
              </span>
              {e.source === "machine_translation" ? (
                <Badge variant="outline" lang="en">
                  Machine translated
                </Badge>
              ) : null}
            </div>
            <Section heading={t.what_happened} lang={labels.lang}>{e.what_happened}</Section>
            <Section heading={t.what_it_means} lang={labels.lang}>{e.what_it_means}</Section>
            <Section heading={t.what_to_do} lang={labels.lang}>{e.what_to_do}</Section>
            {e.steps.length ? (
              <ol className="flex list-decimal flex-col gap-1 rounded-2xl bg-muted py-3 pr-4 pl-8">
                {e.steps.map((s) => (
                  <li key={s}>{s}</li>
                ))}
              </ol>
            ) : null}
            <Section heading={t.urgency} lang={labels.lang}>
              <span className={e.kind === "alarm" ? "font-semibold text-critical" : "font-medium"}>{e.urgency}</span>
            </Section>
            {e.evidence.length ? (
              <Section heading={t.evidence} lang={labels.lang}>
                <ul className="flex flex-col gap-1">
                  {e.evidence.map((line) => (
                    <li key={line} className="border-l-2 border-signal/60 pl-3">
                      {line}
                    </li>
                  ))}
                </ul>
              </Section>
            ) : null}
            {e.check_notes?.length ? (
              <Section heading={t.check_notes} lang={labels.lang}>
                <ul className="flex flex-col gap-1">
                  {e.check_notes.map((note) => (
                    <li key={note} className="border-l-2 border-foreground/15 pl-3 text-muted-foreground">
                      {note}
                    </li>
                  ))}
                </ul>
              </Section>
            ) : null}
            <Separator />
            <span className="text-[12px] text-muted-foreground">
              {e.source === "machine_translation" ? (
                <span lang="en">
                  Machine translated from the English template; every identifier and number was checked to be unchanged.{" "}
                </span>
              ) : null}
              <span lang={labels.lang}>{t.fields_used}</span> <Mono className="text-[11px]">{e.fields_used.join(", ")}</Mono>
            </span>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function Section({ heading, lang, children }: { heading: string; lang: LabelLang; children: React.ReactNode }) {
  // Devanagari and Tamil faces are loaded at 400 and 500 only: 500 rather than a synthesised 600
  return (
    <div className="flex flex-col gap-0.5">
      <span className={cn("text-[12px] text-muted-foreground", lang === "en" ? "font-semibold" : "font-medium")} lang={lang}>
        {heading}
      </span>
      <div>{children}</div>
    </div>
  )
}

function CapCell({ on }: { on: boolean }) {
  return on ? (
    <HugeiconsIcon icon={CheckmarkCircle02Icon} strokeWidth={2} className="mx-auto size-3.5 text-ok" aria-label="yes" />
  ) : (
    <HugeiconsIcon icon={MinusSignIcon} strokeWidth={2} className="mx-auto size-3.5 text-muted-foreground/60" aria-label="no" />
  )
}

function DevicesCard({ home }: { home: HomeDetail }) {
  const rep = home.readiness
  const caps = Object.keys(CAP_LABEL)
  return (
    <Card className="min-w-0 xl:col-span-8">
      <CardHeader>
        <CardTitle>Device readiness</CardTitle>
        <CardDescription>
          {rep
            ? `Capabilities each client announced in its association request. Report of ${fmtTime(rep.ts)} UTC.`
            : "No readiness report received for this home."}
        </CardDescription>
      </CardHeader>
      <CardContent>
        {rep ? (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Device</TableHead>
                <TableHead>Model</TableHead>
                <TableHead className="text-center">Wi-Fi</TableHead>
                {caps.map((c) => (
                  <TableHead key={c} className="text-center font-mono text-[11px]">
                    {CAP_LABEL[c]}
                  </TableHead>
                ))}
                <TableHead>Verdict</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {[...rep.devices]
                .sort((a, b) => ["legacy", "needs_transition", "wpa3_ready"].indexOf(a.verdict) - ["legacy", "needs_transition", "wpa3_ready"].indexOf(b.verdict))
                .map((d) => (
                  <TableRow key={d.device_id}>
                    <TableCell className="font-mono">{d.device_id}</TableCell>
                    <TableCell>
                      <span className="font-medium">{d.vendor}</span> <span className="text-muted-foreground">{d.model_hint}</span>
                    </TableCell>
                    <TableCell className="text-center font-mono">{d.wifi_gen}</TableCell>
                    {caps.map((c) => (
                      <TableCell key={c}>
                        <CapCell on={d.caps[c]} />
                      </TableCell>
                    ))}
                    <TableCell>
                      <VerdictBadge verdict={d.verdict} />
                    </TableCell>
                  </TableRow>
                ))}
            </TableBody>
          </Table>
        ) : null}
      </CardContent>
    </Card>
  )
}

function PlanCard({ home, onExplain }: { home: HomeDetail; onExplain: (id: string) => void }) {
  const rep = home.readiness
  if (!rep) {
    return (
      <Card className="xl:col-span-4">
        <CardHeader>
          <CardTitle>Migration plan</CardTitle>
        </CardHeader>
        <CardContent className="text-muted-foreground">No readiness report yet.</CardContent>
      </Card>
    )
  }
  const ready = rep.devices.filter((d) => d.verdict === "wpa3_ready").length
  return (
    <Card className="self-start xl:col-span-4">
      <CardHeader>
        <CardTitle>Migration plan</CardTitle>
        <CardDescription>
          Ordered steps to reach WPA3-only, from the gateway's readiness report. Transition Disable comes last: once every
          device supports WPA3, devices then refuse a WPA2 copy of the network.
        </CardDescription>
        <CardAction>
          <Button size="sm" variant="secondary" onClick={() => onExplain(rep.event_id)}>
            Explain plan
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap items-end gap-6">
          <div className="flex flex-col">
            <Eyebrow>Readiness score</Eyebrow>
            <span className="font-display text-[44px] leading-none">
              {rep.home_score}
              <span className="text-[18px] text-muted-foreground"> / 100</span>
            </span>
          </div>
          <Stat label="Mode">{rep.security_mode}</Stat>
          <Stat label="WPA3 ready">
            {ready} of {rep.devices.length}
          </Stat>
        </div>
        <Progress value={rep.home_score} aria-label="Readiness score" />
        {rep.plan.length ? (
          <ol className="flex flex-col gap-2">
            {rep.plan.map((p) => (
              <li key={p.step} className="grid grid-cols-[1.75rem_1fr] gap-2">
                <span className="flex size-6 items-center justify-center rounded-full bg-primary font-display text-[12px] text-primary-foreground">
                  {p.step}
                </span>
                <span className="flex flex-col">
                  <span className="font-medium">{ACTION_LABEL[p.action] ?? p.action}</span>
                  <span className="text-muted-foreground">{p.detail}</span>
                </span>
              </li>
            ))}
          </ol>
        ) : (
          <span className="text-ok">No steps left: the home can run WPA3-only.</span>
        )}
      </CardContent>
    </Card>
  )
}

export function HomePage() {
  const { homeId = "" } = useParams()
  const [params, setParams] = useSearchParams()
  usePageTitle(homeId ? `Home ${homeId}` : "Home")
  const home = useApi<HomeDetail>(`/v1/homes/${encodeURIComponent(homeId)}`, { live: true })

  if (home.error) return <ApiError error={home.error} />
  if (!home.data || home.data.home_id !== homeId) return <PageSkeleton />
  const h = home.data
  const requested = params.get("event")
  const selectedIncident = h.incidents.find((i) => i.event_id === requested) ?? h.incidents[0]
  const explainId = requested ?? h.incidents[0]?.event_id ?? h.readiness?.event_id ?? null
  const select = (id: string) => setParams({ event: id }, { replace: true })
  const explainLabel =
    explainId && explainId === h.readiness?.event_id
      ? "Showing the readiness report."
      : selectedIncident && explainId === selectedIncident.event_id
        ? `Showing the ${incidentLabel(selectedIncident).toLowerCase()} of ${fmtTime(selectedIncident.ts)} UTC.`
        : ""

  return (
    <div className="flex flex-col gap-4">
      <HomeHeader home={h} />
      <HomeHealthStrip homeId={h.home_id} />
      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-12">
        <div className="flex min-w-0 flex-col gap-4 xl:col-span-7">
          <Card>
            <CardHeader>
              <CardTitle>Incident timeline</CardTitle>
              <CardDescription>
                Evil twins, downgrade attempts and same-name networks to confirm, newest first. A notice ("To confirm") is a new
                network with this home's name and no sign of harm. Select one to see its evidence and to triage it.
              </CardDescription>
              <CardAction>
                <Badge variant="secondary" className="font-mono">{h.incidents.length}</Badge>
              </CardAction>
            </CardHeader>
            <CardContent>
              {h.incidents.length ? (
                <HouseholdProvider homeId={h.home_id}>
                  <IncidentTimeline incidents={h.incidents} selected={selectedIncident?.event_id ?? null} onSelect={select} />
                </HouseholdProvider>
              ) : (
                <Empty>
                  <EmptyHeader>
                    <EmptyTitle>No incidents</EmptyTitle>
                    <EmptyDescription>No witness in this home has reported a twin or a downgrade.</EmptyDescription>
                  </EmptyHeader>
                </Empty>
              )}
            </CardContent>
          </Card>
          {selectedIncident ? (
            <Card>
              <CardHeader>
                <CardTitle>Evidence behind the decision</CardTitle>
                <CardDescription>
                  Each witness compares what it heard with the profile it learned for this home. Transmitter fingerprint{" "}
                  <Mono>{selectedIncident.attacker_fp}</Mono>, decision score {pct(selectedIncident.score)}.
                  {selectedIncident.kind === "notice"
                    ? selectedIncident.escalated
                      ? " This notice escalated: the same BSSID later raised an alarm in this home."
                      : " This is a notice: no evidence of harm (spoofed disconnects, captured clients, copied beacons) yet."
                    : null}
                </CardDescription>
                <EvidenceActions eventId={selectedIncident.event_id} className="pt-1" />
              </CardHeader>
              <CardContent className="flex flex-col gap-3">
                <WitnessRoster incident={selectedIncident} known={h.witnesses_seen} />
                <EvidenceTable evidence={selectedIncident.evidence} notice={selectedIncident.kind === "notice"} />
              </CardContent>
            </Card>
          ) : null}
        </div>
        <div className="flex min-w-0 flex-col gap-4 xl:col-span-5">
          <AllowlistCard home={h} />
          <ExplanationCard eventId={explainId} label={explainLabel} />
        </div>
      </div>
      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-12">
        <DevicesCard home={h} />
        <PlanCard home={h} onExplain={select} />
      </div>
      <MigrationWhatIfCard homeId={h.home_id} />
    </div>
  )
}
