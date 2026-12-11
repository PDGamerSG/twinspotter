"""SQLite event store. Every contract event is kept as received, keyed by event_id."""

from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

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
"""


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
        with self._lock:
            self._conn.executescript(SCHEMA_SQL)

    def close(self) -> None:
        self._conn.close()

    def reset(self) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM events")
            self._conn.commit()

    def ingest(self, events: Iterable[Any]) -> IngestResult:
        """Validate and store events. Valid events are kept even when others in the batch are rejected.

        Idempotent on event_id: a repeated event_id is counted as a duplicate and the first copy wins.
        A repeated event_id with a different body is reported in `conflicts` and not stored.
        """
        result = IngestResult()
        now = format_utc(datetime.now(timezone.utc))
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
                        now,
                    ),
                )
                result.accepted += 1
            self._conn.commit()
        return result

    # ---- reads -------------------------------------------------------------------------

    def query(self, sql: str, params: Iterable[Any] = ()) -> list[dict[str, Any]]:
        """Run a SELECT that returns `body` and `ts` columns. Each event body gets its normalised `ts`."""
        with self._lock:
            rows = self._conn.execute(sql, tuple(params)).fetchall()
        out = []
        for r in rows:
            ev = json.loads(r["body"])
            ev["ts"] = r["ts"]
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
