"""Security-operations endpoints: incident export (OCSF, CEF, syslog, JSON Lines), webhook routing status and
fleet delivery lag. All read-only. Mounted on the API by `mount` (one line in api.py)."""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Callable, Literal

from fastapi import APIRouter, FastAPI, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from . import delivery, export
from .contract import parse_utc
from .queries import Queries
from .store import Store
from .webhooks import WebhookRouter

Severity = Literal["info", "warning", "critical"]
IncidentType = Literal["twin_detected", "downgrade_attempt"]
IncidentKind = Literal["alarm", "warning", "notice", "info"]
ExportFormat = Literal["ocsf", "cef", "syslog", "jsonl"]
EXPORT_MAX = 10_000


def _check_ts(name: str, value: str | None) -> None:
    if value is None:
        return
    try:
        parse_utc(value)
    except ValueError as exc:
        raise HTTPException(422, f"{name}: {exc}") from None


def build_router(
    store: Store,
    queries_for: Callable[[Request], Queries],
    webhooks: WebhookRouter,
    replay: Any | None = None,
) -> APIRouter:
    router = APIRouter()
    syslog_host = os.environ.get("TWINSPOTTER_SYSLOG_HOSTNAME", "").strip() or "twinspotter-fleet"

    @router.get("/v1/incidents/export")
    def export_incidents(
        request: Request,
        format: ExportFormat = "ocsf",
        home_id: str | None = None,
        building_id: str | None = None,
        type: IncidentType | None = None,
        severity: Severity | None = None,
        min_severity: Severity | None = None,
        attacker_fp: str | None = None,
        since: str | None = None,
        until: str | None = None,
        kind: IncidentKind | None = None,
        limit: int = Query(500, ge=1, le=EXPORT_MAX),
        framing: Literal["lf", "octet"] = "lf",
        download: bool = True,
    ):
        """Incidents (same filters as `/v1/incidents`, newest first) streamed one record per line:
        `ocsf` (OCSF 1.10.0 Detection Finding JSON), `cef` (ArcSight CEF:0), `syslog` (the CEF line in an
        RFC 5424 message; `framing=octet` for RFC 6587 octet counting) or `jsonl` (the incidents as they are)."""
        _check_ts("since", since)
        _check_ts("until", until)
        rows = queries_for(request).incidents(
            home_id=home_id, building_id=building_id, type=type, severity=severity, min_severity=min_severity,
            attacker_fp=attacker_fp, since=since, until=until, kind=kind, limit=limit,
        )
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        headers = {"X-TwinSpotter-Count": str(len(rows))}
        if replay is not None:
            headers["X-TwinSpotter-Source"] = "simulation"
        if download:
            headers["Content-Disposition"] = (
                f'attachment; filename="twinspotter-incidents-{stamp}.{export.EXTENSIONS[format]}"'
            )
        media = export.MEDIA_TYPES[format]
        if format == "syslog" and framing == "octet":
            media = "application/octet-stream"
        return StreamingResponse(
            export.lines(rows, format, hostname=syslog_host, framing=framing), media_type=media, headers=headers
        )

    @router.get("/v1/webhooks")
    def webhooks_status(limit: int = Query(50, ge=1, le=200)):
        """Webhook destinations (secrets and URL paths redacted), the signature scheme, recent deliveries with
        every attempt, and what the built-in demo sink received. Destinations come only from server
        configuration; there is no endpoint to add one."""
        return {"simulated": replay is not None, **webhooks.snapshot(limit)}

    @router.get("/v1/fleet/delivery")
    def fleet_delivery(request: Request, window_hours: float | None = Query(None, gt=0, le=24 * 365)):
        """Delivery lag across the fleet: events that reached the service more than the threshold after the
        gateway recorded them (`received_at - ts`), homes affected, the largest lag and recent delayed
        incidents. `window_hours` counts only events detected in that many hours before the fleet clock."""
        since = None
        if window_hours is not None:
            clock = store.max_epoch()
            since = (clock or 0.0) - window_hours * 3600
        out = delivery.fleet_delivery(store, since)
        outages = (replay.status().get("wan_outages") if replay is not None else None) or []
        return {**out, "window_hours": window_hours, "simulated_outages": outages}

    return router


def mount(app: FastAPI, store: Store, queries_for: Callable[[Request], Queries], replay: Any | None = None,
          webhooks: WebhookRouter | None = None) -> WebhookRouter:
    """Add the export, webhook and delivery endpoints and route newly ingested incidents to webhooks."""
    webhooks = webhooks or WebhookRouter.from_env(simulated=replay is not None)
    store.add_listener(webhooks.submit)
    app.state.webhooks = webhooks
    app.include_router(build_router(store, queries_for, webhooks, replay))
    return webhooks
