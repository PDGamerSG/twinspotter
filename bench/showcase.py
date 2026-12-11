"""Showcase dataset for the live fleet service: about 130 simulated homes over seven simulated days.

    python -m bench.showcase                 writes bench/results/showcase_events.jsonl and showcase.md
    python -m bench.showcase --workers 4 --out DIR

Every incident, readiness report and heartbeat body in the file comes from the edge engine running on
capture files written by the simulator, with the frozen parameters in bench/results/frozen_params.json.
Seeds are 6000 and up, outside every development, evaluation and demo range. Nothing here is radio traffic.

How the timeline is built:
- Each home is simulated once (one run of 5 minutes for an attack scenario, 10 minutes for a benign one).
  The run's base time places it on a seven-day timeline that starts at TIMELINE_START, so its notices
  and alarms carry the times the engine decided them.
- The engine sends one readiness report and one heartbeat per run (heartbeat_s is one hour, longer than a
  run). The readiness report is re-timed to the home's onboarding (2 to 5 hours into the week) and the
  heartbeat is repeated every three hours for the whole week. Re-timed copies get a new `event_id` and
  `ts` (made with the engine's own event-id function); their bodies are the engine's, unchanged.
- The first LIVE_LEAD_HOURS of the week are the "live block": a campaign that unfolds over an hour and a
  few single-home events. The cloud's replay mode seeds the rest of the week as history and drips the
  live block first (see cloud/README.md, "Live replay").
"""
from __future__ import annotations

import argparse
import collections
import os
import random
import time
from datetime import datetime, timezone

from twinspotter_edge import events as E
from twinspotter_edge.params import Params

from . import jobs
from .run import RESULTS, USED_EVAL, DEFAULT_EVAL, log, pool_map

TIMELINE_START = datetime(2026, 12, 4, 0, 0, 0, tzinfo=timezone.utc).timestamp()
DAY = 86400.0
WEEK = 7 * DAY
HOUR = 3600.0
MINUTE = 60.0
LIVE_LEAD_HOURS = 2.0
HEARTBEAT_EVERY = 3 * HOUR
SEED_BASE = 6000
PLAN_SEED = 20261211

BUILDINGS = {  # building -> (homes, router model the ISP installed there)
    "bldg-01": (16, "R1"), "bldg-02": (14, "R2"), "bldg-03": (12, "R3"), "bldg-04": (12, "R2"),
    "bldg-05": (12, "R1"), "bldg-06": (10, "R3"), "bldg-07": (10, "R1"), "bldg-08": (8, "R2"),
}
STANDALONE_HOMES = 40

# Attacker hardware, fixed per campaign so the engine's radio fingerprint matches across homes.
A2_HW = {"skew_ppm": -6.2, "mac": "00:c0:ca:5e:71:aa", "seq_lambda": 0.1, "naive_full_power": False}
A2_HW_B = {"skew_ppm": 9.7, "mac": "00:c0:ca:13:4d:e2", "seq_lambda": 0.08, "naive_full_power": False}
A4_HW = {"skew_ppm": 3.4, "mac": "00:c0:ca:77:20:5b", "seq_lambda": 0.02, "naive_full_power": False}
A7_HW = {"skew_ppm": 14.3, "mac": "00:c0:ca:91:0b:3c", "seq_lambda": 0.05, "naive_full_power": False,
         "twin_mode": "WPA3-transition", "twin_copy": True}
A7_HW_B = {"skew_ppm": -11.8, "mac": "00:c0:ca:2f:c6:19", "seq_lambda": 0.07, "naive_full_power": False,
           "twin_mode": "WPA3-transition", "twin_copy": True}

# (label, building, scenario, attacker hardware, first run offset, spacing, homes). The live campaign is first.
CAMPAIGNS = [
    ("live campaign: active twin, own BSSID", "bldg-04", "A7", A7_HW, 6 * MINUTE, None, 4),
    ("cloned BSSID", "bldg-02", "A2", A2_HW, 1 * DAY + 14 * HOUR + 10 * MINUTE, 25 * MINUTE, 5),
    ("careful twin", "bldg-06", "A4", A4_HW, 3 * DAY + 21 * HOUR + 30 * MINUTE, 40 * MINUTE, 3),
    ("active twin, own BSSID", "bldg-01", "A7", A7_HW_B, 4 * DAY + 2 * HOUR + 15 * MINUTE, 30 * MINUTE, 3),
    ("cloned BSSID, last day", "bldg-08", "A2", A2_HW_B, 6 * DAY + 13 * HOUR, 35 * MINUTE, 4),
]
LIVE_CAMPAIGN_OFFSETS = [6 * MINUTE, 18 * MINUTE, 31 * MINUTE, 47 * MINUTE]

# Single-home events in the live block (standalone homes): (scenario, offset)
LIVE_SINGLES = [("B7", 3 * MINUTE), ("A6", 25 * MINUTE), ("A1", 70 * MINUTE), ("A5", 95 * MINUTE)]
# Single-home attacks spread over the rest of the week: (scenario, day offset)
WEEK_ATTACKS = [("A6", 1.4), ("A6", 5.2), ("A5", 2.3), ("A5", 6.4), ("A1", 0.8), ("A1", 4.7), ("A3", 3.1),
                ("A8", 5.8)]
# Benign scenarios that raise notices (genuine new same-name neighbours) and the quiet ones.
NOTICE_BENIGN = ["B7"] * 4 + ["B6"] * 4 + ["B1"] * 6
QUIET_BENIGN = ["B0", "B2", "B3", "B4", "B5"]


def plan_homes() -> list[dict]:
    """The fleet: one entry per home with its scenario, run offset, building, deployment and seed."""
    rng = random.Random(PLAN_SEED)
    homes = []
    n = 0

    def add(building, scenario, offset, deployment, model=None, mode=None, attacker=None, label=None):
        nonlocal n
        homes.append({"home_id": f"home-{1001 + n:04d}", "building_id": building, "scenario": scenario,
                      "offset": float(offset), "deployment": deployment, "model": model, "mode": mode,
                      "attacker": attacker, "seed": SEED_BASE + n, "label": label})
        n += 1

    def deployment():
        return rng.choices(["gw+2", "gw+1", "gw"], weights=[65, 25, 10])[0]

    def benign_offset():
        return rng.uniform(LIVE_LEAD_HOURS * HOUR, WEEK - HOUR)

    free_slots = {b: size for b, (size, _) in BUILDINGS.items()}
    # campaigns: one attacker across several homes of one building (gateway + 2 nodes, WPA3 transition mode)
    for label, bldg, sc, hw, first, spacing, count in CAMPAIGNS:
        offsets = LIVE_CAMPAIGN_OFFSETS if spacing is None else [first + i * spacing for i in range(count)]
        for off in offsets:
            add(bldg, sc, off, "gw+2", model=BUILDINGS[bldg][1], mode="WPA3-transition", attacker=hw, label=label)
            free_slots[bldg] -= 1
    # the rest of every building: benign, with notices from new same-name neighbours in some homes
    pool = list(NOTICE_BENIGN)
    building_slots = [b for b, k in free_slots.items() for _ in range(k)]
    rng.shuffle(building_slots)
    standalone = ["-"] * STANDALONE_HOMES
    singles = [(sc, off, True) for sc, off in LIVE_SINGLES] + [(sc, d * DAY, False) for sc, d in WEEK_ATTACKS]
    slots = building_slots + standalone
    # singles go to standalone homes (live ones) or to any free home (the rest)
    for sc, off, live in singles:
        if live:
            i = slots.index("-")
        else:
            i = rng.randrange(len(slots))
        bldg = slots.pop(i)
        bldg = None if bldg == "-" else bldg
        add(bldg, sc, off, "gw+2" if live else deployment(), model=BUILDINGS[bldg][1] if bldg else None)
    rng.shuffle(slots)
    for k, bldg in enumerate(slots):
        bldg = None if bldg == "-" else bldg
        sc = pool[k] if k < len(pool) else rng.choice(QUIET_BENIGN)
        add(bldg, sc, benign_offset(), deployment(), model=BUILDINGS[bldg][1] if bldg else None)
    return homes


def showcase_jobs(params: dict, homes: list[dict]) -> list[dict]:
    out = []
    for h in homes:
        kw = {"home_id": h["home_id"], "building_id": h["building_id"], "base_time": TIMELINE_START + h["offset"]}
        if h["attacker"] is not None:
            kw["attacker"] = h["attacker"]
        if h["model"]:
            kw["home_model"] = h["model"]
        if h["mode"]:
            kw["security_mode"] = h["mode"]
        out.append({"scenario": h["scenario"], "seed": h["seed"], "params": params, "run_kw": kw,
                    "keep_events": True, "only": h["deployment"]})
    return out


def _phase(home_id: str, span: float) -> float:
    """Deterministic per-home phase in [0, span), whole seconds."""
    return float(int(E.event_id(home_id, "phase", 0.0).replace("-", "")[:8], 16) % int(span))


def assemble(home: dict, engine_events: list[dict]) -> list[dict]:
    """The home's events on the timeline: the engine's incidents as decided, its readiness report re-timed
    to onboarding and its heartbeat repeated every three hours."""
    hid = home["home_id"]
    incidents = [e for e in engine_events if e["type"] in jobs.INCIDENT_TYPES]
    report = next(e for e in engine_events if e["type"] == "readiness_report")
    beat = [e for e in engine_events if e["type"] == "heartbeat"][-1]
    out = list(incidents)
    t_report = TIMELINE_START + LIVE_LEAD_HOURS * HOUR + _phase(hid, 3 * HOUR)
    out.append(dict(report, event_id=E.event_id(hid, "readiness_report", t_report, "showcase"), ts=E.iso_ts(t_report)))
    t = TIMELINE_START + _phase(hid + "/hb", HEARTBEAT_EVERY)
    while t < TIMELINE_START + WEEK:
        out.append(dict(beat, event_id=E.event_id(hid, "heartbeat", t, "showcase"), ts=E.iso_ts(t)))
        t += HEARTBEAT_EVERY
    return out


def kind(ev: dict) -> str | None:
    if ev["type"] not in jobs.INCIDENT_TYPES:
        return None
    if ev["severity"] == "critical":
        return "alarm"
    return "notice" if jobs.is_notice(ev) else "warning"


def write_showcase(P: Params, out_dir: str, workers: int) -> dict:
    homes = plan_homes()
    seeds = [h["seed"] for h in homes]
    for lo, hi in USED_EVAL + [DEFAULT_EVAL, (0, 39), (5000, 5019)]:
        assert not set(seeds) & set(range(lo, hi + 1)), "showcase seeds overlap a reserved range"
    log(f"showcase: {len(homes)} homes, seeds {min(seeds)}-{max(seeds)}")
    results = pool_map(jobs.run_job, showcase_jobs(P.to_dict(), homes), workers)
    events, per_home = [], []
    for h, r in zip(homes, results):
        evs = r["deployments"][h["deployment"]]["events"]
        placed = assemble(h, evs)
        events.extend(placed)
        inc = [e for e in placed if e["type"] in jobs.INCIDENT_TYPES]
        per_home.append({**h, "incidents": [(e["type"], kind(e), e["attacker_fp"], e["ts"]) for e in inc]})
    events.sort(key=lambda e: (e["ts"], e["home_id"], e["type"], e["event_id"]))
    bad = [(e["event_id"], E.validate_event(e)) for e in events if E.validate_event(e)]
    ids = [e["event_id"] for e in events]
    assert len(ids) == len(set(ids)), "duplicate event_id"
    path = os.path.join(out_dir, "showcase_events.jsonl")
    with open(path, "w") as f:
        for e in events:
            f.write(E.dumps(e) + "\n")
    return {"homes": per_home, "events": events, "bad": bad, "path": path}


def describe(res: dict, seconds: float, workers: int) -> str:
    homes, events = res["homes"], res["events"]
    by_type = collections.Counter(e["type"] for e in events)
    by_kind = collections.Counter(kind(e) for e in events if kind(e))
    by_sc = collections.Counter(h["scenario"] for h in homes)
    by_dep = collections.Counter(h["deployment"] for h in homes)
    buildings = sorted({h["building_id"] for h in homes if h["building_id"]})
    size = os.path.getsize(res["path"])
    escalated = sorted({h["home_id"] for h in homes
                        if any(k == "notice" for _, k, _, _ in h["incidents"])
                        and any(k == "alarm" for _, k, _, _ in h["incidents"])})
    benign_alarms = sorted(h["home_id"] for h in homes
                           if h["scenario"].startswith("B") and any(k == "alarm" for _, k, _, _ in h["incidents"]))
    lines = [
        "# Showcase dataset for the live service (simulation)",
        "",
        "`showcase_events.jsonl` is simulated fleet data for the live demo at https://twinspotter.pallabdas.me. "
        "It is not radio traffic and no real home is in it.",
        "",
        "## How it was made",
        "",
        "- `python -m bench.showcase` (this file is written by the same command). "
        f"{len(homes)} homes, each simulated once by `twinspotter_sim` (seeds {homes[0]['seed']}-{homes[-1]['seed']}, "
        "outside the development seeds 0-39, the demo seeds 5000-5019 and every evaluation range: 2000-2149, "
        "3000-3149, 4000-4149), then read by the edge engine with the frozen parameters in `frozen_params.json`.",
        "- Each run's base time places it on a seven-day timeline starting "
        f"{E.iso_ts(TIMELINE_START)}. Notices and alarms keep the times and bodies the engine produced.",
        "- The engine sends one readiness report and one heartbeat per run. The readiness report is re-timed to "
        "the home's onboarding (2 to 5 hours into the week) and the heartbeat is repeated every three hours "
        "for the week. Copies get a new `event_id` and `ts`; their bodies are the engine's, unchanged, so a "
        "home's heartbeat figures are the same all week.",
        f"- The first {LIVE_LEAD_HOURS:g} hours of the week are the live block: a campaign that unfolds over an "
        "hour (one active twin across four homes of bldg-04) and single-home events (a new same-name "
        "neighbour, a client downgrade, a passive twin, a downgrade twin). The cloud's replay mode "
        "(`TWINSPOTTER_REPLAY=1`) seeds the rest of the week as history ending at the current time, then drips "
        "the live block and loops over the week with fresh event IDs and current timestamps.",
        f"- Contract problems found by the validator: {len(res['bad'])}. "
        f"Generation took {seconds:.0f} s with {workers} worker processes on a laptop.",
        "",
        "## What is in it",
        "",
        f"- Homes: {len(homes)}; buildings: {len(buildings)} ({', '.join(buildings)}); "
        f"stand-alone homes: {sum(1 for h in homes if not h['building_id'])}.",
        f"- Deployments: gateway + 2 nodes {by_dep['gw+2']}, gateway + 1 node {by_dep['gw+1']}, "
        f"gateway alone {by_dep['gw']}.",
        f"- Events: {len(events)} ({size / 1e6:.2f} MB). By type: "
        + ", ".join(f"{t} {n}" for t, n in sorted(by_type.items())) + ".",
        "- Incidents by kind: " + ", ".join(f"{k} {n}" for k, n in sorted(by_kind.items())) + ".",
        "- Scenarios (homes): " + ", ".join(f"{s} {n}" for s, n in sorted(by_sc.items())) + ".",
        "- Homes where a notice and an alarm were both raised (escalation): "
        + (", ".join(escalated) if escalated else "none") + ".",
        "- Benign homes with an alarm (false alarms, kept as the engine produced them): "
        + (", ".join(benign_alarms) if benign_alarms else "none") + ".",
        "",
        "## Campaigns (one attacker, several homes of one building)",
        "",
        "| Campaign | Building | Scenario | Homes | Alarms | Notices | First event |",
        "|---|---|---|---|---|---|---|",
    ]
    for label, bldg, sc, _, _, _, _ in CAMPAIGNS:
        hs = [h for h in homes if h["label"] == label]
        inc = [i for h in hs for i in h["incidents"]]
        first = min((i[3] for i in inc), default="-")
        lines.append(f"| {label} | {bldg} | {sc} | {len(hs)} | {sum(1 for i in inc if i[1] == 'alarm')} | "
                     f"{sum(1 for i in inc if i[1] == 'notice')} | {first} |")
    lines += [
        "",
        "## Homes with incidents",
        "",
        "| Home | Building | Scenario | Deployment | Incidents (type, kind, ts) |",
        "|---|---|---|---|---|",
    ]
    for h in homes:
        if h["incidents"]:
            inc = "; ".join(f"{t} {k} {ts}" for t, k, _, ts in h["incidents"])
            lines.append(f"| {h['home_id']} | {h['building_id'] or '-'} | {h['scenario']} | {h['deployment']} | {inc} |")
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="bench.showcase")
    ap.add_argument("--out", default=RESULTS)
    ap.add_argument("--params", default=os.path.join(RESULTS, "frozen_params.json"))
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 1))
    a = ap.parse_args(argv)
    t0 = time.time()
    P = Params.load(a.params)
    os.makedirs(a.out, exist_ok=True)
    res = write_showcase(P, a.out, a.workers)
    seconds = time.time() - t0
    with open(os.path.join(a.out, "showcase.md"), "w") as f:
        f.write(describe(res, seconds, a.workers))
    log(f"showcase: {len(res['events'])} events, {len(res['bad'])} contract problems -> {res['path']} "
        f"({seconds:.0f} s)")
    return 1 if res["bad"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
