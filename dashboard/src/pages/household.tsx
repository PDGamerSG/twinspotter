import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import { Alert02Icon, CheckmarkCircle02Icon, Shield01Icon } from "@hugeicons/core-free-icons"
import { useParams } from "react-router"

import { Mark } from "@/components/brand"
import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group"
import {
  answerHousehold,
  getHouseholdPage,
  isHouseholdError,
  type HouseholdAnswer,
  type HouseholdError,
  type HouseholdLang,
  type HouseholdPage as Page,
} from "@/lib/household"
import { cn } from "@/lib/utils"

const LANG_KEY = "twinspotter.household.lang"
const FALLBACK_LANGS: { code: HouseholdLang; name: string }[] = [
  { code: "en", name: "English" },
  { code: "hi", name: "हिन्दी" },
  { code: "ta", name: "தமிழ்" },
]

function initialLang(): HouseholdLang {
  try {
    const saved = localStorage.getItem(LANG_KEY)
    if (saved === "en" || saved === "hi" || saved === "ta") return saved
  } catch {
    /* no storage */
  }
  const nav = typeof navigator !== "undefined" ? navigator.language.slice(0, 2) : "en"
  return nav === "hi" || nav === "ta" ? nav : "en"
}

/** The household's one-screen page at /h/:token: phone width, no dashboard chrome, no operator data. */
export function HouseholdPage() {
  const { token = "" } = useParams()
  const [lang, setLangState] = React.useState<HouseholdLang>(initialLang)
  const [data, setData] = React.useState<Page | HouseholdError | undefined>()
  const [failure, setFailure] = React.useState<string | undefined>()
  const [sending, setSending] = React.useState<HouseholdAnswer | null>(null)

  const setLang = (l: HouseholdLang) => {
    setLangState(l)
    try {
      localStorage.setItem(LANG_KEY, l)
    } catch {
      /* no storage */
    }
  }

  React.useEffect(() => {
    const ctrl = new AbortController()
    getHouseholdPage(token, lang, ctrl.signal)
      .then((d) => {
        setData(d)
        setFailure(undefined)
      })
      .catch((e: Error) => {
        if (!ctrl.signal.aborted) setFailure(e.message)
      })
    return () => ctrl.abort()
  }, [token, lang])

  React.useEffect(() => {
    document.title = data?.texts.title ?? "Wi-Fi check"
    document.documentElement.lang = lang
    return () => {
      document.documentElement.lang = "en"
    }
  }, [data, lang])

  const send = async (answer: HouseholdAnswer) => {
    setSending(answer)
    try {
      setData(await answerHousehold(token, answer, lang))
      setFailure(undefined)
    } catch (e) {
      setFailure((e as Error).message)
    } finally {
      setSending(null)
    }
  }

  const languages = data?.languages ?? FALLBACK_LANGS
  const t = data?.texts

  return (
    <div className="min-h-dvh bg-background">
      <main lang={lang} className="mx-auto flex w-full max-w-md flex-col gap-4 px-4 pt-5 pb-10">
        <header className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
          <span className="flex items-center gap-2">
            <Mark className="size-6" />
            <span className="font-heading text-[17px] font-extrabold tracking-tight whitespace-nowrap">{t?.title ?? "Wi-Fi check"}</span>
          </span>
          <ToggleGroup
            size="sm"
            className="ml-auto shrink-0"
            value={[lang]}
            onValueChange={(v) => v[0] && setLang(v[0] as HouseholdLang)}
            aria-label={t?.language ?? "Language"}
          >
            {languages.map((l) => (
              <ToggleGroupItem key={l.code} value={l.code} lang={l.code} aria-label={l.name}>
                {l.name}
              </ToggleGroupItem>
            ))}
          </ToggleGroup>
        </header>

        {failure && !data ? (
          <Panel>
            <p className="text-[15px]">{failure}</p>
          </Panel>
        ) : !data ? (
          <Panel>
            <Skeleton className="h-7 w-4/5" />
            <Skeleton className="h-16 w-full" />
            <Skeleton className="h-12 w-full rounded-full" />
            <Skeleton className="h-12 w-full rounded-full" />
            <Skeleton className="h-12 w-full rounded-full" />
          </Panel>
        ) : isHouseholdError(data) ? (
          <Panel>
            <span className="flex size-10 items-center justify-center rounded-full bg-muted">
              <HugeiconsIcon icon={Alert02Icon} strokeWidth={2} className="size-5" />
            </span>
            <p className="text-[16px] leading-relaxed">{data.texts.error}</p>
          </Panel>
        ) : (
          <Question page={data} sending={sending} onAnswer={(a) => void send(a)} />
        )}

        {failure && data ? <p className="px-1 text-[13px] text-critical">{failure}</p> : null}

        {t ? (
          <Panel className="gap-2.5">
            <h2 className="flex items-center gap-2 font-heading text-[16px] font-bold">
              <HugeiconsIcon icon={Shield01Icon} strokeWidth={2} className="size-4.5" />
              {t.safety_title}
            </h2>
            <ul className="flex flex-col gap-2 text-[14.5px] leading-relaxed">
              {t.safety.map((s) => (
                <li key={s} className="flex gap-2">
                  <span aria-hidden className="mt-2.5 size-1.5 shrink-0 rounded-full bg-foreground/50" />
                  <span>{s}</span>
                </li>
              ))}
            </ul>
          </Panel>
        ) : null}

        {t ? (
          <footer className="flex flex-col gap-1.5 px-1 text-[12.5px] leading-relaxed text-muted-foreground">
            <p>{t.privacy}</p>
            {data && !isHouseholdError(data) ? <p>{t.expires}</p> : null}
            <p>
              <span className="inline-flex h-6 items-center rounded-full border border-dashed border-foreground/30 px-2.5 font-medium text-foreground">
                {t.demo}
              </span>
            </p>
          </footer>
        ) : null}
      </main>
    </div>
  )
}

function Panel({ children, className }: { children: React.ReactNode; className?: string }) {
  return <section className={cn("flex flex-col gap-4 rounded-3xl bg-card p-5", className)}>{children}</section>
}

function Question({
  page,
  sending,
  onAnswer,
}: {
  page: Page
  sending: HouseholdAnswer | null
  onAnswer: (a: HouseholdAnswer) => void
}) {
  const t = page.texts
  // "Not sure" can be replaced by a later answer; the other two are final.
  const open = page.status === "awaiting" || page.answer === "not_sure"
  return (
    <Panel>
      <h1 className="font-heading text-[23px] leading-tight font-extrabold tracking-tight text-balance">{t.question}</h1>
      <p className="text-[15px] leading-relaxed text-muted-foreground">{t.context}</p>
      {page.alarm ? (
        <p className="flex gap-2 rounded-2xl bg-critical/10 px-3.5 py-3 text-[14.5px] leading-relaxed text-critical">
          <HugeiconsIcon icon={Alert02Icon} strokeWidth={2} className="mt-0.5 size-4.5 shrink-0" />
          <span>{t.alarm_note}</span>
        </p>
      ) : null}
      {page.result ? (
        <div className="flex flex-col gap-1.5 rounded-2xl bg-muted px-3.5 py-3" role="status">
          <span className="flex items-start gap-2 text-[13px] font-medium text-muted-foreground">
            <HugeiconsIcon icon={CheckmarkCircle02Icon} strokeWidth={2} className="mt-0.5 size-4 shrink-0" />
            {t.you_answered}
          </span>
          <p className="text-[15px] leading-relaxed">{page.result}</p>
        </div>
      ) : null}
      {open ? (
        <div className="flex flex-col gap-2.5">
          {page.answers
            .filter((a) => !(page.answer === "not_sure" && a.id === "not_sure"))
            .map((a) => (
              <Button
                key={a.id}
                size="lg"
                variant="secondary"
                className="h-auto min-h-12 w-full py-3 text-[15.5px] whitespace-normal"
                disabled={sending !== null}
                aria-busy={sending === a.id}
                onClick={() => onAnswer(a.id)}
              >
                {a.label}
              </Button>
            ))}
        </div>
      ) : null}
    </Panel>
  )
}
