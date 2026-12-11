"""Delivery lag (received_at - ts) on incidents, the feed, the fleet count, MCP, and the replay's simulated
WAN outages."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import anyio
import pytest
from fastapi.testclient import TestClient

from factories import heartbeat, readiness, twin
from twinspotter_cloud.api import create_app
from twinspotter_cloud.contract import format_utc
from twinspotter_cloud.mcp_server import build_server
from twinspotter_cloud.queries import Queries
from twinspotter_cloud.replay import OUTAGE_S, Replay, ReplaySettings, plan_outages
from twinspotter_cloud.seed import seed_file

T0 = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)


def iso(dt: datetime) -> str:
    return format_utc(dt)


def load(store, events_with_lag: list[tuple[dict, float]]) -> None:
    """Ingest each event as received `lag` seconds after its ts."""
    lag_of = {ev["event_id"]: lag for ev, lag in events_with_lag}
    store.ingest(
        [ev for ev, _ in events_with_lag],
        received_at=lambda ev: iso(datetime.fromisoformat(ev["ts"]) + timedelta(seconds=lag_of[ev["event_id"]])),
    )


@pytest.fixture
def lagged(store):
    on_time = twin("home-0001", iso(T0), severity="critical")
    late = twin("home-0002", iso(T0 + timedelta(minutes=1)), severity="warning", bssid_cloned=False)
    edge = twin("home-0003", iso(T0 + timedelta(minutes=2)), severity="critical")
    early = twin("home-0004", iso(T0 + timedelta(minutes=3)), severity="critical")
    hb = heartbeat("home-0002", iso(T0 + timedelta(minutes=4)))
    load(store, [(on_time, 3), (late, 2400), (edge, 300), (early, -20), (hb, 1800)])
    return store, {"on_time": on_time, "late": late, "edge": edge, "early": early, "hb": hb}


def test_incidents_carry_lag_and_delayed_flag(lagged):
    store, evs = lagged
    c = TestClient(create_app(store))
    by_id = {i["event_id"]: i for i in c.get("/v1/incidents").json()["incidents"]}
    assert by_id[evs["on_time"]["event_id"]]["delivery_lag_s"] == 3
    assert by_id[evs["on_time"]["event_id"]]["delayed"] is False
    late = by_id[evs["late"]["event_id"]]
    assert late["delivery_lag_s"] == 2400 and late["delayed"] is True
    assert late["received_at"] == "2026-12-11T10:41:00Z"
    assert by_id[evs["edge"]["event_id"]]["delayed"] is False  # threshold is "above 300 s"
    assert by_id[evs["early"]["event_id"]]["delivery_lag_s"] == 0  # gateway clock ahead: clamped
    home = c.get("/v1/homes/home-0002").json()
    assert home["incidents"][0]["delayed"] is True


def test_threshold_from_environment(lagged, monkeypatch):
    store, evs = lagged
    monkeypatch.setenv("TWINSPOTTER_DELAY_THRESHOLD_S", "2")
    rows = {i["event_id"]: i for i in Queries(store).incidents()}
    assert rows[evs["on_time"]["event_id"]]["delayed"] is True


def test_feed_carries_lag(lagged):
    store, evs = lagged
    items = TestClient(create_app(store)).get("/v1/feed").json()["items"]
    hb = next(i for i in items if i["event_id"] == evs["hb"]["event_id"])
    assert hb["delivery_lag_s"] == 1800 and hb["delayed"] is True


def test_fleet_delivery_counts(lagged):
    store, evs = lagged
    body = TestClient(create_app(store)).get("/v1/fleet/delivery").json()
    assert body["threshold_s"] == 300
    assert body["delayed_events"] == 2 and body["delayed_incidents"] == 1 and body["homes_with_delayed"] == 1
    assert body["max_lag_s"] == 2400
    assert [i["event_id"] for i in body["recent_delayed_incidents"]] == [evs["late"]["event_id"]]
    assert body["recent_delayed_incidents"][0]["kind"] == "notice"
    assert body["simulated_outages"] == []
    windowed = TestClient(create_app(store)).get("/v1/fleet/delivery", params={"window_hours": 0.03}).json()
    assert windowed["delayed_events"] == 1  # only the heartbeat is inside the last ~2 minutes


def test_live_ingest_records_now(store):
    ev = twin("home-0001", "2020-01-01T00:00:00Z")
    TestClient(create_app(store)).post("/v1/events", json=[ev])
    inc = Queries(store).incidents()[0]
    assert inc["delayed"] is True and inc["delivery_lag_s"] > 365 * 86400


def test_seed_file_is_a_backfill_with_no_lag(tmp_path):
    import json

    path = tmp_path / "ev.jsonl"
    path.write_text(json.dumps(twin("home-0001", "2020-01-01T00:00:00Z")) + "\n")
    db = tmp_path / "f.db"
    assert seed_file(path, db).accepted == 1
    from twinspotter_cloud.store import Store

    s = Store(db)
    try:
        assert Queries(s).incidents()[0]["delivery_lag_s"] == 0
    finally:
        s.close()


def test_mcp_incidents_carry_lag(lagged):
    store, evs = lagged

    async def run():
        server = build_server(store)
        result = await server.call_tool("fleet_incidents", {"kind": "notice"})
        return result

    res = anyio.run(run)
    data = res.structured_content if hasattr(res, "structured_content") else res[1]
    assert data["incidents"][0]["delivery_lag_s"] == 2400 and data["incidents"][0]["delayed"] is True


# ---- replay: simulated WAN outages --------------------------------------------------------------------------

ORIGIN = datetime(2026, 12, 4, tzinfo=timezone.utc)
NOW = datetime(2027, 3, 1, 12, 0, tzinfo=timezone.utc).timestamp()
HOUR = 3600.0


def at(hours: float) -> str:
    return iso(ORIGIN + timedelta(hours=hours))


def timeline() -> list[dict]:
    return [
        twin("home-a", at(0.5), severity="critical"),                       # lead block
        readiness("home-b", at(1.5)),
        heartbeat("home-b", at(1.9)),                                       # inside the outage window
        twin("home-b", at(2.0), severity="critical", attacker_fp="fp-b"),   # first incident after the lead
        heartbeat("home-b", at(2.4)),                                       # inside (2.0 - 10 min .. +40 min)
        heartbeat("home-b", at(3.0)),                                       # after
        heartbeat("home-a", at(2.0)),                                       # other home: on time
        twin("home-c", at(14.0), severity="warning", bssid_cloned=False, attacker_fp="fp-c"),
        heartbeat("home-c", at(14.1)),
    ]


def make(store, tmp_path, outages=2) -> Replay:
    s = ReplaySettings(file=tmp_path / "x.jsonl", speed=1.0, lead_hours=1.0, period_hours=24.0, tick_s=1.0,
                       retention_hours=48.0, max_events=60_000, wan_outages=outages)
    return Replay(store, timeline(), s, clock=lambda: NOW)


def test_plan_outages_is_deterministic_and_one_per_home(store, tmp_path):
    r = make(store, tmp_path)
    assert [(o.home_id, o.start / HOUR) for o in r.outages] == [("home-b", pytest.approx(2.0 - 1 / 6)),
                                                                 ("home-c", pytest.approx(14.0 - 1 / 6))]
    assert all(o.end - o.start == OUTAGE_S for o in r.outages)
    assert plan_outages(r.timeline, r.lead, r.period, 2) == r.outages
    assert make(store, tmp_path, outages=0).outages == []


def test_seeded_history_has_late_deliveries_only_behind_an_outage(store, tmp_path):
    r = make(store, tmp_path)
    r.seed(NOW)
    rows = {(e["home_id"], e["type"], e["ts"][11:16]): e for e in store.query("SELECT body, ts, received_at FROM events")}
    lag = {k: (datetime.fromisoformat(v["received_at"]) - datetime.fromisoformat(v["ts"])).total_seconds() for k, v in rows.items()}
    # home-b's outage runs from 1:50 to 2:30 of the timeline; history ends at NOW
    assert lag[("home-b", "heartbeat", "13:54")] == pytest.approx(36 * 60, abs=1)  # held 36 min
    assert lag[("home-b", "twin_detected", "14:00")] == pytest.approx(30 * 60, abs=1)
    assert lag[("home-b", "heartbeat", "15:00")] == 0
    assert lag[("home-a", "heartbeat", "14:00")] == 0
    delayed = [i for i in Queries(store).incidents() if i["delayed"]]
    assert {i["home_id"] for i in delayed} == {"home-b", "home-c"}


def test_live_replay_holds_events_and_delivers_them_in_a_burst(store, tmp_path):
    r = make(store, tmp_path)
    r.seed(NOW)
    hooks: list[list[dict]] = []
    store.add_listener(hooks.append)
    r.step(NOW + 2.2 * HOUR)  # inside home-b's outage: its alarm is held
    live = [i for i in Queries(store).incidents() if i["ts"] >= iso(datetime.fromtimestamp(NOW, tz=timezone.utc))]
    assert [i["home_id"] for i in live] == ["home-a"]  # only the lead-block alarm so far
    assert r.status()["held_events"] == 2
    res = r.step(NOW + 2.6 * HOUR)  # outage over: the backlog arrives, original timestamps kept
    assert res.accepted >= 3
    burst = [i for i in Queries(store).incidents() if i["home_id"] == "home-b" and i["ts"] > iso(datetime.fromtimestamp(NOW, tz=timezone.utc))]
    assert len(burst) == 1 and burst[0]["delayed"] is True
    assert burst[0]["delivery_lag_s"] == pytest.approx(0.6 * HOUR, abs=2)
    st = r.status()
    assert st["held_events"] == 0 and st["delivered_late"] == 3
    assert st["wan_outages"][0] == {"home_id": "home-b", "building_id": "bldg-01", "starts_after_h": 1.83,
                                    "minutes": 40, "simulated": True}
    # webhooks see the live delivery, with its lag, but never the seeded history
    sent = [e for batch in hooks for e in batch]
    assert any(e["home_id"] == "home-b" and e["type"] == "twin_detected" for e in sent)


def test_seed_is_not_sent_to_webhooks(store, tmp_path):
    hooks: list = []
    store.add_listener(hooks.append)
    make(store, tmp_path).seed(NOW)
    assert hooks == []


def test_fleet_delivery_lists_simulated_outages(store, tmp_path):
    r = make(store, tmp_path)
    app = create_app(store, replay=r)
    with TestClient(app) as c:
        body = c.get("/v1/fleet/delivery").json()
    assert [o["home_id"] for o in body["simulated_outages"]] == ["home-b", "home-c"]
    assert body["delayed_incidents"] == 2
