"""Seed command and development seed generator."""

from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter

from conftest import SAMPLE_FILE
from twinspotter_cloud import contract
from twinspotter_cloud.devseed import generate
from twinspotter_cloud.queries import Queries
from twinspotter_cloud.seed import seed_file
from twinspotter_cloud.store import Store


def test_seed_file_loads_and_is_idempotent(tmp_path):
    db = tmp_path / "f.db"
    r1 = seed_file(SAMPLE_FILE, db)
    assert (r1.accepted, r1.duplicates, r1.rejected) == (5, 0, [])
    r2 = seed_file(SAMPLE_FILE, db)
    assert (r2.accepted, r2.duplicates) == (0, 5)


def test_seed_reports_bad_lines_with_line_numbers(tmp_path):
    src = tmp_path / "events.jsonl"
    good = SAMPLE_FILE.read_text().splitlines()[0]
    src.write_text(good + "\n\n{not json\n" + json.dumps({"schema": 1}) + "\n")
    r = seed_file(src, tmp_path / "f.db")
    assert r.accepted == 1
    assert [x["line"] for x in r.rejected] == [3, 4]
    assert "JSON" in r.rejected[0]["errors"][0]


def test_seed_reset_clears_previous_data(tmp_path):
    db = tmp_path / "f.db"
    seed_file(SAMPLE_FILE, db)
    r = seed_file(SAMPLE_FILE, db, reset=True)
    assert r.accepted == 5


def test_seed_cli(tmp_path):
    db = tmp_path / "f.db"
    out = subprocess.run(
        [sys.executable, "-m", "twinspotter_cloud", "seed", str(SAMPLE_FILE), "--db", str(db)],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "accepted 5" in out.stdout


def test_devseed_events_follow_the_contract():
    events = generate(seed=7)
    for ev in events:
        contract.validate_event(ev)  # raises on violation
    assert len({e["event_id"] for e in events}) == len(events)


def test_devseed_shape():
    events = generate(seed=7)
    homes = {e["home_id"] for e in events}
    assert 18 <= len(homes) <= 22
    buildings = {e["building_id"] for e in events if e["building_id"]}
    assert len(buildings) == 2
    types = Counter(e["type"] for e in events)
    assert types["readiness_report"] >= len(homes)
    assert types["heartbeat"] >= len(homes)

    s = Store(":memory:")
    s.ingest(events)
    q = Queries(s)
    camps = q.campaigns()
    assert any(len(c["homes"]) >= 3 for c in camps)
    scores = [h["readiness_score"] for h in q.homes() if h["readiness_score"] is not None]
    assert min(scores) < 40 and max(scores) > 80
    assert q.readiness()["blocking_models"]


def test_devseed_is_deterministic():
    assert generate(seed=3) == generate(seed=3)
    assert generate(seed=3) != generate(seed=4)


def test_devseed_cli_writes_jsonl(tmp_path):
    out = tmp_path / "dev.jsonl"
    subprocess.run(
        [sys.executable, "-m", "twinspotter_cloud", "devseed", "--out", str(out)], check=True, capture_output=True
    )
    lines = out.read_text().splitlines()
    assert len(lines) > 50
    json.loads(lines[0])


def test_devseed_has_notices_new_checks_and_the_new_plan_step():
    from twinspotter_cloud.queries import incident_kind

    events = generate(seed=7)
    incidents = [e for e in events if e["type"] in ("twin_detected", "downgrade_attempt")]
    kinds = Counter(incident_kind(e) for e in incidents)
    assert kinds["notice"] >= 3
    assert kinds["alarm"] >= 5
    checks = {ev["check"] for e in incidents for ev in e["evidence"]}
    assert {"new_same_ssid_bssid", "spoofed_deauth", "client_capture", "element_copy", "stronger_than_neighbours"} <= checks
    actions = {p["action"] for e in events if e["type"] == "readiness_report" for p in e["plan"]}
    assert "enable_transition_disable" in actions

    s = Store(":memory:")
    s.ingest(events)
    q = Queries(s)
    camps = q.campaigns()
    assert any(not c["confirmed"] for c in camps)  # a campaign made only of notices
    assert any(c["confirmed"] and c["notice_events"] for c in camps)  # a notice that escalated inside a campaign
    assert any(i["kind"] == "notice" and i["escalated"] for i in q.incidents(limit=10_000))
    statuses = Counter(h["status"] for h in q.homes())
    assert statuses["notice"] >= 2
