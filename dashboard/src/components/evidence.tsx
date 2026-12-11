import * as React from "react"
import { HugeiconsIcon } from "@hugeicons/react"
import {
  Alert02Icon,
  CancelCircleIcon,
  CheckmarkCircle02Icon,
  Download04Icon,
  PrinterIcon,
  Upload04Icon,
} from "@hugeicons/core-free-icons"
import { Link } from "react-router"
import { toast } from "sonner"

import { Mono } from "@/components/status"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import {
  FILE_STATUS_LABEL,
  MAX_BUNDLE_BYTES,
  downloadBundle,
  reportPath,
  shortHash,
  signatureLabel,
  verifyBundleFile,
  verifySummary,
  type VerifyResult,
} from "@/lib/evidence"
import { cn } from "@/lib/utils"

/** "Download evidence bundle" and "Printable report" for one incident (home page, evidence card). */
export function EvidenceActions({
  eventId,
  report = true,
  className,
}: {
  eventId: string
  report?: boolean
  className?: string
}) {
  const [busy, setBusy] = React.useState(false)
  const download = async () => {
    setBusy(true)
    try {
      const hash = await downloadBundle(eventId)
      toast.success("Evidence bundle downloaded", {
        description: `Bundle hash ${shortHash(hash)}. Unsigned unless the server has a bundle key; check it on the Integrations page.`,
      })
    } catch (error) {
      toast.error("Bundle not downloaded", { description: (error as Error).message })
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className={cn("flex flex-wrap items-center gap-2", className)}>
      <Button size="sm" variant="secondary" onClick={download} disabled={busy}>
        <HugeiconsIcon icon={Download04Icon} strokeWidth={2} data-icon="inline-start" />
        {busy ? "Preparing…" : "Download evidence bundle"}
      </Button>
      {report ? (
        <Button size="sm" variant="outline" render={<Link to={reportPath(eventId)} />} nativeButton={false}>
          <HugeiconsIcon icon={PrinterIcon} strokeWidth={2} data-icon="inline-start" />
          Printable report
        </Button>
      ) : null}
    </div>
  )
}

const STATUS_VARIANT = { ok: "ok", mismatch: "critical", missing: "critical", unexpected: "warning", duplicate: "critical" } as const

function VerifyOutcome({ result }: { result: VerifyResult }) {
  const s = verifySummary(result)
  return (
    <div className="flex flex-col gap-3" aria-live="polite">
      <div
        className={cn(
          "flex items-start gap-3 rounded-2xl p-3",
          s.tone === "ok" ? "bg-ok/10" : s.tone === "bad" ? "bg-critical/10" : "bg-muted"
        )}
      >
        <HugeiconsIcon
          icon={s.tone === "ok" ? CheckmarkCircle02Icon : s.tone === "bad" ? CancelCircleIcon : Alert02Icon}
          strokeWidth={2}
          className={cn("mt-0.5 size-5 shrink-0", s.tone === "ok" ? "text-ok" : s.tone === "bad" ? "text-critical" : "")}
        />
        <div className="flex min-w-0 flex-col gap-0.5">
          <span className="font-semibold">{s.title}</span>
          <span className="text-muted-foreground">{s.detail}</span>
          {result.readable ? (
            <span className="text-[12px] text-muted-foreground">
              Incident <Mono className="text-[11px]">{result.event_id ?? "—"}</Mono> · {signatureLabel(result.signature)}
              {result.server_copy?.available
                ? result.server_copy.match
                  ? " · this server still builds the same bundle hash"
                  : " · this server now builds a different bundle hash (triage or household changed since, or the file was changed)"
                : " · the incident is no longer stored here"}
            </span>
          ) : null}
        </div>
      </div>
      {result.files.length ? (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>File</TableHead>
              <TableHead>Result</TableHead>
              <TableHead>SHA-256 in manifest</TableHead>
              <TableHead>SHA-256 of the file</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {result.files.map((f) => (
              <TableRow key={`${f.name}-${f.status}`}>
                <TableCell className="font-mono text-[12px]">{f.name}</TableCell>
                <TableCell>
                  <Badge variant={STATUS_VARIANT[f.status]}>{FILE_STATUS_LABEL[f.status]}</Badge>
                </TableCell>
                <TableCell className="font-mono text-[12px] text-muted-foreground">{shortHash(f.expected_sha256)}</TableCell>
                <TableCell className={cn("font-mono text-[12px]", f.status !== "ok" && "text-critical")}>
                  {shortHash(f.actual_sha256)}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      ) : null}
    </div>
  )
}

/** Upload an evidence bundle and check every file against its integrity manifest. Nothing is stored. */
export function VerifyBundleCard() {
  const input = React.useRef<HTMLInputElement>(null)
  const [name, setName] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)
  const [result, setResult] = React.useState<VerifyResult | null>(null)
  const [error, setError] = React.useState<string | null>(null)

  const onFile = async (file: File | undefined) => {
    if (!file) return
    setName(file.name)
    setResult(null)
    setError(null)
    if (file.size > MAX_BUNDLE_BYTES) {
      setError("A bundle is at most 2 MB.")
      return
    }
    setBusy(true)
    try {
      setResult(await verifyBundleFile(file, file.name))
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
      if (input.current) input.current.value = ""
    }
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Verify a bundle</CardTitle>
        <CardDescription>
          An incident's evidence bundle (Home page, "Download evidence bundle") carries an integrity manifest: the SHA-256
          of every file and of the manifest. Upload one to see whether any file was changed since. Designed to support
          incident reporting; it is not a legal chain of custody. Unless the server signs bundles with its key, someone
          who rewrites the manifest too is caught only by comparing the bundle hash with a copy kept elsewhere.
        </CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <input
            ref={input}
            type="file"
            accept=".zip,application/zip"
            className="sr-only"
            id="bundle-file"
            onChange={(e) => onFile(e.target.files?.[0])}
          />
          <Button size="sm" onClick={() => input.current?.click()} disabled={busy}>
            <HugeiconsIcon icon={Upload04Icon} strokeWidth={2} data-icon="inline-start" />
            {busy ? "Checking…" : "Choose a bundle (.zip)"}
          </Button>
          <span className="text-[12px] text-muted-foreground">
            {name ? <Mono className="text-[11px]">{name}</Mono> : "At most 2 MB. Checked on the server, not stored."}
          </span>
        </div>
        {error ? <p className="text-critical">{error}</p> : null}
        {result ? <VerifyOutcome result={result} /> : null}
      </CardContent>
    </Card>
  )
}
