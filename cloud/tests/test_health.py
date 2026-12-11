"""Witness health and coverage posture: delivery rate, stale homes, offline witnesses, budgets, tiers, the scripted
replay issues and the MCP tool."""

from __future__ import annotations

import pathlib
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from mcp import Client

from factories import heartbeat, twin
from twinspotter_cloud.api import create_app
from twinspotter_cloud.health import HealthSettings, fleet_health, home_health, tier_of
from twinspotter_cloud.health_sim import apply_health_issues, plan_health_issues
from twinspotter_cloud.mcp_server import build_server
from twinspotter_cloud.replay import Replay, ReplaySettings, load_events

CLOCK = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
HOUR = 3600.0
SHOWCASE = pathlib.Path(__file__).resolve().parents[2] / "bench" / "results" / "showcase_events.jsonl"


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def beats(home_id: str, witnesses: int, skip=(), building_id: str | None = "bldg-01", **over_by_k) -> list[dict]:
    """Heartbeats every 3 h for 48 h, the newest at CLOCK (k = 0). `skip` leaves out the k-th heartbeats;
    `over_by_k` maps a field to a function k -> value."""
    out = []
    for k in range(16):
        if k in skip:
            continue
        fields = {"witnesses_online": witnesses, "cpu_pct": 0.2, "mem_mb": 100.0}
        for name, fn in over_by_k.items():
            fields[name] = fn(k)
        out.append(heartbeat(home_id, iso(CLOCK - timedelta(hours=3 * k)), building_id=building_id, **fields))
    return out


def fleet_events() -> list[dict]:
    """Ten homes: three gateway-only, three with one node, four with two nodes. home-gap (one node) has sent nothing
    for 9 h, home-off (two nodes) reports 2 of 3 witnesses for the last 9 h, home-cpu (gateway only) reports 3.1% CPU."""
    ev: list[dict] = []
    ev += beats("home-gw1", 1) + beats("home-gw2", 1, building_id=None)
    ev += beats("home-cpu", 1, cpu_pct=lambda k: 3.1)
    ev += beats("home-n1a", 2) + beats("home-n1b", 2)
    ev += beats("home-gap", 2, skip=(0, 1, 2))
    ev += beats("home-n2a", 3) + beats("home-n2b", 3) + beats("home-n2c", 3)
    ev += beats("home-off", 3, witnesses_online=lambda k: 2 if k <= 3 else 3)
    return ev


def ingest(store, events: list[dict]) -> None:
    """Store events as delivered on time (received at their own ts), as the seed command does."""
    r = store.ingest(events, received_at=lambda e: e["ts"])
    assert not r.rejected


@pytest.fixture
def fleet(store):
    r = store.ingest(fleet_events(), received_at=lambda e: e["ts"])
    assert not r.rejected
    return store


def test_tiers():
    assert [tier_of(n) for n in (None, 0, 1, 2, 3, 4)] == [None, None, "gateway_only", "one_node", "two_nodes", "two_nodes"]


def test_fleet_counts_reasons_and_delivery(fleet):
    h = fleet_health(fleet, HealthSettings())
    assert h["fleet_clock"] == "2026-12-11T12:00:00Z"
    assert h["homes"] == {"total": 10, "healthy": 7, "degraded": 2, "stale": 1, "reporting": 9}
    issues = {i["home_id"]: i for i in h["issues"]}
    assert set(issues) == {"home-gap", "home-off", "home-cpu"}
    assert [i["home_id"] for i in h["issues"]][0] == "home-gap"  # stale homes first
    assert [r["code"] for r in issues["home-gap"]["reasons"]] == ["stale", "low_delivery"]
    assert issues["home-gap"]["status"] == "stale"
    assert issues["home-gap"]["reasons"][0]["since"] == "2026-12-11T03:00:00Z"
    off = issues["home-off"]
    assert off["status"] == "degraded" and [r["code"] for r in off["reasons"]] == ["witness_offline"]
    assert off["witnesses_online"] == 2 and off["witnesses_installed"] == 3
    assert off["reasons"][0]["since"] == "2026-12-11T03:00:00Z"
    assert off["tier_installed"] == "two_nodes" and off["tier_online"] == "one_node"
    assert [r["code"] for r in issues["home-cpu"]["reasons"]] == ["cpu_over_budget"]
    # delivery: received / expected over the last 24 h (8 expected per home at a 3 h interval)
    assert issues["home-gap"]["delivery_rate"] == pytest.approx(5 / 8, abs=0.005)
    d = h["heartbeat_delivery"]
    assert d["window_hours"] == 24 and d["received"] == 77 and d["expected"] == 80
    assert round(d["rate"], 2) == round(77 / 80, 2)
    assert d["rate_7d"]["expected"] >= d["expected"]


def test_degraded_reasons_count_only_degraded_homes(fleet):
    """The Health page's Degraded tile explains its count by reason. A stale home also misses heartbeats, but it
    is counted as stale, so it must not show up among the degraded homes' reasons."""
    h = fleet_health(fleet, HealthSettings())
    assert h["heartbeat_delivery"]["homes_below_min"] == 1  # home-gap, which is stale
    by = h["degraded_reasons"]
    assert by["witness_offline"] == 1 and by["cpu_over_budget"] == 1 and by["low_delivery"] == 0
    assert set(by) == {"witness_offline", "cpu_over_budget", "mem_over_budget", "low_delivery"}


def test_resources_against_budgets(fleet, monkeypatch):
    h = fleet_health(fleet, HealthSettings())
    res = h["resources"]
    assert res["budget_cpu_pct"] == 2.0 and res["budget_mem_mb"] == 128.0
    assert res["homes_over_budget"] == 1 and res["cpu_pct"]["max"] == 3.1 and res["cpu_pct"]["p50"] == 0.2
    assert "simulated gateways" in res["measurement_basis"] and "laptop" in res["measurement_basis"]
    monkeypatch.setenv("TWINSPOTTER_BUDGET_CPU_PCT", "4")
    monkeypatch.setenv("TWINSPOTTER_BUDGET_MEM_MB", "90")
    h = fleet_health(fleet, HealthSettings.from_env())
    assert h["resources"]["budget_cpu_pct"] == 4.0
    # every home now uses more memory than the budget; the stale home is judged on its last heartbeat too
    assert h["resources"]["homes_over_mem"] == 10 and h["resources"]["homes_over_cpu"] == 0


def test_settings_from_environment(monkeypatch):
    monkeypatch.setenv("TWINSPOTTER_HEARTBEAT_EXPECTED_S", "3600")
    monkeypatch.setenv("TWINSPOTTER_HEALTH_STALE_INTERVALS", "3")
    monkeypatch.setenv("TWINSPOTTER_HEALTH_MIN_DELIVERY", "not a number")
    s = HealthSettings.from_env()
    assert s.expected_heartbeat_s == 3600 and s.stale_intervals == 3 and s.min_delivery == 0.9
    assert s.stale_after_s == 3 * 3600


def test_coverage_posture_and_upgrade_argument(fleet):
    p = fleet_health(fleet, HealthSettings())["posture"]
    assert "simulation" in p["source"] and "A4" in p["attacker"]
    tiers = {t["tier"]: t for t in p["tiers"]}
    assert [t["reference_alarm_rate"] for t in p["tiers"]] == [0.853, 0.967, 0.987]
    assert {k: t["homes_installed"] for k, t in tiers.items()} == {"gateway_only": 3, "one_node": 3, "two_nodes": 4}
    # by witnesses online now: home-off counts as one node, the stale home is not counted
    assert {k: t["homes_online"] for k, t in tiers.items()} == {"gateway_only": 3, "one_node": 3, "two_nodes": 3}
    assert p["homes_not_reporting"] == 1
    up = {u["from_tier"]: u for u in p["upgrade"]}
    assert up["gateway_only"]["to_tier"] == "one_node" and up["gateway_only"]["homes"] == 3
    assert (up["gateway_only"]["from_rate"], up["gateway_only"]["to_rate"]) == (0.853, 0.967)
    assert up["one_node"]["homes"] == 3 and up["one_node"]["to_rate"] == 0.987
    assert p["homes_that_would_gain"] == 6
    assert sorted(up["gateway_only"]["home_ids"]) == ["home-cpu", "home-gw1", "home-gw2"]
    assert [r["home_id"] for r in p["restore"]] == ["home-off"]


def test_delayed_delivery_is_reported_but_does_not_degrade(store):
    ingest(store, beats("home-a", 2))
    late = twin("home-a", iso(CLOCK - timedelta(hours=2)), witnesses_total=2)
    store.ingest([late], received_at=lambda e: iso(CLOCK - timedelta(hours=2) + timedelta(minutes=40)))
    h = fleet_health(store, HealthSettings())
    assert h["homes"]["healthy"] == 1
    (row,) = h["issues"]
    assert row["status"] == "healthy" and [r["code"] for r in row["reasons"]] == ["delayed_delivery"]
    assert row["delayed_events"] == 1 and row["max_lag_s"] == 2400
    assert h["delivery"]["homes_with_delayed"] == 1


def test_incident_witnesses_total_sets_installed_size(store):
    ingest(store, beats("home-a", 2) + [twin("home-a", iso(CLOCK - timedelta(hours=30)), witnesses_total=3)])
    (row,) = fleet_health(store, HealthSettings())["issues"]
    assert row["witnesses_installed"] == 3 and row["reasons"][0]["code"] == "witness_offline"


def test_home_without_heartbeat_is_stale(store):
    ingest(store, beats("home-a", 2) + [twin("home-b", iso(CLOCK - timedelta(hours=1)))])
    h = fleet_health(store, HealthSettings())
    b = next(i for i in h["issues"] if i["home_id"] == "home-b")
    assert b["status"] == "stale" and b["reasons"][0]["code"] == "no_heartbeat" and b["delivery_rate"] is None


def test_home_health_marks_gaps(fleet):
    gap = home_health(fleet, HealthSettings(), "home-gap", window_hours=48)
    assert gap["status"] == "stale" and gap["tier_installed"] == "one_node"
    assert gap["reference_alarm_rate_installed"] == 0.967
    assert gap["gaps"] == [{"from": "2026-12-11T03:00:00Z", "to": None, "hours": 9.0, "open": True}]
    assert len(gap["series"]) == 13 and gap["series"][-1]["ts"] == "2026-12-11T03:00:00Z"
    ok = home_health(fleet, HealthSettings(), "home-n1a", window_hours=48)
    assert ok["gaps"] == [] and ok["status"] == "healthy" and ok["reasons"] == []
    with pytest.raises(KeyError):
        home_health(fleet, HealthSettings(), "home-nope")


def test_mid_series_gap(store):
    ingest(store, beats("home-a", 2, skip=(3, 4)))
    h = home_health(store, HealthSettings(), "home-a", window_hours=48)
    assert h["gaps"] == [{"from": "2026-12-10T21:00:00Z", "to": "2026-12-11T06:00:00Z", "hours": 9.0, "open": False}]
    assert [s["gap_before"] for s in h["series"]].count(True) == 1


def test_http_endpoints(fleet):
    with TestClient(create_app(fleet, mcp_http=False)) as c:
        body = c.get("/v1/fleet/health").json()
        assert body["homes"]["stale"] == 1 and body["simulated"] is False and body["simulated_issues"] == []
        assert c.get("/v1/fleet/health", params={"limit": 1}).json()["issues"][0]["home_id"] == "home-gap"
        assert c.get("/v1/fleet/health", params={"now": "nope"}).status_code == 422
        # an hour before the clock home-gap was still within two intervals of its last heartbeat
        earlier = c.get("/v1/fleet/health", params={"now": "2026-12-11T07:00:00Z"}).json()
        assert earlier["homes"]["stale"] == 0
        one = c.get("/v1/homes/home-off/health").json()
        assert one["status"] == "degraded" and one["window_hours"] == 168
        assert c.get("/v1/homes/home-nope/health").status_code == 404


@pytest.mark.anyio
async def test_mcp_fleet_health(fleet):
    async with Client(build_server(fleet), raise_exceptions=True) as c:
        r = await c.call_tool("fleet_health", {})
        data = r.structured_content
        assert data["homes"]["stale"] == 1 and data["posture"]["homes_that_would_gain"] == 6
        r = await c.call_tool("fleet_health", {"home_id": "home-off"})
        assert r.structured_content["status"] == "degraded" and "series" not in r.structured_content
        r = await c.call_tool("fleet_health", {"home_id": "home-nope"})
        assert r.is_error


# ---- scripted issues in the replay ----------------------------------------------------------------------------


def replay_timeline() -> list[dict]:
    """A week of 3-hourly heartbeats for eight homes of each tier, phases spread over the 3 h."""
    origin = datetime(2026, 12, 4, tzinfo=timezone.utc)
    out = []
    for tier in (1, 2, 3):
        for n in range(8):
            for k in range(56):
                out.append(heartbeat(f"home-{tier}{n}", iso(origin + timedelta(hours=3 * k, minutes=30 + 20 * n)),
                                     witnesses_online=tier, cpu_pct=0.2, mem_mb=100.0, frames_processed=3000))
    # a home with an incident is never scripted
    out.append(twin("home-30", iso(origin + timedelta(hours=40)), witnesses_total=3))
    return out


def replay_settings(tmp_path, **over) -> ReplaySettings:
    base = dict(file=tmp_path / "x.jsonl", lead_hours=2.0, period_hours=168.0, retention_hours=192.0,
                health_issues=True)
    base.update(over)
    return ReplaySettings(**base)


def test_plan_is_deterministic_and_spares_homes_with_incidents(store, tmp_path):
    r = Replay(store, replay_timeline(), replay_settings(tmp_path))
    kinds = [i.kind for i in r.health_issues]
    assert kinds == ["witness_offline", "witness_offline", "witness_offline", "heartbeat_gap", "cpu_over_budget"]
    homes = [i.home_id for i in r.health_issues]
    assert len(set(homes)) == 5 and "home-30" not in homes
    assert all(h.startswith("home-3") for h in homes[:3]) and homes[3].startswith("home-2") and homes[4].startswith("home-1")
    again = Replay(store, replay_timeline(), replay_settings(tmp_path))
    assert again.health_issues == r.health_issues
    assert Replay(store, replay_timeline(), replay_settings(tmp_path, health_issues=False)).health_issues == []
    st = r.status()["health_issues"]
    assert all(s["simulated"] and "scripted" in s["note"] for s in st)


def test_apply_rewrites_only_heartbeats_in_the_window(store, tmp_path):
    r = Replay(store, replay_timeline(), replay_settings(tmp_path, health_issues=False))
    issues = plan_health_issues(r.timeline, r.period)
    out = apply_health_issues(r.timeline, issues)
    gap = next(i for i in issues if i.kind == "heartbeat_gap")
    assert len(r.timeline) - len(out) == sum(1 for off, ev in r.timeline if gap.holds(ev, off))
    off = next(i for i in issues if i.kind == "witness_offline")
    rewritten = [ev for o, ev in out if off.holds(ev, o)]
    assert rewritten and all(ev["witnesses_online"] == 2 and ev["frames_processed"] == 2000 for ev in rewritten)
    assert all(ev["witnesses_online"] == 3 for o, ev in out if ev["home_id"] == off.home_id and not off.holds(ev, o))
    cpu = next(i for i in issues if i.kind == "cpu_over_budget")
    assert {ev["cpu_pct"] for o, ev in out if cpu.holds(ev, o)} == {3.1}
    # the source events are not modified in place
    assert all(ev["witnesses_online"] == 3 for o, ev in r.timeline if ev["home_id"] == off.home_id)


def test_fresh_replay_opens_with_issues(store, tmp_path):
    now = datetime(2027, 3, 1, 12, tzinfo=timezone.utc).timestamp()
    r = Replay(store, replay_timeline(), replay_settings(tmp_path), clock=lambda: now)
    r.seed(now)
    h = fleet_health(store, HealthSettings(), simulated_issues=r.status()["health_issues"])
    codes = {(i["home_id"], r_["code"]) for i in h["issues"] for r_ in i["reasons"]}
    by_kind = {i.kind: [x.home_id for x in r.health_issues if x.kind == i.kind] for i in r.health_issues}
    assert {(hid, "witness_offline") for hid in by_kind["witness_offline"][:2]} <= codes
    assert (by_kind["heartbeat_gap"][0], "stale") in codes
    assert (by_kind["cpu_over_budget"][0], "cpu_over_budget") in codes
    assert h["homes"]["stale"] == 1 and h["homes"]["degraded"] == 3
    assert len(h["simulated_issues"]) == 5


@pytest.mark.skipif(not SHOWCASE.exists(), reason="showcase file not present")
def test_showcase_replay_is_not_all_green(store, tmp_path):
    now = datetime(2027, 3, 1, 12, tzinfo=timezone.utc).timestamp()
    s = replay_settings(tmp_path, file=SHOWCASE, wan_outages=3)
    r = Replay(store, load_events(SHOWCASE), s, clock=lambda: now)
    r.seed(now)
    h = fleet_health(store, HealthSettings())
    assert h["homes"]["total"] == 134 and h["homes"]["stale"] == 1 and h["homes"]["degraded"] >= 3
    tiers = {t["tier"]: t["homes_installed"] for t in h["posture"]["tiers"]}
    assert tiers == {"gateway_only": 11, "one_node": 25, "two_nodes": 98}
    assert h["posture"]["homes_that_would_gain"] == 36
    assert h["resources"]["homes_over_budget"] == 1
