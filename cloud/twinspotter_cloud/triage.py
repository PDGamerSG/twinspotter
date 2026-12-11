"""Operator triage of incidents: known neighbour, acknowledge, resolve.

Triage actions are not contract events. They live apart from the events: in the `triage` table of the store
(shared by every reader, the MCP tools included) or, on a read-only public deployment, in memory per browser
session (`SessionTriage`), so a visitor can try triage without changing what anybody else sees.

One row per incident: `event_id`, `home_id`, `subject_bssid`, `kind`, `state`, `note`, `actor`, `updated_at`.
A `known_neighbour` row puts the notice's BSSID on that home's allowlist (`Queries.allowlist`), served in the
shape of the edge home configuration (`known_neighbours`) so a controller can push it back to the gateway.
"""

from __future__ import annotations

import re
import secrets
import threading
import time
from collections import OrderedDict
from typing import Any, Callable

# Every state an incident can be in. "open" is the default; posting it reopens (undoes) an incident.
STATES = ("open", "acknowledged", "resolved", "known_neighbour")
NOTE_MAX = 280
SESSION_HEADER = "X-TwinSpotter-Session"
_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class TriageError(ValueError):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def valid_session_id(value: str | None) -> bool:
    return bool(value) and bool(_SESSION_RE.match(value or ""))


def new_session_id() -> str:
    return secrets.token_urlsafe(18)


def parse_body(body: Any) -> tuple[str, str | None]:
    """The state and note of a triage request body `{state, note?}`. Raises TriageError (422)."""
    if not isinstance(body, dict):
        raise TriageError(422, "body must be a JSON object {state, note?}")
    state = body.get("state")
    if state not in STATES:
        raise TriageError(422, f"state must be one of {', '.join(STATES)}")
    note = body.get("note")
    if note is not None:
        if not isinstance(note, str):
            raise TriageError(422, "note must be a string")
        note = _CONTROL.sub(" ", note).strip()
        if len(note) > NOTE_MAX:
            raise TriageError(422, f"note is at most {NOTE_MAX} characters")
        note = note or None
    return state, note


class SessionTriage:
    """Triage rows per browser session, in memory, for a read-only deployment.

    A session expires `ttl_s` after its last use. At most `max_sessions` are kept (the least recently used
    goes first) and each holds at most `max_actions` incidents. Nothing is written to the database.
    """

    def __init__(self, ttl_s: float = 3600.0, max_sessions: int = 500, max_actions: int = 200,
                 clock: Callable[[], float] = time.time):
        self.ttl_s = ttl_s
        self.max_sessions = max_sessions
        self.max_actions = max_actions
        self.clock = clock
        self._sessions: OrderedDict[str, tuple[float, dict[str, dict[str, Any]]]] = OrderedDict()
        self._lock = threading.Lock()

    def _expire(self, now: float) -> None:
        while self._sessions:
            sid, (last, _) = next(iter(self._sessions.items()))
            if now - last < self.ttl_s:
                break
            del self._sessions[sid]

    def rows(self, session_id: str | None) -> dict[str, dict[str, Any]]:
        """The session's rows by event_id (a copy). Reading counts as use and keeps the session alive."""
        if not session_id:
            return {}
        with self._lock:
            now = self.clock()
            self._expire(now)
            entry = self._sessions.get(session_id)
            if entry is None:
                return {}
            self._sessions[session_id] = (now, entry[1])
            self._sessions.move_to_end(session_id)
            return {k: dict(v) for k, v in entry[1].items()}

    def put(self, session_id: str, row: dict[str, Any]) -> None:
        """Store one row. OverflowError when the session already holds `max_actions` other incidents."""
        with self._lock:
            now = self.clock()
            self._expire(now)
            _, rows = self._sessions.pop(session_id, (now, {}))
            if row["event_id"] not in rows and len(rows) >= self.max_actions:
                self._sessions[session_id] = (now, rows)
                raise OverflowError(f"at most {self.max_actions} triaged incidents per session")
            rows[row["event_id"]] = dict(row)
            self._sessions[session_id] = (now, rows)
            while len(self._sessions) > self.max_sessions:
                self._sessions.popitem(last=False)

    def count(self) -> int:
        with self._lock:
            self._expire(self.clock())
            return len(self._sessions)
