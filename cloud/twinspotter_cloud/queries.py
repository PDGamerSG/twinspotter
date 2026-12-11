"""Fleet queries shared by the HTTP API and the MCP server.

Time reference: the "fleet clock" is the newest event timestamp in the store,
unless a caller passes `now`. Simulated data carries fixed timestamps, so the
fleet clock keeps "open" and "active" meaningful when the data is replayed later.
"""

from __future__ import annotations

import hashlib
import statistics
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any

from . import delivery
from .contract import INCIDENT_TYPES, SEVERITY_RANK, SEVERITIES, format_utc, parse_utc
from .store import Store

OPEN_HOURS = 24.0
DEFAULT_WINDOW_HOURS = 24.0
BUCKETS = [(0, 19), (20, 39), (40, 59), (60, 79), (80, 100)]
CAP_NAMES = ["pmf_capable", "pmf_required", "sae", "sae_ext_key", "h2e", "gcmp256", "beacon_protection", "mlo"]


KINDS = ("alarm", "warning", "notice", "info")
# Home status order: a notice (a same-name network to confirm) ranks below a real warning.
STATUS_RANK = {"ok": 0, "info": 1, "notice": 2, "warning": 3, "critical": 4}
# Triage states that close a notice. An acknowledged incident stays open; a resolved one is closed.
CLOSED_NOTICE_STATES = ("known_neighbour", "resolved")


class NotFound(KeyError):
    pass


def incident_kind(ev: dict[str, Any]) -> str:
    """How the fleet reads a twin or downgrade event.

    - `alarm`: severity critical. There is evidence of an attack.
    - `notice`: a `twin_detected` event with severity warning whose BSSID is not one of the home's
      own (`bssid_cloned` false). A new network with the home's name appeared; it may be a
      neighbour. It is a question for the operator or household to confirm, not an attack.
    - `warning`: any other warning, for example a copy of the home's own BSSID.
    - `info`: severity info.
    """
    sev = ev.get("severity")
    if sev == "critical":
        return "alarm"
    if sev == "info":
        return "info"
    if ev.get("type") == "twin_detected" and not ev.get("bssid_cloned"):
        return "notice"
    return "warning"


# SQL for each kind, on the events table (bssid_cloned is read from the stored body).
_NOT_CLONED = "COALESCE(json_extract(body, '$.bssid_cloned'), 0) = 0"
_KIND_SQL = {
    "alarm": "severity = 'critical'",
    "info": "severity = 'info'",
    "notice": f"(severity = 'warning' AND type = 'twin_detected' AND {_NOT_CLONED})",
    "warning": f"(severity = 'warning' AND NOT (type = 'twin_detected' AND {_NOT_CLONED}))",
}


def _epoch(ts: str) -> float:
    return parse_utc(ts).timestamp()


def _fmt(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return format_utc(datetime.fromtimestamp(epoch, tz=timezone.utc))


def _max_sev(sevs: list[str]) -> str | None:
    return max(sevs, key=lambda s: SEVERITY_RANK[s]) if sevs else None


def _blocking(report: dict[str, Any]) -> list[dict[str, Any]]:
    return [d for d in report["devices"] if d["verdict"] != "wpa3_ready"]


class Queries:
    def __init__(self, store: Store, overlay: dict[str, dict[str, Any]] | None = None, overlay_scope: str = "session"):
        """`overlay`: triage rows by event_id that take precedence over the stored ones (a browser session's
        rows on a read-only deployment). A row with state `open` in the overlay hides a stored row."""
        self.store = store
        self.overlay = overlay or {}
        self.overlay_scope = overlay_scope

    # ---- triage ------------------------------------------------------------------------

    def triage_rows(self) -> dict[str, dict[str, Any]]:
        """Triage rows in effect by event_id, each with `scope` (`global` or the overlay's scope)."""
        rows = {r["event_id"]: {**r, "scope": "global"} for r in self.store.triage_rows()}
        for eid, r in self.overlay.items():
            rows[eid] = {**r, "scope": self.overlay_scope}
        return {eid: r for eid, r in rows.items() if r["state"] != "open"}

    def _allowlist_index(
        self, rows: dict[str, dict[str, Any]], alarms: dict[tuple[str, str], float]
    ) -> dict[tuple[str, str], dict[str, Any]]:
        """Allowlisted (home, BSSID) pairs that no alarm has revoked: the newest known_neighbour row of each."""
        out: dict[tuple[str, str], dict[str, Any]] = {}
        for r in sorted(rows.values(), key=lambda r: (r["updated_at"], r["event_id"])):
            if r["state"] == "known_neighbour" and r.get("subject_bssid"):
                key = (r["home_id"], r["subject_bssid"].lower())
                if key not in alarms:
                    out[key] = r
        return out

    def allowlist(self, home_id: str) -> dict[str, Any]:
        """The home's allowlist in the shape of the edge home configuration (`known_neighbours`, lower-case
        BSSIDs), with one entry of metadata per BSSID. An alarm from an allowlisted BSSID in the home revokes
        its entry: the BSSID leaves `known_neighbours` (an alarm overrides the allowlist)."""
        rows = [r for r in self.triage_rows().values() if r["home_id"] == home_id and r["state"] == "known_neighbour"]
        if not rows and not self.store.scalar("SELECT 1 FROM events WHERE home_id = ? LIMIT 1", (home_id,)):
            raise NotFound(home_id)
        revoking = {
            (r["bssid"] or "").lower(): r["event_id"]
            for r in self.store.rows(
                "SELECT event_id, json_extract(body, '$.subject_bssid') AS bssid FROM events "
                "WHERE home_id = ? AND type IN (?, ?) AND severity = 'critical' ORDER BY ts_epoch, event_id",
                (home_id, *INCIDENT_TYPES),
            )
        }
        entries: dict[str, dict[str, Any]] = {}
        for r in sorted(rows, key=lambda r: (r["updated_at"], r["event_id"])):
            bssid = (r.get("subject_bssid") or "").lower()
            if not bssid:
                continue
            first = entries.get(bssid)
            entries[bssid] = {
                "bssid": bssid,
                "event_id": r["event_id"],
                "note": r.get("note"),
                "actor": r["actor"],
                "added_at": first["added_at"] if first else r["updated_at"],
                "updated_at": r["updated_at"],
                "scope": r["scope"],
                "revoked": bssid in revoking,
                "revoked_by": revoking.get(bssid),
            }
        listed = sorted(b for b, e in entries.items() if not e["revoked"])
        return {
            "home_id": home_id,
            "known_neighbours": listed,
            "version": hashlib.sha1(",".join(listed).encode()).hexdigest()[:12],
            "updated_at": max((e["updated_at"] for e in entries.values()), default=None),
            "entries": sorted(entries.values(), key=lambda e: (e["added_at"], e["bssid"])),
        }

    # ---- clock -------------------------------------------------------------------------

    def clock(self, now: str | None = None) -> float | None:
        if now is not None:
            return _epoch(now)
        return self.store.max_epoch()

    def _open_since(self, now: str | None) -> float:
        c = self.clock(now)
        return (c if c is not None else 0.0) - OPEN_HOURS * 3600

    # ---- incidents ---------------------------------------------------------------------

    def incidents(
        self,
        home_id: str | None = None,
        building_id: str | None = None,
        type: str | None = None,
        severity: str | None = None,
        min_severity: str | None = None,
        attacker_fp: str | None = None,
        since: str | None = None,
        until: str | None = None,
        kind: str | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """Incidents, newest first. Each carries `kind` (see `incident_kind`) and `escalated`: true for
        a notice whose BSSID later raised an alarm in the same home."""
        where = ["type IN (?, ?)"]
        params: list[Any] = list(INCIDENT_TYPES)
        if home_id:
            where.append("home_id = ?")
            params.append(home_id)
        if building_id:
            where.append("building_id = ?")
            params.append(building_id)
        if type:
            where.append("type = ?")
            params.append(type)
        if severity:
            where.append("severity = ?")
            params.append(severity)
        if min_severity:
            allowed = [s for s in SEVERITIES if SEVERITY_RANK[s] >= SEVERITY_RANK[min_severity]]
            where.append(f"severity IN ({','.join('?' * len(allowed))})")
            params.extend(allowed)
        if attacker_fp:
            where.append("attacker_fp = ?")
            params.append(attacker_fp)
        if since:
            where.append("ts_epoch >= ?")
            params.append(_epoch(since))
        if until:
            where.append("ts_epoch <= ?")
            params.append(_epoch(until))
        if kind:
            if kind not in _KIND_SQL:
                raise ValueError(f"kind must be one of {', '.join(KINDS)}")
            where.append(_KIND_SQL[kind])
        sql = (
            f"SELECT body, ts, received_at FROM events WHERE {' AND '.join(where)} "
            "ORDER BY ts_epoch DESC, event_id DESC LIMIT ?"
        )
        params.append(limit)
        return self._annotate(self.store.query(sql, params))

    def _alarm_index(self) -> dict[tuple[str, str], float]:
        """Latest alarm time per (home, subject BSSID)."""
        rows = self.store.rows(
            "SELECT home_id, json_extract(body, '$.subject_bssid') AS bssid, MAX(ts_epoch) AS last FROM events "
            "WHERE type IN (?, ?) AND severity = 'critical' GROUP BY home_id, bssid",
            INCIDENT_TYPES,
        )
        return {(r["home_id"], (r["bssid"] or "").lower()): r["last"] for r in rows}

    def _annotate(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Add `kind`, `escalated`, triage `state` (open, acknowledged, resolved, known_neighbour) and `triage`
        (the operator action, or None). A notice from a BSSID on the home's allowlist is `known_neighbour`
        with `triage.suppressed` true, unless its BSSID has raised an alarm in that home."""
        alarms: dict[tuple[str, str], float] | None = None
        tri = self.triage_rows()
        allow: dict[tuple[str, str], dict[str, Any]] | None = None
        for ev in rows:
            ev["kind"] = incident_kind(ev)
            delivery.annotate(ev)  # received_at, delivery_lag_s, delayed (when read with received_at)
            escalated = False
            if ev["kind"] == "notice":
                if alarms is None:
                    alarms = self._alarm_index()
                last = alarms.get((ev["home_id"], ev["subject_bssid"].lower()))
                escalated = last is not None and last >= _epoch(ev["ts"])
            ev["escalated"] = escalated
            row = tri.get(ev["event_id"])
            if row is not None:
                ev["state"] = row["state"]
                ev["triage"] = {k: row.get(k) for k in ("state", "note", "actor", "updated_at", "scope")} | {
                    "suppressed": False,
                    "allowlisted_by": None,
                }
                continue
            ev["state"], ev["triage"] = "open", None
            if ev["kind"] == "notice" and tri:
                if allow is None:
                    allow = self._allowlist_index(tri, alarms or {})
                entry = allow.get((ev["home_id"], ev["subject_bssid"].lower()))
                if entry is not None:
                    ev["state"] = "known_neighbour"
                    ev["triage"] = {
                        "state": "known_neighbour",
                        "note": entry.get("note"),
                        "actor": entry["actor"],
                        "updated_at": entry["updated_at"],
                        "scope": entry["scope"],
                        "suppressed": True,
                        "allowlisted_by": entry["event_id"],
                    }
        return rows

    # ---- campaigns ---------------------------------------------------------------------

    def campaigns(
        self,
        window_hours: float = DEFAULT_WINDOW_HOURS,
        min_homes: int = 2,
        active_only: bool = False,
        now: str | None = None,
    ) -> list[dict[str, Any]]:
        """Group incidents by attacker fingerprint. Consecutive sightings of one fingerprint that are no
        more than `window_hours` apart belong to one cluster. A cluster seen by `min_homes` or more homes
        is a campaign. Any such cluster contains two homes whose sightings are inside the window."""
        rows = self._annotate(
            self.store.query(
                "SELECT body, ts FROM events WHERE type IN (?, ?) ORDER BY attacker_fp, ts_epoch, event_id",
                INCIDENT_TYPES,
            )
        )
        window = window_hours * 3600
        clusters: list[list[dict[str, Any]]] = []
        prev_fp, prev_t = None, None
        for ev in rows:
            t = _epoch(ev["ts"])
            if ev["attacker_fp"] != prev_fp or prev_t is None or t - prev_t > window:
                clusters.append([])
            clusters[-1].append(ev)
            prev_fp, prev_t = ev["attacker_fp"], t

        active_since = self._open_since(now)
        out = []
        for cl in clusters:
            homes = {e["home_id"] for e in cl}
            if len(homes) < min_homes:
                continue
            c = self._campaign(cl, active_since)
            if active_only and not c["active"]:
                continue
            out.append(c)
        out.sort(key=lambda c: (c["last_seen"], c["campaign_id"]), reverse=True)
        return out

    @staticmethod
    def _campaign(cl: list[dict[str, Any]], active_since: float) -> dict[str, Any]:
        fp = cl[0]["attacker_fp"]
        per_home: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for e in cl:
            per_home[e["home_id"]].append(e)
        homes = []
        for hid, evs in per_home.items():
            notices = sum(1 for e in evs if e["kind"] == "notice")
            homes.append(
                {
                    "home_id": hid,
                    "building_id": evs[-1]["building_id"],
                    "first_seen": evs[0]["ts"],
                    "last_seen": evs[-1]["ts"],
                    "events": len(evs),
                    "event_ids": [e["event_id"] for e in evs],
                    "types": sorted({e["type"] for e in evs}),
                    "max_severity": _max_sev([e["severity"] for e in evs]),
                    "max_score": max(e["score"] for e in evs),
                    "ssids": sorted({e["ssid"] for e in evs}),
                    "bssid_cloned": any(e["bssid_cloned"] for e in evs),
                    "witnesses_heard": sorted({w for e in evs for w in e["witnesses_heard"]}),
                    "notice_events": notices,
                    "notice_only": notices == len(evs),
                }
            )
        homes.sort(key=lambda h: (_epoch(h["first_seen"]), h["home_id"]))
        first, last = _epoch(cl[0]["ts"]), _epoch(cl[-1]["ts"])
        buildings = sorted({h["building_id"] for h in homes if h["building_id"]})
        cid = "cmp-" + hashlib.sha1(f"{fp}|{cl[0]['event_id']}".encode()).hexdigest()[:8]
        type_counts: dict[str, int] = defaultdict(int)
        for e in cl:
            type_counts[e["type"]] += 1
        return {
            "campaign_id": cid,
            "attacker_fp": fp,
            "home_count": len(homes),
            "homes": homes,
            "buildings": buildings,
            "homes_without_building": sum(1 for h in homes if not h["building_id"]),
            "first_seen": cl[0]["ts"],
            "last_seen": cl[-1]["ts"],
            "span_minutes": round((last - first) / 60, 1),
            "event_count": len(cl),
            "event_types": dict(type_counts),
            "max_severity": _max_sev([e["severity"] for e in cl]),
            "max_score": max(e["score"] for e in cl),
            "subject_bssids": sorted({e["subject_bssid"] for e in cl}),
            "advertised_security": sorted({e["advertised_security"] for e in cl}),
            "distinct_ssids": len({e["ssid"] for e in cl}),
            "notice_events": sum(1 for e in cl if e["kind"] == "notice"),
            # Confirmed: at least one alarm or warning. A campaign made only of notices is one
            # transmitter showing other homes' network names, with no sign of harm yet.
            "confirmed": any(e["kind"] in ("alarm", "warning") for e in cl),
            "active": last >= active_since,
        }

    # ---- readiness ---------------------------------------------------------------------

    def latest_reports(self) -> dict[str, dict[str, Any]]:
        rows = self.store.query(
            "SELECT body, ts FROM events WHERE type = 'readiness_report' ORDER BY ts_epoch, event_id"
        )
        latest: dict[str, dict[str, Any]] = {}
        for ev in rows:
            latest[ev["home_id"]] = ev
        return latest

    def readiness(self, limit: int = 20) -> dict[str, Any]:
        reports = self.latest_reports()
        scores = [r["home_score"] for r in reports.values()]
        distribution = [
            {"range": f"{lo}-{hi}", "min": lo, "max": hi, "homes": sum(1 for s in scores if lo <= s <= hi)}
            for lo, hi in BUCKETS
        ]
        modes = {m: 0 for m in ("WPA2", "WPA3-transition", "WPA3")}
        verdicts = {v: 0 for v in ("wpa3_ready", "needs_transition", "legacy")}
        models: dict[tuple[str, str], dict[str, Any]] = {}
        ready_homes = 0
        for hid, rep in reports.items():
            modes[rep["security_mode"]] += 1
            for d in rep["devices"]:
                verdicts[d["verdict"]] += 1
            blockers = _blocking(rep)
            if not blockers:
                ready_homes += 1
            keys_in_home = {(d["vendor"], d["model_hint"]) for d in blockers}
            for d in blockers:
                key = (d["vendor"], d["model_hint"])
                m = models.setdefault(
                    key,
                    {
                        "vendor": key[0],
                        "model_hint": key[1],
                        "homes": set(),
                        "sole": set(),
                        "devices": 0,
                        "legacy": 0,
                        "needs_transition": 0,
                        "wifi_gens": set(),
                        "lacking": defaultdict(int),
                    },
                )
                m["homes"].add(hid)
                if keys_in_home == {key}:
                    m["sole"].add(hid)
                m["devices"] += 1
                m[d["verdict"]] += 1
                m["wifi_gens"].add(d["wifi_gen"])
                for cap in CAP_NAMES:
                    if not d["caps"][cap]:
                        m["lacking"][cap] += 1
        n = len(reports)
        ranked = sorted(
            models.values(),
            key=lambda m: (-len(m["homes"]), -m["devices"], m["vendor"].lower(), m["model_hint"].lower()),
        )
        blocking = []
        for i, m in enumerate(ranked[:limit], start=1):
            blocking.append(
                {
                    "rank": i,
                    "vendor": m["vendor"],
                    "model_hint": m["model_hint"],
                    "homes_blocked": len(m["homes"]),
                    "share_of_homes": round(len(m["homes"]) / n, 3) if n else 0.0,
                    "sole_blocker_homes": len(m["sole"]),
                    "devices": m["devices"],
                    "legacy": m["legacy"],
                    "needs_transition": m["needs_transition"],
                    "wifi_gens": sorted(m["wifi_gens"]),
                    "missing_caps": [c for c in CAP_NAMES if m["lacking"][c] == m["devices"]],
                    "home_ids": sorted(m["homes"]),
                }
            )
        return {
            "homes_with_report": n,
            "distribution": distribution,
            "median_score": statistics.median(scores) if scores else None,
            "mean_score": round(statistics.fmean(scores), 1) if scores else None,
            "homes_ready_for_wpa3_only": ready_homes,
            "security_modes": modes,
            "device_verdicts": verdicts,
            "blocking_models": blocking,
        }

    # ---- homes -------------------------------------------------------------------------

    def _home_index(self) -> list[dict[str, Any]]:
        return self.store.rows(
            "SELECT home_id, MAX(ts_epoch) AS last, COUNT(*) AS n FROM events GROUP BY home_id ORDER BY home_id"
        )

    def _building_of(self) -> dict[str, str | None]:
        """Latest non-null building per home."""
        rows = self.store.rows(
            "SELECT home_id, building_id FROM events WHERE building_id IS NOT NULL ORDER BY ts_epoch, event_id"
        )
        return {r["home_id"]: r["building_id"] for r in rows}

    def _latest_heartbeats(self) -> dict[str, dict[str, Any]]:
        rows = self.store.query("SELECT body, ts FROM events WHERE type = 'heartbeat' ORDER BY ts_epoch, event_id")
        return {ev["home_id"]: ev for ev in rows}

    def homes(self, now: str | None = None) -> list[dict[str, Any]]:
        open_since = self._open_since(now)
        reports = self.latest_reports()
        beats = self._latest_heartbeats()
        buildings = self._building_of()
        incidents = self.incidents(limit=1_000_000)
        by_home: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for e in incidents:
            by_home[e["home_id"]].append(e)
        camp_of: dict[str, list[str]] = defaultdict(list)
        notice_in_confirmed: set[str] = set()
        for c in self.campaigns(now=now):
            for h in c["homes"]:
                camp_of[h["home_id"]].append(c["campaign_id"])
                if c["confirmed"] and h["notice_only"]:
                    notice_in_confirmed.add(h["home_id"])
        out = []
        for row in self._home_index():
            hid = row["home_id"]
            inc = by_home.get(hid, [])
            recent = [e for e in inc if _epoch(e["ts"]) >= open_since]
            open_inc = [e for e in recent if e["kind"] != "notice" and e["state"] != "resolved"]
            open_notices = [
                e for e in recent
                if e["kind"] == "notice" and not e["escalated"] and e["state"] not in CLOSED_NOTICE_STATES
            ]
            status = _max_sev([e["severity"] for e in open_inc]) or "ok"
            if open_notices and STATUS_RANK[status] < STATUS_RANK["notice"]:
                status = "notice"
            rep = reports.get(hid)
            hb = beats.get(hid)
            out.append(
                {
                    "home_id": hid,
                    "building_id": buildings.get(hid),
                    "last_seen": _fmt(row["last"]),
                    "events": row["n"],
                    "protected": row["last"] >= open_since,
                    "status": status,
                    "incident_count": len(inc),
                    "open_incidents": len(open_inc),
                    "open_notices": len(open_notices),
                    "open_acknowledged": sum(1 for e in open_inc + open_notices if e["state"] == "acknowledged"),
                    "notice_count": sum(1 for e in inc if e["kind"] == "notice"),
                    "notice_in_confirmed_campaign": hid in notice_in_confirmed,
                    "last_incident": inc[0]["ts"] if inc else None,
                    "readiness_score": rep["home_score"] if rep else None,
                    "security_mode": rep["security_mode"] if rep else None,
                    "blocking_devices": len(_blocking(rep)) if rep else None,
                    "device_count": len(rep["devices"]) if rep else None,
                    "witnesses_online": hb["witnesses_online"] if hb else None,
                    "heartbeat_ts": hb["ts"] if hb else None,
                    "campaign_ids": camp_of.get(hid, []),
                }
            )
        return out

    def home(self, home_id: str, now: str | None = None) -> dict[str, Any]:
        summary = next((h for h in self.homes(now=now) if h["home_id"] == home_id), None)
        if summary is None:
            raise NotFound(home_id)
        reports = self.store.query(
            "SELECT body, ts FROM events WHERE home_id = ? AND type = 'readiness_report' ORDER BY ts_epoch, event_id",
            (home_id,),
        )
        beats = self.store.query(
            "SELECT body, ts FROM events WHERE home_id = ? AND type = 'heartbeat' ORDER BY ts_epoch, event_id",
            (home_id,),
        )
        incidents = self.incidents(home_id=home_id, limit=1_000_000)
        witnesses = sorted(
            {w for e in incidents for w in e["witnesses_heard"]} | {ev["witness_id"] for e in incidents for ev in e["evidence"]}
        )
        return {
            **summary,
            "readiness": reports[-1] if reports else None,
            "readiness_history": [{"ts": r["ts"], "home_score": r["home_score"]} for r in reports],
            "heartbeat": beats[-1] if beats else None,
            "heartbeat_history": [
                {"ts": b["ts"], "witnesses_online": b["witnesses_online"], "cpu_pct": b["cpu_pct"], "mem_mb": b["mem_mb"]}
                for b in beats
            ],
            "incidents": incidents,
            "allowlist": self.allowlist(home_id),
            "witnesses_seen": witnesses,
            "witnesses_total": max((e["witnesses_total"] for e in incidents), default=None),
        }

    # ---- summary -----------------------------------------------------------------------

    def summary(self, now: str | None = None) -> dict[str, Any]:
        homes = self.homes(now=now)
        open_since = self._open_since(now)
        recent = [e for e in self.incidents(limit=1_000_000) if _epoch(e["ts"]) >= open_since]
        open_inc = [e for e in recent if e["kind"] != "notice" and e["state"] != "resolved"]
        camps = self.campaigns(now=now)
        rd = self.readiness(limit=0)
        return {
            "fleet_clock": _fmt(self.clock(now)),
            "open_window_hours": OPEN_HOURS,
            "events_total": self.store.scalar("SELECT COUNT(*) FROM events"),
            "homes_total": len(homes),
            "homes_protected": sum(1 for h in homes if h["protected"]),
            "buildings": len({h["building_id"] for h in homes if h["building_id"]}),
            "witnesses_online": sum(h["witnesses_online"] or 0 for h in homes),
            "open_incidents": len(open_inc),
            "open_critical": sum(1 for e in open_inc if e["severity"] == "critical"),
            "open_warning": sum(1 for e in open_inc if e["severity"] == "warning"),
            "homes_with_open_incidents": len({e["home_id"] for e in open_inc}),
            "open_by_type": {t: sum(1 for e in open_inc if e["type"] == t) for t in INCIDENT_TYPES},
            "open_notices": sum(h["open_notices"] for h in homes),
            "open_acknowledged": sum(h["open_acknowledged"] for h in homes),
            "homes_to_confirm": sum(1 for h in homes if h["open_notices"]),
            "campaigns_total": len(camps),
            "active_campaigns": sum(1 for c in camps if c["active"] and c["confirmed"]),
            "active_unconfirmed_campaigns": sum(1 for c in camps if c["active"] and not c["confirmed"]),
            "homes_with_report": rd["homes_with_report"],
            "median_readiness": rd["median_score"],
            "homes_ready_for_wpa3_only": rd["homes_ready_for_wpa3_only"],
        }

    # ---- live feed ---------------------------------------------------------------------

    def feed(self, limit: int = 20) -> list[dict[str, Any]]:
        """Newest events first across all types, in a compact form. `kind` as in `incident_kind` for twin
        and downgrade events, None for heartbeats and readiness reports."""
        rows = self.store.query(
            "SELECT body, ts, received_at FROM events ORDER BY ts_epoch DESC, event_id DESC LIMIT ?", (int(limit),)
        )
        return [
            {
                "event_id": ev["event_id"],
                "home_id": ev["home_id"],
                "building_id": ev.get("building_id"),
                "ts": ev["ts"],
                "type": ev["type"],
                "severity": ev["severity"],
                "kind": incident_kind(ev) if ev["type"] in INCIDENT_TYPES else None,
                "subject_bssid": ev.get("subject_bssid"),
                **delivery.lag_fields(ev["ts"], ev["received_at"]),
            }
            for ev in rows
        ]

    # ---- per-home views used by the MCP tools ------------------------------------------

    def migration_plan(self, home_id: str) -> dict[str, Any]:
        detail = self.home(home_id)
        rep = detail["readiness"]
        if rep is None:
            return {"home_id": home_id, "available": False, "reason": "No readiness report received for this home."}
        blockers = _blocking(rep)
        return {
            "home_id": home_id,
            "available": True,
            "report_ts": rep["ts"],
            "report_event_id": rep["event_id"],
            "home_score": rep["home_score"],
            "security_mode": rep["security_mode"],
            "device_count": len(rep["devices"]),
            "ready_devices": len(rep["devices"]) - len(blockers),
            "blocking_devices": [
                {k: d[k] for k in ("device_id", "vendor", "model_hint", "wifi_gen", "verdict")}
                | {"missing_caps": [c for c in CAP_NAMES if not d["caps"][c]]}
                for d in blockers
            ],
            "steps": rep["plan"],
            "can_switch_to_wpa3_only_now": not blockers,
        }
