"""Fleet-wide search for the dashboard's command menu (`GET /v1/search`) and the read-only `search_fleet` MCP tool.

One text query is matched, case-insensitively, against:

- home ids and building ids,
- campaign ids and their attacker fingerprints (campaigns as the Campaigns page shows them, 24 h window),
- event ids (any event type),
- BSSIDs of the access points named in twin and downgrade events (`subject_bssid`). A query that is only hex digits
  with optional `:`, `-` or `.` separators is compared without separators, so `A4-91-B1`, `a491b1` and `a4:91:b1`
  all find `a4:91:b1:22:33:44`,
- network names (SSIDs) of twin and downgrade events,
- evidence check names (for example `rsn_downgrade`).

Results are typed (`home`, `building`, `campaign`, `event`, `bssid`, `ssid`, `check`) and ranked: an exact match of
the whole id first, then a prefix match, then a match anywhere; ties go to the most recently seen. Every result
has an `href` to an existing dashboard route.

Privacy: client and device identifiers are not searched and never returned. The fleet only ever receives them as
6-character pseudonyms (`client_id`, `devices[].device_id`, see `privacy.py`), and even those stay out of search:
the dashboard does not offer a way to look up a device. Witness ids and the free text of evidence are not searched
either. BSSIDs of access points are searched because the dashboard already shows them.

SQL is parameterised; the user's text is escaped for LIKE (`%`, `_` and the escape character itself match only
themselves). Queries shorter than 2 characters return nothing; longer ones are cut to 64 characters.
"""

from __future__ import annotations

import re
from urllib.parse import quote
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query

from .contract import INCIDENT_TYPES, format_utc, parse_utc
from .explain import CHECK_NAMES
from .queries import DEFAULT_WINDOW_HOURS, Queries
from .read_limits import per_client_limit
from .store import Store

MIN_QUERY = 2
MAX_QUERY = 64
DEFAULT_LIMIT = 20
MAX_LIMIT = 50
KINDS = ("home", "building", "campaign", "event", "bssid", "ssid", "check")
MATCH = ("exact", "prefix", "substring")

_SEPARATORS = re.compile(r"[\s:.\-]")
_HEX = re.compile(r"[0-9a-f]{2,12}")
_INCIDENTS = "type IN (?, ?)"
_TYPE_LABEL = {
    "twin_detected": "Twin detected",
    "downgrade_attempt": "Downgrade attempt",
    "readiness_report": "Readiness report",
    "heartbeat": "Heartbeat",
}
# Normalised BSSID: lower case, no separators.
_BSSID = "replace(replace(replace(lower(json_extract(body, '$.subject_bssid')), ':', ''), '-', ''), '.', '')"


def like_escape(text: str) -> str:
    """`text` as a LIKE pattern that matches only itself (use with ESCAPE '\\')."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def normalise_query(q: str | None) -> str:
    """Trimmed, cut to 64 characters; empty when shorter than 2."""
    q = (q or "").strip()[:MAX_QUERY].strip()
    return q if len(q) >= MIN_QUERY else ""


def bssid_hex(q: str) -> str | None:
    """The hex digits of a query that looks like a full or partial BSSID, else None."""
    h = _SEPARATORS.sub("", q.lower())
    return h if _HEX.fullmatch(h) else None


def _when(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return format_utc(datetime.fromtimestamp(round(epoch), tz=timezone.utc))


def _short(epoch: float | None) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if epoch else "never"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _rank(expr: str) -> str:
    """SQL rank of `expr` against the exact and prefix parameters: 0 exact, 1 prefix, 2 anywhere."""
    return f"CASE WHEN lower({expr}) = ? THEN 0 WHEN {expr} LIKE ? ESCAPE '\\' THEN 1 ELSE 2 END"


def _result(kind: str, id_: str, label: str, href: str, detail: str, rank: int, last: float | None) -> dict[str, Any]:
    return {
        "kind": kind,
        "id": id_,
        "label": label,
        "href": href,
        "detail": detail,
        "match": MATCH[rank],
        "last_seen": _when(last),
        "_rank": rank,
        "_last": last or 0.0,
    }


def _path(segment: str) -> str:
    """An id as one URL path segment, query value or fragment (ids come from the field; keep them inert)."""
    return quote(segment, safe="")


def _event_href(home_id: str, event_id: str) -> str:
    return f"/homes/{_path(home_id)}?event={_path(event_id)}"


def search(store: Store, q: str | None, limit: int = DEFAULT_LIMIT) -> list[dict[str, Any]]:
    """Ranked results for `q` (see the module docstring). At most `limit` (1 to 50)."""
    q = normalise_query(q)
    if not q:
        return []
    limit = max(1, min(int(limit), MAX_LIMIT))
    low = q.lower()
    esc = like_escape(low)
    exact, prefix, anywhere = low, esc + "%", "%" + esc + "%"
    ranked = [exact, prefix]
    out: list[dict[str, Any]] = []

    # homes
    for r in store.rows(
        f"SELECT home_id, MAX(ts_epoch) AS last, MAX(building_id) AS building, "
        f"SUM({_INCIDENTS}) AS incidents, {_rank('home_id')} AS rank "
        "FROM events WHERE home_id LIKE ? ESCAPE '\\' GROUP BY home_id "
        "ORDER BY rank, last DESC, home_id LIMIT ?",
        [*INCIDENT_TYPES, *ranked, anywhere, limit],
    ):
        where = f"Building {r['building']}" if r["building"] else "No building"
        detail = f"{where}, {_plural(r['incidents'], 'incident')}, last event {_short(r['last'])}"
        out.append(_result("home", r["home_id"], r["home_id"], f"/homes/{_path(r['home_id'])}", detail, r["rank"], r["last"]))

    # buildings
    for r in store.rows(
        f"SELECT building_id, MAX(ts_epoch) AS last, COUNT(DISTINCT home_id) AS homes, "
        f"{_rank('building_id')} AS rank FROM events "
        "WHERE building_id IS NOT NULL AND building_id LIKE ? ESCAPE '\\' GROUP BY building_id "
        "ORDER BY rank, last DESC, building_id LIMIT ?",
        [*ranked, anywhere, limit],
    ):
        b = r["building_id"]
        detail = f"{_plural(r['homes'], 'home')}, last event {_short(r['last'])}"
        out.append(_result("building", b, b, f"/buildings/{_path(b)}", detail, r["rank"], r["last"]))

    # events
    for r in store.rows(
        f"SELECT event_id, home_id, type, severity, ts_epoch, {_rank('event_id')} AS rank FROM events "
        "WHERE event_id LIKE ? ESCAPE '\\' ORDER BY rank, ts_epoch DESC, event_id LIMIT ?",
        [*ranked, anywhere, limit],
    ):
        detail = f"{_TYPE_LABEL.get(r['type'], r['type'])} ({r['severity']}) in {r['home_id']}, {_short(r['ts_epoch'])}"
        out.append(
            _result("event", r["event_id"], r["event_id"], _event_href(r["home_id"], r["event_id"]), detail,
                    r["rank"], r["ts_epoch"])
        )

    # access point BSSIDs (never client addresses: see the module docstring)
    hexq = bssid_hex(low)
    if hexq is not None:
        for r in store.rows(
            "SELECT norm, bssid, MAX(ts_epoch) AS last, home_id, event_id, "
            "COUNT(DISTINCT home_id) AS homes, COUNT(*) AS n, "
            "CASE WHEN norm = ? THEN 0 WHEN norm LIKE ? THEN 1 ELSE 2 END AS rank FROM ("
            f"SELECT {_BSSID} AS norm, lower(json_extract(body, '$.subject_bssid')) AS bssid, ts_epoch, home_id, "
            f"event_id FROM events WHERE {_INCIDENTS}) WHERE norm LIKE ? GROUP BY norm "
            "ORDER BY rank, last DESC, norm LIMIT ?",
            [hexq, hexq + "%", *INCIDENT_TYPES, "%" + hexq + "%", limit],
        ):
            detail = (f"Access point in {_plural(r['n'], 'incident')} across {_plural(r['homes'], 'home')}, "
                      f"latest in {r['home_id']}, {_short(r['last'])}")
            out.append(
                _result("bssid", r["bssid"], r["bssid"], _event_href(r["home_id"], r["event_id"]), detail,
                        r["rank"], r["last"])
            )

    # network names
    ssid = "json_extract(body, '$.ssid')"
    for r in store.rows(
        f"SELECT {ssid} AS ssid, MAX(ts_epoch) AS last, home_id, event_id, COUNT(DISTINCT home_id) AS homes, "
        f"COUNT(*) AS n, {_rank(ssid)} AS rank FROM events "
        f"WHERE {_INCIDENTS} AND {ssid} LIKE ? ESCAPE '\\' GROUP BY {ssid} "
        "ORDER BY rank, last DESC, ssid LIMIT ?",
        [*ranked, *INCIDENT_TYPES, anywhere, limit],
    ):
        detail = (f"Network name in {_plural(r['n'], 'incident')} across {_plural(r['homes'], 'home')}, "
                  f"latest in {r['home_id']}, {_short(r['last'])}")
        out.append(
            _result("ssid", r["ssid"], r["ssid"], _event_href(r["home_id"], r["event_id"]), detail, r["rank"], r["last"])
        )

    # evidence checks
    check = "json_extract(j.value, '$.check')"
    for r in store.rows(
        f"SELECT {check} AS chk, MAX(e.ts_epoch) AS last, e.home_id AS home_id, e.event_id AS event_id, "
        "COUNT(DISTINCT e.event_id) AS n, COUNT(DISTINCT e.home_id) AS homes, "
        f"{_rank(check)} AS rank FROM events e, json_each(e.body, '$.evidence') j "
        f"WHERE e.{_INCIDENTS} AND {check} LIKE ? ESCAPE '\\' GROUP BY {check} "
        "ORDER BY rank, last DESC, chk LIMIT ?",
        [*ranked, *INCIDENT_TYPES, anywhere, limit],
    ):
        name = CHECK_NAMES["en"].get(r["chk"])
        detail = (f"{name + ': ' if name else ''}evidence check in {_plural(r['n'], 'incident')} across "
                  f"{_plural(r['homes'], 'home')}, latest in {r['home_id']}")
        out.append(
            _result("check", r["chk"], r["chk"], _event_href(r["home_id"], r["event_id"]), detail, r["rank"], r["last"])
        )

    # campaigns (computed, not stored): match the campaign id or the attacker fingerprint
    for c in Queries(store).campaigns(window_hours=DEFAULT_WINDOW_HOURS):
        ranks = [_text_rank(c["campaign_id"], low), _text_rank(c["attacker_fp"], low)]
        rank = min((x for x in ranks if x is not None), default=None)
        if rank is None:
            continue
        state = "confirmed" if c["confirmed"] else "unconfirmed"
        detail = (f"{state.capitalize()} campaign, fingerprint {c['attacker_fp']}, "
                  f"{_plural(c['home_count'], 'home')}, last seen {_short(_epoch(c['last_seen']))}")
        out.append(
            _result("campaign", c["campaign_id"], c["campaign_id"], f"/campaigns#{_path(c['campaign_id'])}", detail, rank,
                    _epoch(c["last_seen"]))
        )

    order = {k: i for i, k in enumerate(KINDS)}
    out.sort(key=lambda r: (r["_rank"], -r["_last"], order[r["kind"]], r["id"]))
    for r in out:
        del r["_rank"], r["_last"]
    return out[:limit]


def _text_rank(value: str | None, low: str) -> int | None:
    if not value:
        return None
    v = value.lower()
    if v == low:
        return 0
    if v.startswith(low):
        return 1
    return 2 if low in v else None


def _epoch(ts: str) -> float:
    return parse_utc(ts).timestamp()


def build_router(store: Store) -> APIRouter:
    """`GET /v1/search`, limited per client (TWINSPOTTER_SEARCH_PER_MINUTE, default 240; see `read_limits.py`)."""
    router = APIRouter()
    limit = Depends(per_client_limit("SEARCH", "searches"))

    @router.get("/v1/search", dependencies=[limit])
    def fleet_search(q: str = "", limit: int = Query(DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)):
        """Search home, building, campaign and event ids, access point BSSIDs (with or without separators), network
        names and evidence check names. Ranked exact, prefix, then anywhere; ties by recency. Each result has
        `kind`, `id`, `label`, `href` (a dashboard route), `detail`, `match` and `last_seen`. Queries under 2
        characters return no results; longer than 64 are cut. Client and device identifiers are never searched."""
        query = normalise_query(q)
        results = search(store, query, limit)
        return {"query": query, "count": len(results), "results": results}

    return router


def register_mcp_tools(mcp: Any, store: Store) -> None:
    """Adds the read-only `search_fleet` tool to an MCPServer."""

    @mcp.tool(name="search_fleet")
    def search_fleet(query: str, limit: int = DEFAULT_LIMIT) -> dict[str, Any]:
        """Find homes, buildings, campaigns, events, access point BSSIDs, network names (SSIDs) or evidence checks
        by a piece of their id or name, case-insensitive. A BSSID can be given in part and with or without colons
        or dashes. Results are ranked exact match, then prefix, then anywhere, most recent first, each with its
        kind, id and a one-line detail. Use it to turn a partial identifier into the exact one other tools take.
        Client and device identifiers are not searchable."""
        q = normalise_query(query)
        results = search(store, q, max(1, min(limit, MAX_LIMIT)))
        return {"query": q, "count": len(results), "results": results}
