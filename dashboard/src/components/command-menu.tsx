import * as React from "react"
import { useLocation, useNavigate } from "react-router"
import { HugeiconsIcon, type IconSvgElement } from "@hugeicons/react"
import {
  Alert02Icon,
  ArrowRight01Icon,
  Building03Icon,
  CheckListIcon,
  Home01Icon,
  Router01Icon,
  Search01Icon,
  Target02Icon,
  Wifi01Icon,
} from "@hugeicons/core-free-icons"

import { Button } from "@/components/ui/button"
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog"
import { getJSON } from "@/lib/api"
import {
  MAX_QUERY,
  MIN_QUERY,
  currentPlatform,
  debouncedSearch,
  describeSearchError,
  filterPages,
  groupResults,
  isApplePlatform,
  isAppPath,
  isSearchShortcut,
  searchPath,
  searchQuery,
  shortcutLabel,
  type PageLink,
  type SearchKind,
  type SearchError,
  type SearchResponse,
  type SearchResult,
} from "@/lib/search"
import { cn } from "@/lib/utils"

const KIND_ICON: Record<SearchKind, IconSvgElement> = {
  home: Home01Icon,
  building: Building03Icon,
  campaign: Target02Icon,
  event: Alert02Icon,
  bssid: Router01Icon,
  ssid: Wifi01Icon,
  check: CheckListIcon,
}
// identifiers read better in the mono face; network names are free text
const MONO: ReadonlySet<SearchKind> = new Set(["home", "building", "campaign", "event", "bssid", "check"])

interface SearchState {
  results: SearchResult[]
  loading: boolean
  error: SearchError | null
}

/** Debounced, abortable `GET /v1/search` for the current query ("" means do not search). Over the API's per-client
 * limit (429) it waits for Retry-After and then searches again for the same query. */
function useFleetSearch(q: string): SearchState {
  const [searcher] = React.useState(() =>
    debouncedSearch((query: string, signal: AbortSignal) => getJSON<SearchResponse>(searchPath(query), signal))
  )
  const [state, setState] = React.useState<{ q: string; results: SearchResult[]; error: SearchError | null }>({
    q: "",
    results: [],
    error: null,
  })
  const [retry, setRetry] = React.useState(0)
  React.useEffect(() => {
    if (!q) {
      searcher.cancel()
      return
    }
    let again: ReturnType<typeof setTimeout> | undefined
    searcher.run(
      q,
      (r) => setState({ q, results: r.results, error: null }),
      (e) => {
        const error = describeSearchError(e)
        setState({ q, results: [], error })
        if (error.retryAfter !== null) again = setTimeout(() => setRetry((n) => n + 1), error.retryAfter * 1000)
      }
    )
    return () => {
      searcher.cancel()
      if (again !== undefined) clearTimeout(again)
    }
  }, [q, searcher, retry])
  const settled = state.q === q
  return { results: q ? state.results : [], loading: !!q && !settled, error: settled ? state.error : null }
}

function ResultItem({ r, onGo }: { r: SearchResult; onGo: (href: string) => void }) {
  return (
    <CommandItem value={`${r.kind}:${r.id}`} onSelect={() => onGo(r.href)}>
      <HugeiconsIcon icon={KIND_ICON[r.kind] ?? Search01Icon} strokeWidth={1.8} className="size-4 text-muted-foreground" />
      <span className="flex min-w-0 flex-1 flex-col">
        <span className={cn("truncate font-medium", MONO.has(r.kind) && "font-mono text-[12.5px]")}>{r.label}</span>
        <span className="line-clamp-2 text-[12px] text-muted-foreground sm:truncate">{r.detail}</span>
      </span>
    </CommandItem>
  )
}

function SearchPanel({ pages, onGo }: { pages: readonly PageLink[]; onGo: (href: string) => void }) {
  const [text, setText] = React.useState("")
  const q = searchQuery(text)
  const { results, loading, error } = useFleetSearch(q)
  const shownPages = filterPages(pages, text)
  const groups = groupResults(results)

  let empty = "No page matches."
  if (q) empty = loading ? "Searching the fleet…" : error ? error.message : `Nothing matches “${q}”.`
  let status = `Type ${MIN_QUERY} or more characters to search the fleet.`
  if (q) {
    status = loading
      ? "Searching…"
      : error
        ? error.status
        : `${results.length} ${results.length === 1 ? "match" : "matches"} in the simulated fleet.`
  }

  return (
    <Command shouldFilter={false} loop>
      <CommandInput
        value={text}
        onValueChange={setText}
        maxLength={MAX_QUERY}
        placeholder="Home, building, campaign, BSSID, network name…"
        aria-label="Search pages and the fleet"
      />
      <CommandList className="mt-1">
        <CommandEmpty>{empty}</CommandEmpty>
        {shownPages.length > 0 && (
          <CommandGroup heading="Pages">
            {shownPages.map((p) => (
              <CommandItem key={p.to} value={`page:${p.to}`} onSelect={() => onGo(p.to)}>
                <HugeiconsIcon icon={ArrowRight01Icon} strokeWidth={1.8} className="size-4 text-muted-foreground" />
                <span className="flex-1 truncate font-medium">{p.label}</span>
                <span className="font-mono text-[11.5px] text-muted-foreground">{p.to}</span>
              </CommandItem>
            ))}
          </CommandGroup>
        )}
        {groups.map((g) => (
          <CommandGroup key={g.kind} heading={g.heading}>
            {g.items.map((r) => (
              <ResultItem key={`${r.kind}:${r.id}`} r={r} onGo={onGo} />
            ))}
          </CommandGroup>
        ))}
      </CommandList>
      <div className="mt-1 flex items-center justify-between gap-3 border-t border-border/60 px-3 pt-2 pb-1 text-[11.5px] text-muted-foreground">
        <span role="status" aria-live="polite" className="flex items-center gap-1.5">
          {loading && <span aria-hidden className="size-1.5 animate-pulse rounded-full bg-foreground/40" />}
          {status}
        </span>
        <span className="hidden whitespace-nowrap sm:inline">↑↓ to move · Enter to open · Esc to close</span>
      </div>
    </Command>
  )
}

/** Search button for the header, and the command menu it opens (also on Cmd+K or Ctrl+K). Mounted once, in AppShell. */
export function CommandMenu({ pages }: { pages: readonly PageLink[] }) {
  const [open, setOpen] = React.useState(false)
  const navigate = useNavigate()
  const location = useLocation()
  const [platform] = React.useState(currentPlatform)
  const shortcut = shortcutLabel(platform)

  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!isSearchShortcut(e)) return
      e.preventDefault()
      setOpen((o) => !o)
    }
    document.addEventListener("keydown", onKey)
    return () => document.removeEventListener("keydown", onKey)
  }, [])

  // Each opening starts from an empty query (the popup may stay mounted while it closes).
  const [session, setSession] = React.useState(0)
  const [wasOpen, setWasOpen] = React.useState(open)
  if (wasOpen !== open) {
    setWasOpen(open)
    if (open) setSession((n) => n + 1)
  }

  // Any navigation closes the menu, including back and forward.
  const [seenKey, setSeenKey] = React.useState(location.key)
  if (seenKey !== location.key) {
    setSeenKey(location.key)
    if (open) setOpen(false)
  }

  const go = React.useCallback(
    (href: string) => {
      if (!isAppPath(href)) return
      setOpen(false)
      navigate(href)
    },
    [navigate]
  )

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger
        render={
          <Button
            variant="outline"
            size="sm"
            aria-label={`Search (${shortcut})`}
            aria-keyshortcuts={isApplePlatform(platform) ? "Meta+K" : "Control+K"}
            className="w-8 px-0 sm:w-auto sm:pr-1.5 sm:pl-3"
          />
        }
      >
        <HugeiconsIcon icon={Search01Icon} strokeWidth={2} />
        <span className="hidden text-muted-foreground sm:inline">Search</span>
        <kbd className="ml-1 hidden h-5 items-center rounded-full bg-secondary px-2 font-sans text-[11px] font-medium text-muted-foreground sm:inline-flex">
          {shortcut}
        </kbd>
      </DialogTrigger>
      <DialogContent
        showCloseButton={false}
        className="top-3 translate-y-0 gap-0 overflow-hidden p-0 sm:top-[12vh] sm:max-w-xl"
      >
        <DialogHeader className="sr-only">
          <DialogTitle>Search</DialogTitle>
          <DialogDescription>
            Go to a page, or find a home, building, campaign, event, access point, network name or evidence check.
          </DialogDescription>
        </DialogHeader>
        <SearchPanel key={session} pages={pages} onGo={go} />
      </DialogContent>
    </Dialog>
  )
}
