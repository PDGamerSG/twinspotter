"""Live replay of simulated events: time shifting, looping, validation path, bounded growth, health and feed."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from factories import heartbeat, readiness, twin
from twinspotter_cloud.api import create_app
from twinspotter_cloud.replay import Replay, ReplaySettings, load_events, replay_id
from twinspotter_cloud.store import Store

ORIGIN = datetime(2026, 12, 4, tzinfo=timezone.utc).timestamp()
NOW = datetime(2027, 3, 1, 12, 0, 0, tzinfo=timezone.utc).timestamp()
HOUR = 3600.0


def at(hours: float) -> str:
    return datetime.fromtimestamp(ORIGIN + hours * HOUR, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def epoch(ts: str) -> float:
    return datetime.fromisoformat(ts).timestamp()


def timeline() -> list[dict]:
    """One simulated day: a lead block (first hour) with a heartbeat and an alarm, then history."""
    return [
        heartbeat("home-a", at(10 / 60)),
        twin("home-a", at(0.5), severity="critical"),
        readiness("home-a", at(2)),
        readiness("home-b", at(3), building_id=None),
        twin("home-b", at(12), severity="warning", bssid_cloned=False, attacker_fp="fp-bbbb0002",
             subject_bssid="00:c0:ca:00:00:02", building_id=None),
        *[heartbeat("home-a", at(h)) for h in (2, 6, 12, 18, 23)],
        heartbeat("home-b", at(4), building_id=None),
    ]


def settings(tmp_path, **over) -> ReplaySettings:
    base = dict(file=tmp_path / "events.jsonl", speed=1.0, lead_hours=1.0, period_hours=24.0, tick_s=1.0,
                retention_hours=48.0, max_events=60_000)
    base.update(over)
    return ReplaySettings(**base)


@pytest.fixture
def events():
    return timeline()


def make(store, events, tmp_path, **over) -> Replay:
    return Replay(store, events, settings(tmp_path, **over), clock=lambda: NOW)


def test_seed_shifts_history_to_end_now_and_leaves_out_the_lead_block(store, events, tmp_path):
    r = make(store, events, tmp_path)
    res = r.seed(NOW)
    history = [e for e in events if epoch(e["ts"]) - ORIGIN >= HOUR]
    assert res.accepted == len(history) and not res.rejected
    stored = store.query("SELECT body, ts FROM events ORDER BY ts_epoch")
    # the last event of the day (23:00) lands one hour before now; everything is in the past day
    assert epoch(stored[-1]["ts"]) == NOW - HOUR
    assert all(NOW - 24 * HOUR <= epoch(e["ts"]) <= NOW for e in stored)
    # fresh event ids, bodies otherwise unchanged
    originals = {e["event_id"]: e for e in events}
    assert not {e["event_id"] for e in stored} & set(originals)
    by_new = {replay_id(eid, 0): e for eid, e in originals.items()}
    for e in stored:
        src = by_new[e["event_id"]]
        assert {k: v for k, v in e.items() if k not in ("event_id", "ts")} == {
            k: v for k, v in src.items() if k not in ("event_id", "ts")
        }
    # the lead block is not in the history
    assert not store.rows("SELECT event_id FROM events WHERE type = 'twin_detected' AND severity = 'critical'")


def test_seed_resets_the_database(store, events, tmp_path):
    store.ingest([heartbeat("home-zzz", "2026-01-01T00:00:00Z")])
    make(store, events, tmp_path).seed(NOW)
    assert not store.rows("SELECT event_id FROM events WHERE home_id = 'home-zzz'")


def test_step_drips_the_lead_block_at_current_time(store, events, tmp_path):
    r = make(store, events, tmp_path)
    r.seed(NOW)
    n0 = store.count()
    assert r.step(NOW + 5 * 60).accepted == 0
    assert r.step(NOW + 11 * 60).accepted == 1           # heartbeat due at +10 min
    assert r.step(NOW + 31 * 60).accepted == 1           # alarm due at +30 min
    assert store.count() == n0 + 2
    alarm = store.query("SELECT body, ts FROM events WHERE severity = 'critical'")[0]
    assert alarm["ts"] == datetime.fromtimestamp(NOW + 30 * 60, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert alarm["event_id"] == replay_id(events[1]["event_id"], 1)
    # the fleet clock follows the replay
    assert store.max_epoch() == NOW + 30 * 60


def test_speed_compresses_the_timeline(store, events, tmp_path):
    r = make(store, events, tmp_path, speed=60.0)
    r.seed(NOW)
    res = r.step(NOW + 60)                                # one wall minute = one timeline hour
    assert res.accepted == 2
    alarm = store.query("SELECT body, ts FROM events WHERE severity = 'critical'")[0]
    assert epoch(alarm["ts"]) == NOW + 30                 # 30 timeline minutes after start, at speed 60


def test_loops_forever_with_fresh_ids(store, events, tmp_path):
    r = make(store, events, tmp_path, speed=3600.0)       # one timeline hour per wall second
    r.seed(NOW)
    for s in range(1, 60):                                # 59 timeline hours: more than two loops
        res = r.step(NOW + s)
        assert not res.rejected and not res.conflicts and res.duplicates == 0
    assert r.cycle == 3
    alarms = store.rows("SELECT event_id, ts_epoch FROM events WHERE severity = 'critical' ORDER BY ts_epoch")
    assert len(alarms) == 3                               # one per loop
    assert len({a["event_id"] for a in alarms}) == 3


def test_replayed_events_go_through_contract_validation(store, events, tmp_path, monkeypatch):
    bad = heartbeat("home-a", at(0.75))
    del bad["frames_processed"]
    calls = []
    real = store.ingest

    def spy(batch, **kw):
        batch = list(batch)
        calls.append(len(batch))
        return real(batch, **kw)

    monkeypatch.setattr(store, "ingest", spy)
    r = make(store, events + [bad], tmp_path)
    r.seed(NOW)
    res = r.step(NOW + HOUR)
    assert calls and res.accepted == 2
    assert len(res.rejected) == 1 and "frames_processed" in " ".join(res.rejected[0]["errors"])
    assert r.rejected == 1


def test_growth_is_bounded_and_latest_readiness_is_kept(store, events, tmp_path):
    r = make(store, events, tmp_path, retention_hours=30.0, max_events=1000)
    r.seed(NOW)
    for h in range(1, 24 * 20, 7):                       # twenty days of wall-clock time, a step every 7 h
        r.step(NOW + h * HOUR)
        oldest = store.scalar("SELECT MIN(ts_epoch) FROM events WHERE type != 'readiness_report'")
        assert oldest >= NOW + h * HOUR - 30 * HOUR
    assert store.count() < 40
    reports = store.rows("SELECT home_id FROM events WHERE type = 'readiness_report'")
    assert sorted(r["home_id"] for r in reports) == ["home-a", "home-b"]


def test_row_cap_drops_oldest_heartbeats_first(store):
    store.ingest([readiness("home-a", "2026-12-01T00:00:00Z")])
    store.ingest([heartbeat("home-a", f"2026-12-02T{h:02d}:00:00Z") for h in range(20)])
    store.ingest([twin("home-a", "2026-12-01T01:00:00Z")])
    deleted = store.prune(0.0, max_events=10)
    assert deleted == 12 and store.count() == 10
    assert store.scalar("SELECT COUNT(*) FROM events WHERE type = 'twin_detected'") == 1
    assert store.scalar("SELECT MIN(ts) FROM events WHERE type = 'heartbeat'") == "2026-12-02T12:00:00Z"


def test_prune_keeps_only_the_newest_old_readiness_and_cleans_translations(store):
    old = readiness("home-a", "2026-11-01T00:00:00Z")
    newer = readiness("home-a", "2026-11-02T00:00:00Z")
    store.ingest([old, newer, heartbeat("home-a", "2026-11-02T00:00:00Z")])
    store.put_translation(old["event_id"], "bn", "v1", {"x": 1})
    store.prune(datetime(2026, 12, 1, tzinfo=timezone.utc).timestamp())
    assert [e["event_id"] for e in store.query("SELECT body, ts FROM events")] == [newer["event_id"]]
    assert store.get_translation(old["event_id"], "bn", "v1") is None


def test_long_pause_replays_at_most_one_period(store, events, tmp_path):
    r = make(store, events, tmp_path)
    r.seed(NOW)
    n0 = store.count()
    res = r.step(NOW + 10 * 24 * HOUR)
    assert res.accepted <= len(events)
    assert store.count() <= n0 + len(events)


def test_settings_from_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("TWINSPOTTER_REPLAY_FILE", str(tmp_path / "x.jsonl"))
    monkeypatch.setenv("TWINSPOTTER_REPLAY_SPEED", "12")
    monkeypatch.setenv("TWINSPOTTER_REPLAY_INTERVAL_S", "2.5")
    monkeypatch.setenv("TWINSPOTTER_REPLAY_RETENTION_HOURS", "not a number")
    s = ReplaySettings.from_env()
    assert s.file == tmp_path / "x.jsonl" and s.speed == 12.0 and s.tick_s == 2.5
    assert s.retention_hours == 192.0


def test_load_events_skips_blank_and_broken_lines(tmp_path, events):
    p = tmp_path / "e.jsonl"
    p.write_text("\n".join(json.dumps(e) for e in events[:3]) + "\n\nnot json\n[1]\n")
    assert len(load_events(p)) == 3


# ---- HTTP: health flag, replay status, read-only ingest, feed --------------------------------------------------


def write(tmp_path, events) -> None:
    (tmp_path / "events.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n")


def test_app_seeds_on_start_and_reports_replay(store, events, tmp_path):
    write(tmp_path, events)
    r = Replay(store, load_events(tmp_path / "events.jsonl"), settings(tmp_path, tick_s=0.05))
    with TestClient(create_app(store, replay=r, read_only=True, mcp_http=False)) as client:
        h = client.get("/v1/health").json()
        assert h["replay"] is True and h["events"] > 0
        st = client.get("/v1/replay").json()
        assert st["replay"] is True and st["source"] == "simulation" and st["period_hours"] == 24.0
        # replay ingests internally; the public ingest stays closed
        assert client.post("/v1/events", json=[heartbeat("home-x")]).status_code == 403
        assert client.get("/v1/homes").json()["homes"]


def test_app_replay_from_environment(store, events, tmp_path, monkeypatch):
    write(tmp_path, events)
    monkeypatch.setenv("TWINSPOTTER_REPLAY", "1")
    monkeypatch.setenv("TWINSPOTTER_REPLAY_FILE", str(tmp_path / "events.jsonl"))
    with TestClient(create_app(store, mcp_http=False)) as client:
        assert client.get("/v1/health").json()["replay"] is True
        assert client.get("/v1/health").json()["events"] > 0


def test_health_without_replay(client):
    assert client.get("/v1/health").json()["replay"] is False
    assert client.get("/v1/replay").json() == {"replay": False}


def test_feed_shape_order_and_kinds(client):
    evs = [
        heartbeat("home-a", "2026-12-11T10:00:00Z"),
        readiness("home-a", "2026-12-11T10:01:00Z"),
        twin("home-a", "2026-12-11T10:02:00Z", severity="critical"),
        twin("home-b", "2026-12-11T10:03:00Z", severity="warning", bssid_cloned=False, subject_bssid="00:c0:ca:00:00:09"),
        twin("home-c", "2026-12-11T10:04:00Z", severity="warning", bssid_cloned=True),
    ]
    assert client.post("/v1/events", json=evs).status_code == 200
    body = client.get("/v1/feed").json()
    assert body["count"] == 5
    items = body["items"]
    assert [i["ts"] for i in items] == sorted((i["ts"] for i in items), reverse=True)
    assert [i["kind"] for i in items] == ["warning", "notice", "alarm", None, None]
    assert set(items[0]) == {"event_id", "home_id", "building_id", "ts", "type", "severity", "kind", "subject_bssid",
                             "received_at", "delivery_lag_s", "delayed"}
    assert items[1]["subject_bssid"] == "00:c0:ca:00:00:09"
    assert items[-1]["type"] == "heartbeat" and items[-1]["subject_bssid"] is None
    assert [i["event_id"] for i in client.get("/v1/feed?limit=2").json()["items"]] == [evs[4]["event_id"], evs[3]["event_id"]]


def test_feed_limits(client):
    client.post("/v1/events", json=[heartbeat("home-a", f"2026-12-11T{h:02d}:{m:02d}:00Z") for h in range(3) for m in range(50)])
    assert client.get("/v1/feed").json()["count"] == 20
    assert client.get("/v1/feed?limit=100").json()["count"] == 100
    assert client.get("/v1/feed?limit=101").status_code == 422
    assert client.get("/v1/feed?limit=0").status_code == 422


def test_feed_on_empty_store(client):
    assert client.get("/v1/feed").json() == {"count": 0, "items": []}
