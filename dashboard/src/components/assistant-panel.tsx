import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { AlertCircleIcon, ArrowUp02Icon, BubbleChatQuestionIcon, DatabaseIcon } from "@hugeicons/core-free-icons"

import { Alert, AlertDescription } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Bubble, BubbleContent } from "@/components/ui/bubble"
import { Button } from "@/components/ui/button"
import { InputGroup, InputGroupAddon, InputGroupButton, InputGroupText, InputGroupTextarea } from "@/components/ui/input-group"
import { Message, MessageContent, MessageFooter } from "@/components/ui/message"
import {
  MessageScroller,
  MessageScrollerButton,
  MessageScrollerContent,
  MessageScrollerItem,
  MessageScrollerProvider,
  MessageScrollerViewport,
} from "@/components/ui/message-scroller"
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle, SheetTrigger } from "@/components/ui/sheet"
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceDescription,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from "@/components/ui/trace"
import {
  postJSON,
  type AssistantAnswer,
  type AssistantStatus,
  type AssistantToolCall,
  type AssistantTurn,
} from "@/lib/api"

type Entry =
  | { id: string; role: "user"; text: string }
  | { id: string; role: "assistant"; answer: AssistantAnswer }
  | { id: string; role: "pending" }
  | { id: string; role: "error"; text: string }

const TOOL_LABEL: Record<string, string> = {
  home_security_status: "Home security status",
  fleet_incidents: "Fleet incidents",
  fleet_campaigns: "Campaigns",
  home_migration_plan: "Migration plan",
  fleet_readiness: "Fleet readiness",
  fleet_summary: "Fleet summary",
}

function argText(args: Record<string, unknown>): string {
  const parts = Object.entries(args)
    .filter(([, v]) => v !== null && v !== undefined && v !== "")
    .map(([k, v]) => `${k}=${typeof v === "string" ? v : JSON.stringify(v)}`)
  return parts.join(", ")
}

/** "Grounded in" list: collapsed by default, one line per tool call, each opening to its result summary. */
function Grounding({ calls }: { calls: AssistantToolCall[] }) {
  if (!calls.length) {
    return (
      <Trace>
        <TraceLine>
          <TraceIcon>
            <HugeiconsIcon icon={DatabaseIcon} strokeWidth={2} />
          </TraceIcon>
          <TraceTitle>No fleet data was queried for this answer</TraceTitle>
        </TraceLine>
      </Trace>
    )
  }
  const failed = calls.filter((c) => c.is_error).length
  return (
    <Trace>
      <TraceCollapsible>
        <TraceCollapsibleTrigger>
          <TraceLine status={failed === calls.length ? "error" : undefined}>
            <TraceIcon>
              <HugeiconsIcon icon={DatabaseIcon} strokeWidth={2} />
            </TraceIcon>
            <TraceTitle>Grounded in fleet data</TraceTitle>
            <TraceDescription>
              {calls.length} {calls.length === 1 ? "query" : "queries"}
              {failed ? `, ${failed} failed` : ""}
            </TraceDescription>
          </TraceLine>
        </TraceCollapsibleTrigger>
        <TraceCollapsibleContent>
          <Trace>
            {calls.map((c, i) => (
              <TraceCollapsible key={i}>
                <TraceCollapsibleTrigger>
                  <TraceLine status={c.is_error ? "error" : undefined}>
                    <TraceTitle>
                      {c.is_error ? "Failed to run " : "Ran "}
                      {TOOL_LABEL[c.name] ?? c.name}
                    </TraceTitle>
                    {argText(c.arguments) ? (
                      <TraceDescription className="font-mono">{argText(c.arguments)}</TraceDescription>
                    ) : null}
                  </TraceLine>
                </TraceCollapsibleTrigger>
                <TraceCollapsibleContent>
                  <div className="flex flex-col gap-1">
                    <span>{c.summary}</span>
                    <span className="font-mono text-[11px]">
                      {c.name}({JSON.stringify(c.arguments)})
                    </span>
                  </div>
                </TraceCollapsibleContent>
              </TraceCollapsible>
            ))}
          </Trace>
        </TraceCollapsibleContent>
      </TraceCollapsible>
    </Trace>
  )
}

function AnswerMessage({ answer }: { answer: AssistantAnswer }) {
  const notes = [
    answer.turn_limit_reached ? "Stopped at the tool-call limit; the answer uses what was gathered." : null,
    answer.truncated ? "The answer reached the output limit and is cut short." : null,
  ].filter(Boolean)
  return (
    <Message align="start">
      <MessageContent>
        <div className="text-[14px] leading-relaxed whitespace-pre-wrap" lang={answer.lang}>
          {answer.answer}
        </div>
        <Grounding calls={answer.tool_calls} />
        {notes.length ? (
          <MessageFooter className="text-muted-foreground">{notes.join(" ")}</MessageFooter>
        ) : null}
      </MessageContent>
    </Message>
  )
}

function Suggestions({ questions, onPick }: { questions: string[]; onPick: (q: string) => void }) {
  return (
    <div className="flex flex-col gap-2">
      <span className="text-[12px] font-semibold text-muted-foreground">Try asking</span>
      {questions.map((q) => (
        <Button
          key={q}
          variant="secondary"
          className="h-auto justify-start rounded-2xl px-4 py-2.5 text-left whitespace-normal"
          onClick={() => onPick(q)}
        >
          {q}
        </Button>
      ))}
    </div>
  )
}

export function AssistantPanel({ status }: { status: AssistantStatus }) {
  // `?assistant=open` opens the panel on load, so a link can lead straight to it.
  const [open, setOpen] = React.useState(
    () => new URLSearchParams(window.location.search).get("assistant") === "open"
  )
  const [entries, setEntries] = React.useState<Entry[]>([])
  const [draft, setDraft] = React.useState("")
  const [lang, setLang] = React.useState("en")
  const [busy, setBusy] = React.useState(false)
  const nextId = React.useRef(0)
  const id = () => String(nextId.current++)

  const history = (): AssistantTurn[] =>
    entries.flatMap((e): AssistantTurn[] =>
      e.role === "user"
        ? [{ role: "user", content: e.text }]
        : e.role === "assistant"
          ? [{ role: "assistant", content: e.answer.answer }]
          : []
    )

  async function send(question: string) {
    const q = question.trim()
    if (!q || busy) return
    const pendingId = id()
    const sentHistory = history()
    setEntries((es) => [...es, { id: id(), role: "user", text: q }, { id: pendingId, role: "pending" }])
    setDraft("")
    setBusy(true)
    try {
      const answer = await postJSON<AssistantAnswer>("/v1/assistant", { question: q, lang, history: sentHistory })
      setEntries((es) => es.map((e) => (e.id === pendingId ? { id: pendingId, role: "assistant", answer } : e)))
    } catch (err) {
      const text = err instanceof Error ? err.message : "The assistant could not answer."
      setEntries((es) => es.map((e) => (e.id === pendingId ? { id: pendingId, role: "error", text } : e)))
    } finally {
      setBusy(false)
    }
  }

  const langItems = status.languages.map((l) => ({ value: l.code, label: l.name }))
  const tooLong = draft.length > status.max_question_chars

  return (
    <Sheet open={open} onOpenChange={setOpen}>
      <SheetTrigger render={<Button size="sm" variant="default" />}>
        <HugeiconsIcon icon={BubbleChatQuestionIcon} strokeWidth={2} data-icon="inline-start" />
        <span className="hidden sm:inline">Ask the assistant</span>
        <span className="sm:hidden">Ask</span>
      </SheetTrigger>
      <SheetContent side="right" className="w-full gap-0 sm:max-w-xl data-[side=right]:sm:max-w-xl">
        <SheetHeader className="border-b">
          <SheetTitle>Operator assistant</SheetTitle>
          <SheetDescription>
            Answers questions from the fleet data through read-only queries. It suggests actions; it cannot change
            anything. All data is simulated.
          </SheetDescription>
          <div className="flex flex-wrap items-center gap-2 pt-1">
            <Badge variant="outline" className="font-mono">
              {status.model}
            </Badge>
            <Badge variant="secondary">Read-only</Badge>
            <span className="text-[12px] text-muted-foreground">
              {status.remaining_today} of {status.daily_limit} questions left today
            </span>
          </div>
        </SheetHeader>

        <div className="flex min-h-0 flex-1 flex-col">
          {entries.length === 0 ? (
            <div className="flex flex-1 flex-col justify-between gap-4 overflow-y-auto p-4">
              <p className="text-muted-foreground">
                It can query the fleet summary, incidents, campaigns, fleet readiness, the security status of a
                home and a home's migration plan. Each answer lists the queries it is grounded in. Answers come
                from a language model on the Claude API and can be wrong; check them against the evidence.
              </p>
              <Suggestions questions={status.suggested_questions} onPick={send} />
            </div>
          ) : (
            <MessageScrollerProvider autoScroll>
              <MessageScroller className="flex-1">
                <MessageScrollerViewport>
                  <MessageScrollerContent className="p-4">
                    {entries.map((e) => (
                      <MessageScrollerItem key={e.id} messageId={e.id} scrollAnchor={e.role === "user"}>
                        {e.role === "user" ? (
                          <Message align="end">
                            <MessageContent>
                              <Bubble variant="tinted" align="end">
                                <BubbleContent className="text-[14px]">{e.text}</BubbleContent>
                              </Bubble>
                            </MessageContent>
                          </Message>
                        ) : e.role === "assistant" ? (
                          <AnswerMessage answer={e.answer} />
                        ) : e.role === "pending" ? (
                          <Message align="start">
                            <MessageContent>
                              <Trace>
                                <TraceLine status="running">
                                  <TraceIcon>
                                    <HugeiconsIcon icon={DatabaseIcon} strokeWidth={2} />
                                  </TraceIcon>
                                  <TraceTitle>Querying fleet data</TraceTitle>
                                </TraceLine>
                              </Trace>
                            </MessageContent>
                          </Message>
                        ) : (
                          <Alert variant="destructive">
                            <HugeiconsIcon icon={AlertCircleIcon} strokeWidth={2} />
                            <AlertDescription>{e.text}</AlertDescription>
                          </Alert>
                        )}
                      </MessageScrollerItem>
                    ))}
                  </MessageScrollerContent>
                </MessageScrollerViewport>
                <MessageScrollerButton />
              </MessageScroller>
            </MessageScrollerProvider>
          )}

          <form
            className="border-t p-3"
            onSubmit={(ev) => {
              ev.preventDefault()
              if (!tooLong) void send(draft)
            }}
          >
            <InputGroup className="h-auto rounded-3xl">
              <InputGroupTextarea
                value={draft}
                onChange={(ev) => setDraft(ev.target.value)}
                onKeyDown={(ev) => {
                  if (ev.key === "Enter" && !ev.shiftKey) {
                    ev.preventDefault()
                    if (!tooLong) void send(draft)
                  }
                }}
                placeholder="Ask about homes, incidents, campaigns or WPA3 readiness"
                aria-label="Question for the assistant"
                aria-invalid={tooLong}
                rows={2}
                disabled={busy}
              />
              <InputGroupAddon align="block-end">
                <Select items={langItems} value={lang} onValueChange={(v) => v && setLang(v)}>
                  <SelectTrigger size="sm" aria-label="Answer language">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {langItems.map((l) => (
                        <SelectItem key={l.value} value={l.value}>
                          {l.label}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
                <InputGroupText className={tooLong ? "ml-auto text-destructive" : "ml-auto"}>
                  {draft.length}/{status.max_question_chars}
                </InputGroupText>
                <InputGroupButton
                  type="submit"
                  variant="default"
                  size="icon-xs"
                  disabled={busy || !draft.trim() || tooLong}
                  aria-label="Send question"
                >
                  <HugeiconsIcon icon={ArrowUp02Icon} strokeWidth={2} />
                </InputGroupButton>
              </InputGroupAddon>
            </InputGroup>
          </form>
        </div>
      </SheetContent>
    </Sheet>
  )
}
