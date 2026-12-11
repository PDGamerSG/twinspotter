"""Store-and-forward uplink: a durable spool on the gateway and a batch sender to the fleet cloud.

Detection is local. The cloud only joins events across homes, so when the WAN link to it is down the gateway keeps
detecting and the events wait here until the link returns (the "WAN disconnection freeze" case). This module is the
WAN side only: it speaks HTTP to `POST <cloud>/v1/events` and never touches the radio. Nothing in TwinSpotter
transmits an 802.11 frame.

Spool format: SQLite through the standard library `sqlite3`, WAL journal, `synchronous=FULL`, one transaction per
append, per acknowledgement and per cap drop. SQLite was chosen over an append-only file with fsync because the
spool must delete from the middle of the queue (a cap drop picks heartbeats before alarms, a rejected event goes
on its own) and keep counters that survive a restart; SQLite does that atomically and recovers from a crash or
power loss mid-write by itself, where an append-only file would need its own acknowledgement index and compaction.
Row and byte totals are kept by triggers, so the cap check costs the same with 10 or 100,000 events waiting.

Delivery: oldest first, in batches (default 200). The cloud is idempotent on `event_id` (engine event IDs are
deterministic), so an event is deleted from the spool only after a 200 reply that accounts for it, and a resend
after a lost reply is counted by the cloud as a duplicate, never twice.

- Network errors, timeouts, 408, 429 and 5xx: keep the events, retry with exponential backoff and jitter, capped at
  `backoff_max`. `Retry-After` (seconds or an HTTP date) is a floor, also capped.
- A 200 reply with per-event `rejected` entries (contract errors): those events are dropped with a log line; they
  would be refused again. `conflicts` (same ID, different body; the cloud keeps its first copy) are logged too.
- A whole batch refused with 413 or 422: the batch is halved until the offending event is alone, then that event
  is dropped with a log line.
- Any other 4xx (401, 403, 404, 400, ...): a configuration problem (token, URL, a read-only cloud). The events are
  kept and retried with backoff; a misconfiguration must never empty the spool.
- A 200 reply that is not the cloud's JSON (for example a captive portal page) is not an acknowledgement.

Cap: `max_rows` and `max_bytes` (bytes of event JSON, not of the database file). Over the cap, the spool drops in
this order, oldest first within each tier: heartbeats; readiness reports that a newer report of the same home
supersedes; incident events of severity info; notices (severity warning); the remaining readiness reports; and
alarms (severity critical) only when the spool holds nothing else. Drops are counted per kind and logged.

Limits: one sender per spool (a second one would only cause duplicates, which the cloud absorbs); no TLS client
certificates; the only authentication is an optional bearer token (`TWINSPOTTER_UPLINK_TOKEN` in the CLI).
"""
from __future__ import annotations

import http.client
import json
import logging
import os
import random
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Callable, Iterable, Optional

from . import __version__
from .events import dumps

log = logging.getLogger("twinspotter_edge.uplink")

DEFAULT_MAX_ROWS = 50_000
DEFAULT_MAX_BYTES = 32 * 1024 * 1024
DEFAULT_BATCH = 200
TOKEN_ENV = "TWINSPOTTER_UPLINK_TOKEN"
USER_AGENT = f"twinspotter-edge/{__version__}"
MAX_REPLY_BYTES = 1 << 20
RETRY_STATUSES = (408, 425, 429)
SPLIT_STATUSES = (413, 422)
NETWORK_ERRORS = (OSError, http.client.HTTPException)

# priority tiers: lower is dropped first
P_HEARTBEAT, P_READINESS, P_INFO, P_WARNING, P_CRITICAL = 0, 1, 2, 3, 4
_LABEL = {P_HEARTBEAT: "heartbeat", P_READINESS: "readiness_report", P_INFO: "incident_info",
          P_WARNING: "incident_warning", P_CRITICAL: "incident_critical"}


def priority(ev: dict) -> int:
    etype = ev.get("type")
    if etype == "heartbeat":
        return P_HEARTBEAT
    if etype == "readiness_report":
        return P_READINESS
    return {"critical": P_CRITICAL, "warning": P_WARNING}.get(ev.get("severity"), P_INFO)


_SCHEMA = """
CREATE TABLE IF NOT EXISTS spool (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    type TEXT NOT NULL,
    prio INTEGER NOT NULL,
    home_id TEXT,
    nbytes INTEGER NOT NULL,
    enqueued_at REAL NOT NULL,
    body TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS spool_prio ON spool (prio, seq);
CREATE INDEX IF NOT EXISTS spool_home ON spool (prio, home_id, seq);
CREATE TABLE IF NOT EXISTS totals (id INTEGER PRIMARY KEY CHECK (id = 1), nrows INTEGER NOT NULL,
                                   nbytes INTEGER NOT NULL);
INSERT OR IGNORE INTO totals VALUES (1, 0, 0);
CREATE TRIGGER IF NOT EXISTS spool_ins AFTER INSERT ON spool BEGIN
    UPDATE totals SET nrows = nrows + 1, nbytes = nbytes + NEW.nbytes WHERE id = 1;
END;
CREATE TRIGGER IF NOT EXISTS spool_del AFTER DELETE ON spool BEGIN
    UPDATE totals SET nrows = nrows - 1, nbytes = nbytes - OLD.nbytes WHERE id = 1;
END;
CREATE TABLE IF NOT EXISTS counters (name TEXT PRIMARY KEY, n INTEGER NOT NULL);
"""

# eviction tiers, in order; each query yields candidates oldest first
_TIERS = (
    f"SELECT seq, prio, nbytes FROM spool WHERE prio = {P_HEARTBEAT} ORDER BY seq LIMIT 256",
    f"""SELECT seq, prio, nbytes FROM spool AS a WHERE prio = {P_READINESS} AND EXISTS (
            SELECT 1 FROM spool AS b WHERE b.prio = {P_READINESS} AND b.home_id IS a.home_id AND b.seq > a.seq)
        ORDER BY seq LIMIT 256""",
    f"SELECT seq, prio, nbytes FROM spool WHERE prio = {P_INFO} ORDER BY seq LIMIT 256",
    f"SELECT seq, prio, nbytes FROM spool WHERE prio = {P_WARNING} ORDER BY seq LIMIT 256",
    f"SELECT seq, prio, nbytes FROM spool WHERE prio = {P_READINESS} ORDER BY seq LIMIT 256",
    f"SELECT seq, prio, nbytes FROM spool WHERE prio = {P_CRITICAL} ORDER BY seq LIMIT 256",
)


@dataclass(frozen=True)
class SpoolItem:
    seq: int
    event_id: str
    type: str
    body: str          # the event as compact JSON, sent as is


class Spool:
    """Durable FIFO of contract events with a size cap that drops by priority. Thread-safe."""

    def __init__(self, path, max_rows: int = DEFAULT_MAX_ROWS, max_bytes: int = DEFAULT_MAX_BYTES) -> None:
        p = Path(path)
        if p.is_dir():
            p = p / "spool.db"
        p.parent.mkdir(parents=True, exist_ok=True)
        self.path = p
        self.max_rows, self.max_bytes = int(max_rows), int(max_bytes)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(p), timeout=30.0, isolation_level=None, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.executescript(_SCHEMA)

    # ------------------------------------------------------------------ writes

    def append(self, ev: dict) -> bool:
        """Add one event. False if an event with the same ID is already waiting."""
        return self.extend([ev]) == 1

    def extend(self, evs: Iterable[dict]) -> int:
        """Add events in one transaction; returns how many were new."""
        rows = []
        now = time.time()
        for ev in evs:
            eid = ev.get("event_id") if isinstance(ev, dict) else None
            if not isinstance(eid, str) or not eid:
                raise ValueError("an event needs a string event_id")
            body = dumps(ev)
            rows.append((eid, str(ev.get("type")), priority(ev), ev.get("home_id"), len(body.encode()), now, body))
        if not rows:
            return 0
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                before = self._totals()[0]
                self._db.executemany("INSERT OR IGNORE INTO spool (event_id, type, prio, home_id, nbytes, "
                                     "enqueued_at, body) VALUES (?,?,?,?,?,?,?)", rows)
                added = self._totals()[0] - before
                self._enforce_cap()
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return added

    def ack(self, event_ids: Iterable[str], counters: Optional[dict] = None) -> int:
        """Delete delivered (or permanently refused) events and bump counters, in one transaction."""
        ids = list(event_ids)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                n = 0
                for i in range(0, len(ids), 500):
                    chunk = ids[i:i + 500]
                    cur = self._db.execute(f"DELETE FROM spool WHERE event_id IN ({','.join('?' * len(chunk))})",
                                           chunk)
                    n += cur.rowcount
                for name, k in (counters or {}).items():
                    if k:
                        self._bump(name, k)
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
        return n

    def set_cap(self, max_rows: Optional[int] = None, max_bytes: Optional[int] = None) -> None:
        with self._lock:
            if max_rows is not None:
                self.max_rows = int(max_rows)
            if max_bytes is not None:
                self.max_bytes = int(max_bytes)
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._enforce_cap()
                self._db.execute("COMMIT")
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    def _bump(self, name: str, k: int) -> None:
        self._db.execute("INSERT INTO counters VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET n = n + excluded.n",
                         (name, int(k)))

    def _totals(self) -> tuple[int, int]:
        return self._db.execute("SELECT nrows, nbytes FROM totals WHERE id = 1").fetchone()

    def _enforce_cap(self) -> None:
        rows, nbytes = self._totals()
        if rows <= self.max_rows and nbytes <= self.max_bytes:
            return
        dropped: dict[str, int] = {}
        for sql in _TIERS:
            while rows > self.max_rows or nbytes > self.max_bytes:
                cands = self._db.execute(sql).fetchall()
                if not cands:
                    break
                for seq, prio, nb in cands:
                    if rows <= self.max_rows and nbytes <= self.max_bytes:
                        break
                    self._db.execute("DELETE FROM spool WHERE seq = ?", (seq,))
                    rows, nbytes = rows - 1, nbytes - nb
                    dropped[_LABEL[prio]] = dropped.get(_LABEL[prio], 0) + 1
            if rows <= self.max_rows and nbytes <= self.max_bytes:
                break
        for label, k in dropped.items():
            self._bump(f"cap_dropped.{label}", k)
        if dropped:
            log.warning("spool over its cap (%d rows, %d bytes): dropped %s",
                        self.max_rows, self.max_bytes, ", ".join(f"{k} {lab}" for lab, k in sorted(dropped.items())))

    # ------------------------------------------------------------------ reads

    def peek(self, n: int) -> list[SpoolItem]:
        with self._lock:
            rows = self._db.execute("SELECT seq, event_id, type, body FROM spool ORDER BY seq LIMIT ?",
                                    (int(n),)).fetchall()
        return [SpoolItem(*r) for r in rows]

    def __len__(self) -> int:
        with self._lock:
            return self._totals()[0]

    def stats(self) -> dict:
        with self._lock:
            rows, nbytes = self._totals()
            by_type = dict(self._db.execute("SELECT type, COUNT(*) FROM spool GROUP BY type").fetchall())
            oldest = self._db.execute("SELECT MIN(enqueued_at) FROM spool").fetchone()[0]
            counters = dict(self._db.execute("SELECT name, n FROM counters ORDER BY name").fetchall())
        files = [self.path, Path(f"{self.path}-wal"), Path(f"{self.path}-shm")]
        return {"path": str(self.path), "rows": rows, "bytes": nbytes, "by_type": by_type,
                "oldest_enqueued_at": oldest, "max_rows": self.max_rows, "max_bytes": self.max_bytes,
                "file_bytes": sum(f.stat().st_size for f in files if f.exists()), "counters": counters}

    def close(self) -> None:
        with self._lock:
            try:
                self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
            self._db.close()


# ---------------------------------------------------------------------- sender

Transport = Callable[[str, bytes, dict, float], tuple]


def urllib_transport(url: str, body: bytes, headers: dict, timeout: float) -> tuple[int, dict, bytes]:
    """POST with the standard library. Returns (status, headers, body); raises OSError on network errors."""
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers.items()), resp.read(MAX_REPLY_BYTES)
    except urllib.error.HTTPError as e:
        try:
            data = e.read(MAX_REPLY_BYTES)
        except Exception:  # noqa: BLE001 - the status is what matters
            data = b""
        return e.code, dict(e.headers.items()) if e.headers else {}, data


def backoff_delay(attempt: int, base: float, cap: float, rng: random.Random) -> float:
    """Exponential backoff with equal jitter: a uniform draw from [d/2, d], d = min(cap, base * 2**attempt)."""
    d = min(cap, base * (2 ** min(attempt, 62)))
    return d / 2 + rng.uniform(0, d / 2)


def _retry_after(headers: dict) -> Optional[float]:
    v = {k.lower(): val for k, val in headers.items()}.get("retry-after")
    if not v:
        return None
    try:
        return max(0.0, float(v))
    except ValueError:
        pass
    try:
        return max(0.0, parsedate_to_datetime(v).timestamp() - time.time())
    except (TypeError, ValueError):
        return None


def events_endpoint(url: str) -> str:
    u = url.rstrip("/")
    return u if u.endswith("/v1/events") else u + "/v1/events"


@dataclass
class Attempt:
    outcome: str                  # "empty", "delivered", "split", "retry"
    sent: int = 0
    status: Optional[int] = None
    error: Optional[str] = None
    retry_after: Optional[float] = None


def _default_sleep(seconds: float, stop: Optional[threading.Event] = None) -> None:
    if stop is not None:
        stop.wait(seconds)
    else:
        time.sleep(seconds)


class Uplink:
    """Sends spooled events to `<url>/v1/events` and deletes them once the cloud has accounted for them."""

    def __init__(self, spool: Spool, url: str, *, batch: int = DEFAULT_BATCH, timeout: float = 15.0,
                 backoff_base: float = 1.0, backoff_max: float = 300.0, token: Optional[str] = None,
                 transport: Optional[Transport] = None, sleep: Optional[Callable] = None,
                 rng: Optional[random.Random] = None, idle_s: float = 2.0) -> None:
        self.spool = spool
        self.endpoint = events_endpoint(url)
        self.batch = max(1, int(batch))
        self.timeout = float(timeout)
        self.backoff_base, self.backoff_max = float(backoff_base), float(backoff_max)
        self.token = token
        self.transport = transport or urllib_transport
        self._sleep = sleep or _default_sleep
        self._rng = rng or random.Random()
        self.idle_s = float(idle_s)
        self._limit = self.batch
        self._failures = 0
        self._down_since: Optional[float] = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.stats = {"delivered": 0, "accepted": 0, "duplicates": 0, "conflicts": 0, "rejected": 0,
                      "requests": 0, "network_errors": 0, "http_errors": 0, "bad_replies": 0}
        host = urllib.parse.urlsplit(self.endpoint).hostname or ""
        if token and self.endpoint.startswith("http://") and host not in ("localhost", "127.0.0.1", "::1"):
            log.warning("a bearer token is set but %s is plain HTTP; use https:// in a deployment", self.endpoint)

    # ------------------------------------------------------------------ one request

    def send_batch(self) -> Attempt:
        items = self.spool.peek(self._limit)
        if not items:
            return Attempt("empty")
        body = ("[" + ",".join(it.body for it in items) + "]").encode()
        headers = {"Content-Type": "application/json", "User-Agent": USER_AGENT}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        self.stats["requests"] += 1
        try:
            status, rheaders, rbody = self.transport(self.endpoint, body, headers, self.timeout)
        except NETWORK_ERRORS as exc:
            self.stats["network_errors"] += 1
            return self._failed(Attempt("retry", len(items), error=f"{type(exc).__name__}: {exc}"))
        if 200 <= status < 300:
            reply = self._parse_reply(rbody)
            if reply is None:
                self.stats["bad_replies"] += 1
                return self._failed(Attempt("retry", len(items), status, "reply is not the cloud's ingest result"))
            self._delivered(items, reply)
            return Attempt("delivered", len(items), status)
        self.stats["http_errors"] += 1
        if status in SPLIT_STATUSES:
            if len(items) > 1:
                self._limit = max(1, len(items) // 2)
                log.info("cloud refused a batch of %d with HTTP %d; retrying in batches of %d",
                         len(items), status, self._limit)
                return Attempt("split", len(items), status)
            self._drop(items, {items[0].event_id: [f"HTTP {status}: {rbody[:200].decode('utf-8', 'replace')}"]})
            return Attempt("delivered", 1, status)
        if status in RETRY_STATUSES or status >= 500:
            why = f"HTTP {status}"
        else:
            why = f"HTTP {status} (check the URL, the token and that the cloud accepts ingest)"
        return self._failed(Attempt("retry", len(items), status, why, _retry_after(rheaders)))

    @staticmethod
    def _parse_reply(raw: bytes) -> Optional[dict]:
        try:
            r = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            return None
        if not isinstance(r, dict):
            return None
        ok = (isinstance(r.get("accepted"), int) and isinstance(r.get("duplicates"), int)
              and isinstance(r.get("conflicts", []), list) and isinstance(r.get("rejected", []), list))
        return r if ok else None

    def _delivered(self, items: list[SpoolItem], reply: dict) -> None:
        by_index = {i: it for i, it in enumerate(items)}
        ids = {it.event_id for it in items}
        bad: dict[str, list] = {}
        for rej in reply.get("rejected", []):
            if not isinstance(rej, dict):
                continue
            idx = rej.get("index")
            eid = by_index[idx].event_id if isinstance(idx, int) and idx in by_index else rej.get("event_id")
            if eid in ids:
                bad[eid] = rej.get("errors")
        conflicts = [c for c in reply.get("conflicts", []) if c in ids]
        for eid in conflicts:
            log.warning("event %s: the cloud already holds a different body under this ID and kept its copy", eid)
        accounted = reply["accepted"] + reply["duplicates"] + len(conflicts) + len(bad)
        if accounted != len(items):
            log.warning("cloud reply accounts for %d of %d events sent", accounted, len(items))
        types = {it.event_id: it.type for it in items}
        for eid, errs in bad.items():
            log.warning("dropped event %s (%s): the cloud rejected it against the contract: %s", eid,
                        types.get(eid), errs)
        delivered = len(items) - len(bad)
        self.spool.ack(ids, {"delivered": delivered, "rejected": len(bad), "conflicts": len(conflicts)})
        for k, v in (("delivered", delivered), ("accepted", reply["accepted"]),
                     ("duplicates", reply["duplicates"]), ("conflicts", len(conflicts)), ("rejected", len(bad))):
            self.stats[k] += v
        self._recovered()
        self._limit = min(self.batch, self._limit * 2)

    def _drop(self, items: list[SpoolItem], errors: dict) -> None:
        for it in items:
            log.warning("dropped event %s (%s): the cloud rejected it: %s", it.event_id, it.type,
                        errors.get(it.event_id))
        self.spool.ack([it.event_id for it in items], {"rejected": len(items)})
        self.stats["rejected"] += len(items)
        self._recovered()

    def _failed(self, a: Attempt) -> Attempt:
        self._failures += 1
        if self._down_since is None:
            self._down_since = time.monotonic()
            log.warning("cannot deliver to %s (%s); %d events wait in the spool, retrying with backoff",
                        self.endpoint, a.error, len(self.spool))
        elif self._failures % 20 == 0:
            log.info("still cannot deliver (%s) after %d attempts; %d events wait", a.error, self._failures,
                     len(self.spool))
        return a

    def _recovered(self) -> None:
        if self._down_since is not None:
            log.info("delivering again after %.1f s and %d failed attempts",
                     time.monotonic() - self._down_since, self._failures)
        self._failures = 0
        self._down_since = None

    def next_delay(self, a: Attempt) -> float:
        d = backoff_delay(max(0, self._failures - 1), self.backoff_base, self.backoff_max, self._rng)
        if a.retry_after is not None:
            d = max(d, min(a.retry_after, self.backoff_max))
        return d

    # ------------------------------------------------------------------ loops

    def flush(self, timeout: Optional[float] = None, stop: Optional[threading.Event] = None) -> int:
        """Send until the spool is empty, `timeout` seconds pass or `stop` is set. Returns events still waiting."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while not (stop is not None and stop.is_set()):
            a = self.send_batch()
            if a.outcome == "empty":
                break
            if a.outcome != "retry":
                continue
            delay = self.next_delay(a)
            if deadline is not None:
                left = deadline - time.monotonic()
                if left <= 0:
                    break
                delay = min(delay, left)
            self._sleep(delay, stop)
        return len(self.spool)

    def run(self, stop: threading.Event) -> None:
        """Follow the spool until `stop` is set: send what arrives, wait `idle_s` (or a notify) when empty."""
        while not stop.is_set():
            a = self.send_batch()
            if a.outcome == "empty":
                self._wake.wait(self.idle_s)
                self._wake.clear()
            elif a.outcome == "retry":
                self._sleep(self.next_delay(a), stop)

    def notify(self) -> None:
        """Wake the background sender (new events were appended)."""
        self._wake.set()

    def start(self) -> None:
        """Run the sender in a background thread."""
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self.run, args=(self._stop,), name="twinspotter-uplink", daemon=True)
        self._thread.start()

    def stop(self, flush_timeout: float = 5.0) -> int:
        """Stop the background sender, then try once more to empty the spool. Returns events still waiting
        (they stay on disk for the next start)."""
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join()
            self._thread = None
        remaining = self.flush(timeout=flush_timeout) if flush_timeout > 0 else len(self.spool)
        if remaining:
            log.info("%d events stay in the spool %s for the next run", remaining, self.spool.path)
        return remaining


def token_from_env(name: str = TOKEN_ENV) -> Optional[str]:
    v = os.environ.get(name, "").strip()
    return v or None
