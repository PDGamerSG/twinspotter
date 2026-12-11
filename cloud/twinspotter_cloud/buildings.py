"""Buildings view and the weekly operator report.

The event contract carries a `building_id` and nothing about where a home sits inside the building, so everything
here is per building and per home: counts, a roster ordered by home id, and, for each campaign that touched the
building, the order in which its homes first saw the transmitter ("order of sightings"). Nothing here says where a
home or a transmitter is.

- `GET /v1/buildings`: one row per building: homes, homes by status (the fleet page's rule, `Queries.homes`), alarms
  and notices raised in the 24 h and 7 days before the fleet clock, active campaigns touching the building, homes
  by deployment tier (installed and online, as `health.py` computes them) and homes by witness health.
- `GET /v1/buildings/{building_id}`: the roster (status, tier, witnesses, last event, open alarms and notices) and
  the order of sightings of each campaign touching the building (`Queries.campaigns`).
- `GET /v1/reports/weekly`: per building, the 7 days before the fleet clock: alarms and notices by evidence check,
  triage states of those incidents (`triage.py`), household answers about them (`household.py`), homes whose
  witness health got worse over the week (`health.py`, at the start and the end of the week) and the delivery lag
  (`delivery.py`). JSON, or CSV with a header row as a download.

Counts of alarms and notices are of events raised, whatever their triage state; status counts follow triage, as on
the fleet page. Homes without a building are counted apart (`homes_without_building`) and left out of the rows.

Registered on the API with one line in `api.py` (`build_router`).
"""

from __future__ import annotations

import csv
import io
import re
import statistics
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Any, Callable, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response

from . import delivery, health
from .contract import INCIDENT_TYPES, format_utc, parse_utc
from .household import ANSWERS, GlobalPrompts, describe
from .queries import OPEN_HOURS, Queries, incident_kind
from .read_limits import per_client_limit
from .store import Store

HOUR = 3600.0
DAY = 24 * HOUR
WEEK = 7 * DAY
STATUSES = ("critical", "warning", "notice", "info", "ok")
TIERS = ("gateway_only", "one_node", "two_nodes")
HEALTH = ("healthy", "degraded", "stale")
HEALTH_RANK = {"healthy": 0, "degraded": 1, "stale": 2}
TRIAGE_STATES = ("open", "acknowledged", "resolved", "known_neighbour")
ROSTER_ORDER = "home_id"

NOTE_SIMULATION = (
    "Simulated data: every home, event and heartbeat comes from the replay of a simulated week "
    "(bench/results/showcase_events.jsonl), not from radio hardware."
)
NOTE_INGESTED = "Events as ingested by this Fleet service."
NOTE_SCOPE = (
    "Counts of alarms and notices are of events raised in the week, whatever their triage state. Household answers "
    "are those stored for every operator; answers given in a demo browser session are not included. Witness health "
    "compares each home at the start and at the end of the week."
)


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return format_utc(datetime.fromtimestamp(round(epoch, 3), tz=timezone.utc))


def _epoch(ts: str) -> float:
    return parse_utc(ts).timestamp()


def _source(replay: Any | None) -> dict[str, Any]:
    simulated = replay is not None
    return {
        "simulated": simulated,
        "data_source": "simulation" if simulated else "ingested",
        "note": NOTE_SIMULATION if simulated else NOTE_INGESTED,
    }


def health_rows(store: Store, clock: float | None) -> dict[str, dict[str, Any]]:
    """Witness health of every home as `GET /v1/fleet/health` judges it at `clock` (24 h window), by home id."""
    if clock is None:
        return {}
    f = health._Fleet(store, health.HealthSettings.from_env(), clock)  # noqa: SLF001 - same rows as the health page
    day = health.DEFAULT_WINDOW_HOURS * HOUR
    delayed = f.delayed(store, clock - day)
    return {h: f.home(h, day, delayed) for h in f.homes}


class _View:
    """What the buildings endpoints read, once per request."""

    def __init__(self, q: Queries, now: str | None = None):
        self.q = q
        self.clock = q.clock(now)
        self.homes = q.homes(now=now)
        self.building_of = {h["home_id"]: h["building_id"] for h in self.homes}
        self.by_building: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for h in self.homes:
            if h["building_id"]:
                self.by_building[h["building_id"]].append(h)
        self.incidents = q.incidents(limit=1_000_000)
        self.campaigns = q.campaigns(now=now)
        self.health = health_rows(q.store, self.clock)

    def building_ids(self) -> list[str]:
        return sorted(self.by_building)

    def incidents_of(self, building_id: str) -> list[dict[str, Any]]:
        return [e for e in self.incidents if self.building_of.get(e["home_id"]) == building_id]

    def campaigns_of(self, building_id: str) -> list[dict[str, Any]]:
        return [c for c in self.campaigns if building_id in c["buildings"]]

    def overview(self, building_id: str) -> dict[str, Any]:
        homes = self.by_building[building_id]
        ids = {h["home_id"] for h in homes}
        clock = self.clock or 0.0
        inc = self.incidents_of(building_id)

        def count(kind: str, seconds: float) -> int:
            return sum(1 for e in inc if e["kind"] == kind and _epoch(e["ts"]) >= clock - seconds)

        camps = self.campaigns_of(building_id)
        active = [c["campaign_id"] for c in camps if c["active"]]
        rows = [self.health[h] for h in sorted(ids) if h in self.health]
        status = Counter(h["status"] for h in homes)
        installed = Counter(r["tier_installed"] or "unknown" for r in rows)
        online = Counter(r["tier_online"] or "not_reporting" for r in rows)
        hs = Counter(r["status"] for r in rows)
        return {
            "building_id": building_id,
            "homes": len(homes),
            "status": {s: status.get(s, 0) for s in STATUSES},
            "homes_with_open_alarm_or_warning": sum(1 for h in homes if h["open_incidents"]),
            "homes_to_confirm": sum(1 for h in homes if h["open_notices"]),
            "alarms_24h": count("alarm", DAY),
            "alarms_7d": count("alarm", WEEK),
            "notices_24h": count("notice", DAY),
            "notices_7d": count("notice", WEEK),
            "campaigns_active": len(active),
            "campaign_ids_active": active,
            "campaigns_total": len(camps),
            "tiers_installed": {**{t: installed.get(t, 0) for t in TIERS}, "unknown": installed.get("unknown", 0)},
            "tiers_online": {**{t: online.get(t, 0) for t in TIERS}, "not_reporting": online.get("not_reporting", 0)},
            "health": {s: hs.get(s, 0) for s in HEALTH},
            "last_event": max((h["last_seen"] for h in homes), default=None),
        }

    def last_events(self, home_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Newest event of each home (any type)."""
        if not home_ids:
            return {}
        marks = ",".join("?" * len(home_ids))
        rows = self.q.store.query(
            f"SELECT body, ts FROM events e WHERE home_id IN ({marks}) AND ts_epoch = "
            "(SELECT MAX(ts_epoch) FROM events WHERE home_id = e.home_id) ORDER BY event_id",
            home_ids,
        )
        out: dict[str, dict[str, Any]] = {}
        for ev in rows:
            out.setdefault(ev["home_id"], ev)
        return out

    def roster(self, building_id: str) -> list[dict[str, Any]]:
        homes = sorted(self.by_building[building_id], key=lambda h: h["home_id"])
        ids = [h["home_id"] for h in homes]
        last = self.last_events(ids)
        open_since = (self.clock or 0.0) - OPEN_HOURS * 3600
        by_home: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for e in self.incidents_of(building_id):  # newest first
            by_home[e["home_id"]].append(e)
        out = []
        for h in homes:
            hid = h["home_id"]
            inc = by_home.get(hid, [])
            hr = self.health.get(hid, {})
            ev = last.get(hid)
            out.append({
                "home_id": hid,
                "status": h["status"],
                "health_status": hr.get("status"),
                "tier_installed": hr.get("tier_installed"),
                "tier_online": hr.get("tier_online"),
                "witnesses_online": hr.get("witnesses_online", h["witnesses_online"]),
                "witnesses_total": hr.get("witnesses_installed"),
                "last_event_ts": ev["ts"] if ev else h["last_seen"],
                "last_event_type": ev["type"] if ev else None,
                "last_event_kind": incident_kind(ev) if ev and ev["type"] in INCIDENT_TYPES else None,
                "last_incident_ts": inc[0]["ts"] if inc else None,
                "last_incident_kind": inc[0]["kind"] if inc else None,
                # open alarms: the alarm part of `open_incidents`, by the same rule as Queries.homes
                "open_alarms": sum(
                    1 for e in inc if e["kind"] == "alarm" and e["state"] != "resolved" and _epoch(e["ts"]) >= open_since
                ),
                "open_incidents": h["open_incidents"],
                "open_notices": h["open_notices"],
                "open_acknowledged": h["open_acknowledged"],
                "campaign_ids": h["campaign_ids"],
            })
        return out

    def sightings(self, building_id: str) -> list[dict[str, Any]]:
        """Per campaign touching the building (newest first): its homes in this building in the order they first saw
        it. `offset_s` counts from the building's first sighting."""
        out = []
        for c in self.campaigns_of(building_id):
            here = sorted(
                (h for h in c["homes"] if h["building_id"] == building_id),
                key=lambda h: (_epoch(h["first_seen"]), h["home_id"]),
            )
            if not here:
                continue
            t0 = _epoch(here[0]["first_seen"])
            out.append({
                "campaign_id": c["campaign_id"],
                "attacker_fp": c["attacker_fp"],
                "active": c["active"],
                "confirmed": c["confirmed"],
                "max_severity": c["max_severity"],
                "first_seen": c["first_seen"],
                "last_seen": c["last_seen"],
                "home_count": c["home_count"],
                "homes_in_building": len(here),
                "homes_elsewhere": c["home_count"] - len(here),
                "order": [
                    {
                        "rank": i,
                        "home_id": h["home_id"],
                        "first_seen": h["first_seen"],
                        "last_seen": h["last_seen"],
                        "offset_s": round(_epoch(h["first_seen"]) - t0),
                        "events": h["events"],
                        "max_severity": h["max_severity"],
                        "notice_only": h["notice_only"],
                    }
                    for i, h in enumerate(here, start=1)
                ],
            })
        return out


# ---- weekly report ----------------------------------------------------------------------------------------------


def _by_check(events: list[dict[str, Any]]) -> dict[str, int]:
    """Events per evidence check: an event counts once for each distinct check in its evidence."""
    c: Counter[str] = Counter()
    for e in events:
        for check in {x["check"] for x in e.get("evidence", [])}:
            c[check] += 1
    return dict(sorted(c.items(), key=lambda kv: (-kv[1], kv[0])))


def _degraded(start: dict[str, dict[str, Any]], end: dict[str, dict[str, Any]], ids: list[str]) -> list[dict[str, Any]]:
    """Homes whose witness health is worse at the end of the week than at its start. A home that was not reporting
    at the start is compared from healthy, unless it has never sent a heartbeat."""
    out = []
    for hid in ids:
        e = end.get(hid)
        if e is None or e["status"] == "healthy":
            continue
        s = start.get(hid)
        reporting = s is not None and s["last_heartbeat"] is not None
        if not reporting and e["last_heartbeat"] is None:
            continue
        before = s["status"] if reporting else "not_reporting"
        if HEALTH_RANK[e["status"]] <= HEALTH_RANK.get(before, 0):
            continue
        out.append({
            "home_id": hid,
            "from": before,
            "to": e["status"],
            "reasons": [r["code"] for r in e["reasons"] if r["code"] in health.DEGRADING | {"stale", "no_heartbeat"}],
            "tier_installed": e["tier_installed"],
            "tier_online": e["tier_online"],
        })
    return out


def weekly_report(
    store: Store, q: Queries, replay: Any | None = None, building_id: str | None = None, now: str | None = None
) -> dict[str, Any]:
    """The weekly summary per building (or one). Raises KeyError for an unknown building."""
    v = _View(q, now)
    if building_id is not None and building_id not in v.by_building:
        raise KeyError(building_id)
    ids = [building_id] if building_id is not None else v.building_ids()
    end = v.clock
    start = end - WEEK if end is not None else None
    health_start = health_rows(store, start)
    prompt_rows = GlobalPrompts(store).rows()
    lag_by_home: dict[str, list[float]] = defaultdict(list)
    if start is not None:
        for r in store.rows(
            f"SELECT home_id, {delivery._LAG_SQL} AS lag FROM events WHERE ts_epoch >= ? AND ts_epoch <= ?",  # noqa: SLF001
            (start, end),
        ):
            if r["lag"] is not None:
                lag_by_home[r["home_id"]].append(max(0.0, r["lag"]))
    threshold = delivery.threshold_s()
    now_epoch = datetime.now(timezone.utc).timestamp()
    rows = []
    for b in ids:
        homes = sorted(h["home_id"] for h in v.by_building[b])
        week = [e for e in v.incidents_of(b) if start is not None and _epoch(e["ts"]) >= start]
        alarms = [e for e in week if e["kind"] == "alarm"]
        notices = [e for e in week if e["kind"] == "notice"]
        tri = Counter(e["state"] for e in week)
        week_ids = {e["event_id"] for e in week}
        prompts = {k: r for k, r in prompt_rows.items() if k in week_ids}
        hh = describe(store, q, prompts, now_epoch)
        lags = [x for h in homes for x in lag_by_home.get(h, [])]
        end_rows = {h: v.health[h] for h in homes if h in v.health}
        hs = Counter(r["status"] for r in end_rows.values())
        rows.append({
            "building_id": b,
            "homes": len(homes),
            "incidents": {"alarms": len(alarms), "warnings": sum(1 for e in week if e["kind"] == "warning"),
                          "notices": len(notices)},
            "alarms_by_check": _by_check(alarms),
            "notices_by_check": _by_check(notices),
            "triage": {s: tri.get(s, 0) for s in TRIAGE_STATES},
            "household": {
                "asked": len(hh["prompts"]),
                "awaiting": hh["awaiting"],
                "answered": hh["answered"],
                "expired": hh["expired"],
                **{a: hh["by_answer"][a] for a in ANSWERS},
                "household_says_unknown": hh["household_says_unknown"],
            },
            "witness_health": {
                "now": {s: hs.get(s, 0) for s in HEALTH},
                "degraded_this_week": _degraded(health_start, end_rows, homes),
            },
            "delivery": {
                "events": len(lags),
                "median_lag_s": round(statistics.median(lags)) if lags else None,
                "max_lag_s": round(max(lags)) if lags else None,
                "delayed_events": sum(1 for x in lags if x > threshold),
                "threshold_s": threshold,
            },
        })
    return {
        **_source(replay),
        "scope_note": NOTE_SCOPE,
        "fleet_clock": _iso(end),
        "week_start": _iso(start),
        "week_end": _iso(end),
        "building_id": building_id,
        "homes_without_building": sum(1 for h in v.homes if not h["building_id"]),
        "buildings": rows,
    }


CSV_FIELDS = [
    "data_source", "building_id", "week_start", "week_end", "homes", "alarms", "warnings", "notices",
    "triage_open", "triage_acknowledged", "triage_resolved", "triage_known_neighbour",
    "household_asked", "household_awaiting", "household_yes_known", "household_no_not_ours", "household_not_sure",
    "household_says_unknown", "homes_healthy", "homes_degraded", "homes_stale", "homes_degraded_this_week",
    "degraded_home_ids", "delivery_events", "median_delivery_lag_s", "max_delivery_lag_s", "delayed_events",
]


# A cell starting with one of these is read as a formula by spreadsheet programs (CSV injection).
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_cell(value: Any) -> Any:
    """`value` safe to open in a spreadsheet: text that would start a formula gets a leading apostrophe. Building
    and home ids come from the gateways and can be any text. Numbers are left as they are."""
    if isinstance(value, str) and value.startswith(FORMULA_START):
        return "'" + value
    return value


def report_csv(report: dict[str, Any]) -> str:
    """One row per building under a header row. Evidence checks become `alarm_check_<check>` and
    `notice_check_<check>` columns (every check seen in the report, 0 where a building has none)."""
    checks_a = sorted({c for b in report["buildings"] for c in b["alarms_by_check"]})
    checks_n = sorted({c for b in report["buildings"] for c in b["notices_by_check"]})
    fields = CSV_FIELDS + [f"alarm_check_{c}" for c in checks_a] + [f"notice_check_{c}" for c in checks_n]
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, lineterminator="\r\n")
    w.writeheader()
    for b in report["buildings"]:
        hh, wh, d, t = b["household"], b["witness_health"], b["delivery"], b["triage"]
        row = {
            "data_source": report["data_source"],
            "building_id": b["building_id"],
            "week_start": report["week_start"],
            "week_end": report["week_end"],
            "homes": b["homes"],
            **b["incidents"],
            **{f"triage_{s}": t[s] for s in TRIAGE_STATES},
            "household_asked": hh["asked"],
            "household_awaiting": hh["awaiting"],
            **{f"household_{a}": hh[a] for a in ANSWERS},
            "household_says_unknown": hh["household_says_unknown"],
            **{f"homes_{s}": wh["now"][s] for s in HEALTH},
            "homes_degraded_this_week": len(wh["degraded_this_week"]),
            "degraded_home_ids": ";".join(x["home_id"] for x in wh["degraded_this_week"]),
            "delivery_events": d["events"],
            "median_delivery_lag_s": "" if d["median_lag_s"] is None else d["median_lag_s"],
            "max_delivery_lag_s": "" if d["max_lag_s"] is None else d["max_lag_s"],
            "delayed_events": d["delayed_events"],
            **{f"alarm_check_{c}": b["alarms_by_check"].get(c, 0) for c in checks_a},
            **{f"notice_check_{c}": b["notices_by_check"].get(c, 0) for c in checks_n},
        }
        w.writerow({k: csv_cell(v) for k, v in row.items()})
    return buf.getvalue()


# ---- HTTP -------------------------------------------------------------------------------------------------------


def _check_now(now: str | None) -> None:
    if now is None:
        return
    try:
        parse_utc(now)
    except ValueError as exc:
        raise HTTPException(422, f"now: {exc}") from None


def build_router(store: Store, queries_for: Callable[[Request], Queries], replay: Any | None = None) -> APIRouter:
    """Buildings and the weekly report, limited per client (see `read_limits.py`): the list and one building share
    TWINSPOTTER_BUILDINGS_PER_MINUTE (default 120), the report has TWINSPOTTER_WEEKLY_REPORT_PER_MINUTE (default 30)."""
    router = APIRouter()
    view_limit = Depends(per_client_limit("BUILDINGS", "building views"))
    report_limit = Depends(per_client_limit("WEEKLY_REPORT", "weekly reports"))

    @router.get("/v1/buildings", dependencies=[view_limit])
    def buildings(request: Request, now: str | None = None):
        """One row per building: homes, homes by status (as on the fleet page), alarms and notices raised in the
        last 24 h and 7 days, active campaigns touching it, homes by deployment tier (installed and online) and by
        witness health. Homes without a building are only counted (`homes_without_building`)."""
        _check_now(now)
        v = _View(queries_for(request), now)
        return {
            **_source(replay),
            "fleet_clock": _iso(v.clock),
            "homes_without_building": sum(1 for h in v.homes if not h["building_id"]),
            "buildings": [v.overview(b) for b in v.building_ids()],
        }

    @router.get("/v1/buildings/{building_id}", dependencies=[view_limit])
    def building(request: Request, building_id: str, now: str | None = None):
        """One building: its row as in `/v1/buildings`, the roster of its homes ordered by home id (status, tier,
        witnesses online of installed, last event, open alarms and notices) and `sightings`: for each campaign that
        touched it, its homes here in the order they first saw the transmitter. The contract has no position inside
        a building, so neither does this. 404 for an unknown building."""
        _check_now(now)
        v = _View(queries_for(request), now)
        if building_id not in v.by_building:
            raise HTTPException(404, f"unknown building {building_id}")
        return {
            **_source(replay),
            "fleet_clock": _iso(v.clock),
            "building_id": building_id,
            "summary": v.overview(building_id),
            "roster_order": ROSTER_ORDER,
            "roster": v.roster(building_id),
            "sightings": v.sightings(building_id),
        }

    @router.get("/v1/reports/weekly", dependencies=[report_limit])
    def weekly(
        request: Request,
        building_id: str | None = None,
        format: Literal["json", "csv"] = "json",
        now: str | None = None,
    ):
        """Weekly operator report for the 7 days before the fleet clock, per building or for one (`building_id`):
        alarms and notices by evidence check, triage states of those incidents, household answers about them, homes
        whose witness health got worse, and delivery lag. `format=csv` downloads one row per building under a header
        row; its first column, `data_source`, says `simulation` on the replayed demo."""
        _check_now(now)
        try:
            out = weekly_report(store, queries_for(request), replay, building_id, now)
        except KeyError:
            raise HTTPException(404, f"unknown building {building_id}") from None
        if format == "json":
            return out
        day = (out["week_end"] or "")[:10] or "empty"
        label = re.sub(r"[^A-Za-z0-9_.-]", "_", building_id) if building_id else "all-buildings"
        name = f"twinspotter-weekly-{label}-{day}.csv"
        headers = {"Content-Disposition": f'attachment; filename="{name}"'}
        if replay is not None:
            headers["X-TwinSpotter-Source"] = "simulation"
        return Response(report_csv(out), media_type="text/csv; charset=utf-8", headers=headers)

    return router


__all__ = ["build_router", "weekly_report", "report_csv", "csv_cell", "health_rows"]
