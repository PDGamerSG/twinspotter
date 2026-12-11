"""Buildings view and the weekly operator report: per-building counts, the roster and order of sightings of one
building, and the weekly summary as JSON and CSV."""

from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from factories import heartbeat, twin
from twinspotter_cloud.api import create_app
from twinspotter_cloud.buildings import build_router
from twinspotter_cloud.queries import Queries

CLOCK = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def ago(**kw) -> str:
    return iso(CLOCK - timedelta(**kw))


def beats(home_id: str, building_id: str | None, witnesses: int, online=None) -> list[dict]:
    """Heartbeats every 3 h for 48 h, the newest at CLOCK. `online(k)` overrides witnesses_online of the k-th."""
    return [
        heartbeat(home_id, ago(hours=3 * k), building_id=building_id,
                  witnesses_online=online(k) if online else witnesses, cpu_pct=0.2, mem_mb=100.0)
        for k in range(16)
    ]


NOTICE = dict(severity="warning", bssid_cloned=False, subject_bssid="66:55:44:33:22:11", ssid="Test_Home",
              evidence=[{"check": "new_same_ssid_bssid", "witness_id": "gw", "observed": "new BSSID",
                         "expected": "own BSSIDs only", "weight": 0.5}])


def fleet_events() -> tuple[list[dict], dict[str, dict]]:
    """bldg-01: home-a (gateway alone), home-b (+1 node), home-c (+2 nodes, one witness offline for 9 h).
    bldg-02: home-d (+2 nodes). home-e has no building.
    Campaign fp-1 is seen by home-b (2 h ago), home-a (1 h ago) and home-d (30 min ago). home-c has a notice 3 h ago.
    home-a has an older alarm (fp-3) five days ago, outside the 24 h window but inside the week."""
    ev: list[dict] = []
    ev += beats("home-a", "bldg-01", 1)
    ev += beats("home-b", "bldg-01", 2)
    ev += beats("home-c", "bldg-01", 3, online=lambda k: 2 if k <= 3 else 3)
    ev += beats("home-d", "bldg-02", 3)
    ev += beats("home-e", None, 1)
    named = {
        "b1": twin("home-b", ago(hours=2), attacker_fp="fp-1", building_id="bldg-01", witnesses_total=2),
        "a1": twin("home-a", ago(hours=1), attacker_fp="fp-1", building_id="bldg-01", witnesses_total=1),
        "d1": twin("home-d", ago(minutes=30), attacker_fp="fp-1", building_id="bldg-02", witnesses_total=3),
        "c_notice": twin("home-c", ago(hours=3), attacker_fp="fp-2", building_id="bldg-01", witnesses_total=3,
                         **NOTICE),
        "a_old": twin("home-a", ago(days=5), attacker_fp="fp-3", building_id="bldg-01", witnesses_total=1),
    }
    return ev + list(named.values()), named


@pytest.fixture
def fleet(store):
    events, named = fleet_events()
    late = named["a1"]["event_id"]

    def received(e):  # one event reached the service 10 min late; the rest on time
        ts = datetime.strptime(e["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        return iso(ts + timedelta(minutes=10)) if e["event_id"] == late else e["ts"]

    r = store.ingest(events, received_at=received)
    assert not r.rejected
    return named


@pytest.fixture
def api(store, fleet) -> TestClient:
    return TestClient(create_app(store, read_only=False, mcp_http=False))


def by_id(rows: list[dict], key: str = "building_id") -> dict[str, dict]:
    return {r[key]: r for r in rows}


# ---- GET /v1/buildings ------------------------------------------------------------------------------------------


def test_buildings_list_counts(api):
    r = api.get("/v1/buildings")
    assert r.status_code == 200
    body = r.json()
    assert body["fleet_clock"] == iso(CLOCK)
    assert body["homes_without_building"] == 1
    rows = by_id(body["buildings"])
    assert list(rows) == ["bldg-01", "bldg-02"]
    b1 = rows["bldg-01"]
    assert b1["homes"] == 3
    assert b1["status"] == {"critical": 2, "warning": 0, "notice": 1, "info": 0, "ok": 0}
    assert (b1["alarms_24h"], b1["alarms_7d"]) == (2, 3)
    assert (b1["notices_24h"], b1["notices_7d"]) == (1, 1)
    assert b1["campaigns_active"] == 1 and len(b1["campaign_ids_active"]) == 1
    assert b1["tiers_installed"] == {"gateway_only": 1, "one_node": 1, "two_nodes": 1, "unknown": 0}
    # home-c reports 2 of its 3 witnesses now, so it covers as gateway + 1 node
    assert b1["tiers_online"] == {"gateway_only": 1, "one_node": 2, "two_nodes": 0, "not_reporting": 0}
    assert b1["health"] == {"healthy": 2, "degraded": 1, "stale": 0}
    b2 = rows["bldg-02"]
    assert b2["homes"] == 1 and b2["status"]["critical"] == 1
    assert b2["campaign_ids_active"] == b1["campaign_ids_active"]


def test_buildings_status_follows_triage(api, fleet):
    """The status counts use the fleet page's rule, so resolving an alarm changes them."""
    for key in ("a1", "a_old"):
        assert api.post(f"/v1/incidents/{fleet[key]['event_id']}/triage", json={"state": "resolved"}).status_code == 200
    b1 = by_id(api.get("/v1/buildings").json()["buildings"])["bldg-01"]
    assert b1["status"]["critical"] == 1 and b1["status"]["ok"] == 1


def test_buildings_empty_store(client):
    body = client.get("/v1/buildings").json()
    assert body["buildings"] == [] and body["homes_without_building"] == 0


# ---- GET /v1/buildings/{id} -------------------------------------------------------------------------------------


def test_building_roster(api):
    r = api.get("/v1/buildings/bldg-01")
    assert r.status_code == 200
    body = r.json()
    assert body["building_id"] == "bldg-01"
    assert body["roster_order"] == "home_id"
    roster = by_id(body["roster"], "home_id")
    assert [h["home_id"] for h in body["roster"]] == ["home-a", "home-b", "home-c"]
    a, c = roster["home-a"], roster["home-c"]
    assert a["status"] == "critical" and a["open_alarms"] == 1 and a["open_notices"] == 0
    assert a["tier_installed"] == "gateway_only"
    assert (a["witnesses_online"], a["witnesses_total"]) == (1, 1)
    assert a["last_incident_kind"] == "alarm" and a["last_incident_ts"] == ago(hours=1)
    assert a["last_event_ts"] == iso(CLOCK) and a["last_event_type"] == "heartbeat" and a["last_event_kind"] is None
    assert c["status"] == "notice" and c["open_notices"] == 1 and c["open_alarms"] == 0
    assert (c["witnesses_online"], c["witnesses_total"]) == (2, 3)
    assert c["health_status"] == "degraded"
    assert body["summary"]["homes"] == 3


def test_building_order_of_sightings(api):
    body = api.get("/v1/buildings/bldg-01").json()
    assert len(body["sightings"]) == 1  # the fp-2 and fp-3 sightings are one home each: not campaigns
    s = body["sightings"][0]
    assert s["attacker_fp"] == "fp-1"
    assert s["active"] is True and s["confirmed"] is True
    assert (s["home_count"], s["homes_in_building"], s["homes_elsewhere"]) == (3, 2, 1)
    assert [(o["rank"], o["home_id"]) for o in s["order"]] == [(1, "home-b"), (2, "home-a")]
    assert s["order"][0]["first_seen"] == ago(hours=2)
    assert [o["offset_s"] for o in s["order"]] == [0, 3600]
    other = api.get("/v1/buildings/bldg-02").json()["sightings"][0]
    assert [o["home_id"] for o in other["order"]] == ["home-d"] and other["homes_elsewhere"] == 2


def test_building_unknown_is_404(api):
    assert api.get("/v1/buildings/bldg-99").status_code == 404


# ---- GET /v1/reports/weekly -------------------------------------------------------------------------------------


def test_weekly_report_json(api, fleet):
    assert api.post(f"/v1/incidents/{fleet['a_old']['event_id']}/triage", json={"state": "resolved"}).status_code == 200
    assert api.post(f"/v1/incidents/{fleet['b1']['event_id']}/triage", json={"state": "acknowledged"}).status_code == 200
    r = api.get("/v1/reports/weekly")
    assert r.status_code == 200
    body = r.json()
    assert body["data_source"] == "ingested"
    assert body["simulated"] is False
    assert body["week_end"] == iso(CLOCK) and body["week_start"] == ago(days=7)
    rows = by_id(body["buildings"])
    b1 = rows["bldg-01"]
    assert b1["incidents"] == {"alarms": 3, "warnings": 0, "notices": 1}
    assert b1["alarms_by_check"] == {"rssi_geometry": 3}
    assert b1["notices_by_check"] == {"new_same_ssid_bssid": 1}
    assert b1["triage"] == {"open": 2, "acknowledged": 1, "resolved": 1, "known_neighbour": 0}
    degraded = b1["witness_health"]["degraded_this_week"]
    assert [d["home_id"] for d in degraded] == ["home-c"]
    assert degraded[0]["to"] == "degraded" and degraded[0]["from"] == "not_reporting"
    assert degraded[0]["reasons"] == ["witness_offline"]
    assert b1["witness_health"]["now"] == {"healthy": 2, "degraded": 1, "stale": 0}
    d = b1["delivery"]
    assert d["median_lag_s"] == 0 and d["delayed_events"] == 1 and d["max_lag_s"] == 600
    assert rows["bldg-02"]["incidents"]["alarms"] == 1


def test_weekly_report_household_answers(api, fleet):
    eid = fleet["c_notice"]["event_id"]
    issued = api.post(f"/v1/incidents/{eid}/household")
    assert issued.status_code == 200, issued.text
    answered = api.post(f"/v1/household/{issued.json()['token']}/answer", json={"answer": "yes_known"})
    assert answered.status_code == 200, answered.text
    b1 = by_id(api.get("/v1/reports/weekly").json()["buildings"])["bldg-01"]
    hh = b1["household"]
    assert hh["asked"] == 1 and hh["answered"] == 1 and hh["yes_known"] == 1 and hh["no_not_ours"] == 0
    assert b1["triage"]["known_neighbour"] == 1


def test_weekly_report_one_building(api):
    body = api.get("/v1/reports/weekly", params={"building_id": "bldg-02"}).json()
    assert body["building_id"] == "bldg-02"
    assert [b["building_id"] for b in body["buildings"]] == ["bldg-02"]
    assert api.get("/v1/reports/weekly", params={"building_id": "bldg-99"}).status_code == 404


def test_weekly_report_csv(api):
    r = api.get("/v1/reports/weekly", params={"format": "csv"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/csv")
    assert r.headers["content-disposition"].startswith("attachment; filename=")
    rows = list(csv.DictReader(io.StringIO(r.text)))
    header = r.text.splitlines()[0].split(",")
    assert header[0] == "data_source"
    assert "alarm_check_rssi_geometry" in header and "notice_check_new_same_ssid_bssid" in header
    assert [row["building_id"] for row in rows] == ["bldg-01", "bldg-02"]
    b1 = rows[0]
    assert b1["data_source"] == "ingested"
    assert (b1["alarms"], b1["notices"], b1["alarm_check_rssi_geometry"]) == ("3", "1", "3")
    assert b1["degraded_home_ids"] == "home-c"
    assert rows[1]["notice_check_new_same_ssid_bssid"] == "0"


def test_weekly_report_csv_one_building_and_bad_format(api):
    r = api.get("/v1/reports/weekly", params={"format": "csv", "building_id": "bldg-01"})
    assert "bldg-01" in r.headers["content-disposition"]
    assert len(list(csv.DictReader(io.StringIO(r.text)))) == 1
    assert api.get("/v1/reports/weekly", params={"format": "xml"}).status_code == 422


def test_simulated_source_is_labelled(store, fleet):
    """With a replay of simulated data the report says so: `note` in JSON, `data_source` in CSV."""
    app = FastAPI()
    app.include_router(build_router(store, lambda _r: Queries(store), replay=object()))
    c = TestClient(app)
    body = c.get("/v1/reports/weekly").json()
    assert body["data_source"] == "simulation" and body["simulated"] is True
    assert "simulat" in body["note"].lower()
    assert c.get("/v1/buildings").json()["simulated"] is True
    rows = list(csv.DictReader(io.StringIO(c.get("/v1/reports/weekly?format=csv").text)))
    assert {row["data_source"] for row in rows} == {"simulation"}


def test_weekly_report_csv_neutralises_formulas(store, fleet):
    """Building and home ids come from the gateways and can be any text. A cell starting with =, +, -, @, tab or
    carriage return is read as a formula by spreadsheet programs, so it is written with a leading apostrophe."""
    hostile_building = '=HYPERLINK("http://example.invalid","x")'
    ev = beats("-home-x", hostile_building, 3, online=lambda k: 2 if k <= 3 else 3)  # degraded, like home-c
    ev += beats("@home-y", "+bldg", 1)
    assert not store.ingest(ev, received_at=lambda e: e["ts"]).rejected
    c = TestClient(create_app(store, read_only=False, mcp_http=False))
    rows = by_id(list(csv.DictReader(io.StringIO(c.get("/v1/reports/weekly?format=csv").text))))
    assert "'" + hostile_building in rows
    assert rows["'" + hostile_building]["degraded_home_ids"] == "'-home-x"
    assert "'+bldg" in rows
    for row in rows.values():
        for value in row.values():
            assert not value or value[0] not in "=+-@\t\r", value
    # ordinary ids and numbers are untouched
    assert rows["bldg-01"]["degraded_home_ids"] == "home-c" and rows["bldg-01"]["alarms"] == "3"
    # JSON keeps the ids as they are
    body = c.get("/v1/reports/weekly").json()
    assert hostile_building in {b["building_id"] for b in body["buildings"]}
