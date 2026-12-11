"""Witness health and coverage posture: is the detection software alive and cheap on every gateway, and how much
of the benchmark's detection does each home have right now?

Every gateway sends a `heartbeat` (witnesses_online, frames_processed, cpu_pct, mem_mb) every
`expected_heartbeat_s`. From the stored heartbeats, per home:

- heartbeat delivery: heartbeats received in the window divided by those expected (window length, or the time since
  the home's first heartbeat, over the interval; capped at 1). Received means stored with its `ts` in the window,
  late or not.
- stale: no heartbeat for more than `stale_intervals` intervals (or none ever: `no_heartbeat`).
- witness offline: the latest `witnesses_online` is below the home's installed size, which is the most witnesses the
  home has reported online, or the `witnesses_total` of its incidents.
- over budget: the latest `cpu_pct` or `mem_mb` above the operator's budget. These are values reported by the
  simulated gateways; the figures come from the witness engine measured on a laptop, not from gateway hardware.
- delayed deliveries: events that reached the service more than the delay threshold after the gateway recorded them
  (`delivery.py`). Informational: the home was out of reach for a while, its detections are unchanged.

A home is `stale`, else `degraded` (witness offline, over budget, or delivery below `min_delivery`), else `healthy`.

Coverage posture: homes per deployment tier (gateway alone, + 1 node, + 2 nodes), by installed size and by witnesses
online now, each with the benchmark's alarm rate for the careful attacker (A4) in that tier. These rates come from
simulation (bench/results/summary.md, evaluation seeds 4000-4149); they are a reference, not a measurement of the
fleet. Homes below two nodes are listed as the ones that would gain coverage with one more node.

Mounted on the API with one line (`mount`); the read-only MCP tool is added by `register_mcp_tools`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException, Query

from . import config, delivery
from .contract import INCIDENT_TYPES, format_utc, parse_utc
from .store import Store

DEFAULT_EXPECTED_S = 10800.0      # the showcase repeats each heartbeat every 3 h; a deployment would use 3600
DEFAULT_STALE_INTERVALS = 2.0
DEFAULT_BUDGET_CPU_PCT = 2.0
DEFAULT_BUDGET_MEM_MB = 128.0
DEFAULT_MIN_DELIVERY = 0.9
DEFAULT_WINDOW_HOURS = 24.0
GAP_FACTOR = 1.5                  # a home missed at least one heartbeat when two are more than 1.5 intervals apart
HOUR = 3600.0

MEASUREMENT_BASIS = (
    "Values reported by the simulated gateways in their heartbeats. The figures come from the witness engine "
    "measured on a laptop reading capture files, not from gateway hardware."
)
POSTURE_SOURCE = (
    "simulation: benchmark alarm rate for the careful attacker (A4) per deployment, evaluation seeds 4000-4149, "
    "bench/results/summary.md"
)
ATTACKER = "A4 careful attacker: an evil twin with a faked clock, a tracked sequence counter and power matched at one node"

# Copied from bench/results/summary.md (simulation). The only reference figures this module uses.
TIERS: list[dict[str, Any]] = [
    {"tier": "gateway_only", "label": "Gateway alone", "witnesses": 1, "reference_alarm_rate": 0.853},
    {"tier": "one_node", "label": "Gateway + 1 node", "witnesses": 2, "reference_alarm_rate": 0.967},
    {"tier": "two_nodes", "label": "Gateway + 2 nodes", "witnesses": 3, "reference_alarm_rate": 0.987},
]
RATE = {t["tier"]: t["reference_alarm_rate"] for t in TIERS}
NEXT_TIER = {"gateway_only": "one_node", "one_node": "two_nodes"}

# reason code -> does it degrade the home (stale is its own status)
REASONS = ("no_heartbeat", "stale", "witness_offline", "cpu_over_budget", "mem_over_budget", "low_delivery",
           "delayed_delivery")
DEGRADING = {"witness_offline", "cpu_over_budget", "mem_over_budget", "low_delivery"}
STATUS_ORDER = {"stale": 0, "degraded": 1, "healthy": 2}


def tier_of(witnesses: int | None) -> str | None:
    """Deployment tier for a number of witnesses (the gateway counts as one)."""
    if not witnesses or witnesses < 1:
        return None
    return ("gateway_only", "one_node", "two_nodes")[min(witnesses, 3) - 1]


@dataclass(frozen=True)
class HealthSettings:
    expected_heartbeat_s: float = DEFAULT_EXPECTED_S
    stale_intervals: float = DEFAULT_STALE_INTERVALS
    budget_cpu_pct: float = DEFAULT_BUDGET_CPU_PCT
    budget_mem_mb: float = DEFAULT_BUDGET_MEM_MB
    min_delivery: float = DEFAULT_MIN_DELIVERY

    @property
    def stale_after_s(self) -> float:
        return self.stale_intervals * self.expected_heartbeat_s

    @classmethod
    def from_env(cls) -> "HealthSettings":
        return cls(
            expected_heartbeat_s=config.env_float("TWINSPOTTER_HEARTBEAT_EXPECTED_S", DEFAULT_EXPECTED_S, minimum=60.0),
            stale_intervals=config.env_float("TWINSPOTTER_HEALTH_STALE_INTERVALS", DEFAULT_STALE_INTERVALS, minimum=1.0),
            budget_cpu_pct=config.env_float("TWINSPOTTER_BUDGET_CPU_PCT", DEFAULT_BUDGET_CPU_PCT),
            budget_mem_mb=config.env_float("TWINSPOTTER_BUDGET_MEM_MB", DEFAULT_BUDGET_MEM_MB),
            min_delivery=min(1.0, config.env_float("TWINSPOTTER_HEALTH_MIN_DELIVERY", DEFAULT_MIN_DELIVERY)),
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "expected_heartbeat_s": self.expected_heartbeat_s,
            "stale_after_intervals": self.stale_intervals,
            "stale_after_s": self.stale_after_s,
            "budget_cpu_pct": self.budget_cpu_pct,
            "budget_mem_mb": self.budget_mem_mb,
            "min_delivery": self.min_delivery,
            "delay_threshold_s": delivery.threshold_s(),
        }


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return format_utc(datetime.fromtimestamp(round(epoch, 3), tz=timezone.utc))


def _pctl(values: list[float], q: float) -> float | None:
    """Nearest-rank percentile."""
    if not values:
        return None
    s = sorted(values)
    return s[max(0, math.ceil(q * len(s)) - 1)]


def _dist(values: list[float]) -> dict[str, float | None]:
    return {"p50": _pctl(values, 0.5), "p95": _pctl(values, 0.95), "max": max(values) if values else None}


def _trailing_since(beats: list[dict[str, Any]], bad) -> float | None:
    """Epoch of the first heartbeat of the trailing run for which `bad(beat)` holds."""
    since = None
    for b in reversed(beats):
        if not bad(b):
            break
        since = b["epoch"]
    return since


# ---- per-home computation ---------------------------------------------------------------------------------------


class _Fleet:
    """The rows one health answer needs, read once."""

    def __init__(self, store: Store, s: HealthSettings, clock: float):
        self.s = s
        self.clock = clock
        self.homes = [r["home_id"] for r in store.rows(
            "SELECT DISTINCT home_id FROM events WHERE ts_epoch <= ? ORDER BY home_id", (clock,))]
        self.building: dict[str, str | None] = {}
        for r in store.rows("SELECT home_id, building_id FROM events WHERE building_id IS NOT NULL AND ts_epoch <= ? "
                            "ORDER BY ts_epoch, event_id", (clock,)):
            self.building[r["home_id"]] = r["building_id"]
        self.beats: dict[str, list[dict[str, Any]]] = {}
        for r in store.rows(
            "SELECT home_id, ts, ts_epoch AS epoch, json_extract(body, '$.witnesses_online') AS witnesses, "
            "json_extract(body, '$.cpu_pct') AS cpu, json_extract(body, '$.mem_mb') AS mem, "
            "json_extract(body, '$.frames_processed') AS frames "
            "FROM events WHERE type = 'heartbeat' AND ts_epoch <= ? ORDER BY ts_epoch, event_id", (clock,)
        ):
            self.beats.setdefault(r["home_id"], []).append(r)
        self.total: dict[str, int] = {
            r["home_id"]: r["n"] for r in store.rows(
                "SELECT home_id, MAX(json_extract(body, '$.witnesses_total')) AS n FROM events "
                f"WHERE type IN ({','.join('?' * len(INCIDENT_TYPES))}) AND ts_epoch <= ? GROUP BY home_id",
                (*INCIDENT_TYPES, clock),
            ) if r["n"] is not None
        }
        self.recent_incidents: dict[str, int] = {
            r["home_id"]: r["n"] for r in store.rows(
                "SELECT home_id, COUNT(*) AS n FROM events "
                f"WHERE type IN ({','.join('?' * len(INCIDENT_TYPES))}) AND severity IN ('warning', 'critical') "
                "AND ts_epoch > ? AND ts_epoch <= ? GROUP BY home_id",
                (*INCIDENT_TYPES, clock - 24 * HOUR, clock),
            )
        }

    def delayed(self, store: Store, since: float) -> dict[str, dict[str, Any]]:
        lag = delivery._LAG_SQL  # noqa: SLF001 - the same definition of lag as the delivery endpoint
        return {
            r["home_id"]: r for r in store.rows(
                f"SELECT home_id, COUNT(*) AS n, MAX({lag}) AS max_lag, MAX(received_at) AS last FROM events "
                f"WHERE {lag} > ? AND ts_epoch > ? AND ts_epoch <= ? GROUP BY home_id",
                (delivery.threshold_s(), since, self.clock),
            )
        }

    def delivery_of(self, beats: list[dict[str, Any]], window_s: float) -> tuple[int, int] | None:
        """(received, expected) heartbeats in the window ending at the clock; None for a home that never sent one."""
        if not beats:
            return None
        start = self.clock - window_s
        interval = self.s.expected_heartbeat_s
        first = beats[0]["epoch"]
        if first > start:  # the home started reporting inside the window: its first heartbeat counts
            expected = math.floor((self.clock - first) / interval + 1e-9) + 1
        else:
            expected = max(1, math.floor(window_s / interval + 1e-9))
        received = sum(1 for b in beats if b["epoch"] > start)
        return min(received, expected), expected

    def home(self, home_id: str, window_s: float, delayed: dict[str, dict[str, Any]]) -> dict[str, Any]:
        s, clock = self.s, self.clock
        beats = self.beats.get(home_id, [])
        last = beats[-1] if beats else None
        installed = max([b["witnesses"] for b in beats] + [self.total.get(home_id) or 0]) or None
        online = last["witnesses"] if last else None
        reasons: list[dict[str, Any]] = []

        def add(code: str, detail: str, since: float | None) -> None:
            reasons.append({"code": code, "detail": detail, "since": _iso(since)})

        stale = last is None or clock - last["epoch"] > s.stale_after_s
        if last is None:
            add("no_heartbeat", "No heartbeat received from this home.", None)
        elif stale:
            hours = (clock - last["epoch"]) / HOUR
            add("stale", f"No heartbeat for {hours:.1f} h (expected every {s.expected_heartbeat_s / HOUR:g} h).",
                last["epoch"])
        if last is not None and installed and online is not None and online < installed:
            add("witness_offline", f"{online} of {installed} witnesses online.",
                _trailing_since(beats, lambda b: b["witnesses"] < installed))
        if last is not None and last["cpu"] is not None and last["cpu"] > s.budget_cpu_pct:
            add("cpu_over_budget", f"CPU {last['cpu']:g}% over the {s.budget_cpu_pct:g}% budget.",
                _trailing_since(beats, lambda b: (b["cpu"] or 0) > s.budget_cpu_pct))
        if last is not None and last["mem"] is not None and last["mem"] > s.budget_mem_mb:
            add("mem_over_budget", f"Memory {last['mem']:g} MB over the {s.budget_mem_mb:g} MB budget.",
                _trailing_since(beats, lambda b: (b["mem"] or 0) > s.budget_mem_mb))
        rd = self.delivery_of(beats, window_s)
        rate = rd[0] / rd[1] if rd else None
        if rate is not None and rate < s.min_delivery:
            add("low_delivery", f"{rd[0]} of {rd[1]} expected heartbeats received in the last "
                f"{window_s / HOUR:g} h.", None)
        late = delayed.get(home_id)
        if late:
            add("delayed_delivery", f"{late['n']} events delivered late (up to {round(late['max_lag'] / 60)} min): "
                "the gateway was out of reach and sent its queue later.", None)
        codes = {r["code"] for r in reasons}
        status = "stale" if stale else "degraded" if codes & DEGRADING else "healthy"
        t_inst, t_on = tier_of(installed), None if stale else tier_of(online)
        return {
            "home_id": home_id,
            "building_id": self.building.get(home_id),
            "status": status,
            "reasons": reasons,
            "last_heartbeat": last["ts"] if last else None,
            "since_last_heartbeat_s": round(clock - last["epoch"]) if last else None,
            "witnesses_online": online,
            "witnesses_installed": installed,
            "tier_installed": t_inst,
            "tier_online": t_on,
            "reference_alarm_rate_installed": RATE.get(t_inst) if t_inst else None,
            "reference_alarm_rate_online": RATE.get(t_on) if t_on else None,
            "cpu_pct": last["cpu"] if last else None,
            "mem_mb": last["mem"] if last else None,
            "frames_processed": last["frames"] if last else None,
            "heartbeats_received": rd[0] if rd else 0,
            "heartbeats_expected": rd[1] if rd else None,
            "delivery_rate": round(rate, 4) if rate is not None else None,
            "delayed_events": late["n"] if late else 0,
            "max_lag_s": round(late["max_lag"]) if late else 0,
            "recent_incidents_24h": self.recent_incidents.get(home_id, 0),
        }


def _clock(store: Store, now: str | None) -> float | None:
    return parse_utc(now).timestamp() if now is not None else store.max_epoch()


def _posture(rows: list[dict[str, Any]]) -> dict[str, Any]:
    tiers = []
    for t in TIERS:
        tiers.append({
            **t,
            "homes_installed": sum(1 for r in rows if r["tier_installed"] == t["tier"]),
            "homes_online": sum(1 for r in rows if r["tier_online"] == t["tier"]),
        })
    upgrade = []
    for frm, to in NEXT_TIER.items():
        ids = sorted(r["home_id"] for r in rows if r["tier_installed"] == frm)
        upgrade.append({
            "from_tier": frm, "to_tier": to, "homes": len(ids), "home_ids": ids,
            "from_rate": RATE[frm], "to_rate": RATE[to],
        })
    order = [t["tier"] for t in TIERS]
    restore = [
        {"home_id": r["home_id"], "building_id": r["building_id"], "tier_installed": r["tier_installed"],
         "tier_online": r["tier_online"], "from_rate": RATE[r["tier_online"]], "to_rate": RATE[r["tier_installed"]]}
        for r in rows
        if r["tier_online"] and r["tier_installed"] and order.index(r["tier_online"]) < order.index(r["tier_installed"])
    ]
    return {
        "source": POSTURE_SOURCE,
        "simulated": True,
        "attacker": ATTACKER,
        "tiers": tiers,
        "homes_not_reporting": sum(1 for r in rows if r["tier_online"] is None),
        "upgrade": upgrade,
        "homes_that_would_gain": sum(u["homes"] for u in upgrade),
        "restore": restore,
    }


def fleet_health(
    store: Store,
    settings: HealthSettings,
    now: str | None = None,
    window_hours: float = DEFAULT_WINDOW_HOURS,
    limit: int = 50,
    simulated_issues: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Fleet-wide health: status counts, heartbeat delivery, resources against budgets, delayed deliveries,
    coverage posture and the homes with an issue (stale first, then degraded, then informational)."""
    clock = _clock(store, now)
    base = {"fleet_clock": _iso(clock), "window_hours": window_hours, "settings": settings.as_dict(),
            "simulated_issues": simulated_issues or []}
    if clock is None:
        clock = datetime.now(timezone.utc).timestamp()
    f = _Fleet(store, settings, clock)
    window_s = window_hours * HOUR
    delayed = f.delayed(store, clock - window_s)
    rows = [f.home(h, window_s, delayed) for h in f.homes]
    week = [f.delivery_of(f.beats.get(h, []), 7 * 24 * HOUR) for h in f.homes]
    week = [w for w in week if w]
    received = sum(r["heartbeats_received"] for r in rows if r["heartbeats_expected"])
    expected = sum(r["heartbeats_expected"] for r in rows if r["heartbeats_expected"])
    reported = [r for r in rows if r["cpu_pct"] is not None]
    over_cpu = [r for r in reported if r["cpu_pct"] > settings.budget_cpu_pct]
    over_mem = [r for r in reported if r["mem_mb"] is not None and r["mem_mb"] > settings.budget_mem_mb]
    issues = sorted(
        (r for r in rows if r["reasons"]),
        key=lambda r: (STATUS_ORDER[r["status"]], r["reasons"][0]["since"] or "", r["home_id"]),
    )
    return {
        **base,
        "homes": {
            "total": len(rows),
            "healthy": sum(1 for r in rows if r["status"] == "healthy"),
            "degraded": sum(1 for r in rows if r["status"] == "degraded"),
            "stale": sum(1 for r in rows if r["status"] == "stale"),
            "reporting": sum(1 for r in rows if r["status"] != "stale"),
        },
        # degraded homes per reason (a home can have several); stale homes are counted apart, not here
        "degraded_reasons": {
            code: sum(1 for r in rows if r["status"] == "degraded" and any(x["code"] == code for x in r["reasons"]))
            for code in sorted(DEGRADING, key=REASONS.index)
        },
        "witnesses": {
            "online": sum(r["witnesses_online"] or 0 for r in rows if r["status"] != "stale"),
            "installed": sum(r["witnesses_installed"] or 0 for r in rows),
            "homes_with_witness_offline": sum(1 for r in rows if any(x["code"] == "witness_offline" for x in r["reasons"])),
        },
        "heartbeat_delivery": {
            "window_hours": window_hours,
            "received": received,
            "expected": expected,
            "rate": round(received / expected, 4) if expected else None,
            "rate_7d": {
                "received": sum(w[0] for w in week),
                "expected": sum(w[1] for w in week),
                "rate": round(sum(w[0] for w in week) / sum(w[1] for w in week), 4) if week else None,
            },
            "homes_below_min": sum(1 for r in rows if any(x["code"] == "low_delivery" for x in r["reasons"])),
        },
        "resources": {
            "measurement_basis": MEASUREMENT_BASIS,
            "budget_cpu_pct": settings.budget_cpu_pct,
            "budget_mem_mb": settings.budget_mem_mb,
            "homes_reporting": len(reported),
            "cpu_pct": _dist([r["cpu_pct"] for r in reported]),
            "mem_mb": _dist([r["mem_mb"] for r in reported if r["mem_mb"] is not None]),
            "homes_over_cpu": len(over_cpu),
            "homes_over_mem": len(over_mem),
            "homes_over_budget": len({r["home_id"] for r in over_cpu + over_mem}),
            "homes": [{"home_id": r["home_id"], "cpu_pct": r["cpu_pct"], "mem_mb": r["mem_mb"]} for r in reported],
        },
        "delivery": {
            "threshold_s": delivery.threshold_s(),
            "homes_with_delayed": len(delayed),
            "delayed_events": sum(d["n"] for d in delayed.values()),
            "max_lag_s": round(max((d["max_lag"] for d in delayed.values()), default=0.0)),
        },
        "posture": _posture(rows),
        "issues_total": len(issues),
        "issues": issues[: max(0, limit)],
    }


def home_health(
    store: Store, settings: HealthSettings, home_id: str, now: str | None = None, window_hours: float = 168.0
) -> dict[str, Any]:
    """One home: the fleet row, the heartbeat series of the window with gaps marked, and the reference alarm rates of
    its tiers. Raises KeyError for a home with no events."""
    clock = _clock(store, now)
    if clock is None:
        raise KeyError(home_id)
    f = _Fleet(store, settings, clock)
    if home_id not in f.homes:
        raise KeyError(home_id)
    window_s = window_hours * HOUR
    day = DEFAULT_WINDOW_HOURS * HOUR  # the status and reasons are judged as on the fleet page
    row = f.home(home_id, day, f.delayed(store, clock - day))
    gap_s = GAP_FACTOR * settings.expected_heartbeat_s
    beats = [b for b in f.beats.get(home_id, []) if b["epoch"] > clock - window_s]
    series, gaps, prev = [], [], None
    for b in beats:
        gap = prev is not None and b["epoch"] - prev["epoch"] > gap_s
        if gap:
            gaps.append({"from": prev["ts"], "to": b["ts"], "hours": round((b["epoch"] - prev["epoch"]) / HOUR, 2),
                         "open": False})
        series.append({"ts": b["ts"], "witnesses_online": b["witnesses"], "cpu_pct": b["cpu"], "mem_mb": b["mem"],
                       "frames_processed": b["frames"], "gap_before": gap})
        prev = b
    if prev is not None and clock - prev["epoch"] > gap_s:
        gaps.append({"from": prev["ts"], "to": None, "hours": round((clock - prev["epoch"]) / HOUR, 2), "open": True})
    week = f.delivery_of(f.beats.get(home_id, []), window_s)
    return {
        **row,
        "fleet_clock": _iso(clock),
        "window_hours": window_hours,
        "delivery_window": {"received": week[0], "expected": week[1], "rate": round(week[0] / week[1], 4)}
        if week else None,
        "settings": settings.as_dict(),
        "measurement_basis": MEASUREMENT_BASIS,
        "posture_source": POSTURE_SOURCE,
        "next_tier": NEXT_TIER.get(row["tier_installed"]) if row["tier_installed"] else None,
        "reference_alarm_rate_next": RATE[NEXT_TIER[row["tier_installed"]]]
        if row["tier_installed"] in NEXT_TIER else None,
        "gaps": gaps,
        "series": series,
    }


# ---- HTTP ---------------------------------------------------------------------------------------------------------


def _check_now(now: str | None) -> None:
    if now is None:
        return
    try:
        parse_utc(now)
    except ValueError as exc:
        raise HTTPException(422, f"now: {exc}") from None


def _simulated(replay: Any | None) -> list[dict[str, Any]]:
    return (replay.status().get("health_issues") if replay is not None else None) or []


def build_router(store: Store, replay: Any | None = None) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/fleet/health")
    def fleet_health_route(
        window_hours: float = Query(DEFAULT_WINDOW_HOURS, gt=0, le=24 * 30),
        limit: int = Query(50, ge=0, le=1000),
        now: str | None = None,
    ):
        """Witness health across the fleet: homes healthy, degraded or stale; heartbeat delivery (received over
        expected in `window_hours` and 7 days); CPU and memory from the latest heartbeats against the budgets
        (values reported by the simulated gateways, measured on a laptop); homes with delayed deliveries; coverage
        posture per deployment tier with the benchmark's A4 alarm rate (simulation); the homes with an issue."""
        _check_now(now)
        out = fleet_health(store, HealthSettings.from_env(), now=now, window_hours=window_hours, limit=limit,
                           simulated_issues=_simulated(replay))
        return {"simulated": replay is not None, **out}

    @router.get("/v1/homes/{home_id}/health")
    def home_health_route(
        home_id: str, window_hours: float = Query(168.0, gt=0, le=24 * 30), now: str | None = None
    ):
        """One home's witness health: status and reasons, tiers with reference alarm rates (simulation), and the
        heartbeat series of the window with gaps (more than 1.5 intervals between heartbeats) marked."""
        _check_now(now)
        try:
            out = home_health(store, HealthSettings.from_env(), home_id, now=now, window_hours=window_hours)
        except KeyError:
            raise HTTPException(404, f"unknown home {home_id}") from None
        scripted = [i for i in _simulated(replay) if i.get("home_id") == home_id]
        return {"simulated": replay is not None, "simulated_issues": scripted, **out}

    return router


def mount(app: FastAPI, store: Store, replay: Any | None = None) -> None:
    """Add the health endpoints to the API."""
    app.include_router(build_router(store, replay))


# ---- MCP (read-only) ----------------------------------------------------------------------------------------------


def register_mcp_tools(mcp: Any, store: Store) -> None:
    """Adds the read-only `fleet_health` tool to an MCPServer."""
    from mcp.server.mcpserver.exceptions import ToolError

    @mcp.tool(name="fleet_health")
    def fleet_health_tool(home_id: str | None = None, limit: int = 20) -> dict[str, Any]:
        """Witness health and coverage posture. Without `home_id`: homes healthy, degraded (a witness offline, CPU or
        memory over the operator budget, heartbeats missing) or stale (no heartbeat for more than two intervals),
        heartbeat delivery rate, resources against budgets, homes with delayed deliveries, homes per deployment tier
        (gateway alone, + 1 node, + 2 nodes) with the benchmark alarm rate for the careful attacker A4 in each tier
        (simulation, not a fleet measurement), the homes that would gain coverage with one more node, and the homes
        with an issue. With `home_id`: that home's status, reasons, tiers and heartbeat gaps. CPU and memory are values
        reported by the simulated gateways, measured on a laptop, not on gateway hardware."""
        s = HealthSettings.from_env()
        if home_id:
            try:
                out = home_health(store, s, home_id)
            except KeyError:
                raise ToolError(f"Unknown home {home_id!r}. Call fleet_health without home_id to list homes with issues.")
            out.pop("series", None)
            return out
        out = fleet_health(store, s, limit=max(0, min(limit, 100)))
        out["resources"].pop("homes", None)
        for u in out["posture"]["upgrade"]:
            u["home_ids"] = u["home_ids"][:20]
        return out
