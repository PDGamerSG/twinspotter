"""Showcase dataset for the live service: the plan, the timeline assembly and the committed file."""
import collections
import json
import os

from bench import showcase as S
from twinspotter_edge.events import validate_event
from twinspotter_edge.params import Params

HERE = os.path.dirname(os.path.abspath(__file__))
FILE = os.path.join(HERE, "..", "results", "showcase_events.jsonl")


def test_plan_is_deterministic_and_uses_fresh_seeds():
    a, b = S.plan_homes(), S.plan_homes()
    assert a == b
    seeds = [h["seed"] for h in a]
    assert len(set(seeds)) == len(seeds) and min(seeds) >= 6000
    for lo, hi in [(0, 39), (2000, 2149), (3000, 3149), (4000, 4149), (5000, 5019)]:
        assert not set(seeds) & set(range(lo, hi + 1))
    assert 100 <= len(a) <= 150
    buildings = collections.Counter(h["building_id"] for h in a if h["building_id"])
    assert len(buildings) == 8
    assert sum(1 for h in a if not h["building_id"]) == S.STANDALONE_HOMES
    # the live campaign sits in the lead block, in one building, with one attacker
    live = [h for h in a if h["offset"] < S.LIVE_LEAD_HOURS * S.HOUR and h["scenario"] == "A7"]
    assert len(live) == 4 and {h["building_id"] for h in live} == {"bldg-04"}
    assert len({h["attacker"]["mac"] for h in live}) == 1


def test_assemble_keeps_engine_incidents_and_retimes_the_rest():
    home = {"home_id": "home-1001", "building_id": "bldg-04", "scenario": "A7", "offset": 360.0, "deployment": "gw+2",
            "model": "R2", "mode": "WPA3-transition", "attacker": S.A7_HW, "seed": 6000, "label": None}
    job = S.showcase_jobs(Params.load(os.path.join(HERE, "..", "results", "frozen_params.json")).to_dict(), [home])[0]
    from bench import jobs
    evs = jobs.run_job(job)["deployments"]["gw+2"]["events"]
    placed = S.assemble(home, evs)
    incidents = [e for e in evs if e["type"] in jobs.INCIDENT_TYPES]
    assert [e for e in placed if e["type"] in jobs.INCIDENT_TYPES] == incidents
    beats = [e for e in placed if e["type"] == "heartbeat"]
    assert len(beats) == 56                                 # every three hours for seven days
    assert len({e["event_id"] for e in placed}) == len(placed)
    assert all(not validate_event(e) for e in placed)


def test_committed_file_is_valid_contract_data():
    events = [json.loads(line) for line in open(FILE)]
    assert all(not validate_event(e) for e in events)
    assert len({e["event_id"] for e in events}) == len(events)
    types = collections.Counter(e["type"] for e in events)
    assert types["readiness_report"] == len({e["home_id"] for e in events})
    assert types["twin_detected"] > 0 and types["downgrade_attempt"] > 0
    assert os.path.getsize(FILE) < 5_000_000
