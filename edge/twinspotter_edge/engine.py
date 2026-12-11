"""Engine: runs the witnesses of one home on time-merged frame streams.

The witnesses' frames are merged by receive time. Every tick each witness emits
evidence, the cross-witness signal-vector check runs, and consensus decides.
A readiness report is emitted at the end of the capture, heartbeats every
`heartbeat_s` of capture time and at the end. `on_event`, if given, receives
each event as it is emitted (the uplink spools it there); the returned list is
the same either way.
"""
from __future__ import annotations

import heapq
import math
import resource
import sys
import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

from . import events as E
from .capture import Frame
from .consensus import Consensus
from .params import Params
from .witness import HomeState, Witness

DEFAULT_LEARNING_S = 600.0


def peak_rss_mb() -> float:
    r = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return r / (1024 * 1024) if sys.platform == "darwin" else r / 1024


@dataclass
class EngineResult:
    events: list
    frames: int
    capture_s: float
    cpu_s: float
    wall_s: float
    evidence_log: list = field(default_factory=list)   # [(tick time, [Evidence, ...])]
    learning_until: Optional[float] = None
    shifts: list = field(default_factory=list)


def run_home(home: dict, sources: dict[str, Iterable[Frame]], P: Optional[Params] = None,
             record_evidence: bool = False, on_event: Optional[Callable[[dict], None]] = None) -> EngineResult:
    P = P or Params()
    cpu0, wall0 = time.process_time(), time.perf_counter()
    state = HomeState(home, P)
    witnesses = {wid: Witness(wid, state, P) for wid in sources}
    cons = Consensus(state, witnesses, P)
    learning_s = float(home.get("learning_s", DEFAULT_LEARNING_S))
    out: list[dict] = []
    log: list = []
    frames = 0
    first = last = None
    next_tick = next_hb = 0.0
    cpu_hb, t_hb = cpu0, None

    def emit(ev: dict) -> None:
        out.append(ev)
        if on_event is not None:
            on_event(ev)

    def heartbeat(now: float) -> None:
        nonlocal cpu_hb, t_hb
        cpu = time.process_time()
        span = max(1e-9, now - (t_hb if t_hb is not None else first))
        online = sum(1 for w in witnesses.values() if w.last_frame_t is not None and w.last_frame_t >= now - 60)
        emit(E.heartbeat_event(home, now, online, frames, 100.0 * (cpu - cpu_hb) / span, peak_rss_mb()))
        cpu_hb, t_hb = cpu, now

    def tick(now: float) -> None:
        evs = []
        for w in witnesses.values():
            evs.extend(w.tick(now))
        if not state.learning(now):
            evs.extend(cons.vector_evidence(now))
        if evs:
            cons.add(evs)
            if record_evidence:
                log.append((now, evs))
            for ev in cons.decide(now):
                emit(ev)

    def frames_iter(wid, src):
        for f in src:
            f.witness_id = wid
            yield f

    merged = heapq.merge(*(frames_iter(w, s) for w, s in sources.items()), key=lambda f: f.t)
    for f in merged:
        if first is None:
            first = f.t
            state.learning_until = first + learning_s
            next_tick = math.floor(first) + P.tick_s
            next_hb = first + P.heartbeat_s
        while f.t >= next_tick:
            tick(next_tick)
            if next_tick >= next_hb:
                heartbeat(next_tick)
                next_hb += P.heartbeat_s
            next_tick += P.tick_s
        witnesses[f.witness_id].feed(f)
        frames += 1
        last = f.t
    if first is not None:
        end = last + P.tick_s
        while next_tick <= end:
            tick(next_tick)
            next_tick += P.tick_s
        rep = state.readiness.report()
        emit(E.readiness_event(home, last, **rep))
        heartbeat(last)
    return EngineResult(out, frames, (last - first) if first is not None else 0.0, time.process_time() - cpu0,
                        time.perf_counter() - wall0, log, state.learning_until,
                        [s for w in witnesses.values() for s in w.shifts])
