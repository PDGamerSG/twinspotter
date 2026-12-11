"""Alert routing: signed webhooks for new incidents, with filters, retries and a bounded delivery log.

Destinations come only from server configuration (env TWINSPOTTER_WEBHOOKS, a JSON array). There is no
endpoint to add one: on a public demo that would let any visitor make the server send requests to an address
of their choice (server-side request forgery). Instead a built-in demo sink (on by default, env
TWINSPOTTER_WEBHOOK_DEMO_SINK=0 switches it off) receives the same signed requests in process, checks the
signature the way a receiver would, and shows what arrived.

Signature scheme: Standard Webhooks, symmetric v1
(https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md).
    webhook-id:        unique message id (the same on every retry, so a receiver can drop duplicates)
    webhook-timestamp: integer seconds since the epoch at the attempt
    webhook-signature: "v1," + base64(HMAC-SHA256(key, f"{webhook-id}.{webhook-timestamp}.{body}"))
    The secret is "whsec_" + base64(key), key 24 to 64 random bytes. A receiver recomputes the HMAC over the
    raw body, compares in constant time and rejects timestamps more than 5 minutes from its clock.

SSRF protections for configured URLs: https only, no user name or password in the URL, no `localhost`,
`.local`, `.internal` or `.localhost` names; every address the name resolves to (at each attempt) must be
public: loopback, private (RFC 1918, unique local), link-local (169.254.0.0/16, which holds the cloud metadata
address 169.254.169.254, and fe80::/10), carrier-grade NAT (100.64.0.0/10), multicast, reserved and
unspecified addresses are refused, IPv4-mapped IPv6 included. Redirects are not followed. A name could still
resolve differently between the check and the connection (DNS rebinding); a production deployment should also
send webhooks through an egress proxy that filters internal addresses, as the Standard Webhooks spec advises.

Retries: an attempt that fails (network error, timeout, HTTP status other than 2xx) is retried with
exponential backoff, plus up to 10 % jitter: 5 s, 5 min, 30 min, 2 h (the first steps of the schedule the
spec gives as an example); the demo sink uses 2 s, 4 s, 8 s. Pending deliveries live in memory (at most
1000; a restart drops them) and the log keeps the last 200 deliveries.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import logging
import os
import random
import secrets
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

from . import delivery, export
from .contract import INCIDENT_TYPES, SEVERITY_RANK, format_utc

log = logging.getLogger("twinspotter.webhooks")

SIGNATURE_VERSION = "v1"
TOLERANCE_S = 300
REAL_BACKOFF_S = (5.0, 300.0, 1800.0, 7200.0)
DEMO_BACKOFF_S = (2.0, 4.0, 8.0)
LOG_SIZE = 200
MAX_PENDING = 1000
TIMEOUT_S = 5.0
DEMO_SINK = "demo-sink"
DEMO_URL = "internal:demo-sink"
KINDS = ("alarm", "warning", "notice", "info")
CGNAT = ipaddress.ip_network("100.64.0.0/10")
BLOCKED_SUFFIXES = (".local", ".internal", ".localhost", ".localdomain", ".home.arpa")


class ConfigError(ValueError):
    pass


# ---- signing --------------------------------------------------------------------------------------------


def new_secret(n: int = 32) -> str:
    return "whsec_" + base64.b64encode(secrets.token_bytes(n)).decode()


def secret_key(secret: str) -> bytes:
    """The HMAC key of a `whsec_` secret (24 to 64 bytes)."""
    if not secret.startswith("whsec_"):
        raise ConfigError("secret must start with whsec_ followed by base64")
    try:
        key = base64.b64decode(secret[len("whsec_"):], validate=True)
    except (ValueError, TypeError):
        raise ConfigError("secret is not valid base64 after whsec_") from None
    if not 24 <= len(key) <= 64:
        raise ConfigError("secret key must be 24 to 64 bytes")
    return key


def sign(key: bytes, msg_id: str, timestamp: int, body: bytes) -> str:
    mac = hmac.new(key, f"{msg_id}.{timestamp}.".encode() + body, hashlib.sha256).digest()
    return f"{SIGNATURE_VERSION},{base64.b64encode(mac).decode()}"


def verify(key: bytes, headers: dict[str, str], body: bytes, now: float | None = None,
           tolerance_s: int = TOLERANCE_S) -> tuple[bool, str]:
    """Check a Standard Webhooks v1 signature as a receiver would. Returns (ok, reason)."""
    h = {k.lower(): v for k, v in headers.items()}
    msg_id, ts, sigs = h.get("webhook-id"), h.get("webhook-timestamp"), h.get("webhook-signature")
    if not msg_id or not ts or not sigs:
        return False, "missing webhook-id, webhook-timestamp or webhook-signature"
    try:
        t = int(ts)
    except ValueError:
        return False, "timestamp is not an integer"
    now = time.time() if now is None else now
    if abs(now - t) > tolerance_s:
        return False, f"timestamp outside the {tolerance_s} s tolerance"
    expected = sign(key, msg_id, t, body)
    for candidate in sigs.split(" "):
        if hmac.compare_digest(candidate.encode(), expected.encode()):
            return True, "signature valid"
    return False, "no signature matches"


# ---- destinations ---------------------------------------------------------------------------------------


def _blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved
        or ip.is_unspecified or (isinstance(ip, ipaddress.IPv4Address) and ip in CGNAT)
        or not ip.is_global
    )


def check_url(url: str) -> urllib.parse.SplitResult:
    """Reject URLs a configured destination may not use (see the module docstring). Does not resolve names."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https":
        raise ConfigError("webhook URL must use https")
    if parts.username or parts.password:
        raise ConfigError("webhook URL must not carry a user name or password")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host:
        raise ConfigError("webhook URL has no host")
    if host == "localhost" or host.endswith(BLOCKED_SUFFIXES) or "." not in host and ":" not in host:
        raise ConfigError(f"webhook host {host!r} is internal")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None and _blocked_ip(ip):
        raise ConfigError(f"webhook host {host} is not a public address")
    return parts


def resolve_public(host: str, port: int, resolver: Callable[..., Any] = socket.getaddrinfo) -> list[str]:
    """Every address `host` resolves to, or ConfigError if any of them is not public."""
    infos = resolver(host, port, proto=socket.IPPROTO_TCP)
    addrs = sorted({info[4][0] for info in infos})
    if not addrs:
        raise ConfigError(f"{host} does not resolve")
    for a in addrs:
        if _blocked_ip(ipaddress.ip_address(a.split("%")[0])):
            raise ConfigError(f"{host} resolves to {a}, which is not a public address")
    return addrs


@dataclass(frozen=True)
class Destination:
    name: str
    url: str
    key: bytes = field(repr=False)
    kinds: frozenset[str] | None = None
    min_severity: str | None = None
    buildings: frozenset[str] | None = None
    payload: str = "twinspotter"   # or "ocsf"
    demo: bool = False

    def matches(self, inc: dict[str, Any]) -> bool:
        if self.kinds is not None and inc.get("kind") not in self.kinds:
            return False
        if self.min_severity and SEVERITY_RANK[inc["severity"]] < SEVERITY_RANK[self.min_severity]:
            return False
        if self.buildings is not None and inc.get("building_id") not in self.buildings:
            return False
        return True

    def redacted(self) -> dict[str, Any]:
        if self.demo:
            target = DEMO_URL
        else:
            p = urllib.parse.urlsplit(self.url)
            target = f"{p.scheme}://{p.hostname}{':' + str(p.port) if p.port else ''}/…"
        return {
            "name": self.name,
            "target": target,
            "demo": self.demo,
            "secret": "whsec_…(redacted)",
            "filters": {
                "kinds": sorted(self.kinds) if self.kinds is not None else None,
                "min_severity": self.min_severity,
                "buildings": sorted(self.buildings) if self.buildings is not None else None,
            },
            "payload": self.payload,
            "backoff_s": list(DEMO_BACKOFF_S if self.demo else REAL_BACKOFF_S),
        }


def parse_destination(raw: Any, env: dict[str, str] | None = None) -> Destination:
    """One destination from configuration: {name, url, secret | secret_env, kinds?, min_severity?,
    buildings?, payload?}."""
    env = os.environ if env is None else env
    if not isinstance(raw, dict):
        raise ConfigError("each destination must be a JSON object")
    name = str(raw.get("name") or "").strip()
    if not name or len(name) > 64:
        raise ConfigError("destination needs a name of at most 64 characters")
    url = str(raw.get("url") or "")
    check_url(url)
    secret = raw.get("secret") or (env.get(str(raw["secret_env"]), "") if raw.get("secret_env") else "")
    if not secret:
        raise ConfigError(f"{name}: secret or secret_env is required")
    kinds = raw.get("kinds")
    if kinds is not None:
        if not isinstance(kinds, list) or any(k not in KINDS for k in kinds):
            raise ConfigError(f"{name}: kinds must be a list of {', '.join(KINDS)}")
        kinds = frozenset(kinds)
    min_sev = raw.get("min_severity")
    if min_sev is not None and min_sev not in SEVERITY_RANK:
        raise ConfigError(f"{name}: min_severity must be info, warning or critical")
    buildings = raw.get("buildings")
    if buildings is not None:
        if not isinstance(buildings, list) or not all(isinstance(b, str) for b in buildings):
            raise ConfigError(f"{name}: buildings must be a list of building ids")
        buildings = frozenset(buildings)
    payload = raw.get("payload", "twinspotter")
    if payload not in ("twinspotter", "ocsf"):
        raise ConfigError(f"{name}: payload must be twinspotter or ocsf")
    return Destination(name, url, secret_key(str(secret)), kinds, min_sev, buildings, payload)


def destinations_from_env(env: dict[str, str] | None = None) -> tuple[list[Destination], list[str]]:
    """Configured destinations and one error message per destination that was refused."""
    env = os.environ if env is None else env
    text = env.get("TWINSPOTTER_WEBHOOKS", "").strip()
    if not text:
        return [], []
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        return [], [f"TWINSPOTTER_WEBHOOKS is not JSON: {exc.msg}"]
    if not isinstance(raw, list):
        return [], ["TWINSPOTTER_WEBHOOKS must be a JSON array"]
    out, errors = [], []
    for i, item in enumerate(raw):
        try:
            out.append(parse_destination(item, env))
        except ConfigError as exc:
            errors.append(f"destination {i}: {exc}")
    return out, errors


# ---- transport ------------------------------------------------------------------------------------------


class Transport(Protocol):
    def __call__(self, dest: Destination, body: bytes, headers: dict[str, str], attempt: int) -> tuple[int | None, str | None]:
        """Send one request. Returns (HTTP status or None, error text or None)."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:  # noqa: D102
        return None


class HttpTransport:
    """POST over https with no redirects, after checking that the host resolves only to public addresses."""

    def __init__(self, timeout_s: float = TIMEOUT_S, resolver: Callable[..., Any] = socket.getaddrinfo):
        self.timeout_s = timeout_s
        self.resolver = resolver
        self.opener = urllib.request.build_opener(_NoRedirect)

    def __call__(self, dest: Destination, body: bytes, headers: dict[str, str], attempt: int) -> tuple[int | None, str | None]:
        try:
            parts = check_url(dest.url)
            resolve_public(parts.hostname or "", parts.port or 443, self.resolver)
        except (ConfigError, OSError) as exc:
            return None, f"refused: {exc}"
        req = urllib.request.Request(dest.url, data=body, method="POST",
                                     headers={**headers, "Content-Type": "application/json",
                                              "User-Agent": "TwinSpotter-Fleet-Webhooks"})
        try:
            with self.opener.open(req, timeout=self.timeout_s) as resp:
                return resp.status, None
        except urllib.error.HTTPError as exc:
            return exc.code, f"HTTP {exc.code}"
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            return None, str(getattr(exc, "reason", exc))[:200]


class DemoSink:
    """In-process receiver for the demo: verifies each signed request like a real receiver and keeps the last
    50 it accepted. To show retries, it answers 503 to the first attempt of about one delivery in five
    (chosen from the message id, so it is deterministic); that failure is simulated and labelled as such."""

    def __init__(self, key: bytes, clock: Callable[[], float] = time.time, fail_one_in: int = 5, size: int = 50):
        self.key = key
        self.clock = clock
        self.fail_one_in = fail_one_in
        self.received: deque[dict[str, Any]] = deque(maxlen=size)
        self._lock = threading.Lock()

    def simulated_failure(self, msg_id: str, attempt: int) -> bool:
        if attempt > 1 or self.fail_one_in <= 0:
            return False
        return int(hashlib.sha256(msg_id.encode()).hexdigest(), 16) % self.fail_one_in == 0

    def __call__(self, dest: Destination, body: bytes, headers: dict[str, str], attempt: int) -> tuple[int | None, str | None]:
        ok, reason = verify(self.key, headers, body, self.clock())
        if not ok:
            return 401, reason
        if self.simulated_failure(headers["webhook-id"], attempt):
            return 503, "simulated: demo receiver unavailable on the first attempt"
        payload = json.loads(body)
        with self._lock:
            self.received.appendleft({
                "webhook_id": headers["webhook-id"],
                "received_at": format_utc(datetime.fromtimestamp(int(self.clock()), tz=timezone.utc)),
                "attempt": attempt,
                "signature": headers["webhook-signature"],
                "timestamp": int(headers["webhook-timestamp"]),
                "verified": True,
                "verification": reason,
                "body_bytes": len(body),
                "payload": payload,
            })
        return 204, None

    def snapshot(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self.received)


# ---- router ---------------------------------------------------------------------------------------------


@dataclass
class Delivery:
    webhook_id: str
    destination: Destination
    body: bytes
    event_id: str
    summary: dict[str, Any]
    created_at: float
    due: float
    attempts: list[dict[str, Any]] = field(default_factory=list)
    status: str = "pending"   # pending, retrying, delivered, failed

    def public(self) -> dict[str, Any]:
        return {
            "webhook_id": self.webhook_id,
            "destination": self.destination.name,
            "demo": self.destination.demo,
            "event_id": self.event_id,
            **self.summary,
            "created_at": _iso(self.created_at),
            "status": self.status,
            "next_attempt_at": _iso(self.due) if self.status in ("pending", "retrying") else None,
            "attempts": self.attempts,
        }


def _iso(epoch: float) -> str:
    return format_utc(datetime.fromtimestamp(int(epoch), tz=timezone.utc))


def incident_payload(inc: dict[str, Any], webhook_id: str, created: float, simulated: bool) -> dict[str, Any]:
    keys = ("event_id", "home_id", "building_id", "ts", "received_at", "delivery_lag_s", "delayed", "type",
            "kind", "severity", "ssid", "subject_bssid", "bssid_cloned", "score", "attacker_fp",
            "advertised_security", "witnesses_heard", "witnesses_total")
    return {
        "type": "incident.created",
        "id": webhook_id,
        "timestamp": _iso(created),
        "source": "simulation" if simulated else "fleet",
        "data": {k: inc.get(k) for k in keys} | {"title": export.title(inc)},
    }


class WebhookRouter:
    """Fans new incidents out to the destinations whose filters match, signs and sends them, retries."""

    def __init__(
        self,
        destinations: list[Destination],
        *,
        transport: Transport | None = None,
        demo_sink: DemoSink | None = None,
        clock: Callable[[], float] = time.time,
        simulated: bool = False,
        autostart: bool = True,
        config_errors: list[str] | None = None,
        rng: random.Random | None = None,
    ):
        self.destinations = destinations
        self.transport = transport or HttpTransport()
        self.demo_sink = demo_sink
        self.clock = clock
        self.simulated = simulated
        self.autostart = autostart
        self.config_errors = config_errors or []
        self.rng = rng or random.Random()
        self.pending: list[Delivery] = []
        self.log: deque[Delivery] = deque(maxlen=LOG_SIZE)
        self.dropped = 0
        self.sent = 0
        self.failed = 0
        self._cond = threading.Condition()
        self._worker: threading.Thread | None = None

    @classmethod
    def from_env(cls, simulated: bool = False, demo: bool | None = None, **kw: Any) -> "WebhookRouter":
        from . import config

        dests, errors = destinations_from_env()
        demo = config.env_flag("TWINSPOTTER_WEBHOOK_DEMO_SINK", True) if demo is None else demo
        sink = None
        if demo:
            secret = new_secret()
            key = secret_key(secret)
            sink = DemoSink(key)
            dests = [Destination(DEMO_SINK, DEMO_URL, key, frozenset({"alarm", "warning", "notice"}),
                                 demo=True), *dests]
        return cls(dests, demo_sink=sink, simulated=simulated, config_errors=errors, **kw)

    # -- intake

    def submit(self, events: list[dict[str, Any]]) -> int:
        """Queue a delivery per matching destination for each new twin or downgrade event. Returns the count."""
        from .queries import incident_kind  # late import: queries imports delivery, not this module

        now = self.clock()
        queued = 0
        with self._cond:
            for ev in events:
                if ev.get("type") not in INCIDENT_TYPES:
                    continue
                inc = {**ev, "kind": incident_kind(ev), "state": "open", "triage": None}
                delivery.annotate(inc)
                for dest in self.destinations:
                    if not dest.matches(inc):
                        continue
                    wid = "msg_" + uuid.uuid4().hex
                    if dest.payload == "ocsf":
                        body_obj: dict[str, Any] = export.ocsf_finding(inc)
                    else:
                        body_obj = incident_payload(inc, wid, now, self.simulated)
                    body = json.dumps(body_obj, ensure_ascii=False, separators=(",", ":")).encode()
                    summary = {
                        "home_id": inc["home_id"], "building_id": inc.get("building_id"), "kind": inc["kind"],
                        "severity": inc["severity"], "type": inc["type"], "ts": inc["ts"],
                        "delivery_lag_s": inc.get("delivery_lag_s"), "delayed": inc.get("delayed", False),
                        "title": export.title(inc),
                    }
                    d = Delivery(wid, dest, body, inc["event_id"], summary, now, now)
                    if len(self.pending) >= MAX_PENDING:
                        self.pending.pop(0)
                        self.dropped += 1
                    self.pending.append(d)
                    self.log.appendleft(d)
                    queued += 1
            if queued:
                self._cond.notify()
        if queued and self.autostart:
            self._ensure_worker()
        return queued

    # -- sending

    def _send(self, d: Delivery, now: float) -> None:
        attempt = len(d.attempts) + 1
        ts = int(now)
        headers = {
            "webhook-id": d.webhook_id,
            "webhook-timestamp": str(ts),
            "webhook-signature": sign(d.destination.key, d.webhook_id, ts, d.body),
        }
        transport = self.demo_sink if d.destination.demo and self.demo_sink is not None else self.transport
        started = time.monotonic()
        try:
            status, error = transport(d.destination, d.body, headers, attempt)
        except Exception as exc:  # noqa: BLE001 - one bad destination must not stop the others
            status, error = None, f"{type(exc).__name__}: {exc}"[:200]
        ok = status is not None and 200 <= status < 300
        d.attempts.append({
            "attempt": attempt,
            "at": _iso(now),
            "status": status,
            "ok": ok,
            "error": error,
            "ms": int((time.monotonic() - started) * 1000),
            "signature": headers["webhook-signature"][:14] + "…",
        })
        backoff = DEMO_BACKOFF_S if d.destination.demo else REAL_BACKOFF_S
        if ok:
            d.status = "delivered"
            self.sent += 1
        elif attempt > len(backoff):
            d.status = "failed"
            self.failed += 1
        else:
            d.status = "retrying"
            delay = backoff[attempt - 1]
            d.due = now + delay + (0.0 if d.destination.demo else self.rng.uniform(0, 0.1 * delay))

    def process_due(self, now: float | None = None) -> int:
        """Attempt every delivery that is due. Returns the number of attempts made."""
        now = self.clock() if now is None else now
        with self._cond:
            due = [d for d in self.pending if d.due <= now]
            self.pending = [d for d in self.pending if d.due > now]
        for d in due:
            self._send(d, now)
        with self._cond:
            self.pending.extend(d for d in due if d.status == "retrying")
        return len(due)

    def _ensure_worker(self) -> None:
        with self._cond:
            if self._worker is not None and self._worker.is_alive():
                return
            self._worker = threading.Thread(target=self._run, name="twinspotter-webhooks", daemon=True)
            self._worker.start()

    def _run(self) -> None:
        """Send until nothing is pending, then exit (the next submit starts a new worker)."""
        while True:
            try:
                self.process_due()
            except Exception:  # noqa: BLE001
                log.exception("webhook worker step failed")
            with self._cond:
                if not self.pending:
                    self._worker = None
                    return
                wait = max(0.05, min(d.due for d in self.pending) - self.clock())
                self._cond.wait(timeout=min(wait, 5.0))

    # -- reporting

    def snapshot(self, limit: int = 50) -> dict[str, Any]:
        with self._cond:
            recent = [d.public() for d in list(self.log)[:limit]]
            pending = len(self.pending)
        return {
            "signature": {
                "scheme": "Standard Webhooks v1 (HMAC-SHA256)",
                "spec": "https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md",
                "headers": ["webhook-id", "webhook-timestamp", "webhook-signature"],
                "signed_content": "{webhook-id}.{webhook-timestamp}.{raw body}",
                "tolerance_s": TOLERANCE_S,
            },
            "configured_by": "server configuration only (TWINSPOTTER_WEBHOOKS); there is no endpoint to add a destination",
            "destinations": [d.redacted() for d in self.destinations],
            "config_errors": self.config_errors,
            "stats": {"pending": pending, "delivered": self.sent, "failed": self.failed, "dropped": self.dropped,
                      "log_size": LOG_SIZE},
            "deliveries": recent,
            "demo_sink": None if self.demo_sink is None else {
                "enabled": True,
                "note": "In-process receiver for the demo. It checks each signature like a real receiver; "
                        "the first attempt of about one delivery in five is answered 503 on purpose (simulated) "
                        "to show the retry.",
                "received": self.demo_sink.snapshot()[:limit],
            },
        }
