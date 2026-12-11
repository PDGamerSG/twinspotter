"""Per-client limits on the public read endpoints that do real work per request.

Search, the buildings view, the weekly report, the evidence bundle reads and `/metrics` each query the whole store
on every request. Each gets its own one-minute window per client address (`RateLimiter` and `client_key` from
`assistant.py`, as the household, privacy and bundle-verify routes use them: behind Render the client is the last
X-Forwarded-For entry). Over the limit the route answers 429 with `Retry-After` and `{"detail": ...}`.

The defaults are sized from what the dashboard sends, with room for several tabs or people behind one address:

| Setting (env)                           | Default | Routes                                                    |
|-----------------------------------------|---------|-----------------------------------------------------------|
| `TWINSPOTTER_SEARCH_PER_MINUTE`         | 240     | `GET /v1/search`                                          |
| `TWINSPOTTER_BUILDINGS_PER_MINUTE`      | 120     | `GET /v1/buildings`, `GET /v1/buildings/{id}` (shared)    |
| `TWINSPOTTER_WEEKLY_REPORT_PER_MINUTE`  | 30      | `GET /v1/reports/weekly`                                  |
| `TWINSPOTTER_BUNDLE_READ_PER_MINUTE`    | 60      | `GET /v1/incidents/{id}/bundle`, `/manifest`, `/contents` |
| `TWINSPOTTER_METRICS_PER_MINUTE`        | 60      | `GET /metrics`                                            |

Settings are read when the app is built, like the other limits.
"""

from __future__ import annotations

import time
from typing import Awaitable, Callable

from fastapi import HTTPException, Request

from . import config
from .assistant import RateLimiter, client_key

DEFAULTS: dict[str, int] = {
    "SEARCH": 240,
    "BUILDINGS": 120,
    "WEEKLY_REPORT": 30,
    "BUNDLE_READ": 60,
    "METRICS": 60,
}


def env_name(name: str) -> str:
    return f"TWINSPOTTER_{name}_PER_MINUTE"


def per_minute(name: str) -> int:
    """The limit for `name` (a key of DEFAULTS): its env setting, or the default."""
    return config.env_int(env_name(name), DEFAULTS[name], minimum=1)


def per_client_limit(name: str, what: str) -> Callable[[Request], Awaitable[None]]:
    """A FastAPI dependency that counts one request per call against the client's window for `name` and raises
    429 (with Retry-After) over the limit. `what` names the requests in the message, for example "searches".
    One dependency object is one window: share it between routes to give them one limit."""
    limit = per_minute(name)
    limiter = RateLimiter(limit)

    async def check(request: Request) -> None:
        peer = request.client.host if request.client else None
        wait = limiter.check(client_key(dict(request.headers), peer), time.monotonic())
        if wait is not None:
            raise HTTPException(
                429,
                f"at most {limit} {what} per minute per client; retry in {wait} s",
                headers={"Retry-After": str(wait)},
            )

    return check


__all__ = ["DEFAULTS", "env_name", "per_minute", "per_client_limit"]
