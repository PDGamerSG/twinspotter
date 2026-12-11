import * as React from "react"
import { toast } from "sonner"

import { ApiError, Eyebrow, Mono, PageHeader, PageSkeleton } from "@/components/status"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import {
  Combobox,
  ComboboxContent,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxItem,
  ComboboxList,
} from "@/components/ui/combobox"
import { Popover, PopoverContent, PopoverDescription, PopoverHeader, PopoverTitle, PopoverTrigger } from "@/components/ui/popover"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { useApi, type HomeRow } from "@/lib/api"
import { fmtTime } from "@/lib/format"
import {
  CATEGORY_LABEL,
  PERSONAL_LABEL,
  TYPE_TITLE,
  downloadExport,
  postErase,
  type EraseCounts,
  type EraseReceipt,
  type EraseResult,
  type EventType,
  type Manifest,
  type PersonalData,
  type RetentionStatus,
} from "@/lib/privacy"
import { usePageTitle } from "@/lib/use-page-title"

const PERSONAL_VARIANT: Record<PersonalData, "info" | "warning" | "secondary" | "outline"> = {
  pseudonymous: "info",
  clear_identifier: "warning",
  household_attribute: "secondary",
  technical: "outline",
}

function days(n: number) {
  return `${Number.isInteger(n) ? n : n.toFixed(1)} day${n === 1 ? "" : "s"}`
}

function FieldsCard({ manifest }: { manifest: Manifest }) {
  const [type, setType] = React.useState<EventType>("twin_detected")
  const group = manifest.event_types.find((t) => t.type === type) ?? manifest.event_types[0]
  return (
    <Card className="min-w-0">
      <CardHeader>
        <CardTitle>What leaves the home</CardTitle>
        <CardDescription>
          Every field of every event a gateway sends, generated from the event contract. A field the contract adds without
          a privacy category fails the build's tests, so this table cannot fall behind.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <ToggleGroup size="sm" value={[type]} onValueChange={(v) => v[0] && setType(v[0] as EventType)} aria-label="Event type">
            {manifest.event_types.map((t) => (
              <ToggleGroupItem key={t.type} value={t.type}>
                {TYPE_TITLE[t.type]}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
          <span className="text-[12.5px] text-muted-foreground">
            Kept {days(group.retention.days)}
            {group.retention.keeps_latest_per_home ? ", plus the newest report of each home" : ""}
          </span>
        </div>
        <div className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Field</TableHead>
                <TableHead>Category</TableHead>
                <TableHead>Personal data</TableHead>
                <TableHead>Leaves as</TableHead>
                <TableHead className="min-w-72">Purpose</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {group.fields.map((f) => (
                <TableRow key={f.field}>
                  <TableCell className="align-top">
                    <Mono>{f.field}</Mono>
                    <div className="text-[11.5px] text-muted-foreground">{f.type}</div>
                  </TableCell>
                  <TableCell className="align-top text-[12.5px]">{CATEGORY_LABEL[f.category] ?? f.category}</TableCell>
                  <TableCell className="align-top">
                    <Badge variant={PERSONAL_VARIANT[f.personal_data]} title={manifest.personal_data[f.personal_data]}>
                      {PERSONAL_LABEL[f.personal_data]}
                    </Badge>
                  </TableCell>
                  <TableCell className="align-top">
                    <Badge variant={f.leaves_home_as === "hashed" ? "ok" : "outline"}>
                      {f.leaves_home_as === "hashed" ? "Hashed" : "Clear"}
                    </Badge>
                  </TableCell>
                  <TableCell className="align-top text-[12.5px] whitespace-normal">{f.purpose}</TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
        <p className="text-[12px] text-muted-foreground">
          Visible to: {group.fields[0]?.visible_to.join(" ")} Recipients beyond operations staff are listed below.
        </p>
      </CardContent>
    </Card>
  )
}

function ListCard({ title, description, items }: { title: string; description?: string; items: string[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        {description ? <CardDescription>{description}</CardDescription> : null}
      </CardHeader>
      <CardContent>
        <ul className="flex flex-col divide-y divide-border text-[13px]">
          {items.map((t) => (
            <li key={t} className="py-2 first:pt-0 last:pb-0">
              {t}
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  )
}

function RetentionCard({ retention }: { retention: RetentionStatus }) {
  const last = retention.last_run
  return (
    <Card>
      <CardHeader>
        <CardTitle>Retention, enforced</CardTitle>
        <CardDescription>
          The store deletes each event type outside its window after every ingest and on a timer. {retention.reference}
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Event type</TableHead>
              <TableHead>Kept</TableHead>
              <TableHead className="min-w-64">Why</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {(Object.keys(retention.event_types) as EventType[]).map((t) => {
              const r = retention.event_types[t]
              return (
                <TableRow key={t}>
                  <TableCell className="align-top">{TYPE_TITLE[t]}</TableCell>
                  <TableCell className="align-top font-mono text-[12.5px] whitespace-nowrap">
                    {days(r.days)}
                    {r.keeps_latest_per_home ? " + newest" : ""}
                  </TableCell>
                  <TableCell className="align-top text-[12.5px] whitespace-normal">
                    {r.reason} <span className="font-mono text-[11.5px] text-muted-foreground">{r.env}</span>
                  </TableCell>
                </TableRow>
              )
            })}
          </TableBody>
        </Table>
        <div className="flex flex-col gap-1 text-[12.5px]">
          <Eyebrow>Last run</Eyebrow>
          {last ? (
            <span>
              {fmtTime(last.ran_at)} UTC, counted back from <Mono>{fmtTime(last.reference)}</Mono>: deleted{" "}
              <span className="font-mono">{last.total}</span> events
              {last.deleted.triage ? `, ${last.deleted.triage} triage rows` : ""}
              {last.deleted.translations ? `, ${last.deleted.translations} cached translations` : ""}.
            </span>
          ) : (
            <span className="text-muted-foreground">Not run yet in this process.</span>
          )}
          {retention.replay ? <span className="text-muted-foreground">{retention.replay.note}</span> : null}
        </div>
      </CardContent>
    </Card>
  )
}

function TablesCard({ manifest }: { manifest: Manifest }) {
  return (
    <Card className="min-w-0">
      <CardHeader>
        <CardTitle>What the fleet stores</CardTitle>
        <CardDescription>Every table in the database, read from the database itself.</CardDescription>
      </CardHeader>
      <CardContent className="overflow-x-auto">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Table</TableHead>
              <TableHead className="min-w-56">Holds</TableHead>
              <TableHead className="min-w-56">Kept</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {manifest.stored_tables.map((t) => (
              <TableRow key={t.table}>
                <TableCell className="align-top">
                  <Mono>{t.table}</Mono>
                  {!t.described ? (
                    <Badge variant="warning" className="ml-2">
                      Not described
                    </Badge>
                  ) : null}
                </TableCell>
                <TableCell className="align-top text-[12.5px] whitespace-normal">
                  {t.purpose}
                  <div className="mt-1 font-mono text-[11px] text-muted-foreground">
                    {t.columns.map((c) => c.name).join(", ")}
                  </div>
                </TableCell>
                <TableCell className="align-top text-[12.5px] whitespace-normal">{t.retention}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </CardContent>
    </Card>
  )
}

function RecipientsCard({ manifest }: { manifest: Manifest }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>Who can see it</CardTitle>
        <CardDescription>There are no other recipients. Switched-off ones receive nothing.</CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="flex flex-col divide-y divide-border text-[13px]">
          {manifest.recipients.map((r) => (
            <li key={r.who} className="flex items-start justify-between gap-3 py-2 first:pt-0 last:pb-0">
              <span>
                <span className="font-medium">{r.who}</span>
                <span className="block text-muted-foreground">{r.how}</span>
              </span>
              <Badge variant={r.enabled ? "secondary" : "outline"}>{r.enabled ? "On here" : "Off here"}</Badge>
            </li>
          ))}
        </ul>
      </CardContent>
    </Card>
  )
}

function Counts({ counts }: { counts: EraseCounts }) {
  const byType = Object.entries(counts.events_by_type)
    .map(([t, n]) => `${n} ${TYPE_TITLE[t as EventType]?.toLowerCase() ?? t}`)
    .join(", ")
  return (
    <span>
      <span className="font-mono">{counts.events}</span> events{byType ? ` (${byType})` : ""},{" "}
      <span className="font-mono">{counts.triage}</span> triage rows (
      <span className="font-mono">{counts.allowlist_entries}</span> on the allowlist),{" "}
      <span className="font-mono">{counts.translations}</span> cached translations
      {counts.household_prompts !== undefined ? (
        <>
          , <span className="font-mono">{counts.household_prompts}</span> household links
        </>
      ) : null}
    </span>
  )
}

function EraseButton({ homeId, readOnly, onDone }: { homeId: string; readOnly: boolean; onDone: (r: EraseResult) => void }) {
  const [open, setOpen] = React.useState(false)
  const [busy, setBusy] = React.useState(false)
  const run = async () => {
    setOpen(false)
    setBusy(true)
    try {
      const r = await postErase(homeId, readOnly)
      onDone(r)
      if (r.erased) toast.success(`Erased ${homeId}`, { description: "An erase receipt was written." })
      else toast(`Dry run for ${homeId}`, { description: "Nothing was deleted." })
    } catch (e) {
      toast.error("Erase failed", { description: (e as Error).message })
    } finally {
      setBusy(false)
    }
  }
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger render={<Button size="sm" variant="secondary" disabled={busy} />}>
        {readOnly ? "Erase (dry run)" : "Erase"}
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80">
        <PopoverHeader>
          <PopoverTitle>{readOnly ? `Dry run: erase ${homeId}` : `Erase ${homeId}?`}</PopoverTitle>
          <PopoverDescription>
            {readOnly
              ? "This public demo is read-only. You will see what would be deleted; nothing changes."
              : "Deletes every event, triage row (and so the allowlist) and cached translation held for this home, and writes an erase receipt with counts. This cannot be undone."}
          </PopoverDescription>
        </PopoverHeader>
        <div className="flex justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button size="sm" variant={readOnly ? "default" : "destructive"} onClick={run}>
            {readOnly ? "Run dry run" : "Erase"}
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  )
}

function HomeDataCard({ readOnly }: { readOnly: boolean }) {
  const homes = useApi<{ homes: HomeRow[] }>("/v1/homes")
  const items = React.useMemo(
    () => [...(homes.data?.homes ?? [])].sort((a, b) => a.home_id.localeCompare(b.home_id)),
    [homes.data]
  )
  const [selected, setSelected] = React.useState<HomeRow | null>(null)
  const home = selected ?? items[0] ?? null
  const [result, setResult] = React.useState<EraseResult | null>(null)
  const [exporting, setExporting] = React.useState(false)
  const receipts = useApi<{ erasures: EraseReceipt[] }>(result?.erased ? `/v1/privacy/erasures?r=${result.receipt?.receipt_id}` : "/v1/privacy/erasures")

  const doExport = async () => {
    if (!home) return
    setExporting(true)
    try {
      const size = await downloadExport(home.home_id)
      toast.success(`Exported ${home.home_id}`, { description: `${(size / 1024).toFixed(1)} KB of JSON downloaded.` })
    } catch (e) {
      toast.error("Export failed", { description: (e as Error).message })
    } finally {
      setExporting(false)
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>One home's data: export and erase</CardTitle>
        <CardDescription>
          Export downloads everything the fleet holds for a home as one JSON file. Erase deletes it and keeps a receipt
          with counts only. Both are rate-limited.
        </CardDescription>
        {readOnly ? (
          <CardAction>
            <Badge variant="notice">Read-only demo: erase is a dry run</Badge>
          </CardAction>
        ) : null}
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <Combobox
            items={items}
            value={home}
            onValueChange={(h) => {
              setSelected(h)
              setResult(null)
            }}
            itemToStringLabel={(h) => h.home_id}
            isItemEqualToValue={(a, b) => a.home_id === b.home_id}
            filter={(h, q) => !q.trim() || h.home_id.toLowerCase().includes(q.trim().toLowerCase())}
          >
            <ComboboxInput placeholder="Search home" aria-label="Choose a home" className="w-full font-mono sm:w-56" />
            <ComboboxContent className="min-w-64">
              <ComboboxEmpty>No home matches.</ComboboxEmpty>
              <ComboboxList>
                {(h: HomeRow) => (
                  <ComboboxItem key={h.home_id} value={h}>
                    <span className="font-mono">{h.home_id}</span>
                    <span className="text-muted-foreground">{h.building_id ?? "stand-alone"}</span>
                  </ComboboxItem>
                )}
              </ComboboxList>
            </ComboboxContent>
          </Combobox>
          <Button size="sm" onClick={doExport} disabled={!home || exporting}>
            {exporting ? "Exporting…" : "Export JSON"}
          </Button>
          {home ? <EraseButton homeId={home.home_id} readOnly={readOnly} onDone={setResult} /> : null}
        </div>
        {result ? (
          <Alert variant={result.erased ? "default" : undefined}>
            <AlertTitle>{result.erased ? `Erased ${result.home_id}` : `Dry run for ${result.home_id}: nothing was deleted`}</AlertTitle>
            <AlertDescription>
              <p>
                {result.erased ? "Deleted " : "Would delete "}
                <Counts counts={result.counts} />.
              </p>
              <p>{result.message}</p>
              <p className="text-muted-foreground">Not covered: {result.not_covered}</p>
            </AlertDescription>
          </Alert>
        ) : null}
        <div className="flex flex-col gap-1.5">
          <Eyebrow>Erase receipts</Eyebrow>
          {receipts.data?.erasures.length ? (
            <ul className="flex flex-col gap-1 text-[12.5px]">
              {receipts.data.erasures.slice(0, 10).map((r) => (
                <li key={r.receipt_id}>
                  <Mono>{r.home_id}</Mono> erased {fmtTime(r.erased_at)} UTC by {r.actor}: <Counts counts={r.counts} />
                </li>
              ))}
            </ul>
          ) : (
            <span className="text-[12.5px] text-muted-foreground">
              None{readOnly ? ": a dry run writes no receipt." : "."}
            </span>
          )}
        </div>
      </CardContent>
    </Card>
  )
}

export function PrivacyPage() {
  usePageTitle("Privacy")
  const manifest = useApi<Manifest>("/v1/privacy/manifest")
  const retention = useApi<RetentionStatus>("/v1/privacy/retention", { live: true })
  if (manifest.error) return <ApiError error={manifest.error} />
  if (!manifest.data) return <PageSkeleton />
  const m = manifest.data
  return (
    <div className="flex flex-col gap-4">
      <PageHeader
        title="Privacy"
        description="What leaves each home, how long the fleet keeps it, who can see it, and one home's export and erase. Every control on this page is enforced by the service, not only described."
      />
      <p className="max-w-4xl text-[13px] text-muted-foreground">{m.wording}</p>
      <div className="grid gap-4 lg:grid-cols-2">
        <ListCard title="Never leaves the home" items={m.never_sent} />
        <ListCard
          title="Limits"
          description="What these protections do not do."
          items={m.limits}
        />
      </div>
      <FieldsCard manifest={m} />
      <div className="grid gap-4 lg:grid-cols-2">
        {retention.data ? <RetentionCard retention={retention.data} /> : <PageSkeleton />}
        <HomeDataCard readOnly={m.read_only} />
      </div>
      <div className="grid gap-4 lg:grid-cols-[3fr_2fr]">
        <TablesCard manifest={m} />
        <RecipientsCard manifest={m} />
      </div>
    </div>
  )
}
