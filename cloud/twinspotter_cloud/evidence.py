"""Incident evidence bundle: one incident as a ZIP with an integrity manifest, to hand to a security team or an
authority. Designed to support incident reporting; it is not a legal chain of custody.

- `GET /v1/incidents/{event_id}/bundle`: a ZIP built in memory, deterministic (fixed entry dates, sorted entries,
  fixed compression), so the same incident in the same state always gives the same bytes:
  - `event.json`: the stored event exactly as ingested (the store's canonical JSON of the validated event).
  - `explanation.en.json`: the fixed-template English explanation (`explain.py`). No machine translation.
  - `evidence.json`: the per-check evidence the home page shows (check, witness, observed, expected, weight).
  - `context.json`: home and building, witness tier, heartbeats within 10 minutes either side of the event, the
    triage action in effect, the household answer (if any) and the delivery lag.
  - `ocsf.json`: the OCSF 1.10.0 Detection Finding for this incident, from `export.py`.
  - `MANIFEST.json`: every other file with its SHA-256 and length, and `bundle_sha256`, the SHA-256 of the
    canonical manifest without `bundle_sha256` and `signature`. With TWINSPOTTER_BUNDLE_KEY set (at least 16
    characters), `signature` is an HMAC-SHA256 of `bundle_sha256` under that key; without it the bundle is
    `unsigned`. No key is built in.
- `GET /v1/incidents/{event_id}/bundle/manifest`: just the manifest.
- `GET /v1/incidents/{event_id}/bundle/contents`: the manifest and every file parsed, for the printable report.
- `POST /v1/bundles/verify`: upload a bundle (multipart field `file`, at most 2 MB); per-file ok or mismatch,
  whether the bundle hash matches, the signature when a key is configured, and whether this server still produces
  the same bundle hash for the incident.

Device and client addresses never reach the Fleet service in clear: the gateway replaces them with 6-character
pseudonyms (keyed with the home's pseudonym key when one is configured, `edge/twinspotter_edge/pseudonym.py`). The
bundle carries the same pseudonyms as every export (`privacy.py`), and its manifest lists which fields they are.

Registered by `api.py` with one line.
"""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import logging
import os
import time
import zipfile
from typing import Any, Callable

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from . import __version__, config, delivery, export
from .assistant import RateLimiter, client_key
from .contract import INCIDENT_TYPES, parse_utc
from .explain import explain_event, template_version
from .health import RATE, TIERS, POSTURE_SOURCE, tier_of
from .household import GlobalPrompts
from .privacy import FIELDS
from .queries import Queries
from .read_limits import per_client_limit
from .store import Store

log = logging.getLogger("twinspotter.evidence")

BUNDLE_FORMAT = "twinspotter-incident-bundle"
BUNDLE_VERSION = 1
MANIFEST = "MANIFEST.json"
KEY_ENV = "TWINSPOTTER_BUNDLE_KEY"
MIN_KEY_CHARS = 16
HEARTBEAT_WINDOW_S = 600
MAX_UPLOAD_BYTES = 2 * 1024 * 1024
MAX_ENTRIES = 32
MAX_ENTRY_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 16 * 1024 * 1024
# The earliest date a ZIP entry can carry. Every entry gets it, so the bytes do not depend on when they were made.
ZIP_DATE = (1980, 1, 1, 0, 0, 0)

WORDING = (
    "Integrity manifest designed to support incident reporting. It shows whether the files are the ones this "
    "service produced; it is not a legal chain of custody and makes no claim that any reporting rule is met."
)
CANONICAL_FORM = (
    "MANIFEST.json without bundle_sha256 and signature, as JSON with keys sorted, separators ',' and ':', "
    "non-ASCII characters kept, UTF-8"
)
LIMITS = [
    "Anyone who changes a file can also rewrite the manifest and its bundle_sha256. Only the HMAC signature "
    "(checked with the key) or a bundle_sha256 recorded somewhere else (a ticket, an email) detects that.",
    "Without TWINSPOTTER_BUNDLE_KEY the bundle is unsigned.",
    "context.json reflects the triage and household state at the time of the download; a later action gives a "
    "different bundle hash for the same incident.",
    "Only the triage action in effect is kept (the latest one), not a history of every action.",
    "On a read-only deployment, triage is this browser session's; household answers kept for a session are not "
    "included (a household 'yes' that allowlisted the notice shows in triage, actor household).",
]

DESCRIPTIONS = {
    "event.json": "The stored event exactly as ingested (canonical JSON of the validated contract event).",
    "explanation.en.json": "Plain-language explanation in English from fixed templates (no machine translation).",
    "evidence.json": "Per-check evidence behind the decision: check, witness, observed, expected, weight.",
    "context.json": "Home, building, witness tier, heartbeats within 10 minutes of the event, triage, household "
                    "answer and delivery lag.",
    "ocsf.json": "The incident as an OCSF 1.10.0 Detection Finding (class 2004), as the SIEM export writes it.",
}


class BundleError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


# ---- building -------------------------------------------------------------------------------------------------


def _json_bytes(obj: Any) -> bytes:
    return (json.dumps(obj, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def canonical_manifest(manifest: dict[str, Any]) -> bytes:
    """The bytes `bundle_sha256` is taken over: the manifest without `bundle_sha256` and `signature`."""
    body = {k: v for k, v in manifest.items() if k not in ("bundle_sha256", "signature")}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def signing_key() -> bytes | None:
    """The bundle signing key from TWINSPOTTER_BUNDLE_KEY, or None (unsigned). A key shorter than 16 characters is
    ignored with a warning."""
    raw = os.environ.get(KEY_ENV, "")
    if not raw.strip():
        return None
    if len(raw.strip()) < MIN_KEY_CHARS:
        log.warning("%s is shorter than %d characters; bundles stay unsigned", KEY_ENV, MIN_KEY_CHARS)
        return None
    return raw.strip().encode("utf-8")


def key_id(key: bytes) -> str:
    """A short public name for a key (first 8 hex digits of its SHA-256), so a verifier knows which key to use."""
    return sha256(key)[:8]


def sign(bundle_sha256: str, key: bytes) -> str:
    return hmac.new(key, bundle_sha256.encode("ascii"), hashlib.sha256).hexdigest()


def _privacy(ev: dict[str, Any]) -> dict[str, Any]:
    """Which fields of this event are pseudonyms and which are identifiers in clear, from privacy.py's field map."""
    present = set(ev)
    pseudo = sorted(p for p, f in FIELDS.items() if f.category == "device_pseudonym" and p in present)
    homes = sorted(p for p, f in FIELDS.items() if f.category == "home_identifier" and p in present)
    clear = sorted(p for p, f in FIELDS.items() if f.personal_data == "clear_identifier" and p in present)
    return {
        "device_addresses": (
            "Device and client addresses appear only as the gateway's 6-character pseudonyms, the same as in every "
            "export (privacy.py). The gateway makes them with HMAC-SHA256 under the home's pseudonym key when one "
            "is configured (edge pseudonym.py), else with an unkeyed hash; the key never leaves the gateway. The "
            "Fleet service never receives a device address in clear, so the bundle holds none."
        ),
        "device_pseudonym_fields": pseudo,
        "home_identifier_fields": homes,
        "clear_identifier_fields": clear,
        "clear_identifier_note": "Network names and radio addresses (SSID, BSSID) are in clear because the "
                                 "operator must act on the exact transmitter.",
    }


def _tier(witnesses_total: int | None) -> dict[str, Any]:
    t = tier_of(witnesses_total)
    label = next((x["label"] for x in TIERS if x["tier"] == t), None)
    return {
        "tier": t,
        "label": label,
        "reference_alarm_rate": RATE.get(t) if t else None,
        "reference_source": POSTURE_SOURCE,
    }


def _household(store: Store, event_id: str, session_scoped: bool) -> dict[str, Any] | None:
    if session_scoped:
        return None
    row = GlobalPrompts(store).rows().get(event_id)
    if row is None:
        return None
    return {k: row.get(k) for k in ("issued_at", "expires_at", "answer", "answered_at", "outcome")}


def collect(store: Store, q: Queries, event_id: str) -> tuple[bytes, dict[str, Any]]:
    """The stored body of an incident and the annotated incident. BundleError 404 (unknown) or 422 (not an
    incident)."""
    rows = store.rows("SELECT body, ts, received_at, type FROM events WHERE event_id = ?", (event_id,))
    if not rows:
        raise BundleError(404, f"unknown event {event_id}")
    row = rows[0]
    if row["type"] not in INCIDENT_TYPES:
        raise BundleError(422, "only twin_detected and downgrade_attempt events (alarms, warnings and notices) "
                               "have an evidence bundle")
    ev = json.loads(row["body"])
    ev["ts"], ev["received_at"] = row["ts"], row["received_at"]
    inc = q._annotate([ev])[0]
    return row["body"].encode("utf-8"), inc


def bundle_files(
    store: Store, q: Queries, event_id: str, *, simulated: bool = False, session_scoped: bool = False
) -> dict[str, bytes]:
    """Every file of the bundle except the manifest, by name."""
    raw, inc = collect(store, q, event_id)
    ev = json.loads(raw)
    t0 = parse_utc(inc["ts"]).timestamp()
    beats = store.query(
        "SELECT body, ts FROM events WHERE home_id = ? AND type = 'heartbeat' AND ts_epoch BETWEEN ? AND ? "
        "ORDER BY ts_epoch, event_id",
        (inc["home_id"], t0 - HEARTBEAT_WINDOW_S, t0 + HEARTBEAT_WINDOW_S),
    )
    explanation = {"template_version": template_version(), **explain_event(ev, "en")}
    evidence = {
        "event_id": inc["event_id"],
        "type": inc["type"],
        "kind": inc["kind"],
        "severity": inc["severity"],
        "score": inc.get("score"),
        "bssid_cloned": inc.get("bssid_cloned"),
        "subject_bssid": inc.get("subject_bssid"),
        "attacker_fp": inc.get("attacker_fp"),
        "witnesses_total": inc.get("witnesses_total"),
        "witnesses_heard": inc.get("witnesses_heard"),
        "checks": inc.get("evidence") or [],
    }
    context = {
        "event_id": inc["event_id"],
        "home_id": inc["home_id"],
        "building_id": inc.get("building_id"),
        "kind": inc["kind"],
        "escalated": inc["escalated"],
        "simulated": simulated,
        "witnesses": {
            "total": inc.get("witnesses_total"),
            "heard": inc.get("witnesses_heard"),
            **_tier(inc.get("witnesses_total")),
        },
        "heartbeats_window_s": HEARTBEAT_WINDOW_S,
        "heartbeats": beats,
        "triage": {
            "state": inc["state"],
            "action": inc["triage"],
            "note": "The triage action in effect (the latest one); earlier actions are not kept.",
            "scope": "session" if session_scoped else "global",
        },
        "household": _household(store, event_id, session_scoped),
        "household_note": (
            "Household answers kept for a browser session on this read-only demo are not included."
            if session_scoped else "The answer to the household confirmation link, if one was issued."
        ),
        "delivery": delivery.lag_fields(inc["ts"], inc.get("received_at")),
    }
    return {
        "context.json": _json_bytes(context),
        "event.json": raw,
        "evidence.json": _json_bytes(evidence),
        "explanation.en.json": _json_bytes(explanation),
        "ocsf.json": _json_bytes(export.ocsf_finding(inc)),
    }


def make_manifest(
    files: dict[str, bytes], ev: dict[str, Any], *, simulated: bool = False, key: bytes | None = None
) -> dict[str, Any]:
    manifest: dict[str, Any] = {
        "format": BUNDLE_FORMAT,
        "bundle_version": BUNDLE_VERSION,
        "title": "Integrity manifest",
        "wording": WORDING,
        "producer": {"name": "TwinSpotter Fleet", "version": __version__},
        "event_id": ev["event_id"],
        "home_id": ev["home_id"],
        "event_type": ev["type"],
        "event_ts": ev["ts"],
        "simulated": simulated,
        "hash_algorithm": "SHA-256",
        "files": [
            {"name": n, "sha256": sha256(b), "bytes": len(b), "description": DESCRIPTIONS.get(n, "")}
            for n, b in sorted(files.items())
        ],
        "canonical_form": CANONICAL_FORM,
        "privacy": _privacy(ev),
        "limits": LIMITS,
    }
    manifest["bundle_sha256"] = sha256(canonical_manifest(manifest))
    if key is None:
        manifest["signature"] = {"status": "unsigned"}
    else:
        manifest["signature"] = {
            "status": "signed",
            "algorithm": "HMAC-SHA256",
            "over": "bundle_sha256 (its 64 hex characters as ASCII)",
            "key_id": key_id(key),
            "value": sign(manifest["bundle_sha256"], key),
        }
    return manifest


def build(
    store: Store, q: Queries, event_id: str, *, simulated: bool = False, session_scoped: bool = False,
    key: bytes | None = None,
) -> tuple[dict[str, bytes], dict[str, Any]]:
    """The bundle's files (manifest included, as bytes) and the manifest."""
    files = bundle_files(store, q, event_id, simulated=simulated, session_scoped=session_scoped)
    manifest = make_manifest(files, json.loads(files["event.json"]), simulated=simulated, key=key)
    return {**files, MANIFEST: _json_bytes(manifest)}, manifest


def zip_bytes(files: dict[str, bytes]) -> bytes:
    """A deterministic ZIP: entries sorted by name, each dated 1980-01-01, deflated at level 9, mode 0644."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o100644 << 16
            info.create_system = 3
            zf.writestr(info, files[name], compresslevel=9)
    return buf.getvalue()


# ---- verifying ------------------------------------------------------------------------------------------------


def _fail(error: str) -> dict[str, Any]:
    return {"ok": False, "readable": False, "error": error, "event_id": None, "files": [],
            "bundle_hash": None, "signature": None}


def _read_entries(data: bytes) -> tuple[dict[str, bytes], list[str]] | str:
    """The entries of a ZIP by name and any duplicated names, or an error message. Sizes are capped."""
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError, OSError):
        return "not a ZIP file"
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            return f"more than {MAX_ENTRIES} entries; not a TwinSpotter bundle"
        if sum(i.file_size for i in infos) > MAX_TOTAL_BYTES:
            return "the entries are too large once uncompressed"
        out: dict[str, bytes] = {}
        dupes: list[str] = []
        for info in infos:
            if info.is_dir():
                continue
            if info.file_size > MAX_ENTRY_BYTES:
                return f"entry {info.filename!r} is too large once uncompressed"
            try:
                with zf.open(info) as fh:
                    body = fh.read(MAX_ENTRY_BYTES + 1)
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError) as exc:
                return f"entry {info.filename!r} cannot be read ({type(exc).__name__})"
            if len(body) > MAX_ENTRY_BYTES:
                return f"entry {info.filename!r} is too large once uncompressed"
            if info.filename in out:
                dupes.append(info.filename)
            out[info.filename] = body
        return out, dupes


def verify_bundle(data: bytes, key: bytes | None = None) -> dict[str, Any]:
    """Check a bundle against its own manifest.

    Per file: `ok`, `mismatch` (other hash or length), `missing` (listed, not in the ZIP), `unexpected` (in the
    ZIP, not listed) or `duplicate` (the name appears twice). `bundle_hash.match`: the manifest's `bundle_sha256`
    equals the SHA-256 of its canonical form. `signature.status`: `valid` or `invalid` (a key was given),
    `not_checked` (signed, no key here) or `unsigned`. `ok` is true only when every file is ok, the hash matches
    and the signature is not invalid."""
    read = _read_entries(data)
    if isinstance(read, str):
        return _fail(read)
    entries, dupes = read
    if MANIFEST not in entries:
        return _fail(f"no {MANIFEST} in the ZIP; not a TwinSpotter bundle")
    try:
        manifest = json.loads(entries[MANIFEST].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):  # deep nesting: RecursionError
        return _fail(f"{MANIFEST} is not valid JSON")
    listed = manifest.get("files") if isinstance(manifest, dict) else None
    if not isinstance(listed, list) or not all(
        isinstance(f, dict) and isinstance(f.get("name"), str) for f in listed
    ):
        return _fail(f"{MANIFEST} has no list of files")

    files: list[dict[str, Any]] = []
    names = set()
    for f in listed:
        name = f["name"]
        names.add(name)
        body = entries.get(name)
        item = {"name": name, "expected_sha256": f.get("sha256"), "expected_bytes": f.get("bytes")}
        if body is None:
            files.append({**item, "status": "missing", "actual_sha256": None, "actual_bytes": None})
            continue
        actual = sha256(body)
        same = actual == f.get("sha256") and len(body) == f.get("bytes")
        status = "duplicate" if name in dupes else ("ok" if same else "mismatch")
        files.append({**item, "status": status, "actual_sha256": actual, "actual_bytes": len(body)})
    for name in sorted(set(entries) - names - {MANIFEST}):
        body = entries[name]
        files.append({"name": name, "status": "unexpected", "expected_sha256": None, "expected_bytes": None,
                      "actual_sha256": sha256(body), "actual_bytes": len(body)})
    if MANIFEST in dupes:
        files.append({"name": MANIFEST, "status": "duplicate", "expected_sha256": None, "expected_bytes": None,
                      "actual_sha256": sha256(entries[MANIFEST]), "actual_bytes": len(entries[MANIFEST])})

    claimed = manifest.get("bundle_sha256")
    recomputed = sha256(canonical_manifest(manifest))
    bundle_hash = {"expected": claimed, "actual": recomputed, "match": claimed == recomputed}

    sig = manifest.get("signature") if isinstance(manifest.get("signature"), dict) else {}
    if sig.get("status") != "signed":
        signature: dict[str, Any] = {"status": "unsigned"}
    elif key is None:
        signature = {"status": "not_checked", "key_id": sig.get("key_id"),
                     "note": "Signed, but no TWINSPOTTER_BUNDLE_KEY is configured here to check it."}
    else:
        value = sig.get("value")
        # both sides as bytes: a non-ASCII hash or signature in a hostile manifest is simply invalid
        good = isinstance(claimed, str) and isinstance(value, str) and hmac.compare_digest(
            hmac.new(key, claimed.encode("utf-8"), hashlib.sha256).hexdigest().encode("ascii"),
            value.encode("utf-8"))
        signature = {"status": "valid" if good else "invalid", "key_id": sig.get("key_id"),
                     "key_id_here": key_id(key)}

    all_ok = all(f["status"] == "ok" for f in files)
    return {
        "ok": all_ok and bundle_hash["match"] and signature["status"] != "invalid",
        "readable": True,
        "error": None,
        "event_id": manifest.get("event_id"),
        "home_id": manifest.get("home_id"),
        "format": manifest.get("format"),
        "files": files,
        "files_ok": sum(1 for f in files if f["status"] == "ok"),
        "files_bad": sum(1 for f in files if f["status"] != "ok"),
        "bundle_hash": bundle_hash,
        "signature": signature,
    }


# ---- HTTP -----------------------------------------------------------------------------------------------------


async def _read_capped(request: Request, cap: int) -> bytes | None:
    """The request body, or None as soon as it passes `cap` bytes. Content-Length can be absent (chunked transfer),
    so the cap is enforced while reading, before anything is parsed or spooled to disk."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > cap:
            return None
    return bytes(body)


def _buffered(request: Request, body: bytes) -> Request:
    """A copy of `request` whose body is `body` (already read), for the form parser."""
    sent = False

    async def receive() -> dict[str, Any]:
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(request.scope, receive)


def _safe(event_id: str) -> str:
    return "".join(ch for ch in event_id if ch.isalnum() or ch in "-_")[:64] or "incident"


def build_router(
    store: Store,
    queries_for: Callable[[Request], Queries],
    *,
    session_scoped: bool = False,
    replay: Any | None = None,
) -> APIRouter:
    """Bundle routes. TWINSPOTTER_BUNDLE_PER_MINUTE limits verify uploads per client (default 20); the three reads
    (bundle, manifest, contents) share TWINSPOTTER_BUNDLE_READ_PER_MINUTE (default 60, see `read_limits.py`)."""
    router = APIRouter()
    read_limit = Depends(per_client_limit("BUNDLE_READ", "bundle reads"))
    simulated = replay is not None
    per_minute = config.env_int("TWINSPOTTER_BUNDLE_PER_MINUTE", 20, minimum=1)
    limiter = RateLimiter(per_minute)

    def made(request: Request, event_id: str) -> tuple[dict[str, bytes], dict[str, Any]]:
        return build(store, queries_for(request), event_id, simulated=simulated, session_scoped=session_scoped,
                     key=signing_key())

    def err(exc: BundleError) -> JSONResponse:
        return JSONResponse({"detail": exc.detail}, status_code=exc.status)

    @router.get("/v1/incidents/{event_id}/bundle", dependencies=[read_limit])
    def incident_bundle(request: Request, event_id: str):
        """One incident as a ZIP: event.json (as ingested), explanation.en.json, evidence.json, context.json,
        ocsf.json and MANIFEST.json (SHA-256 of every file and of the manifest; HMAC-signed when
        TWINSPOTTER_BUNDLE_KEY is set). Deterministic: the same incident in the same state gives the same bytes.
        An integrity manifest designed to support incident reporting, not a legal chain of custody."""
        try:
            files, manifest = made(request, event_id)
        except BundleError as exc:
            return err(exc)
        return Response(
            zip_bytes(files),
            media_type="application/zip",
            headers={
                "Content-Disposition": f"attachment; filename=twinspotter-incident-{_safe(event_id)}.zip",
                "X-TwinSpotter-Bundle-SHA256": manifest["bundle_sha256"],
            },
        )

    @router.get("/v1/incidents/{event_id}/bundle/manifest", dependencies=[read_limit])
    def incident_bundle_manifest(request: Request, event_id: str):
        """The bundle's MANIFEST.json alone: files with SHA-256 and length, bundle_sha256 and signature status."""
        try:
            return made(request, event_id)[1]
        except BundleError as exc:
            return err(exc)

    @router.get("/v1/incidents/{event_id}/bundle/contents", dependencies=[read_limit])
    def incident_bundle_contents(request: Request, event_id: str):
        """The manifest and every file of the bundle parsed as JSON (what the printable case report shows)."""
        try:
            files, manifest = made(request, event_id)
        except BundleError as exc:
            return err(exc)
        return {"manifest": manifest, "files": {n: json.loads(b) for n, b in files.items() if n != MANIFEST}}

    @router.post("/v1/bundles/verify")
    async def verify_upload(request: Request):
        """Check an uploaded bundle (multipart form, field `file`, at most 2 MB): each file against the manifest,
        the bundle hash, the HMAC signature when this server has the key, and whether this server still produces
        the same bundle hash for the incident. Changes nothing. Rate-limited per client."""
        peer = request.client.host if request.client else None
        wait = limiter.check(client_key(dict(request.headers), peer), time.monotonic())
        if wait is not None:
            return JSONResponse({"detail": f"at most {per_minute} verifications per minute per client; retry in "
                                           f"{wait} s"}, status_code=429, headers={"Retry-After": str(wait)})
        too_big = JSONResponse({"detail": f"a bundle is at most {MAX_UPLOAD_BYTES // (1024 * 1024)} MB"},
                               status_code=413)
        cap = MAX_UPLOAD_BYTES + 64 * 1024  # room for the multipart framing
        try:
            length = int(request.headers.get("content-length") or 0)
        except ValueError:
            length = 0
        if length > cap:
            return too_big
        if not (request.headers.get("content-type") or "").startswith("multipart/form-data"):
            return JSONResponse({"detail": "send the bundle as multipart/form-data in a field named file"},
                                status_code=422)
        body = await _read_capped(request, cap)
        if body is None:
            return too_big
        try:
            form = await _buffered(request, body).form(max_files=1, max_fields=4)
        except Exception:  # noqa: BLE001 - a malformed form is the client's error
            return JSONResponse({"detail": "the multipart form could not be read"}, status_code=422)
        try:
            upload = form.get("file")
            if upload is None or isinstance(upload, str):
                return JSONResponse({"detail": "send the bundle in a form field named file"}, status_code=422)
            data = await upload.read(MAX_UPLOAD_BYTES + 1)
        finally:
            await form.close()
        if len(data) > MAX_UPLOAD_BYTES:
            return too_big
        key = signing_key()
        out = verify_bundle(data, key)
        server: dict[str, Any] = {"available": False, "match": None}
        if out["readable"] and isinstance(out.get("event_id"), str):
            try:
                _, current = made(request, out["event_id"])
                server = {"available": True, "match": current["bundle_sha256"] == out["bundle_hash"]["expected"],
                          "bundle_sha256": current["bundle_sha256"]}
            except BundleError:
                pass
        server["note"] = (
            "Whether this server, now, builds a bundle with the same bundle_sha256 for the incident. It differs "
            "after a later triage or household action, and is unavailable once the event is no longer stored."
        )
        return {**out, "server_copy": server, "wording": WORDING}

    return router


__all__ = ["build_router", "build", "verify_bundle", "zip_bytes", "canonical_manifest", "make_manifest"]
