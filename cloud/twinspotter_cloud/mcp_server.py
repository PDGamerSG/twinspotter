"""MCP server (stdio) for operator agents.

Exposes the Fleet queries as six read-only tools. The operator assistant
(`assistant.py`) uses the same tools in-process, so both share one definition. Run with:

    python -m twinspotter_cloud.mcp_server        # reads TWINSPOTTER_DB
"""

from __future__ import annotations

from typing import Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from . import __version__
from .config import db_path
from .explain import explain_event
from .queries import DEFAULT_WINDOW_HOURS, NotFound, Queries
from .store import Store

Lang = Literal["en", "hi", "ta"]
Severity = Literal["info", "warning", "critical"]
IncidentType = Literal["twin_detected", "downgrade_attempt"]

INSTRUCTIONS = (
    "Read-only access to the TwinSpotter Fleet: Wi-Fi radio-security events (evil twins, WPA3 downgrade "
    "attempts) and WPA3 readiness for the homes of one ISP. Times are UTC. 'Open' incidents and 'active' "
    "campaigns are counted against the fleet clock (newest event received). Data from the demo comes from "
    "simulation."
)


def build_server(store: Store) -> MCPServer:
    q = Queries(store)
    mcp = MCPServer("twinspotter-fleet", version=__version__, instructions=INSTRUCTIONS)

    @mcp.tool()
    def home_security_status(home_id: str, lang: Lang = "en") -> dict[str, Any]:
        """Security status of one home: status (ok, info, warning, critical), open and total incidents,
        the latest incident with its evidence and a plain-language explanation (en, hi or ta), WPA3
        readiness score, witnesses online and the campaigns the home is part of."""
        try:
            d = q.home(home_id)
        except NotFound:
            raise ToolError(f"Unknown home {home_id!r}. Use fleet_incidents or fleet_campaigns to find home IDs.")
        latest = d["incidents"][0] if d["incidents"] else None
        return {
            "home_id": home_id,
            "building_id": d["building_id"],
            "status": d["status"],
            "open_incidents": d["open_incidents"],
            "incident_count": d["incident_count"],
            "last_seen": d["last_seen"],
            "readiness_score": d["readiness_score"],
            "security_mode": d["security_mode"],
            "blocking_devices": d["blocking_devices"],
            "witnesses_online": d["witnesses_online"],
            "campaign_ids": d["campaign_ids"],
            "latest_incident": None
            if latest is None
            else {
                "event_id": latest["event_id"],
                "ts": latest["ts"],
                "type": latest["type"],
                "severity": latest["severity"],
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
        limit: int = 50,
    ) -> dict[str, Any]:
        """Twin and downgrade incidents across the fleet, newest first, with full evidence. Filter by
        home, building, type, exact or minimum severity, attacker fingerprint, and a UTC time range
        (ISO 8601, for example 2026-12-11T10:00:00Z)."""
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
        span and severity for each campaign, newest first."""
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
        witnesses online, open incidents by severity and type, active campaigns, median readiness and
        homes ready for WPA3-only. Call this first for a general 'how is the fleet' question."""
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
        return plan

    return mcp


def main() -> None:
    build_server(Store(db_path())).run()


if __name__ == "__main__":
    main()
