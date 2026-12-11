"""Delivery lag: how late an event reached the Fleet service after the gateway recorded it.

The gateway queues events while its WAN link is down and sends them, with their original `ts`, when the
link returns (the edge uplink, `edge/README.md`). The store records `received_at` for every event, so the lag
is `received_at - ts`. An event is `delayed` when the lag is above a threshold (300 s by default, env
TWINSPOTTER_DELAY_THRESHOLD_S). A detection that arrives 40 minutes late is still the same detection: the
lag only tells the operator that the home was out of reach for a while.

A negative lag (gateway clock ahead of the cloud) is reported as 0. Files loaded with the `seed` command are a
backfill whose delivery time is unknown: they are recorded as received at their own `ts` (lag 0).
"""

from __future__ import annotations

from typing import Any

from . import config
from .contract import INCIDENT_TYPES, parse_utc

DEFAULT_THRESHOLD_S = 300.0


def threshold_s() -> float:
    return config.env_float("TWINSPOTTER_DELAY_THRESHOLD_S", DEFAULT_THRESHOLD_S, minimum=1.0)


def lag_fields(ts: str | None, received_at: str | None, threshold: float | None = None) -> dict[str, Any]:
    """`received_at`, `delivery_lag_s` (whole seconds, None when unknown) and `delayed`."""
    if not ts or not received_at:
        return {"received_at": received_at, "delivery_lag_s": None, "delayed": False}
    lag = max(0, round(parse_utc(received_at).timestamp() - parse_utc(ts).timestamp()))
    limit = threshold_s() if threshold is None else threshold
    return {"received_at": received_at, "delivery_lag_s": lag, "delayed": lag > limit}


def annotate(ev: dict[str, Any], threshold: float | None = None) -> dict[str, Any]:
    """Add the lag fields to an event read with its `received_at` column. Events read without it are left alone."""
    if "received_at" in ev:
        ev.update(lag_fields(ev.get("ts"), ev.get("received_at"), threshold))
    return ev


_LAG_SQL = "(julianday(received_at) - julianday(ts)) * 86400.0"


def fleet_delivery(store: Any, since_epoch: float | None = None, recent: int = 20) -> dict[str, Any]:
    """Fleet-wide delivery figures: delayed events (all types and incidents only), homes affected, the
    largest lag, and the most recent delayed incidents. `since_epoch` limits the count to events detected
    since then (the open window)."""
    from .queries import incident_kind  # late import: queries uses this module

    limit = threshold_s()
    where = f"{_LAG_SQL} > ?"
    params: list[Any] = [limit]
    if since_epoch is not None:
        where += " AND ts_epoch >= ?"
        params.append(since_epoch)
    rows = store.rows(
        f"SELECT home_id, type, {_LAG_SQL} AS lag FROM events WHERE {where}", params
    )
    incidents = [r for r in rows if r["type"] in INCIDENT_TYPES]
    latest = store.query(
        f"SELECT body, ts, received_at FROM events WHERE {where} AND type IN (?, ?) "
        "ORDER BY ts_epoch DESC, event_id DESC LIMIT ?",
        [*params, *INCIDENT_TYPES, recent],
    )
    return {
        "threshold_s": limit,
        "delayed_events": len(rows),
        "delayed_incidents": len(incidents),
        "homes_with_delayed": len({r["home_id"] for r in rows}),
        "max_lag_s": round(max((r["lag"] for r in rows), default=0.0)),
        "recent_delayed_incidents": [
            {
                k: ev.get(k)
                for k in ("event_id", "home_id", "building_id", "ts", "type", "severity", "subject_bssid")
            }
            | {"kind": incident_kind(ev)}
            | lag_fields(ev["ts"], ev["received_at"], limit)
            for ev in latest
        ],
    }
