"""Prometheus metrics for operators: `GET /metrics` in the text exposition format (version 0.0.4).

Every value is computed from the SQLite store when Prometheus scrapes, so the numbers always match what the API
serves at that moment. The format is written here by hand (about a hundred lines) rather than with
`prometheus_client`: the service has no in-process instrumentation to collect, only database reads, so the client
library would add a dependency to format a few dozen lines.

Labels are low-cardinality and come from fixed lists (event types, severities, statuses, tiers, answers), never
from the data: no home id, building id, BSSID or event id is ever a label value.

What each family counts, and its limits:

- `twinspotter_events` counts the events stored now. It is a gauge, not a counter: retention (privacy.py) and the
  showcase replay delete old events, so the number can go down.
- Homes, witnesses and open incidents follow the API's definitions: `Queries.homes` and `Queries.summary` (open
  means detected in the last 24 h of the fleet clock), and witness health from `health.fleet_health`.
- Triage outcomes and household answers are the global ones in the database. On a read-only deployment visitors'
  actions are kept per browser session in memory and are not counted.
- Webhook delivery counters live in memory: they start at zero when the process starts.
- The delivery-lag histogram covers the events stored now (`received_at - ts`, negative lag counted as 0). Use it
  without `rate()`: retention can make its buckets go down.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable

from fastapi import APIRouter, Depends
from fastapi.responses import Response

from . import __version__, delivery
from .contract import EVENT_TYPES, INCIDENT_TYPES, SEVERITIES
from .health import DEGRADING, REASONS, TIERS, HealthSettings, fleet_health
from .household_text import ANSWERS
from .queries import STATUS_RANK, Queries
from .read_limits import per_client_limit
from .store import Store
from .triage import STATES

CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
PREFIX = "twinspotter_"
# Delivery lag buckets, seconds: on time, a minute, the 5-minute delay threshold, then outages up to a day.
LAG_BUCKETS = (1.0, 10.0, 60.0, 300.0, 900.0, 1800.0, 3600.0, 7200.0, 21600.0, 86400.0)
HOME_STATUSES = tuple(STATUS_RANK)                          # ok, info, notice, warning, critical
HEALTH_STATUSES = ("healthy", "degraded", "stale")
TRIAGE_OUTCOMES = tuple(s for s in STATES if s != "open")  # acknowledged, resolved, known_neighbour
WEBHOOK_RESULTS = ("delivered", "failed", "dropped")
OPEN_KINDS = ("alarm", "warning", "notice")


# ---- text format ---------------------------------------------------------------------------------------------


@dataclass
class Family:
    """One metric family: its HELP and TYPE lines and its samples (name suffix, labels, value)."""

    name: str
    help: str
    type: str = "gauge"
    samples: list[tuple[str, dict[str, str], float]] = field(default_factory=list)

    def add(self, value: float, suffix: str = "", **labels: str) -> "Family":
        self.samples.append((suffix, labels, value))
        return self


def _escape_help(text: str) -> str:
    return text.replace("\\", "\\\\").replace("\n", "\\n")


def _escape_label(text: str) -> str:
    return text.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def format_value(value: float) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if math.isnan(value):
        return "NaN"
    if math.isinf(value):
        return "+Inf" if value > 0 else "-Inf"
    if value == int(value) and abs(value) < 1e15:
        return str(int(value))
    return repr(float(value))


def render(families: list[Family]) -> str:
    """The families in the Prometheus text exposition format 0.0.4, ending with a newline."""
    lines: list[str] = []
    for f in families:
        lines.append(f"# HELP {f.name} {_escape_help(f.help)}")
        lines.append(f"# TYPE {f.name} {f.type}")
        for suffix, labels, value in f.samples:
            label_text = ",".join(f'{k}="{_escape_label(str(v))}"' for k, v in labels.items())
            lines.append(f"{f.name}{suffix}{{{label_text}}} {format_value(value)}" if label_text
                         else f"{f.name}{suffix} {format_value(value)}")
    return "\n".join(lines) + "\n"


# ---- collection ----------------------------------------------------------------------------------------------


def _m(name: str, help: str, type: str = "gauge") -> Family:
    return Family(PREFIX + name, help, type)


def _table_exists(store: Store, name: str) -> bool:
    return bool(store.scalar("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)))


def _lag_histogram(store: Store) -> Family:
    lag = delivery._LAG_SQL  # noqa: SLF001 - the same definition of lag as the delivery endpoint
    cases = ", ".join(f"SUM(CASE WHEN MAX(0, {lag}) <= {b!r} THEN 1 ELSE 0 END) AS b{i}"
                      for i, b in enumerate(LAG_BUCKETS))
    row = store.rows(f"SELECT COUNT(*) AS n, COALESCE(SUM(MAX(0, {lag})), 0) AS total, {cases} FROM events")[0]
    count, total = row["n"], row["total"]
    cumulative = [row[f"b{i}"] for i in range(len(LAG_BUCKETS))]
    f = _m("event_delivery_lag_seconds",
           "Delivery lag of the events stored now: received_at minus the gateway's ts, in seconds (negative as 0). "
           "A snapshot of the store, not a running count: use it without rate().", "histogram")
    for b, n in zip(LAG_BUCKETS, cumulative):
        f.add(n or 0, "_bucket", le=format_value(b))
    f.add(count, "_bucket", le="+Inf")
    f.add(round(float(total), 3), "_sum")
    f.add(count, "_count")
    return f


def collect(
    store: Store,
    *,
    replay: Any | None = None,
    webhooks: Any | None = None,
    health_settings: HealthSettings | None = None,
) -> list[Family]:
    """Every metric family, computed from the store now."""
    out: list[Family] = []
    simulated = replay is not None

    out.append(_m("build_info", "Build of the Fleet service; the value is always 1.").add(1, version=__version__))
    out.append(_m("replay_enabled",
                  "1 when this deployment replays a simulated events file (showcase demo), else 0.").add(int(simulated)))

    # events by type and severity
    counts = {(r["type"], r["severity"]): r["n"] for r in store.rows(
        "SELECT type, severity, COUNT(*) AS n FROM events GROUP BY type, severity")}
    f = _m("events", "Events stored now, by contract type and severity. A gauge: retention deletes old events.")
    # every incident pair and the usual info pairs always, so a series does not vanish at zero; never a value
    # that is not in the contract's lists
    usual = {(t, s) for t in INCIDENT_TYPES for s in SEVERITIES} | {("heartbeat", "info"), ("readiness_report", "info")}
    for t in EVENT_TYPES:
        for s in SEVERITIES:
            if (t, s) in usual or (t, s) in counts:
                f.add(counts.get((t, s), 0), type=t, severity=s)
    out.append(f)

    # homes by status, open incidents, campaigns (the API's own definitions)
    q = Queries(store)
    summary = q.summary()
    homes = q.homes()
    f = _m("homes", "Homes by status as the fleet page shows them (worst open incident in the last 24 h).")
    for status in HOME_STATUSES:
        f.add(sum(1 for h in homes if h["status"] == status), status=status)
    out.append(f)
    out.append(_m("open_incidents",
                  "Open incidents by kind: detected in the last 24 h of the fleet clock and not resolved. Notices "
                  "closed by an allowlist or escalated to an alarm are not counted.")
               .add(summary["open_critical"], kind="alarm")
               .add(summary["open_warning"], kind="warning")
               .add(summary["open_notices"], kind="notice"))
    out.append(_m("campaigns_active",
                  "Attacker fingerprints seen in two or more homes within the window and active in the last 24 h; "
                  "confirmed when at least one of the homes raised an alarm.")
               .add(summary["active_campaigns"], confirmed="true")
               .add(summary["active_unconfirmed_campaigns"], confirmed="false"))

    # witness health and deployment tiers (health.py)
    h = fleet_health(store, health_settings or HealthSettings.from_env(), limit=0)
    f = _m("home_health", "Homes by witness health: stale (no heartbeat for more than two intervals), degraded "
                          "(a witness offline, over the CPU or memory budget, or heartbeats missing) or healthy.")
    for status in HEALTH_STATUSES:
        f.add(h["homes"][status], status=status)
    out.append(f)
    f = _m("homes_degraded_reason", "Degraded homes per reason; a home can have several reasons.")
    for code in sorted(DEGRADING, key=REASONS.index):
        f.add(h["degraded_reasons"][code], reason=code)
    out.append(f)
    out.append(_m("witnesses_online", "Witnesses online in the latest heartbeat of every home that is not stale.")
               .add(h["witnesses"]["online"]))
    out.append(_m("witnesses_installed", "Witnesses installed: the most each home has reported online.")
               .add(h["witnesses"]["installed"]))
    out.append(_m("homes_witness_offline", "Homes whose latest heartbeat reports fewer witnesses than installed.")
               .add(h["witnesses"]["homes_with_witness_offline"]))
    f = _m("homes_by_witness_tier", "Homes per deployment tier by installed witnesses: gateway_only, one_node "
                                    "(gateway + 1 mesh node) or two_nodes (gateway + 2 or more).")
    for t in h["posture"]["tiers"]:
        f.add(t["homes_installed"], witness_tier=t["tier"])
    out.append(f)
    f = _m("tier_reference_alarm_rate", "Simulation, not a fleet measurement: the benchmark's alarm rate for the "
                                        "careful attacker A4 per tier (bench/results/summary.md, seeds 4000-4149).")
    for t in TIERS:
        f.add(t["reference_alarm_rate"], witness_tier=t["tier"])
    out.append(f)
    out.append(_m("heartbeat_delivery_ratio",
                  f"Heartbeats received over expected across the fleet in the last {h['window_hours']:g} h.")
               .add(h["heartbeat_delivery"]["rate"] if h["heartbeat_delivery"]["rate"] is not None else math.nan))

    # delivery lag
    out.append(_lag_histogram(store))
    threshold = delivery.threshold_s()
    lag = delivery._LAG_SQL  # noqa: SLF001
    out.append(_m("delivery_delay_threshold_seconds",
                  "Lag above which an event counts as delayed (TWINSPOTTER_DELAY_THRESHOLD_S).").add(threshold))
    out.append(_m("events_delayed", "Events stored now that reached the service later than the threshold.")
               .add(store.scalar(f"SELECT COUNT(*) FROM events WHERE {lag} > ?", (threshold,)) or 0))

    # triage outcomes (global rows only)
    states = {r["state"]: r["n"] for r in store.rows("SELECT state, COUNT(*) AS n FROM triage GROUP BY state")}
    f = _m("triage_outcomes", "Incidents per operator triage outcome stored for every operator. Session-scoped "
                              "triage on a read-only demo is kept in memory per browser and not counted.")
    for state in TRIAGE_OUTCOMES:
        f.add(states.get(state, 0), outcome=state)
    out.append(f)

    # household answers (global rows only)
    answers: dict[str, int] = {}
    if _table_exists(store, "household_prompts"):
        answers = {r["answer"]: r["n"] for r in store.rows(
            "SELECT answer, COUNT(*) AS n FROM household_prompts WHERE answer IS NOT NULL GROUP BY answer")}
    f = _m("household_answers", "Household answers to a notice link, by answer, stored for every operator. "
                                "Session-scoped demo answers are not counted.")
    for a in ANSWERS:
        f.add(answers.get(a, 0), answer=a)
    out.append(f)

    # webhooks (in-process counters)
    if webhooks is not None:
        stats = webhooks.snapshot(limit=1)["stats"]
        f = _m("webhook_deliveries_total", "Webhook deliveries since the process started, by final result: "
                                           "delivered, failed after every retry, or dropped from a full queue.",
               "counter")
        for result in WEBHOOK_RESULTS:
            f.add(stats[result], result=result)
        out.append(f)
        out.append(_m("webhook_deliveries_pending", "Webhook deliveries waiting for a first attempt or a retry.")
                   .add(stats["pending"]))
        out.append(_m("webhook_destinations", "Webhook destinations configured, the demo sink included.")
                   .add(len(webhooks.destinations)))
    return out


# ---- HTTP ----------------------------------------------------------------------------------------------------


def build_router(
    store: Store, replay: Any | None = None, webhooks: Callable[[], Any | None] = lambda: None
) -> APIRouter:
    """`GET /metrics`. `webhooks` returns the app's WebhookRouter (or None) when scraped. Limited per client
    (TWINSPOTTER_METRICS_PER_MINUTE, default 60, see `read_limits.py`)."""
    router = APIRouter()
    limit = Depends(per_client_limit("METRICS", "scrapes"))

    @router.get("/metrics", include_in_schema=False, dependencies=[limit])
    def metrics() -> Response:
        body = render(collect(store, replay=replay, webhooks=webhooks()))
        return Response(body, media_type=CONTENT_TYPE, headers={"Cache-Control": "no-store"})

    return router
