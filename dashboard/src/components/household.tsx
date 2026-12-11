import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { ArrowUpRight01Icon, Copy01Icon, SmartPhone01Icon } from "@hugeicons/core-free-icons"
import { Link } from "react-router"
import { toast } from "sonner"

import { Mono } from "@/components/status"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import { useApi, type Incident } from "@/lib/api"
import { fmtTime } from "@/lib/format"
import {
  issueHouseholdLink,
  type HouseholdCounts,
  type HouseholdIssue,
  type HouseholdLang,
  type HouseholdPrompt,
  type HouseholdState,
} from "@/lib/household"
import { cn } from "@/lib/utils"

interface HouseholdContextValue {
  prompts: Record<string, HouseholdPrompt>
  /** Links issued from this page view. The server keeps only a hash, so a link is shown once. */
  issued: Record<string, HouseholdIssue>
  sessionScoped: boolean
  issue: (incident: Incident) => Promise<void>
}

const HouseholdContext = React.createContext<HouseholdContextValue>({
  prompts: {},
  issued: {},
  sessionScoped: false,
  issue: async () => {},
})

/** Loads the household answer state of one home's notices once, for every row of the timeline. */
export function HouseholdProvider({ homeId, children }: { homeId: string; children: React.ReactNode }) {
  const [version, setVersion] = React.useState(0)
  const [issued, setIssued] = React.useState<Record<string, HouseholdIssue>>({})
  const state = useApi<HouseholdState>(`/v1/household?home_id=${encodeURIComponent(homeId)}&v=${version}`, {
    live: true,
  }).data
  const prompts = React.useMemo(
    () => Object.fromEntries((state?.prompts ?? []).map((p) => [p.event_id, p])),
    [state]
  )
  const issue = React.useCallback(async (incident: Incident) => {
    try {
      const r = await issueHouseholdLink(incident.event_id)
      setIssued((x) => ({ ...x, [incident.event_id]: r }))
      setVersion((v) => v + 1)
    } catch (error) {
      toast.error("Link not created", { description: (error as Error).message })
    }
  }, [])
  const value = React.useMemo(
    () => ({ prompts, issued, sessionScoped: !!state?.session_scoped, issue }),
    [prompts, issued, state?.session_scoped, issue]
  )
  return <HouseholdContext.Provider value={value}>{children}</HouseholdContext.Provider>
}

const useHousehold = () => React.useContext(HouseholdContext)

/** The household's answer for a notice put to it, as a small badge; nothing otherwise. */
export function HouseholdBadge({ incident }: { incident: Incident }) {
  const p = useHousehold().prompts[incident.event_id]
  if (incident.kind !== "notice" || !p) return null
  if (p.status === "awaiting") return <Badge variant="outline">Asked household</Badge>
  if (p.status === "expired") return <Badge variant="outline" className="text-muted-foreground">Household link expired</Badge>
  if (p.outcome === "alarm_overrides") return <Badge variant="critical">Household said yes · alarm overrides</Badge>
  if (p.answer === "yes_known") return <Badge variant="ok">Answered by household</Badge>
  if (p.answer === "no_not_ours") return <Badge variant="warning">Household says unknown</Badge>
  return <Badge variant="outline">Household not sure</Badge>
}

async function copy(text: string, what: string) {
  try {
    await navigator.clipboard.writeText(text)
    toast.success(`${what} copied`, { description: "Nothing was sent. Paste it into your own SMS or app channel." })
  } catch {
    toast.error("Copy failed", { description: "Select the text and copy it by hand." })
  }
}

const LANG_LABEL: Record<HouseholdLang, string> = { en: "English", hi: "हिन्दी", ta: "தமிழ்" }

function IssuedLink({ link }: { link: HouseholdIssue }) {
  const [lang, setLang] = React.useState<HouseholdLang>("en")
  const m = link.messages[lang]
  return (
    <div className="flex flex-col gap-2.5 rounded-2xl bg-muted/70 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-[12px] font-medium">Message to the household</span>
        <Badge variant="outline" className="border-dashed">
          Not sent
        </Badge>
        <ToggleGroup
          size="sm"
          className="ml-auto"
          value={[lang]}
          onValueChange={(v) => v[0] && setLang(v[0] as HouseholdLang)}
          aria-label="Message language"
        >
          {(Object.keys(LANG_LABEL) as HouseholdLang[]).map((l) => (
            <ToggleGroupItem key={l} value={l} lang={l}>
              {LANG_LABEL[l]}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
      </div>
      <p lang={lang} className="rounded-xl bg-card px-3 py-2 text-[13px] leading-relaxed break-words">
        {m.text}
      </p>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-[11.5px] text-muted-foreground">
        <span className={cn(m.chars > m.limit && "text-critical")}>
          {m.chars}/{m.limit} characters · {m.segments} SMS segment{m.segments === 1 ? "" : "s"} ({m.encoding})
        </span>
        <Button size="xs" variant="default" className="ml-auto" onClick={() => void copy(m.text, "Message")}>
          <HugeiconsIcon icon={Copy01Icon} strokeWidth={2} data-icon="inline-start" />
          Copy message
        </Button>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Mono className="min-w-0 flex-1 truncate text-[11.5px]">{link.link}</Mono>
        <Button size="xs" variant="secondary" onClick={() => void copy(link.link, "Link")}>
          <HugeiconsIcon icon={Copy01Icon} strokeWidth={2} data-icon="inline-start" />
          Copy link
        </Button>
        <Button size="xs" variant="ghost" nativeButton={false} render={<a href={link.path} target="_blank" rel="noreferrer" />}>
          Open as household
          <HugeiconsIcon icon={ArrowUpRight01Icon} strokeWidth={2} data-icon="inline-end" />
        </Button>
      </div>
      <p className="text-[11.5px] leading-relaxed text-muted-foreground">
        Not sent: TwinSpotter sends no SMS or app messages. The link names no home, address or BSSID, works until{" "}
        {fmtTime(link.expires_at)} UTC and is shown only once; a new link replaces it.
        {link.session_scoped ? " Demo: kept for this browser only, so open it in this browser to answer." : ""}
      </p>
    </div>
  )
}

/** "Ask household" for a notice: issues a link and shows the SMS-length message to copy, with the answer state. */
export function HouseholdAsk({ incident, className }: { incident: Incident; className?: string }) {
  const { prompts, issued, issue } = useHousehold()
  const [busy, setBusy] = React.useState(false)
  if (incident.kind !== "notice") return null
  const p = prompts[incident.event_id]
  const link = issued[incident.event_id]
  const closed = incident.state === "known_neighbour" || incident.state === "resolved"
  const canAsk = !incident.escalated && !closed && (!p || p.status !== "answered" || p.answer === "not_sure")
  if (!canAsk && !p) return null
  const answered = p?.status === "answered"
  return (
    <div className={cn("flex flex-col gap-2", className)}>
      <div className="flex flex-wrap items-center gap-2">
        {canAsk ? (
          <Button
            size="sm"
            variant="secondary"
            disabled={busy}
            onClick={async () => {
              setBusy(true)
              await issue(incident)
              setBusy(false)
            }}
          >
            <HugeiconsIcon icon={SmartPhone01Icon} strokeWidth={2} data-icon="inline-start" />
            {p && !answered ? "New household link" : "Ask household"}
          </Button>
        ) : null}
        <span className="text-[12px] text-muted-foreground">
          {!p
            ? "Ask the person at home whether they or a neighbour set up this network."
            : p.status === "awaiting"
              ? `Asked ${fmtTime(p.issued_at)} UTC · awaiting an answer · link expires ${fmtTime(p.expires_at)} UTC`
              : p.status === "expired"
                ? `Link expired ${fmtTime(p.expires_at)} UTC without an answer.`
                : p.outcome === "alarm_overrides"
                  ? `Household said it is theirs or a neighbour's (${fmtTime(p.answered_at)} UTC), but this BSSID raised an alarm here: not allowlisted.`
                  : p.answer === "yes_known"
                    ? `Household confirmed it as theirs or a neighbour's (${fmtTime(p.answered_at)} UTC).`
                    : p.answer === "no_not_ours"
                      ? `Household does not know this network (${fmtTime(p.answered_at)} UTC). Still open: decide with the evidence.`
                      : `Household is not sure (${fmtTime(p.answered_at)} UTC). Still open.`}
        </span>
      </div>
      {link ? <IssuedLink link={link} /> : null}
    </div>
  )
}

/** Fleet counts: notices awaiting a household answer, answered, and the ones the household does not know. */
export function HouseholdFleetCard({ className }: { className?: string }) {
  const s = useApi<HouseholdCounts>("/v1/household/summary", { live: true }).data
  if (!s) return null
  const stats: [string, number, string?][] = [
    ["Awaiting answer", s.awaiting],
    ["Answered", s.answered],
    ["Says unknown", s.household_says_unknown, "text-[oklch(0.45_0.1_65)]"],
  ]
  return (
    <Card className={className}>
      <CardHeader>
        <CardTitle>Household confirmation</CardTitle>
        <CardDescription>
          Notices put to the household by link. Nothing is sent from here: the operator copies the message into its own
          channel.{s.session_scoped ? " Demo: counts only the links made in this browser." : ""}
        </CardDescription>
        <CardAction>
          <HugeiconsIcon icon={SmartPhone01Icon} strokeWidth={2} className="size-4 text-muted-foreground" />
        </CardAction>
      </CardHeader>
      <CardContent className="flex flex-col gap-3">
        <div className="grid grid-cols-3 gap-2">
          {stats.map(([label, value, tone]) => (
            <div key={label} className="flex flex-col gap-0.5 rounded-2xl bg-muted/70 px-3 py-2.5">
              <span className={cn("font-display text-[24px] leading-none", tone)}>{value}</span>
              <span className="text-[11.5px] text-muted-foreground">{label}</span>
            </div>
          ))}
        </div>
        {s.answered ? (
          <p className="text-[12px] text-muted-foreground">
            Answers: {s.by_answer.yes_known} theirs or a neighbour's, {s.by_answer.no_not_ours} unknown,{" "}
            {s.by_answer.not_sure} not sure
            {s.alarm_overrides ? `; ${s.alarm_overrides} "yes" overridden by an alarm` : ""}.
          </p>
        ) : null}
        {s.queue.length ? (
          <ul className="flex flex-col gap-1">
            {s.queue.slice(0, 6).map((q) => (
              <li key={q.event_id}>
                <Link
                  to={`/homes/${encodeURIComponent(q.home_id)}?event=${encodeURIComponent(q.event_id)}`}
                  className="flex items-center gap-2 rounded-xl px-2 py-1.5 hover:bg-muted"
                >
                  <Mono>{q.home_id}</Mono>
                  <span className="min-w-0 truncate">"{q.ssid}"</span>
                  <Badge variant="warning" className="ml-auto">
                    Says unknown
                  </Badge>
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-[12px] text-muted-foreground">
            Open a home with a "To confirm" notice and choose <span className="font-medium text-foreground">Ask household</span>.
          </p>
        )}
      </CardContent>
    </Card>
  )
}
