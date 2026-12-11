"""Scripted witness-health issues for the replay of simulated data (TWINSPOTTER_REPLAY_HEALTH_ISSUES, on by default).

The showcase file repeats each home's heartbeat every three hours with the same figures all week, so a health view of
the replay would be uniformly green. When the replay loads the file it rewrites the heartbeats of five homes in its
timeline (the file is unchanged), deterministically:

- `witness_offline`, three homes with two nodes: one witness fewer for 12 hours (`witnesses_online` 3 -> 2, frames
  scaled to match), as if a mesh node was unplugged;
- `heartbeat_gap`, one home with one node: no heartbeat for 9 hours, as if the witness software had stopped;
- `cpu_over_budget`, one gateway-only home: `cpu_pct` 3.1 for 48 hours, above the default 2% budget.

Homes are picked from those without any incident, in a fixed order (a hash of the home ID), so the issues never touch
the scenarios of the benchmark and never meet a simulated WAN outage (those are built around incidents). Windows are
placed relative to the end of the timeline, which a fresh replay seeds as the hours just before now: a new demo opens
with two homes missing a witness, one stale home and one over budget. A window that runs past the end continues at
the start of the next loop, like the timeline. Every issue is scripted, not produced by the engine, and is listed as
simulated in `/v1/replay` and `/v1/fleet/health`.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any

HOUR = 3600.0
CPU_OVER_BUDGET = 3.1
NOTE = "scripted for the demo, not produced by the engine"

# (kind, witnesses of the homes it applies to, hours before the end of the timeline it starts, hours it lasts)
SCRIPT: list[tuple[str, int, float, float]] = [
    ("witness_offline", 3, 9.0, 12.0),
    ("witness_offline", 3, 4.0, 12.0),
    ("witness_offline", 3, 84.0, 12.0),
    ("heartbeat_gap", 2, 7.0, 9.0),
    ("cpu_over_budget", 1, 30.0, 48.0),
]
DETAIL = {
    "witness_offline": "one witness offline (witnesses_online one lower)",
    "heartbeat_gap": "no heartbeat",
    "cpu_over_budget": f"cpu_pct {CPU_OVER_BUDGET}",
}


@dataclass(frozen=True)
class HealthIssue:
    """A scripted issue of one home's heartbeats, in timeline offsets: start <= offset < start + duration, modulo
    the period."""

    kind: str
    home_id: str
    building_id: str | None
    start: float
    duration: float
    period: float

    def holds(self, ev: dict[str, Any], offset: float) -> bool:
        return (
            ev.get("type") == "heartbeat"
            and ev.get("home_id") == self.home_id
            and (offset - self.start) % self.period < self.duration
        )

    def status(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "home_id": self.home_id,
            "building_id": self.building_id,
            "starts_after_h": round(self.start / HOUR, 2),
            "hours": round(self.duration / HOUR, 2),
            "detail": DETAIL[self.kind],
            "simulated": True,
            "note": NOTE,
        }


def plan_health_issues(timeline: list[tuple[float, dict[str, Any]]], period: float) -> list[HealthIssue]:
    """The scripted issues for this timeline. A script line without a fitting home is skipped."""
    witnesses: dict[str, set[int]] = {}
    building: dict[str, str | None] = {}
    with_incident: set[str] = set()
    for _, ev in timeline:
        hid = ev.get("home_id")
        if not isinstance(hid, str):
            continue
        if ev.get("type") == "heartbeat":
            witnesses.setdefault(hid, set()).add(ev.get("witnesses_online"))
            building.setdefault(hid, ev.get("building_id"))
        elif ev.get("type") in ("twin_detected", "downgrade_attempt"):
            with_incident.add(hid)
    order = sorted(witnesses, key=lambda h: hashlib.sha256(h.encode()).hexdigest())
    used: set[str] = set()
    out: list[HealthIssue] = []
    for kind, size, before_h, hours in SCRIPT:
        home = next(
            (h for h in order if h not in used and h not in with_incident and witnesses[h] == {size}), None
        )
        if home is None:
            continue
        used.add(home)
        duration = min(hours * HOUR, period / 2)
        out.append(HealthIssue(kind, home, building.get(home), (period - before_h * HOUR) % period, duration, period))
    return out


def apply_health_issues(
    timeline: list[tuple[float, dict[str, Any]]], issues: list[HealthIssue]
) -> list[tuple[float, dict[str, Any]]]:
    """The timeline with the issues applied: heartbeats in a gap are left out, others rewritten (new dicts; the
    events passed in are not modified)."""
    if not issues:
        return timeline
    out = []
    for off, ev in timeline:
        issue = next((i for i in issues if i.holds(ev, off)), None)
        if issue is None:
            out.append((off, ev))
        elif issue.kind == "witness_offline":
            n = int(ev["witnesses_online"])
            m = max(1, n - 1)
            out.append((off, {**ev, "witnesses_online": m, "frames_processed": round(ev["frames_processed"] * m / n)}))
        elif issue.kind == "cpu_over_budget":
            out.append((off, {**ev, "cpu_pct": CPU_OVER_BUDGET}))
        # heartbeat_gap: the heartbeat is not sent
    return out
