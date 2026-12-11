"""Household confirmation: ask the person who knows whether a same-name network is theirs or a neighbour's.

For an open notice the operator issues a household prompt: an SMS-length message in English, Hindi and Tamil
and a short-lived link `/h/<token>`. Nothing is sent: the message is shown for copying only. The household
opens the link (no login, no operator data) and answers one question; the answer goes into triage:

- `yes_known`: the notice is marked `known_neighbour` with actor `household`, so its BSSID joins the home's
  allowlist, unless that BSSID has raised an alarm in the home (an alarm overrides the allowlist; the page
  says so) or the operator has already closed the notice.
- `no_not_ours`: the notice stays open and counted, flagged for the operator as "household says unknown".
  It is a flag, not an alarm.
- `not_sure`: nothing changes; the answer is recorded and can be replaced by a later answer.

Tokens are 128-bit random values (`secrets.token_urlsafe(16)`), stored only as SHA-256 hashes, valid for
72 hours (`TWINSPOTTER_HOUSEHOLD_TTL_H`), one notice per token and one live token per notice: issuing a new
link replaces the old one. A token carries no event id, home id or personal data.

Storage follows triage: the `household_prompts` table (global), or, on a read-only deployment, memory per
browser session (`X-TwinSpotter-Session`), so a visitor can issue a link and answer it in the same browser
without changing what anybody else sees. Issuing and answering are limited per client address
(`TWINSPOTTER_HOUSEHOLD_PER_MINUTE`, default 30).

Registered with one line each in `api.py` (`build_router`) and `mcp_server.py` (`register_mcp_tools`).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from typing import Any, Callable

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from . import config
from .assistant import RateLimiter, client_key
from .contract import INCIDENT_TYPES, format_utc
from .household_text import ANSWERS, LANG_NAMES, LANGS, compose_sms, page_texts
from .queries import CLOSED_NOTICE_STATES, Queries, incident_kind
from .store import Store
from .triage import SESSION_HEADER, SessionTriage, new_session_id, valid_session_id

TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,64}$")
_ORIGIN_RE = re.compile(r"^https?://[A-Za-z0-9.\-]+(:\d{1,5})?$")
ACTOR = "household"
NOTES = {
    "yes_known": "Household answered by link: it is theirs or a neighbour's.",
    "no_not_ours": "Household says unknown: they do not know this network.",
}

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS household_prompts (
    event_id      TEXT PRIMARY KEY,
    home_id       TEXT NOT NULL,
    token_hash    TEXT NOT NULL UNIQUE,
    issued_at     TEXT NOT NULL,
    expires_at    TEXT NOT NULL,
    expires_epoch REAL NOT NULL,
    answer        TEXT,
    answered_at   TEXT,
    outcome       TEXT
);
CREATE INDEX IF NOT EXISTS household_prompts_home ON household_prompts(home_id);
"""
COLUMNS = ("event_id", "home_id", "token_hash", "issued_at", "expires_at", "expires_epoch", "answer", "answered_at",
           "outcome")


def ttl_hours() -> float:
    return config.env_float("TWINSPOTTER_HOUSEHOLD_TTL_H", 72.0, minimum=1.0)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _fmt(epoch: float) -> str:
    return format_utc(datetime.fromtimestamp(epoch, tz=timezone.utc).replace(microsecond=0))


class GlobalPrompts:
    """Household prompts for every reader, in the store's SQLite file. One row per notice."""

    def __init__(self, store: Store):
        self.store = store
        with store._lock:
            store._conn.executescript(SCHEMA_SQL)

    def rows(self, home_id: str | None = None) -> dict[str, dict[str, Any]]:
        if home_id is None:
            rows = self.store.rows("SELECT * FROM household_prompts")
        else:
            rows = self.store.rows("SELECT * FROM household_prompts WHERE home_id = ?", (home_id,))
        return {r["event_id"]: r for r in rows}

    def by_hash(self, token_hash: str) -> dict[str, Any] | None:
        rows = self.store.rows("SELECT * FROM household_prompts WHERE token_hash = ?", (token_hash,))
        return rows[0] if rows else None

    def put(self, row: dict[str, Any]) -> None:
        with self.store._lock:
            self.store._conn.execute(
                f"INSERT OR REPLACE INTO household_prompts VALUES ({','.join('?' * len(COLUMNS))})",
                tuple(row.get(c) for c in COLUMNS),
            )
            self.store._conn.commit()

    def prune(self, before_epoch: float) -> None:
        """Forget prompts that expired long ago (a week past expiry, answered or not)."""
        with self.store._lock:
            self.store._conn.execute("DELETE FROM household_prompts WHERE expires_epoch < ?", (before_epoch,))
            self.store._conn.commit()


def _status(row: dict[str, Any], ev: dict[str, Any] | None, now: float) -> str:
    if ev is None:
        return "gone"
    if row.get("answer"):
        return "answered"
    return "expired" if now >= row["expires_epoch"] else "awaiting"


def describe(store: Store, q: Queries, rows: dict[str, dict[str, Any]], now: float,
             home_id: str | None = None) -> dict[str, Any]:
    """Answer state of household prompts (never the token), with counts and the operator queue of notices the
    household says it does not know. Prompts whose notice is no longer stored are left out."""
    tri = q.triage_rows()
    items = []
    for row in sorted(rows.values(), key=lambda r: (r["issued_at"], r["event_id"]), reverse=True):
        if home_id is not None and row["home_id"] != home_id:
            continue
        ev = store.get(row["event_id"])
        status = _status(row, ev, now)
        if status == "gone":
            continue
        t = tri.get(row["event_id"])
        items.append({
            "event_id": row["event_id"],
            "home_id": row["home_id"],
            "ssid": ev["ssid"],
            "status": status,
            "answer": row.get("answer"),
            "answered_at": row.get("answered_at"),
            "outcome": row.get("outcome"),
            "issued_at": row["issued_at"],
            "expires_at": row["expires_at"],
            "incident_state": t["state"] if t else "open",
            "incident_actor": t["actor"] if t else None,
        })
    by_answer = {a: sum(1 for i in items if i["answer"] == a) for a in ANSWERS}
    queue = [
        {k: i[k] for k in ("event_id", "home_id", "ssid", "answered_at", "incident_state")}
        for i in items
        if i["answer"] == "no_not_ours" and i["incident_state"] not in CLOSED_NOTICE_STATES
    ]
    return {
        "awaiting": sum(1 for i in items if i["status"] == "awaiting"),
        "answered": sum(1 for i in items if i["status"] == "answered"),
        "expired": sum(1 for i in items if i["status"] == "expired"),
        "by_answer": by_answer,
        "alarm_overrides": sum(1 for i in items if i["outcome"] == "alarm_overrides"),
        "household_says_unknown": len(queue),
        "queue": queue,
        "prompts": items,
    }


def household_answers(store: Store, home_id: str | None = None, now: float | None = None) -> dict[str, Any]:
    """Global household answer state (what the MCP tool returns). Session-scoped demo answers are never here."""
    prompts = GlobalPrompts(store)
    out = describe(store, Queries(store), prompts.rows(home_id), time.time() if now is None else now, home_id)
    return {"home_id": home_id, "count": len(out["prompts"]), **out}


def public_base(request: Request) -> str:
    """Origin for the link: TWINSPOTTER_PUBLIC_URL, else the browser's Origin header, else this server's URL."""
    env = os.environ.get("TWINSPOTTER_PUBLIC_URL", "").strip().rstrip("/")
    if env:
        return env
    origin = request.headers.get("origin", "")
    if _ORIGIN_RE.match(origin):
        return origin
    return str(request.base_url).rstrip("/")


def build_router(
    store: Store,
    queries_for: Callable[[Request], Queries],
    triage_sessions: SessionTriage,
    session_scoped: bool,
    clock: Callable[[], float] = time.time,
) -> APIRouter:
    """Household routes. `triage_sessions` is the API's per-session triage store (read-only mode), so a household
    answer lands in the same place an operator's triage would."""
    router = APIRouter()
    prompts = GlobalPrompts(store)
    sessions = SessionTriage(
        ttl_s=config.env_float("TWINSPOTTER_TRIAGE_SESSION_TTL_S", 3600.0, minimum=60.0),
        max_sessions=config.env_int("TWINSPOTTER_TRIAGE_MAX_SESSIONS", 500, minimum=1),
        max_actions=config.env_int("TWINSPOTTER_TRIAGE_MAX_ACTIONS", 200, minimum=1),
    )
    per_minute = config.env_int("TWINSPOTTER_HOUSEHOLD_PER_MINUTE", 30, minimum=1)
    limiter = RateLimiter(per_minute)

    def session_of(request: Request) -> str | None:
        sid = request.headers.get(SESSION_HEADER)
        return sid if valid_session_id(sid) else None

    def scope() -> dict[str, Any]:
        return {"scope": "session" if session_scoped else "global", "session_scoped": session_scoped}

    def rows_for(request: Request) -> dict[str, dict[str, Any]]:
        if not session_scoped:
            return prompts.rows()
        sid = session_of(request)
        return sessions.rows(sid) if sid else {}

    def find(request: Request, token: str) -> dict[str, Any] | None:
        if not TOKEN_RE.match(token):
            return None
        h = hash_token(token)
        if not session_scoped:
            return prompts.by_hash(h)
        return next((r for r in rows_for(request).values() if r["token_hash"] == h), None)

    def limited(request: Request) -> JSONResponse | None:
        peer = request.client.host if request.client else None
        wait = limiter.check(client_key(dict(request.headers), peer), time.monotonic())
        if wait is None:
            return None
        return JSONResponse(
            {"detail": f"at most {per_minute} household actions per minute per client; retry in {wait} s"},
            status_code=429, headers={"Retry-After": str(wait)},
        )

    def error(status: int, key: str, detail: str, lang: str) -> JSONResponse:
        texts = page_texts(lang, "")
        texts.pop("question", None)
        texts["error"] = texts[f"error.{key}"]
        return JSONResponse({"detail": detail, "lang": lang, "texts": texts, **_languages()}, status_code=status)

    def annotated(q: Queries, ev: dict[str, Any]) -> dict[str, Any]:
        return q._annotate([dict(ev)])[0]

    def page(request: Request, row: dict[str, Any], ev: dict[str, Any], lang: str) -> dict[str, Any]:
        q = queries_for(request)
        now = clock()
        texts = page_texts(lang, ev["ssid"])
        texts["expires"] = texts["expires"].format(when=row["expires_at"].replace("T", " ").rstrip("Z")[:16])
        answer = row.get("answer")
        texts["you_answered"] = texts["you_answered"].format(answer=texts[f"answer.{answer}"]) if answer else None
        outcome = row.get("outcome")
        alarm = q._alarm_index().get((ev["home_id"], (ev.get("subject_bssid") or "").lower())) is not None
        return {
            "lang": lang,
            **_languages(),
            "status": _status(row, ev, now),
            "answer": answer,
            "answered_at": row.get("answered_at"),
            "outcome": outcome,
            "result": texts[f"result.{outcome}"] if outcome else None,
            "expires_at": row["expires_at"],
            "alarm": alarm,
            "answers": [{"id": a, "label": texts[f"answer.{a}"]} for a in ANSWERS],
            "texts": texts,
            "demo": True,
            "sent": False,
        }

    @router.post("/v1/incidents/{event_id}/household")
    def ask_household(request: Request, event_id: str):
        """Issue a household prompt for one open notice: an SMS-length message in en, hi and ta and a link
        `/h/<token>` valid for 72 hours. Nothing is sent. A new link replaces the notice's previous one. 404 unknown
        event, 422 not a notice, 409 a closed or escalated notice, 429 over the per-client limit. Session-scoped
        on a read-only deployment."""
        if (resp := limited(request)) is not None:
            return resp
        ev = store.get(event_id)
        if ev is None:
            return JSONResponse({"detail": f"unknown event {event_id}"}, status_code=404)
        if ev["type"] not in INCIDENT_TYPES or incident_kind(ev) != "notice":
            return JSONResponse({"detail": "only a notice (a same-name network to confirm) can be put to the household"},
                                status_code=422)
        inc = annotated(queries_for(request), ev)
        if inc["escalated"]:
            return JSONResponse({"detail": "this BSSID has raised an alarm in this home; it is not a question for the "
                                           "household"}, status_code=409)
        if inc["state"] in CLOSED_NOTICE_STATES:
            return JSONResponse({"detail": f"this notice is already closed ({inc['state']})"}, status_code=409)

        now = clock()
        hours = ttl_hours()
        token = secrets.token_urlsafe(16)
        row = {
            "event_id": event_id,
            "home_id": ev["home_id"],
            "token_hash": hash_token(token),
            "issued_at": _fmt(now),
            "expires_at": _fmt(now + hours * 3600),
            "expires_epoch": now + hours * 3600,
            "answer": None,
            "answered_at": None,
            "outcome": None,
        }
        headers: dict[str, str] = {}
        sid = None
        if session_scoped:
            sid = session_of(request) or new_session_id()
            headers[SESSION_HEADER] = sid
            try:
                sessions.put(sid, row)
            except OverflowError as exc:
                return JSONResponse({"detail": str(exc)}, status_code=429, headers=headers)
        else:
            prompts.prune(now - 7 * 86400)
            prompts.put(row)
        path = f"/h/{token}"
        link = public_base(request) + path
        out = {
            "event_id": event_id,
            "home_id": ev["home_id"],
            "token": token,
            "path": path,
            "link": link,
            "issued_at": row["issued_at"],
            "expires_at": row["expires_at"],
            "expires_in_hours": int(hours) if hours == int(hours) else hours,
            "messages": {lang: compose_sms(lang, ev["ssid"], link) for lang in LANGS},
            "sent": False,
            "sent_note": "Not sent. Nothing here sends SMS or app messages: copy the text into the operator's own "
                         "channel. The link is shown once; issuing a new one replaces it.",
            **scope(),
        }
        if session_scoped:
            out["message"] = ("Kept for this browser session only: this demo is read-only. Open the link in this "
                              "browser to answer it.")
        if sid is not None:
            out["session_id"] = sid
        return JSONResponse(out, headers=headers)

    @router.get("/v1/household")
    def household_state(request: Request, home_id: str | None = None):
        """Answer state of the household prompts this caller can see (never the tokens), newest first, with counts."""
        return {**scope(), "ttl_hours": ttl_hours(),
                **describe(store, queries_for(request), rows_for(request), clock(), home_id)}

    @router.get("/v1/household/summary")
    def household_summary(request: Request):
        """Fleet counts: notices awaiting a household answer, answered (by answer), expired links, alarm overrides
        and the queue of notices the household says it does not know."""
        d = describe(store, queries_for(request), rows_for(request), clock())
        d.pop("prompts")
        return {**scope(), **d}

    @router.get("/v1/household/{token}")
    def household_page(request: Request, token: str, lang: str = Query("en")):
        """What the household page shows: the question about the network name, three answers, safety advice and
        the answer state. No home id, BSSID, event id or operator data. 404 unknown token, 410 expired."""
        if lang not in LANGS:
            return JSONResponse({"detail": f"lang must be one of {', '.join(LANGS)}"}, status_code=422)
        row = find(request, token)
        if row is None:
            return error(404, "unknown", "unknown or replaced link", lang)
        ev = store.get(row["event_id"])
        if ev is None:
            return error(410, "gone", "the notice is no longer stored", lang)
        if clock() >= row["expires_epoch"] and not row.get("answer"):
            return error(410, "expired", "this link has expired", lang)
        return page(request, row, ev, lang)

    @router.post("/v1/household/{token}/answer")
    async def household_answer(request: Request, token: str):
        """Answer the household question. Body `{answer, lang?}`: `yes_known` (allowlist, unless the BSSID raised
        an alarm here), `no_not_ours` (flag for the operator) or `not_sure` (recorded only). An answer other than
        `not_sure` is final (409 after it). 404 unknown token, 410 expired, 422 bad body, 429 over the limit."""
        if (resp := limited(request)) is not None:
            return resp
        try:
            body = json.loads(await request.body() or b"null")
        except (json.JSONDecodeError, UnicodeDecodeError):
            body = None
        if not isinstance(body, dict) or body.get("answer") not in ANSWERS:
            return JSONResponse({"detail": f"body must be {{answer}} with answer one of {', '.join(ANSWERS)}"},
                                status_code=422)
        lang = body.get("lang") or "en"
        if lang not in LANGS:
            return JSONResponse({"detail": f"lang must be one of {', '.join(LANGS)}"}, status_code=422)
        row = find(request, token)
        if row is None:
            return error(404, "unknown", "unknown or replaced link", lang)
        ev = store.get(row["event_id"])
        if ev is None:
            return error(410, "gone", "the notice is no longer stored", lang)
        now = clock()
        if now >= row["expires_epoch"]:
            return error(410, "expired", "this link has expired", lang)
        if row.get("answer") and row["answer"] != "not_sure":
            return JSONResponse({**page(request, row, ev, lang), "detail": "this link has already been answered"},
                                status_code=409)

        answer = body["answer"]
        q = queries_for(request)
        inc = annotated(q, ev)
        bssid = (ev.get("subject_bssid") or "").lower()
        alarm = q._alarm_index().get((ev["home_id"], bssid)) is not None
        sid = session_of(request) if session_scoped else None
        if answer == "yes_known":
            if alarm:
                outcome = "alarm_overrides"
            elif inc["state"] in CLOSED_NOTICE_STATES:
                outcome = "already_closed"
            else:
                outcome = "allowlisted"
                tri = {
                    "event_id": ev["event_id"],
                    "home_id": ev["home_id"],
                    "subject_bssid": bssid or None,
                    "kind": "notice",
                    "state": "known_neighbour",
                    "note": NOTES["yes_known"],
                    "actor": ACTOR,
                    "updated_at": _fmt(now),
                }
                if sid is not None:
                    try:
                        triage_sessions.put(sid, tri)
                    except OverflowError as exc:
                        return JSONResponse({"detail": str(exc)}, status_code=429)
                else:
                    store.put_triage(tri)
        elif answer == "no_not_ours":
            outcome = "flagged"
        else:
            outcome = "recorded"
        row = {**row, "answer": answer, "answered_at": _fmt(now), "outcome": outcome}
        if sid is not None:
            sessions.put(sid, row)
        else:
            prompts.put(row)
        return page(request, row, ev, lang)

    return router


def _languages() -> dict[str, Any]:
    return {"languages": [{"code": c, "name": LANG_NAMES[c]} for c in LANGS]}


def register_mcp_tools(mcp: Any, store: Store) -> None:
    """Adds the read-only household_answers tool to an MCPServer."""

    @mcp.tool(name="household_answers")
    def household_answers_tool(home_id: str | None = None) -> dict[str, Any]:
        """Household confirmation state of notices (same-name networks to confirm), read-only: per notice put to
        the household, `status` (awaiting, answered, expired), `answer` (yes_known: theirs or a neighbour's,
        no_not_ours: the household does not know it, not_sure), `outcome` (allowlisted, alarm_overrides, flagged,
        recorded, already_closed) and the incident's triage state. Also counts and `queue`: open notices the
        household says it does not know, for the operator. Optional `home_id`. Links are never returned."""
        return household_answers(store, home_id=home_id)


__all__ = ["build_router", "register_mcp_tools", "household_answers", "describe", "GlobalPrompts", "ANSWERS"]
