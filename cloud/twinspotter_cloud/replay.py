"""Live replay of a simulated events file, so a hosted demo keeps moving (opt-in: TWINSPOTTER_REPLAY=1).

The file is read as a timeline that repeats every `period` (seven days for the showcase file). On start the
database is reset and seeded with the timeline as history, shifted so that it ends at the current time (the
first `lead` hours are left out of the history). Then the replay keeps ingesting the timeline again from its
start, as wall-clock time passes, looping forever: the lead block (a campaign that unfolds over an hour in the
showcase file) comes first. Every replayed event gets a fresh `event_id` and the timestamp at which it is
replayed; the rest of its body is unchanged.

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
from .contract import format_utc, parse_utc
from .store import IngestResult, Store

log = logging.getLogger("twinspotter.replay")

REPLAY_NS = uuid.UUID("0b6d6f0e-3f0c-4d55-9a57-3c1b8a6f2e41")
HOUR = 3600.0
BATCH = 5000


@dataclass(frozen=True)
class ReplaySettings:
    file: Path
    speed: float = 1.0               # timeline seconds per wall-clock second
    lead_hours: float = 2.0          # start of the timeline dripped first and left out of the seeded history
    period_hours: float = 168.0      # the timeline repeats this often (longer if the file spans more)
    tick_s: float = 5.0              # how often due events are ingested
    retention_hours: float = 192.0   # events older than this are deleted (newest readiness per home kept)
    max_events: int = 60_000         # hard cap on stored events (oldest heartbeats go first)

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
        self.start: float | None = None
        self.cycle = 1
        self.index = 0
        self.last_prune = 0.0
        self.replayed = 0
        self.rejected = 0

    @classmethod
    def from_env(cls, store: Store, clock: Callable[[], float] | None = None) -> "Replay":
        settings = ReplaySettings.from_env()
        return cls(store, load_events(settings.file), settings, clock)

    # ---- event rewriting -----------------------------------------------------------------------------------

    def _rewrite(self, ev: dict[str, Any], cycle: int, ts: float) -> dict[str, Any]:
        return {**ev, "event_id": replay_id(str(ev.get("event_id")), cycle), "ts": _iso(ts)}

    def _ingest(self, events: list[dict[str, Any]]) -> IngestResult:
        total = IngestResult()
        for i in range(0, len(events), BATCH):
            r = self.store.ingest(events[i : i + BATCH])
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
        history = [self._rewrite(ev, 0, now - (self.period - off)) for off, ev in self.timeline if off >= self.lead]
        self.start, self.cycle, self.index = now, 1, 0
        self.last_prune = now
        return self._ingest(history)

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
            due.append(self._rewrite(ev, self.cycle, t))
            self.index += 1
        result = self._ingest(due) if due else IngestResult()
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
