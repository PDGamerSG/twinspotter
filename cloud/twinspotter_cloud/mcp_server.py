"""MCP server for operator agents: stdio, and streamable HTTP at /mcp inside the Fleet API.

Exposes the Fleet queries as twelve read-only tools (incident triage state and each home's allowlist are
read here too; triage is written only through the HTTP API). The operator assistant
(`assistant.py`) uses the same tools in-process, so both share one definition. Run with:

    python -m twinspotter_cloud.mcp_server        # stdio, reads TWINSPOTTER_DB

The HTTP API mounts the same server at /mcp (stateless streamable HTTP, JSON responses, a per-client
request limit), see `http_route`.
"""

from __future__ import annotations

import time
from typing import Any, Callable, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from . import __version__
from .config import db_path
from .explain import ACTION_NAMES, explain_event
from .queries import DEFAULT_WINDOW_HOURS, NotFound, Queries
from .store import Store

Lang = Literal["en", "hi", "ta"]
Severity = Literal["info", "warning", "critical"]
IncidentType = Literal["twin_detected", "downgrade_attempt"]
IncidentKind = Literal["alarm", "warning", "notice", "info"]

STATUS_MEANING = {
    "critical": "Under attack: an open alarm with evidence of an attack on this home's Wi-Fi.",
    "warning": "Suspicious activity: an open warning that is not yet an alarm.",
    "notice": (
        "Not under attack: a new network with this home's name appeared nearby and no harm has been seen. "
        "It is not known yet whether it is a neighbour's network; the household or operator should confirm."
    ),
    "info": "Informational events only; nothing to act on.",
    "ok": "No open incidents.",
}

INSTRUCTIONS = (
    "Read-only access to the TwinSpotter Fleet: Wi-Fi radio-security events (evil twins, WPA3 downgrade "
    "attempts) and WPA3 readiness for the homes of one ISP. Times are UTC. 'Open' incidents and 'active' "
    "campaigns are counted against the fleet clock (newest event received). Each incident has a kind: "
    "'alarm' (critical, evidence of an attack), 'warning', or 'notice' (a new network with the home's name "
    "and no sign of harm: a question to confirm, not an attack). Each incident also has an operator triage "
    "state: 'open', 'acknowledged' (still open, someone is on it), 'resolved' or 'known_neighbour' (a notice "
    "confirmed as a neighbour's network; its BSSID is on the home's allowlist, which is pushed back to the "
    "gateway). These tools only read; triage is done in the dashboard. Data from the demo comes from simulation."
)


def build_server(store: Store) -> MCPServer:
    q = Queries(store)
    mcp = MCPServer("twinspotter-fleet", version=__version__, instructions=INSTRUCTIONS)

    @mcp.tool()
    def home_security_status(home_id: str, lang: Lang = "en") -> dict[str, Any]:
        """Security status of one home: status (ok, info, notice, warning, critical) and what it means,
        open incidents (alarms and warnings) and open notices (same-name networks to confirm, not
        attacks), the latest incident with its kind, evidence and a plain-language explanation (en, hi
        or ta) and triage state, WPA3 readiness score, witnesses online, the campaigns the home is part of
        and the home's allowlist (`known_neighbours`: BSSIDs confirmed as neighbours, which the gateway
        does not raise notices for)."""
        try:
            d = q.home(home_id)
        except NotFound:
            raise ToolError(f"Unknown home {home_id!r}. Use fleet_incidents or fleet_campaigns to find home IDs.")
        latest = d["incidents"][0] if d["incidents"] else None
        return {
            "home_id": home_id,
            "building_id": d["building_id"],
            "status": d["status"],
            "status_meaning": STATUS_MEANING[d["status"]],
            "open_incidents": d["open_incidents"],
            "open_notices": d["open_notices"],
            "incident_count": d["incident_count"],
            "notice_count": d["notice_count"],
            "notice_in_confirmed_campaign": d["notice_in_confirmed_campaign"],
            "last_seen": d["last_seen"],
            "readiness_score": d["readiness_score"],
            "security_mode": d["security_mode"],
            "blocking_devices": d["blocking_devices"],
            "witnesses_online": d["witnesses_online"],
            "campaign_ids": d["campaign_ids"],
            "open_acknowledged": d["open_acknowledged"],
            "allowlist": d["allowlist"],
            "latest_incident": None
            if latest is None
            else {
                "event_id": latest["event_id"],
                "ts": latest["ts"],
                "type": latest["type"],
                "severity": latest["severity"],
                "kind": latest["kind"],
                "escalated": latest["escalated"],
                "state": latest["state"],
                "triage": latest["triage"],
                "subject_bssid": latest["subject_bssid"],
                "bssid_cloned": latest["bssid_cloned"],
                "score": latest["score"],
                "attacker_fp": latest["attacker_fp"],
                "witnesses_heard": latest["witnesses_heard"],
                "witnesses_total": latest["witnesses_total"],
                "evidence": latest["evidence"],
                "explanation": explain_event(latest, lang),
            },
        }

    @mcp.tool()
    def fleet_incidents(
        home_id: str | None = None,
        building_id: str | None = None,
        type: IncidentType | None = None,
        severity: Severity | None = None,
        min_severity: Severity | None = None,
        attacker_fp: str | None = None,
        since: str | None = None,
        until: str | None = None,
        kind: IncidentKind | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        """Twin and downgrade incidents across the fleet, newest first, with full evidence. Filter by
        home, building, type, exact or minimum severity, attacker fingerprint, a UTC time range
        (ISO 8601, for example 2026-12-11T10:00:00Z) and kind: 'alarm' (critical), 'warning', or
        'notice' (a new same-name network to confirm, not an attack). A notice with `escalated` true
        was followed by an alarm from the same BSSID in that home. Each incident has a triage `state`
        (open, acknowledged, resolved, known_neighbour) and `triage` (note, actor, time; `suppressed` true
        for a notice from a BSSID already on the home's allowlist). `delivery_lag_s` is how long after
        detection the event reached the fleet service; `delayed` is true above the threshold (300 s by
        default), for example when the gateway's WAN link was down and it sent its queue later."""
        try:
            rows = q.incidents(
                home_id=home_id,
                building_id=building_id,
                type=type,
                severity=severity,
                min_severity=min_severity,
                attacker_fp=attacker_fp,
                since=since,
                until=until,
                kind=kind,
                limit=max(1, min(limit, 1000)),
            )
        except ValueError as exc:
            raise ToolError(str(exc))
        return {"count": len(rows), "incidents": rows}

    @mcp.tool()
    def fleet_campaigns(
        window_hours: float = DEFAULT_WINDOW_HOURS, min_homes: int = 2, active_only: bool = False
    ) -> dict[str, Any]:
        """Campaigns: the same attacker radio fingerprint seen by at least `min_homes` homes, where
        consecutive sightings are no more than `window_hours` apart. Returns homes, buildings, time
        span and severity for each campaign, newest first. `confirmed` is false when every sighting is a
        notice (no alarm or warning yet); per home, `notice_only` marks homes that only saw notices."""
        if window_hours <= 0 or min_homes < 2:
            raise ToolError("window_hours must be > 0 and min_homes must be >= 2")
        cs = q.campaigns(window_hours=window_hours, min_homes=min_homes, active_only=active_only)
        return {"window_hours": window_hours, "count": len(cs), "campaigns": cs}

    @mcp.tool()
    def fleet_readiness(limit: int = 10) -> dict[str, Any]:
        """WPA3 readiness across the fleet: distribution of home scores (0 to 100), median, security
        modes, device verdict counts, homes ready for WPA3-only, and the device models that block
        WPA3-only ranked by the number of homes they block. Call this for fleet-wide migration questions."""
        return q.readiness(limit=max(0, min(limit, 50)))

    @mcp.tool()
    def fleet_summary() -> dict[str, Any]:
        """Headline figures for the whole fleet: fleet clock, homes total and protected, buildings,
        witnesses online, open incidents (alarms and warnings) by severity and type, open notices and
        homes to confirm (same-name networks, not attacks), active confirmed and unconfirmed campaigns,
        median readiness and homes ready for WPA3-only. Call this first for a general 'how is the
        fleet' question."""
        return q.summary()

    @mcp.tool()
    def home_migration_plan(home_id: str, lang: Lang = "en") -> dict[str, Any]:
        """WPA3 migration plan for one home from its latest readiness report: score, security mode,
        devices that block WPA3-only (with the capabilities they lack) and the ordered steps, also as
        plain-language text in en, hi or ta."""
        try:
            plan = q.migration_plan(home_id)
        except NotFound:
            raise ToolError(f"Unknown home {home_id!r}.")
        if plan["available"]:
            report = store.get(plan["report_event_id"])
            plan["steps_text"] = explain_event(report, lang)["steps"]
            plan["step_labels"] = [ACTION_NAMES[lang].get(p["action"], p["action"]) for p in plan["steps"]]
        return plan

    from .health import register_mcp_tools as health_tools  # witness health and coverage posture
    health_tools(mcp, store)
    from .whatif_routes import register_mcp_tools  # migration what-if and dry-run USP plan tools
    register_mcp_tools(mcp, store)
    from .household import register_mcp_tools as household_tools  # household answer state, read-only
    household_tools(mcp, store)
    from .search import register_mcp_tools as search_tools  # fleet-wide search, read-only
    search_tools(mcp, store)
    return mcp


class RateLimitedASGI:
    """Wraps an ASGI app with the per-client one-minute limit the operator assistant uses."""

    def __init__(self, app: ASGIApp, per_minute: int, clock: Callable[[], float] = time.monotonic):
        from .assistant import RateLimiter

        self.app = app
        self.per_minute = per_minute
        self.limiter = RateLimiter(per_minute)
        self.clock = clock

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            from .assistant import client_key

            headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
            client = scope.get("client")
            wait = self.limiter.check(client_key(headers, client[0] if client else None), self.clock())
            if wait is not None:
                body = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {
                        "code": -32000,
                        "message": f"Too many requests: at most {self.per_minute} per minute per client. "
                        f"Retry in {wait} s.",
                    },
                }
                await JSONResponse(body, status_code=429, headers={"Retry-After": str(wait)})(scope, receive, send)
                return
        await self.app(scope, receive, send)


def http_route(store: Store, per_minute: int = 60, path: str = "/mcp") -> tuple[MCPServer, Route]:
    """The read-only tools over streamable HTTP, as one route to add to a host app.

    Stateless (no session kept between requests) with JSON responses. DNS-rebinding protection is off:
    the endpoint is public, read-only and unauthenticated by design. The host app must enter
    `server.session_manager.run()` in its lifespan (a mounted app's own lifespan never runs).
    """
    server = build_server(store)
    sub = server.streamable_http_app(
        streamable_http_path=path,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    inner = next(r for r in sub.routes if isinstance(r, Route) and r.path == path)
    return server, Route(path, endpoint=RateLimitedASGI(inner.app, per_minute), include_in_schema=False)


def main() -> None:
    build_server(Store(db_path())).run()


if __name__ == "__main__":
    main()
