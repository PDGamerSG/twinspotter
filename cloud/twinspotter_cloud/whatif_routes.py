"""HTTP routes and read-only MCP tools for the migration what-if (`whatif.py`) and the dry-run USP plan (`usp.py`).

Kept apart from `api.py` and `mcp_server.py`, which register them with one line each.
"""

from __future__ import annotations

from typing import Any, Callable, Literal

from fastapi import APIRouter, HTTPException, Query, Request

from .queries import NotFound, Queries
from .store import Store
from .usp import PLAN_TARGETS, render_plan
from .whatif import TARGETS, fleet_whatif, home_exists, home_whatif, latest_report

Target = Literal["current", "wpa3_transition", "wpa3_compatibility", "wpa3_only", "wifi7_mlo"]
PlanTarget = Literal["plan", "current", "wpa3_transition", "wpa3_compatibility", "wpa3_only", "wifi7_mlo"]


def usp_plan(store: Store, q: Queries, home_id: str, target: str = "plan", access_point: int = 1) -> dict[str, Any]:
    """Dry-run USP plan for a home. Raises KeyError for an unknown home."""
    rep = latest_report(store, home_id)
    if rep is None:
        if not home_exists(store, home_id):
            raise KeyError(home_id)
        return {"home_id": home_id, "available": False, "dry_run": True, "sent": False, "target": target,
                "reason": "No readiness report received for this home, so there is no plan to render."}
    try:
        allowlist = q.allowlist(home_id)
    except NotFound:
        allowlist = None
    return render_plan(rep, allowlist, target=target, access_point=access_point)


def build_router(store: Store, queries_for: Callable[[Request], Queries]) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/homes/{home_id}/whatif")
    def home_migration_whatif(home_id: str):
        """For each target configuration (current, wpa3_transition, wpa3_compatibility, wpa3_only, wifi7_mlo): every
        device of the home's latest readiness report as fine, degraded or blocked, with the missing capabilities,
        the reason and a confidence. Derived from simulated association requests."""
        try:
            return home_whatif(store, home_id)
        except KeyError:
            raise HTTPException(404, f"unknown home {home_id}") from None

    @router.get("/v1/fleet/whatif")
    def fleet_migration_whatif(limit: int = Query(10, ge=0, le=100)):
        """Per target: homes that could move with zero blocked devices, homes with one blocker, device counts and
        the device models that block the target (top `limit`)."""
        return fleet_whatif(store, limit=limit)

    @router.get("/v1/homes/{home_id}/plan/usp")
    def home_plan_usp(
        request: Request,
        home_id: str,
        target: PlanTarget = "plan",
        access_point: int = Query(1, ge=1, le=64),
    ):
        """The home's migration plan (or one what-if target) as a dry-run list of TR-369 USP Set operations on
        TR-181 Device.WiFi.AccessPoint.{i}.Security. parameters, plus manual steps and the home's allowlist.
        `dry_run` is always true: nothing is sent to any device."""
        try:
            return usp_plan(store, queries_for(request), home_id, target, access_point)
        except KeyError:
            raise HTTPException(404, f"unknown home {home_id}") from None

    return router


# ---- MCP tools (read-only) ---------------------------------------------------------------------------------------


def register_mcp_tools(mcp: Any, store: Store) -> None:
    """Adds home_migration_whatif, fleet_migration_whatif and home_usp_plan to an MCPServer."""
    from mcp.server.mcpserver.exceptions import ToolError

    q = Queries(store)

    @mcp.tool()
    def home_migration_whatif(home_id: str, target: Target | None = None) -> dict[str, Any]:
        """WPA3 migration what-if for one home: if the main network moved to a target configuration
        (current, wpa3_transition, wpa3_compatibility = WPA3-Personal Compatibility Mode, wpa3_only, wifi7_mlo = Wi-Fi 7
        security for multi-link), which devices are fine, degraded (join with less security or without multi-link)
        or blocked, with the missing capabilities, a reason and a confidence per device. `can_move` is true when no
        device is blocked. Omit `target` for all five. Derived from simulated association requests."""
        try:
            return home_whatif(store, home_id, (target,) if target else TARGETS)
        except KeyError:
            raise ToolError(f"Unknown home {home_id!r}. Use fleet_incidents or fleet_readiness to find home IDs.")

    @mcp.tool()
    def fleet_migration_whatif(limit: int = 5) -> dict[str, Any]:
        """WPA3 migration what-if for the whole fleet: per target configuration, the homes that could move today
        with zero blocked devices, homes with one blocker, homes blocked only by devices whose SAE support is not
        visible, device counts and the device models that block the target. Call this for 'how many homes can go
        WPA3-only / Compatibility Mode / Wi-Fi 7' questions."""
        return fleet_whatif(store, limit=max(0, min(limit, 50)))

    @mcp.tool()
    def home_usp_plan(home_id: str, target: PlanTarget = "plan") -> dict[str, Any]:
        """Dry run: the home's migration plan (target 'plan') or one what-if target as TR-369 USP Set operations on
        TR-181 Device.WiFi.AccessPoint.{i}.Security. parameters (ModeEnabled, MFPConfig, TransitionDisableIndication,
        ...), with manual steps (moving devices to an IoT network) and the home's allowlist. Nothing is sent to any
        device; this only shows what a USP controller would send."""
        if target not in PLAN_TARGETS:
            raise ToolError(f"target must be one of {', '.join(PLAN_TARGETS)}")
        try:
            return usp_plan(store, q, home_id, target)
        except KeyError:
            raise ToolError(f"Unknown home {home_id!r}.")
