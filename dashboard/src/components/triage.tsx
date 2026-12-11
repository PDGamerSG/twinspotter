import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { RouterIcon } from "@hugeicons/core-free-icons"
import { toast } from "sonner"

import { Mono } from "@/components/status"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Popover, PopoverContent, PopoverDescription, PopoverHeader, PopoverTitle, PopoverTrigger } from "@/components/ui/popover"
import { Separator } from "@/components/ui/separator"
import { Textarea } from "@/components/ui/textarea"
import {
  postTriage,
  useApi,
  type HomeDetail,
  type Incident,
  type TriageInfo,
  type TriageState,
  type TriageStatus,
} from "@/lib/api"
import { RefreshContext } from "@/lib/live-context"
import { fmtTime, incidentLabel } from "@/lib/format"
import { cn } from "@/lib/utils"

const NOTE_MAX = 280

/** An action the server has not confirmed yet, or confirmed but not yet seen in a refetch. */
interface Override {
  state: TriageState
  note: string | null
  pending: boolean
  incident: Pick<Incident, "event_id" | "home_id" | "subject_bssid" | "kind">
}

interface TriageContextValue {
  /** "session" on the read-only demo: actions are kept for this browser only. */
  status: TriageStatus | undefined
  overrides: Record<string, Override>
  act: (incident: Incident, state: TriageState, note?: string | null, undo?: boolean) => Promise<void>
}

const TriageContext = React.createContext<TriageContextValue>({
  status: undefined,
  overrides: {},
  act: async () => {},
})

const sessionLine = (status: TriageStatus | undefined) =>
  status?.session_scoped ? " Saved for this browser only: the public demo is read-only." : ""

/** Holds optimistic triage state and refetches every query after an action. */
export function TriageProvider({ children }: { children: React.ReactNode }) {
  const [refresh, setRefresh] = React.useState(0)
  const [overrides, setOverrides] = React.useState<Record<string, Override>>({})
  const overridesRef = React.useRef(overrides)
  React.useEffect(() => {
    overridesRef.current = overrides
  }, [overrides])

  const act = React.useCallback(async function run(
    incident: Incident,
    state: TriageState,
    note?: string | null,
    undo?: boolean
  ): Promise<void> {
    const id = incident.event_id
    const before = overridesRef.current[id]
    const previous = before
      ? { state: before.state, note: before.note }
      : { state: incident.state, note: incident.triage?.note ?? null }
    const info = { event_id: id, home_id: incident.home_id, subject_bssid: incident.subject_bssid, kind: incident.kind }
    setOverrides((o) => ({ ...o, [id]: { state, note: note ?? null, pending: true, incident: info } }))
    try {
      const r = await postTriage(id, state, note)
      setOverrides((o) => ({ ...o, [id]: { state: r.state, note: r.note, pending: false, incident: info } }))
      setRefresh((x) => x + 1)
      // once the refetch has landed the server's state wins again
      window.setTimeout(
        () =>
          setOverrides((o) => {
            if (!o[id] || o[id].pending || o[id].state !== r.state) return o
            const rest = { ...o }
            delete rest[id]
            return rest
          }),
        8000
      )
      const label = incidentLabel(incident)
      const scope = r.session_scoped ? " Saved for this browser only: the public demo is read-only." : ""
      const text: Record<TriageState, [string, string]> = {
        known_neighbour: [
          "Marked as a known neighbour",
          `${incident.subject_bssid} is on ${incident.home_id}'s allowlist; the notice is closed.${scope}`,
        ],
        acknowledged: ["Acknowledged", `${label} in ${incident.home_id} stays open, marked as being handled.${scope}`],
        resolved: ["Resolved", `${label} in ${incident.home_id} is closed.${scope}`],
        open: ["Reopened", `${label} in ${incident.home_id} is open again.${scope}`],
      }
      const [title, description] = text[r.state]
      if (undo) {
        toast(`Undone: ${title.toLowerCase()}`, { id: `triage-undo-${id}`, description })
      } else {
        toast.success(title, {
          id: `triage-${id}`,
          description,
          duration: 10_000,
          action: {
            label: "Undo",
            onClick: () => void run(incident, previous.state, previous.note, true),
          },
        })
      }
    } catch (error) {
      setOverrides((o) => {
        const rest = { ...o }
        if (before) rest[id] = before
        else delete rest[id]
        return rest
      })
      toast.error("Triage not saved", { description: (error as Error).message })
    }
  }, [])

  const status = useApi<TriageStatus>("/v1/triage").data
  const value = React.useMemo(() => ({ status, overrides, act }), [status, overrides, act])
  return (
    <RefreshContext.Provider value={refresh}>
      <TriageContext.Provider value={value}>{children}</TriageContext.Provider>
    </RefreshContext.Provider>
  )
}

export const useTriage = () => React.useContext(TriageContext)

/** The incident's state as this browser should show it: an unconfirmed action wins over the last poll. */
export function useTriageView(incident: Incident): { state: TriageState; triage: TriageInfo | null; pending: boolean } {
  const { overrides } = useTriage()
  const o = overrides[incident.event_id]
  if (!o || (!o.pending && o.state === incident.state)) {
    return { state: incident.state, triage: incident.triage, pending: false }
  }
  return {
    state: o.state,
    triage:
      o.state === "open"
        ? null
        : { state: o.state, note: o.note, actor: "you", updated_at: "", scope: "session", suppressed: false, allowlisted_by: null },
    pending: o.pending,
  }
}

const STATE_LABEL: Record<Exclude<TriageState, "open">, string> = {
  acknowledged: "Acknowledged",
  resolved: "Resolved",
  known_neighbour: "Known neighbour",
}

/** Nothing for an open incident; otherwise what an operator decided. */
export function TriageBadge({ incident, className }: { incident: Incident; className?: string }) {
  const { state, triage, pending } = useTriageView(incident)
  if (state === "open") return null
  const variant = state === "resolved" ? "ok" : state === "acknowledged" ? "info" : "secondary"
  return (
    <Badge
      variant={variant}
      className={cn(pending && "opacity-60", className)}
      title={triage?.note ? `Note: ${triage.note}` : undefined}
    >
      {triage?.suppressed ? "Known neighbour · allowlisted" : STATE_LABEL[state]}
    </Badge>
  )
}

interface ActionSpec {
  state: TriageState
  label: string
  title: string
  description: string
  note: boolean
  primary?: boolean
}

function actionsFor(incident: Incident, state: TriageState, suppressed: boolean): ActionSpec[] {
  const home = incident.home_id
  const label = incidentLabel(incident).toLowerCase()
  if (suppressed) return []
  const known: ActionSpec = {
    state: "known_neighbour",
    label: "Known neighbour",
    title: "Mark as a known neighbour?",
    description: `Adds ${incident.subject_bssid} to ${home}'s allowlist and closes this notice. Once the allowlist syncs, the gateway stops raising notices for this BSSID. An alarm from it still overrides the allowlist.`,
    note: true,
  }
  const ack: ActionSpec = {
    state: "acknowledged",
    label: "Acknowledge",
    title: `Acknowledge this ${label}?`,
    description: "It stays open and counted, marked as being handled.",
    note: true,
  }
  const resolve: ActionSpec = {
    state: "resolved",
    label: "Resolve",
    title: `Resolve this ${label}?`,
    description: `Closes it: it leaves ${home}'s open count and status.`,
    note: true,
  }
  const canAllowlist = incident.kind === "notice" && !incident.escalated
  if (state === "open") return canAllowlist ? [{ ...known, primary: true }, ack, resolve] : [{ ...ack, primary: true }, resolve]
  if (state === "acknowledged") return canAllowlist ? [known, { ...resolve, primary: true }] : [{ ...resolve, primary: true }]
  return []
}

function ConfirmAction({
  spec,
  size,
  disabled,
  onConfirm,
}: {
  spec: ActionSpec
  size: "xs" | "sm"
  disabled: boolean
  onConfirm: (note: string | null) => void
}) {
  const { status } = useTriage()
  const [open, setOpen] = React.useState(false)
  const [note, setNote] = React.useState("")
  return (
    <Popover
      open={open}
      onOpenChange={(o) => {
        setOpen(o)
        if (!o) setNote("")
      }}
    >
      <PopoverTrigger
        render={<Button size={size} variant={spec.primary ? "default" : "secondary"} disabled={disabled} />}
      >
        {spec.label}
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80">
        <PopoverHeader>
          <PopoverTitle>{spec.title}</PopoverTitle>
          <PopoverDescription>
            {spec.description}
            {sessionLine(status)}
          </PopoverDescription>
        </PopoverHeader>
        {spec.note ? (
          <label className="flex flex-col gap-1">
            <span className="text-[12px] font-medium text-muted-foreground">Note (optional)</span>
            <Textarea
              value={note}
              maxLength={NOTE_MAX}
              onChange={(e) => setNote(e.target.value)}
              placeholder={spec.state === "known_neighbour" ? "e.g. Flat 4B's router, confirmed by phone" : "Short note"}
              className="min-h-14 rounded-xl text-[13px] md:text-[13px]"
            />
          </label>
        ) : null}
        <div className="flex justify-end gap-2">
          <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
            Cancel
          </Button>
          <Button
            size="sm"
            onClick={() => {
              setOpen(false)
              onConfirm(note.trim() || null)
              setNote("")
            }}
          >
            {spec.label}
          </Button>
        </div>
      </PopoverContent>
    </Popover>
  )
}

/** Pill buttons for one incident: Known neighbour (notices), Acknowledge, Resolve, each behind a confirm popover;
 * Reopen undoes a decision. */
export function TriageActions({
  incident,
  size = "sm",
  showBadge = false,
  className,
}: {
  incident: Incident
  size?: "xs" | "sm"
  /** Show the state badge at the start of the row (where the row's header has no room for it). */
  showBadge?: boolean
  className?: string
}) {
  const { act } = useTriage()
  const { state, triage, pending } = useTriageView(incident)
  const suppressed = !!triage?.suppressed
  const specs = actionsFor(incident, state, suppressed)
  return (
    <div className={cn("flex flex-wrap items-center gap-1.5", className)}>
      {showBadge ? <TriageBadge incident={incident} /> : null}
      {specs.map((spec) => (
        <ConfirmAction
          key={spec.state}
          spec={spec}
          size={size}
          disabled={pending}
          onConfirm={(note) => void act(incident, spec.state, note)}
        />
      ))}
      {state !== "open" && !suppressed ? (
        <Button size={size} variant="ghost" disabled={pending} onClick={() => void act(incident, "open")}>
          Reopen
        </Button>
      ) : null}
      {suppressed ? (
        <span className="text-[12px] text-muted-foreground">BSSID already on this home's allowlist.</span>
      ) : null}
      {triage?.note && !suppressed ? (
        <span className="min-w-0 truncate text-[12px] text-muted-foreground" title={triage.note}>
          “{triage.note}”
        </span>
      ) : null}
    </div>
  )
}

/** The BSSIDs that sync back to the gateway as `known_neighbours` in its home configuration. */
export function AllowlistCard({ home, className }: { home: HomeDetail; className?: string }) {
  const { status, overrides } = useTriage()
  const a = home.allowlist
  const listed = new Set(a.entries.map((e) => e.bssid))
  const syncing = Object.values(overrides)
    .filter((o) => o.incident.home_id === home.home_id && o.state === "known_neighbour")
    .map((o) => o.incident.subject_bssid.toLowerCase())
    .filter((b, i, all) => !listed.has(b) && all.indexOf(b) === i)
  const payload = JSON.stringify({ known_neighbours: a.known_neighbours })
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>Allowlist</CardTitle>
        <CardDescription>
          Same-name networks confirmed as neighbours. The gateway raises no notice for these BSSIDs; an alarm from one
          revokes it.
          {status?.session_scoped ? " Demo: your changes are kept for this browser only and expire after an hour." : ""}
        </CardDescription>
        <CardAction>
          <Badge variant="secondary" className="font-mono">
            {a.known_neighbours.length}
          </Badge>
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        {a.entries.length || syncing.length ? (
          <ul className="flex flex-col gap-1">
            {a.entries.map((e) => (
              <li key={e.bssid} className="flex flex-col gap-0.5 rounded-xl bg-muted/60 px-3 py-2">
                <span className="flex flex-wrap items-center gap-2">
                  <Mono className={cn("text-[13px]", e.revoked && "text-muted-foreground line-through")}>{e.bssid}</Mono>
                  {e.revoked ? <Badge variant="critical">Revoked by alarm</Badge> : null}
                  {e.scope === "session" ? <Badge variant="outline">This browser</Badge> : null}
                </span>
                <span className="text-[12px] text-muted-foreground">
                  Added {fmtTime(e.added_at)} UTC by {e.actor}
                  {e.note ? ` · “${e.note}”` : ""}
                </span>
              </li>
            ))}
            {syncing.map((b) => (
              <li key={b} className="flex items-center gap-2 rounded-xl bg-muted/60 px-3 py-2 opacity-60">
                <Mono className="text-[13px]">{b}</Mono>
                <span className="text-[12px] text-muted-foreground">adding…</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-muted-foreground">
            No known neighbours yet. Mark a "To confirm" notice as <span className="font-medium">Known neighbour</span> to add
            its BSSID.
          </p>
        )}
        <Separator />
        <div className="flex flex-col gap-1.5">
          <span className="flex flex-wrap items-center gap-1.5 text-[12px] text-muted-foreground">
            <HugeiconsIcon icon={RouterIcon} strokeWidth={2} className="size-3.5" />
            Synced to the gateway's home configuration (simulated) · version <Mono className="text-[11px]">{a.version}</Mono>
          </span>
          <pre className="overflow-x-auto rounded-xl bg-muted px-3 py-2 font-mono text-[11.5px] leading-relaxed">{payload}</pre>
        </div>
      </CardContent>
    </Card>
  )
}
