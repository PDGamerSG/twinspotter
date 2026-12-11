"""SQLite event store. Every contract event is kept as received, keyed by event_id."""

from __future__ import annotations

import contextlib
import json
import logging
import sqlite3
import threading
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from .contract import ContractError, format_utc, parse_utc, validate_event

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS events (
    event_id    TEXT PRIMARY KEY,
    home_id     TEXT NOT NULL,
    building_id TEXT,
    ts          TEXT NOT NULL,
    ts_epoch    REAL NOT NULL,
    type        TEXT NOT NULL,
    severity    TEXT NOT NULL,
    attacker_fp TEXT,
    body        TEXT NOT NULL,
    received_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS events_home ON events(home_id, ts_epoch);
CREATE INDEX IF NOT EXISTS events_type ON events(type, ts_epoch);
CREATE INDEX IF NOT EXISTS events_fp ON events(attacker_fp, ts_epoch);
CREATE TABLE IF NOT EXISTS translations (
    event_id         TEXT NOT NULL,
    lang             TEXT NOT NULL,
    template_version TEXT NOT NULL,
    body             TEXT NOT NULL,
    created_at       TEXT NOT NULL,
    PRIMARY KEY (event_id, lang, template_version)
);
CREATE TABLE IF NOT EXISTS triage (
    event_id      TEXT PRIMARY KEY,
    home_id       TEXT NOT NULL,
    subject_bssid TEXT,
    kind          TEXT NOT NULL,
    state         TEXT NOT NULL,
    note          TEXT,
    actor         TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS triage_home ON triage(home_id);
CREATE TABLE IF NOT EXISTS assistant_usage (
    day      TEXT PRIMARY KEY,
    requests INTEGER NOT NULL
);
"""


log = logging.getLogger("twinspotter.store")

# Called after a commit with the newly accepted events, each with its `received_at` (see Store.add_listener).
Listener = Callable[[list[dict[str, Any]]], None]


# Known-neighbour triage rows whose BSSID raised an alarm (in the same home) among the events matching `{cond}`
# (on alias `e`). Run before those events are deleted: the alarm revokes the allowlist entry, and once the alarm is
# gone nothing else would, so the BSSID would silently return to `known_neighbours` (privacy.py does the same).
_DROP_REVOKED_ALLOWLIST = (
    "DELETE FROM triage WHERE state = 'known_neighbour' AND subject_bssid IS NOT NULL AND EXISTS ("
    "SELECT 1 FROM events e WHERE e.home_id = triage.home_id AND e.severity = 'critical' "
    "AND e.type IN ('twin_detected', 'downgrade_attempt') "
    "AND lower(json_extract(e.body, '$.subject_bssid')) = lower(triage.subject_bssid) AND {cond})"
)


def canonical(ev: dict[str, Any]) -> str:
    return json.dumps(ev, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass
class IngestResult:
    accepted: int = 0
    duplicates: int = 0
    conflicts: list[str] = field(default_factory=list)
    rejected: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "accepted": self.accepted,
            "duplicates": self.duplicates,
            "conflicts": self.conflicts,
            "rejected": self.rejected,
        }


class Store:
    def __init__(self, path: str | Path = ":memory:"):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        self._listeners: list[Listener] = []
        with self._lock:
            self._conn.executescript(SCHEMA_SQL)
        # privacy.py: enforced retention runs after each ingest that stored something
        self.after_ingest: Callable[[IngestResult], None] | None = None

    def add_listener(self, listener: Listener) -> None:
        """Call `listener` with the events each ingest newly accepts (used by the webhook router)."""
        self._listeners.append(listener)

    def close(self) -> None:
        self._conn.close()

    def reset(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM events")
            self._conn.execute("DELETE FROM translations")
            self._conn.commit()

    def ingest(
        self,
        events: Iterable[Any],
        *,
        received_at: Callable[[dict[str, Any]], str] | None = None,
        notify: bool = True,
    ) -> IngestResult:
        """Validate and store events. Valid events are kept even when others in the batch are rejected.

        Idempotent on event_id: a repeated event_id is counted as a duplicate and the first copy wins.
        A repeated event_id with a different body is reported in `conflicts` and not stored.
        `received_at` gives the delivery time of an event (UTC ISO 8601) when it is not now: a backfill or the
        replay's simulated history. `notify` false keeps the batch from the listeners (webhooks).
        """
        result = IngestResult()
        now = format_utc(datetime.now(timezone.utc))
        fresh: list[dict[str, Any]] = []
        with self._lock:
            cur = self._conn.cursor()
            for index, raw in enumerate(events):
                try:
                    ev = validate_event(raw)
                except ContractError as exc:
                    eid = raw.get("event_id") if isinstance(raw, dict) else None
                    result.rejected.append({"index": index, "event_id": eid, "errors": exc.errors})
                    continue
                body = canonical(ev)
                row = cur.execute("SELECT body FROM events WHERE event_id = ?", (ev["event_id"],)).fetchone()
                if row is not None:
                    if row["body"] == body:
                        result.duplicates += 1
                    else:
                        result.conflicts.append(ev["event_id"])
                    continue
                dt = parse_utc(ev["ts"])
                recv = format_utc(parse_utc(received_at(ev))) if received_at else now
                cur.execute(
                    "INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (
                        ev["event_id"],
                        ev["home_id"],
                        ev["building_id"],
                        format_utc(dt),
                        dt.timestamp(),
                        ev["type"],
                        ev["severity"],
                        ev.get("attacker_fp"),
                        body,
                        recv,
                    ),
                )
                result.accepted += 1
                if notify and self._listeners:
                    fresh.append({**ev, "ts": format_utc(dt), "received_at": recv})
            self._conn.commit()
        for listener in self._listeners if fresh else ():
            try:
                listener(fresh)
            except Exception:  # noqa: BLE001 - a listener must never fail an ingest
                log.exception("ingest listener failed")
        if self.after_ingest is not None and result.accepted:
            self.after_ingest(result)
        return result

    @contextlib.contextmanager
    def transaction(self) -> Iterator[sqlite3.Cursor]:
        """A cursor under the store lock; commits on success, rolls back on error (privacy.py uses it)."""
        with self._lock:
            cur = self._conn.cursor()
            try:
                yield cur
            except BaseException:
                self._conn.rollback()
                raise
            self._conn.commit()

    # ---- reads -------------------------------------------------------------------------

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        """Run a SELECT that returns `body` and `ts` columns. Each event body gets its normalised `ts`."""
        with self._lock:
            rows = self._conn.execute(sql, tuple(params)).fetchall()
        out = []
        for r in rows:
            ev = json.loads(r["body"])
            ev["ts"] = r["ts"]
            if "received_at" in r.keys():
                ev["received_at"] = r["received_at"]
            out.append(ev)
        return out

    def rows(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, tuple(params)).fetchall()]

    def scalar(self, sql: str, params: Iterable[Any] = ()) -> Any:
        with self._lock:
            row = self._conn.execute(sql, tuple(params)).fetchone()
        return row[0] if row else None

    def get(self, event_id: str) -> dict[str, Any] | None:
        rows = self.query("SELECT body, ts FROM events WHERE event_id = ?", (event_id,))
        return rows[0] if rows else None

    def max_epoch(self) -> float | None:
        return self.scalar("SELECT MAX(ts_epoch) FROM events")

    def count(self) -> int:
        return self.scalar("SELECT COUNT(*) FROM events") or 0

    # ---- retention (used by the replay of simulated data) ------------------------------

    def prune(self, before_epoch: float, max_events: int | None = None) -> int:
        """Delete events older than `before_epoch`, except the newest readiness report of each home, then
        the oldest events beyond `max_events` (heartbeats first). Returns the number of events deleted.
        An allowlist entry revoked by a deleted alarm is deleted with it (see `_DROP_REVOKED_ALLOWLIST`)."""
        keep = (
            "SELECT event_id FROM (SELECT event_id, ROW_NUMBER() OVER "
            "(PARTITION BY home_id ORDER BY ts_epoch DESC, event_id DESC) AS rn "
            "FROM events WHERE type = 'readiness_report') WHERE rn = 1"
        )
        with self._lock:
            cur = self._conn.cursor()
            cur.execute(_DROP_REVOKED_ALLOWLIST.format(cond="e.ts_epoch < ?"), (before_epoch,))
            deleted = cur.execute(
                f"DELETE FROM events WHERE ts_epoch < ? AND event_id NOT IN ({keep})", (before_epoch,)
            ).rowcount
            if max_events is not None:
                over = cur.execute("SELECT COUNT(*) FROM events").fetchone()[0] - max_events
                for where in ("type = 'heartbeat'", f"event_id NOT IN ({keep})"):
                    if over <= 0:
                        break
                    doomed = f"SELECT event_id FROM events WHERE {where} ORDER BY ts_epoch, event_id LIMIT ?"
                    cur.execute(_DROP_REVOKED_ALLOWLIST.format(cond=f"e.event_id IN ({doomed})"), (over,))
                    n = cur.execute(f"DELETE FROM events WHERE event_id IN ({doomed})", (over,)).rowcount
                    deleted += n
                    over -= n
            if deleted:
                cur.execute("DELETE FROM translations WHERE event_id NOT IN (SELECT event_id FROM events)")
            self._conn.commit()
        return deleted

    # ---- translation cache -------------------------------------------------------------

    def get_translation(self, event_id: str, lang: str, version: str) -> dict[str, Any] | None:
        body = self.scalar(
            "SELECT body FROM translations WHERE event_id = ? AND lang = ? AND template_version = ?",
            (event_id, lang, version),
        )
        return json.loads(body) if body else None

    def put_translation(self, event_id: str, lang: str, version: str, body: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO translations VALUES (?,?,?,?,?)",
                (event_id, lang, version, json.dumps(body, ensure_ascii=False),
                 format_utc(datetime.now(timezone.utc))),
            )
            self._conn.commit()

    # ---- operator triage (not contract events; see triage.py) ---------------------------

    TRIAGE_COLUMNS = ("event_id", "home_id", "subject_bssid", "kind", "state", "note", "actor", "updated_at")

    def triage_rows(self, home_id: str | None = None) -> list[dict[str, Any]]:
        if home_id is None:
            return self.rows("SELECT * FROM triage ORDER BY updated_at, event_id")
        return self.rows("SELECT * FROM triage WHERE home_id = ? ORDER BY updated_at, event_id", (home_id,))

    def put_triage(self, row: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR REPLACE INTO triage VALUES (?,?,?,?,?,?,?,?)",
                tuple(row.get(c) for c in self.TRIAGE_COLUMNS),
            )
            self._conn.commit()

    def delete_triage(self, event_id: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM triage WHERE event_id = ?", (event_id,))
            self._conn.commit()

    # ---- assistant daily cap -----------------------------------------------------------

    def assistant_requests(self, day: str) -> int:
        return self.scalar("SELECT requests FROM assistant_usage WHERE day = ?", (day,)) or 0

    def take_assistant_request(self, day: str, limit: int) -> bool:
        """Count one assistant request against the day's cap. False (and no count) when the cap is reached."""
        with self._lock:
            row = self._conn.execute("SELECT requests FROM assistant_usage WHERE day = ?", (day,)).fetchone()
            used = row["requests"] if row else 0
            if used >= limit:
                return False
            self._conn.execute(
                "INSERT INTO assistant_usage(day, requests) VALUES (?, 1) "
                "ON CONFLICT(day) DO UPDATE SET requests = requests + 1",
                (day,),
            )
            self._conn.commit()
            return True
