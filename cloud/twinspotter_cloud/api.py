"""HTTP API of the Fleet service (section 9 of the design)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from datetime import datetime, timezone
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Callable, Literal

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse

from . import __version__
from . import config
from . import integrations, translate
from .assistant import Assistant, AssistantError, AssistantSettings, RateLimiter, client_key
from .config import db_path
from .contract import INCIDENT_TYPES, ContractError, format_utc, parse_utc
from .explain import explain_event
from .queries import DEFAULT_WINDOW_HOURS, NotFound, Queries, incident_kind
from .triage import SESSION_HEADER, SessionTriage, TriageError, new_session_id, parse_body, valid_session_id
from .replay import Replay
from .store import Store

MAX_BATCH = 10_000
FEED_MAX = 100

log = logging.getLogger("twinspotter.api")

Severity = Literal["info", "warning", "critical"]
IncidentType = Literal["twin_detected", "downgrade_attempt"]
IncidentKind = Literal["alarm", "warning", "notice", "info"]


def _check_ts(name: str, value: str | None) -> None:
    if value is None:
        return
    try:
        parse_utc(value)
    except ValueError as exc:
        raise HTTPException(422, f"{name}: {exc}") from None


def create_app(
    store: Store | None = None,
    *,
    read_only: bool | None = None,
    static_dir: Path | None = None,
    assistant_client: Any | None = None,
    assistant_settings: AssistantSettings | None = None,
    translator: translate.Translator | None = None,
    clock: Callable[[], float] | None = None,
    replay: Replay | None = None,
    mcp_http: bool | None = None,
    mcp_per_minute: int | None = None,
    triage_per_minute: int | None = None,
    triage_sessions: SessionTriage | None = None,
) -> FastAPI:
    """Build the API. `read_only` switches off HTTP ingest; `static_dir` serves the built dashboard.

    Both default to the environment (TWINSPOTTER_READ_ONLY, TWINSPOTTER_STATIC_DIR).
    `replay` (or TWINSPOTTER_REPLAY=1) re-seeds the database from a simulated events file on start and
    keeps ingesting it over wall-clock time. `mcp_http` (default on, TWINSPOTTER_MCP_HTTP) serves the
    read-only MCP tools at /mcp with `mcp_per_minute` requests per client (TWINSPOTTER_MCP_PER_MINUTE).
    Replay and MCP start with the app's lifespan.
    Triage writes (`POST /v1/incidents/{id}/triage`) are stored for everyone, or, when read-only, only for the
    browser session that sent them (`triage_sessions`, header X-TwinSpotter-Session); `triage_per_minute`
    writes per client (TWINSPOTTER_TRIAGE_PER_MINUTE).
    The operator assistant is on when `assistant_client` is given or ANTHROPIC_API_KEY is set;
    machine translation is on when `translator` is given or SARVAM_API_KEY is set. Read-only mode
    does not affect either: both only read the event data.
    """
    store = store or Store(db_path())
    read_only = config.read_only() if read_only is None else read_only
    static_dir = config.static_dir() if static_dir is None else static_dir
    q = Queries(store)
    clock = clock or time.time
    if assistant_client is None:
        assistant = Assistant.from_env(store, clock)
        if assistant_settings is not None:
            assistant = Assistant(store, assistant.client, assistant_settings, clock)
    else:
        assistant = Assistant(store, assistant_client, assistant_settings or AssistantSettings.from_env(), clock)
    if translator is None and config.sarvam_api_key():
        translator = translate.SarvamTranslator(config.sarvam_api_key())
    if replay is None and config.replay_enabled():
        replay = Replay.from_env(store)
    mcp_http = config.mcp_http_enabled() if mcp_http is None else mcp_http
    session_triage = read_only
    sessions = triage_sessions or SessionTriage(
        ttl_s=config.env_float("TWINSPOTTER_TRIAGE_SESSION_TTL_S", 3600.0, minimum=60.0),
        max_sessions=config.env_int("TWINSPOTTER_TRIAGE_MAX_SESSIONS", 500, minimum=1),
        max_actions=config.env_int("TWINSPOTTER_TRIAGE_MAX_ACTIONS", 200, minimum=1),
    )
    triage_limit = triage_per_minute or config.env_int("TWINSPOTTER_TRIAGE_PER_MINUTE", 30, minimum=1)
    triage_limiter = RateLimiter(triage_limit)

    def session_of(request: Request) -> str | None:
        sid = request.headers.get(SESSION_HEADER)
        return sid if valid_session_id(sid) else None

    def queries_for(request: Request) -> Queries:
        """Queries as this request sees them: with its browser session's triage rows on a read-only deployment."""
        if not session_triage:
            return q
        sid = session_of(request)
        return Queries(store, overlay=sessions.rows(sid)) if sid else q
    mcp_server = mcp_route = None
    if mcp_http:
        from .mcp_server import http_route

        per_minute = mcp_per_minute or config.env_int("TWINSPOTTER_MCP_PER_MINUTE", 60, minimum=1)
        mcp_server, mcp_route = http_route(store, per_minute)

    @contextlib.asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with contextlib.AsyncExitStack() as stack:
            if mcp_server is not None:
                await stack.enter_async_context(mcp_server.session_manager.run())
            task = None
            if replay is not None:
                r = await asyncio.to_thread(replay.seed)
                log.warning(
                    "replay of simulated events from %s: seeded %d events as history, %d rejected; speed %s",
                    replay.settings.file.name, r.accepted, len(r.rejected), replay.settings.speed,
                )
                task = asyncio.create_task(replay.run_forever())
            try:
                yield
            finally:
                if task is not None:
                    task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await task

    app = FastAPI(
        title="TwinSpotter Fleet API",
        version=__version__,
        description="Joins Wi-Fi radio-security events across homes for ISP operations.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5273", "http://127.0.0.1:5273"],
        allow_methods=["GET", "POST"],
        expose_headers=[SESSION_HEADER],
        allow_headers=["*"],
    )
    app.state.store = store
    app.state.replay = replay
    app.state.triage_sessions = sessions

    @app.middleware("http")
    async def _vary_on_session(request: Request, call_next):
        response = await call_next(request)
        if session_triage and request.url.path.startswith("/v1/"):
            response.headers["Vary"] = SESSION_HEADER
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/v1/health")
    def health():
        return {"status": "ok", "events": store.count(), "replay": replay is not None}

    @app.get("/v1/replay")
    def replay_status():
        """Whether this deployment replays a simulated events file, and how far it has got."""
        if replay is None:
            return {"replay": False}
        return {"replay": True, **replay.status()}

    @app.get("/v1/feed")
    def feed(limit: int = Query(20, ge=1, le=FEED_MAX)):
        """Newest events first across all types: event_id, home_id, building_id, ts, type, severity,
        kind (alarm, warning, notice or info for twin and downgrade events; null otherwise), subject_bssid."""
        items = q.feed(limit)
        return {"count": len(items), "items": items}

    @app.post("/v1/events")
    async def ingest(request: Request):
        """Ingest a JSON array of contract events. Idempotent on `event_id`.

        Valid events are stored even when others in the same batch are rejected; each rejection is
        reported with its index in the batch and the contract errors.
        """
        if read_only:
            return JSONResponse({"detail": "this deployment is read-only; event ingest is switched off"}, status_code=403)
        try:
            body = json.loads(await request.body())
        except (json.JSONDecodeError, UnicodeDecodeError):
            return JSONResponse({"detail": "body must be a JSON array of events"}, status_code=422)
        if not isinstance(body, list):
            return JSONResponse({"detail": "body must be a JSON array of events"}, status_code=422)
        if len(body) > MAX_BATCH:
            return JSONResponse({"detail": f"at most {MAX_BATCH} events per request"}, status_code=413)
        return store.ingest(body).as_dict()

    @app.get("/v1/fleet/summary")
    def fleet_summary(request: Request, now: str | None = None):
        _check_ts("now", now)
        return queries_for(request).summary(now=now)

    @app.get("/v1/homes")
    def homes(request: Request, now: str | None = None):
        _check_ts("now", now)
        return {"homes": queries_for(request).homes(now=now)}

    @app.get("/v1/homes/{home_id}")
    def home(request: Request, home_id: str, now: str | None = None):
        _check_ts("now", now)
        try:
            return queries_for(request).home(home_id, now=now)
        except NotFound:
            raise HTTPException(404, f"unknown home {home_id}") from None

    @app.get("/v1/homes/{home_id}/allowlist")
    def allowlist(request: Request, home_id: str):
        """The home's allowlist: `known_neighbours` is the key the edge home configuration reads (lower-case
        BSSIDs a gateway must not raise notices for), with `version`, `updated_at` and one entry of metadata
        per BSSID (who, when, note, the notice it came from, whether an alarm revoked it). This is what a
        controller would push back to the gateway."""
        try:
            a = queries_for(request).allowlist(home_id)
        except NotFound:
            raise HTTPException(404, f"unknown home {home_id}") from None
        return {**a, **_scope()}

    def _scope() -> dict[str, Any]:
        return {"scope": "session" if session_triage else "global", "session_scoped": session_triage}

    @app.get("/v1/triage")
    def triage_status(request: Request):
        """How triage writes are kept here (`global`, or `session` on a read-only deployment) and the
        actions in effect for this caller, newest first."""
        qq = queries_for(request)
        actions = sorted(qq.triage_rows().values(), key=lambda r: (r["updated_at"], r["event_id"]), reverse=True)
        return {
            "mode": "session" if session_triage else "global",
            "session_scoped": session_triage,
            "session_header": SESSION_HEADER,
            "session_ttl_s": sessions.ttl_s if session_triage else None,
            "writes_per_minute": triage_limit,
            "states": ["open", "acknowledged", "resolved", "known_neighbour"],
            "actions": actions[:200],
        }

    @app.post("/v1/incidents/{event_id}/triage")
    async def triage_incident(request: Request, event_id: str):
        """Triage one incident. Body `{state, note?}`: `acknowledged`, `resolved`, `known_neighbour` (notices
        only; adds the BSSID to the home's allowlist) or `open` (reopen, undo). On a read-only deployment the
        action is kept only for the caller's browser session (header X-TwinSpotter-Session; a new session id
        is issued when none is sent). Rate-limited per client."""
        peer = request.client.host if request.client else None
        wait = triage_limiter.check(client_key(dict(request.headers), peer), time.monotonic())
        if wait is not None:
            return JSONResponse(
                {"detail": f"at most {triage_limit} triage actions per minute per client; retry in {wait} s"},
                status_code=429, headers={"Retry-After": str(wait)},
            )
        try:
            body = json.loads(await request.body() or b"null")
        except (json.JSONDecodeError, UnicodeDecodeError):
            body = None
        try:
            state, note = parse_body(body)
            ev = store.get(event_id)
            if ev is None:
                raise TriageError(404, f"unknown event {event_id}")
            if ev["type"] not in INCIDENT_TYPES:
                raise TriageError(422, "only twin_detected and downgrade_attempt events can be triaged")
            kind = incident_kind(ev)
            bssid = (ev.get("subject_bssid") or "").lower()
            if state == "known_neighbour":
                if kind != "notice":
                    raise TriageError(422, f"only a notice can be marked known_neighbour; this event is a {kind}")
                if q._alarm_index().get((ev["home_id"], bssid)) is not None:
                    raise TriageError(
                        422, "this BSSID raised an alarm in this home; an alarm overrides the allowlist"
                    )
        except TriageError as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status)

        row = {
            "event_id": event_id,
            "home_id": ev["home_id"],
            "subject_bssid": bssid or None,
            "kind": kind,
            "state": state,
            "note": note,
            "actor": "demo visitor" if session_triage else "operator",
            "updated_at": format_utc(datetime.now(timezone.utc).replace(microsecond=0)),
        }
        headers: dict[str, str] = {}
        sid = None
        if session_triage:
            sid = session_of(request) or new_session_id()
            headers[SESSION_HEADER] = sid
            try:
                sessions.put(sid, row)
            except OverflowError as exc:
                return JSONResponse({"detail": str(exc)}, status_code=429, headers=headers)
            qq = Queries(store, overlay=sessions.rows(sid))
            message = (
                "Saved for this browser session only: this demo is read-only, so other visitors do not see "
                f"your triage. It expires {int(sessions.ttl_s // 60)} minutes after your last visit."
            )
        else:
            if state == "open":
                store.delete_triage(event_id)
            else:
                store.put_triage(row)
            qq = q
            message = "Saved for every operator."
        detail = qq.home(ev["home_id"])
        incident = next((e for e in detail["incidents"] if e["event_id"] == event_id), None)
        out = {
            **{k: row[k] for k in ("event_id", "home_id", "kind", "state", "note", "actor", "updated_at")},
            **_scope(),
            "message": message,
            "incident": incident,
            "home": {k: detail[k] for k in ("status", "open_incidents", "open_notices", "open_acknowledged")},
            "allowlist": detail["allowlist"],
        }
        if sid is not None:
            out["session_id"] = sid
        return JSONResponse(out, headers=headers)

    @app.get("/v1/incidents")
    def incidents(
        request: Request,
        home_id: str | None = None,
        building_id: str | None = None,
        type: IncidentType | None = None,
        severity: Severity | None = None,
        min_severity: Severity | None = None,
        attacker_fp: str | None = None,
        since: str | None = None,
        until: str | None = None,
        kind: IncidentKind | None = None,
        limit: int = Query(500, ge=1, le=10_000),
    ):
        """Twin and downgrade events, newest first. `kind` filters by how the fleet reads them:
        `alarm` (critical), `warning`, `notice` (a same-name network to confirm) or `info`."""
        _check_ts("since", since)
        _check_ts("until", until)
        rows = queries_for(request).incidents(
            home_id=home_id,
            building_id=building_id,
            type=type,
            severity=severity,
            min_severity=min_severity,
            attacker_fp=attacker_fp,
            since=since,
            until=until,
            kind=kind,
            limit=limit,
        )
        return {"count": len(rows), "incidents": rows}

    @app.get("/v1/fleet/campaigns")
    def campaigns(
        window_hours: float = Query(DEFAULT_WINDOW_HOURS, gt=0, le=24 * 365),
        min_homes: int = Query(2, ge=2),
        active_only: bool = False,
        now: str | None = None,
    ):
        _check_ts("now", now)
        cs = q.campaigns(window_hours=window_hours, min_homes=min_homes, active_only=active_only, now=now)
        return {"window_hours": window_hours, "min_homes": min_homes, "count": len(cs), "campaigns": cs}

    @app.get("/v1/fleet/readiness")
    def readiness(limit: int = Query(20, ge=0, le=500)):
        return q.readiness(limit=limit)

    @app.get("/v1/explain/languages")
    def explain_languages():
        """Languages offered for explanations. Machine-translated ones appear only with SARVAM_API_KEY."""
        return {
            "machine_translation_enabled": translator is not None,
            "languages": translate.languages(translator is not None),
        }

    @app.get("/v1/explain/{event_id}")
    def explain(event_id: str, lang: str = "en"):
        """Fixed templates for en, hi, ta. Other Indian languages are machine-translated from the English
        template output when SARVAM_API_KEY is set, and withheld (English returned, flagged) if any
        identifier or number does not come through unchanged."""
        if lang not in translate.NAMES:
            raise HTTPException(422, f"lang must be one of {', '.join(translate.NAMES)}")
        if lang not in translate.TEMPLATE_LANGS and translator is None:
            raise HTTPException(
                422, f"{translate.NAMES[lang]} needs machine translation, which is off here (set SARVAM_API_KEY)"
            )
        ev = store.get(event_id)
        if ev is None:
            raise HTTPException(404, f"unknown event {event_id}")
        if lang in translate.TEMPLATE_LANGS:
            return {
                **explain_event(ev, lang),
                "requested_lang": lang,
                "source": "template",
                "translation_withheld": False,
                "withheld_reason": None,
            }
        return translate.translate_explanation(explain_event(ev, "en"), lang, translator, store)

    @app.get("/v1/assistant/status")
    def assistant_status():
        return assistant.status()

    @app.post("/v1/assistant")
    async def assistant_ask(request: Request):
        """Ask the operator assistant a question about the fleet. Body: {question, lang?, history?}.
        The answer lists every tool call it is grounded in. 503 when the assistant is off,
        429 over the per-client or daily limit."""
        try:
            body = json.loads(await request.body() or b"null")
        except (json.JSONDecodeError, UnicodeDecodeError):
            body = None
        peer = request.client.host if request.client else None
        try:
            return await assistant.ask(body, client_key(dict(request.headers), peer))
        except AssistantError as exc:
            return JSONResponse({"detail": exc.detail}, status_code=exc.status, headers=exc.headers)

    from .health import mount as mount_health  # witness health and coverage posture
    mount_health(app, store, replay)

    @app.exception_handler(ContractError)
    async def _contract_error(_: Request, exc: ContractError):
        return JSONResponse({"detail": exc.errors}, status_code=422)

    from .whatif_routes import build_router as whatif_router  # migration what-if and dry-run USP plan
    app.include_router(whatif_router(store, queries_for))
    integrations.mount(app, store, queries_for, replay)  # export, webhooks, delivery lag
    from .household import build_router as household_router  # household confirmation of notices
    app.include_router(household_router(store, queries_for, sessions, session_triage, clock))
    from .privacy import build_router as privacy_router  # data manifest, retention, per-home export and erase
    app.include_router(privacy_router(store, queries_for, read_only=read_only, replay=replay, clock=clock))
    from .evidence import build_router as evidence_router  # incident evidence bundle and integrity manifest
    app.include_router(evidence_router(store, queries_for, session_scoped=session_triage, replay=replay))
    from .buildings import build_router as buildings_router  # buildings view and the weekly operator report
    app.include_router(buildings_router(store, queries_for, replay))
    from .search import build_router as search_router  # fleet-wide search for the command menu
    app.include_router(search_router(store))
    from .metrics import build_router as metrics_router  # Prometheus metrics, computed from the store per scrape
    app.include_router(metrics_router(store, replay, lambda: getattr(app.state, "webhooks", None)))
    if mcp_route is not None:
        app.router.routes.append(mcp_route)

    if static_dir is not None:
        _mount_site(app, Path(static_dir).resolve())

    return app


def _mount_site(app: FastAPI, root: Path) -> None:
    """Serve the built dashboard: real files as they are, any other non-API path as index.html."""
    index = root / "index.html"

    @app.get("/{path:path}", include_in_schema=False)
    def site(path: str):
        if path == "v1" or path.startswith("v1/"):
            raise HTTPException(404, "Not Found")
        candidate = (root / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)
        return FileResponse(index)
