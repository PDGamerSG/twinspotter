"""Live replay of a simulated events file, so a hosted demo keeps moving (opt-in: TWINSPOTTER_REPLAY=1).

The file is read as a timeline that repeats every `period` (seven days for the showcase file). On start the
database is reset and seeded with the timeline as history, shifted so that it ends at the current time (the
first `lead` hours are left out of the history). Then the replay keeps ingesting the timeline again from its
start, as wall-clock time passes, looping forever: the lead block (a campaign that unfolds over an hour in the
showcase file) comes first. Every replayed event gets a fresh `event_id` and the timestamp at which it is
replayed; the rest of its body is unchanged.

Simulated WAN outages (TWINSPOTTER_REPLAY_WAN_OUTAGES, default 3 per period): for one home at a time the
gateway's link is "down" for 40 minutes around one of its incidents. Its events in that window keep their
original `ts` but are ingested only when the window ends, in one burst, as the edge uplink would send its
spool. The homes and windows are chosen from the file, deterministically (see `plan_outages`), and the
seeded history carries the same late deliveries. The file itself is unchanged.

Scripted witness-health issues (TWINSPOTTER_REPLAY_HEALTH_ISSUES, default on): a few homes' heartbeats are rewritten
in the timeline (a witness offline, a gap, CPU over budget; see `health_sim.py`), so the health view is not all green.

Replayed events go through `Store.ingest`, the same contract validation as `POST /v1/events`; read-only mode
blocks HTTP ingest only. Events older than the retention window are deleted (the newest readiness report of
each home is kept) and the table is capped. Everything replayed is simulation; nothing is radio traffic.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import config
from .contract import INCIDENT_TYPES, format_utc, parse_utc
from .health_sim import apply_health_issues, plan_health_issues
from .store import IngestResult, Store

log = logging.getLogger("twinspotter.replay")

REPLAY_NS = uuid.UUID("0b6d6f0e-3f0c-4d55-9a57-3c1b8a6f2e41")
HOUR = 3600.0
BATCH = 5000
OUTAGE_BEFORE_S = 10 * 60.0      # a simulated outage starts this long before the incident it is built around
OUTAGE_S = 40 * 60.0             # and lasts this long


@dataclass(frozen=True)
class Outage:
    """A simulated WAN outage of one home, in timeline offsets: events of `home_id` with start <= offset < end
    are held back and delivered at `end`."""

    home_id: str
    building_id: str | None
    start: float
    end: float

    def holds(self, ev: dict[str, Any], offset: float) -> bool:
        return ev.get("home_id") == self.home_id and self.start <= offset < self.end


def plan_outages(timeline: list[tuple[float, dict[str, Any]]], lead: float, period: float, count: int) -> list[Outage]:
    """Up to `count` outages, each around the first incident after an evenly spaced point of the timeline
    (the first just after the lead block, so a fresh demo shows one soon), each for a different home."""
    out: list[Outage] = []
    incidents = [(off, ev) for off, ev in timeline if ev.get("type") in INCIDENT_TYPES and off >= lead]
    for i in range(max(0, count)):
        mark = lead + (period - lead) * i / max(1, count)
        for off, ev in incidents:
            start = max(lead, off - OUTAGE_BEFORE_S)
            if off < mark or any(o.home_id == ev["home_id"] or start < o.end for o in out):
                continue
            out.append(Outage(ev["home_id"], ev.get("building_id"), start, min(period, start + OUTAGE_S)))
            break
    return out


@dataclass(frozen=True)
class ReplaySettings:
    file: Path
    speed: float = 1.0               # timeline seconds per wall-clock second
    lead_hours: float = 2.0          # start of the timeline dripped first and left out of the seeded history
    period_hours: float = 168.0      # the timeline repeats this often (longer if the file spans more)
    tick_s: float = 5.0              # how often due events are ingested
    retention_hours: float = 192.0   # events older than this are deleted (newest readiness per home kept)
    max_events: int = 60_000         # hard cap on stored events (oldest heartbeats go first)
    wan_outages: int = 0             # simulated WAN outages per period (late, bursty deliveries; env default 3)
    health_issues: bool = False      # scripted witness-health issues (health_sim.py; env default on)

    @classmethod
    def from_env(cls) -> "ReplaySettings":
        return cls(
            file=Path(config.replay_file()),
            speed=config.env_float("TWINSPOTTER_REPLAY_SPEED", 1.0, minimum=0.01),
            lead_hours=config.env_float("TWINSPOTTER_REPLAY_LEAD_HOURS", 2.0),
            period_hours=config.env_float("TWINSPOTTER_REPLAY_PERIOD_HOURS", 168.0, minimum=1.0),
            tick_s=config.env_float("TWINSPOTTER_REPLAY_INTERVAL_S", 5.0, minimum=0.1),
            retention_hours=config.env_float("TWINSPOTTER_REPLAY_RETENTION_HOURS", 192.0, minimum=1.0),
            max_events=config.env_int("TWINSPOTTER_REPLAY_MAX_EVENTS", 60_000, minimum=1000),
            wan_outages=config.env_int("TWINSPOTTER_REPLAY_WAN_OUTAGES", 3, minimum=0),
            health_issues=config.env_flag("TWINSPOTTER_REPLAY_HEALTH_ISSUES", True),
        )


def load_events(path: str | Path) -> list[dict[str, Any]]:
    """Events of a JSON Lines file. Lines that are not JSON objects are skipped here; contract checks happen
    at ingest, like every other event."""
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                try:
                    ev = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(ev, dict) and isinstance(ev.get("ts"), str):
                    out.append(ev)
    return out


def _iso(epoch: float) -> str:
    return format_utc(datetime.fromtimestamp(math.floor(epoch), tz=timezone.utc))


def replay_id(event_id: str, cycle: int) -> str:
    """Fresh, deterministic event_id for the `cycle`-th replay of an event (cycle 0 is the seeded history)."""
    return str(uuid.uuid5(REPLAY_NS, f"{event_id}|{cycle}"))


class Replay:
    def __init__(self, store: Store, events: list[dict[str, Any]], settings: ReplaySettings,
                 clock: Callable[[], float] | None = None):
        self.store = store
        self.settings = settings
        self.clock = clock or time.time
        timeline = []
        for ev in events:
            try:
                timeline.append((parse_utc(ev["ts"]).timestamp(), ev))
            except (ValueError, TypeError, KeyError):
                continue
        if not timeline:
            raise ValueError("replay file has no events")
        timeline.sort(key=lambda x: (x[0], str(x[1].get("event_id"))))
        self.origin = math.floor(timeline[0][0] / HOUR) * HOUR
        span = timeline[-1][0] - self.origin
        self.period = max(settings.period_hours * HOUR, math.ceil((span + 1) / HOUR) * HOUR)
        self.lead = min(settings.lead_hours * HOUR, self.period)
        self.timeline = [(t - self.origin, ev) for t, ev in timeline]
        self.health_issues = plan_health_issues(self.timeline, self.period) if settings.health_issues else []
        self.timeline = apply_health_issues(self.timeline, self.health_issues)
        self.start: float | None = None
        self.cycle = 1
        self.index = 0
        self.last_prune = 0.0
        self.replayed = 0
        self.rejected = 0
        self.outages = plan_outages(self.timeline, self.lead, self.period, settings.wan_outages)
        self.held: list[tuple[float, dict[str, Any]]] = []   # (release time, event) for events behind an outage
        self.delivered_late = 0

    @classmethod
    def from_env(cls, store: Store, clock: Callable[[], float] | None = None) -> "Replay":
        settings = ReplaySettings.from_env()
        return cls(store, load_events(settings.file), settings, clock)

    # ---- event rewriting -----------------------------------------------------------------------------------

    def _rewrite(self, ev: dict[str, Any], cycle: int, ts: float) -> dict[str, Any]:
        return {**ev, "event_id": replay_id(str(ev.get("event_id")), cycle), "ts": _iso(ts)}

    def _outage(self, ev: dict[str, Any], offset: float) -> Outage | None:
        return next((o for o in self.outages if o.holds(ev, offset)), None)

    def _ingest(self, events: list[dict[str, Any]], received_at: Callable[[dict[str, Any]], str] | None = None,
                notify: bool = True) -> IngestResult:
        total = IngestResult()
        for i in range(0, len(events), BATCH):
            r = self.store.ingest(events[i : i + BATCH], received_at=received_at, notify=notify)
            total.accepted += r.accepted
            total.duplicates += r.duplicates
            total.conflicts += r.conflicts
            total.rejected += r.rejected
        self.replayed += total.accepted
        self.rejected += len(total.rejected)
        if total.rejected:
            log.warning("replay: %d events rejected by the contract check", len(total.rejected))
        return total

    # ---- seeding and stepping ------------------------------------------------------------------------------

    def seed(self, now: float | None = None) -> IngestResult:
        """Reset the database and load the timeline (after the lead block) as history ending at `now`."""
        now = self.clock() if now is None else now
        self.store.reset()
        history, late = [], {}
        for off, ev in self.timeline:
            if off < self.lead:
                continue
            rewritten = self._rewrite(ev, 0, now - (self.period - off))
            history.append(rewritten)
            o = self._outage(ev, off)
            if o is not None:  # delivered when the simulated outage ended
                late[rewritten["event_id"]] = _iso(now - (self.period - o.end))
        self.start, self.cycle, self.index = now, 1, 0
        self.last_prune = now
        self.held = []
        # history counts as delivered on time, except behind a simulated outage; it is not sent to webhooks
        return self._ingest(history, received_at=lambda e: late.get(e["event_id"], e["ts"]), notify=False)

    def _due_time(self, cycle: int, offset: float) -> float:
        assert self.start is not None
        return self.start + ((cycle - 1) * self.period + offset) / self.settings.speed

    def step(self, now: float | None = None) -> IngestResult:
        """Ingest every event that has come due since the last step, then prune if a minute has passed."""
        now = self.clock() if now is None else now
        if self.start is None:
            return self.seed(now)
        # after a long pause replay at most one period, not every missed cycle
        virtual = (now - self.start) * self.settings.speed
        cursor = (self.cycle - 1) * self.period + (self.timeline[self.index][0] if self.index < len(self.timeline) else self.period)
        if virtual - cursor > self.period:
            target = virtual - self.period
            self.cycle = int(target // self.period) + 1
            off = target - (self.cycle - 1) * self.period
            self.index = next((i for i, (o, _) in enumerate(self.timeline) if o >= off), len(self.timeline))
        due = []
        while True:
            if self.index >= len(self.timeline):
                self.cycle += 1
                self.index = 0
            off, ev = self.timeline[self.index]
            t = self._due_time(self.cycle, off)
            if t > now:
                break
            o = self._outage(ev, off)
            if o is None:
                due.append(self._rewrite(ev, self.cycle, t))
            else:  # the gateway's link is down: it keeps the event and sends it when the outage ends
                self.held.append((self._due_time(self.cycle, o.end), self._rewrite(ev, self.cycle, t)))
            self.index += 1
        released = [ev for when, ev in self.held if when <= now]
        if released:
            self.held = [(when, ev) for when, ev in self.held if when > now]
            self.delivered_late += len(released)
            due = sorted(due + released, key=lambda e: e["ts"])
        stamp = _iso(now)
        result = self._ingest(due, received_at=lambda e: stamp) if due else IngestResult()
        if now - self.last_prune >= 60.0:
            self.prune(now)
        return result

    def prune(self, now: float | None = None) -> int:
        now = self.clock() if now is None else now
        self.last_prune = now
        return self.store.prune(now - self.settings.retention_hours * HOUR, self.settings.max_events)

    def status(self) -> dict[str, Any]:
        return {
            "source": "simulation",
            "file": self.settings.file.name,
            "speed": self.settings.speed,
            "period_hours": self.period / HOUR,
            "cycle": self.cycle,
            "started": _iso(self.start) if self.start is not None else None,
            "replayed": self.replayed,
            "rejected": self.rejected,
            "wan_outages": [
                {
                    "home_id": o.home_id,
                    "building_id": o.building_id,
                    "starts_after_h": round(o.start / HOUR, 2),
                    "minutes": round((o.end - o.start) / 60),
                    "simulated": True,
                }
                for o in self.outages
            ],
            "health_issues": [i.status() for i in self.health_issues],
            "held_events": len(self.held),
            "delivered_late": self.delivered_late,
        }

    async def run_forever(self) -> None:
        """Step every `tick_s` seconds until cancelled. Errors are logged and the loop goes on."""
        while True:
            try:
                await asyncio.to_thread(self.step)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - a demo feeder must not die on one bad step
                log.exception("replay step failed")
            await asyncio.sleep(self.settings.tick_s)
