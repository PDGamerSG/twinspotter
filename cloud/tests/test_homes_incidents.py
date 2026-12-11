"""Homes, home detail, incidents and fleet summary."""

from __future__ import annotations

import factories as f


def test_homes_list_from_sample(seeded):
    homes = {h["home_id"]: h for h in seeded.get("/v1/homes").json()["homes"]}
    assert set(homes) == {"home-0042", "home-0043"}
    h42 = homes["home-0042"]
    assert h42["building_id"] == "bldg-07"
    assert h42["readiness_score"] == 62
    assert h42["security_mode"] == "WPA3-transition"
    assert h42["incident_count"] == 2
    assert h42["open_incidents"] == 2
    assert h42["status"] == "critical"
    assert h42["witnesses_online"] == 2
    assert h42["last_seen"] == "2026-12-11T10:20:11Z"
    assert h42["open_notices"] == 0
    # Sample event 02 is a twin with its own BSSID and severity warning: a notice to confirm.
    h43 = homes["home-0043"]
    assert h43["readiness_score"] is None
    assert h43["status"] == "notice"
    assert h43["open_incidents"] == 0
    assert h43["open_notices"] == 1
    assert h43["incident_count"] == 1


def test_home_detail(seeded):
    r = seeded.get("/v1/homes/home-0042")
    assert r.status_code == 200
    d = r.json()
    assert d["home_id"] == "home-0042"
    assert d["readiness"]["home_score"] == 62
    assert len(d["readiness"]["devices"]) == 3
    assert [i["type"] for i in d["incidents"]] == ["downgrade_attempt", "twin_detected"]  # newest first
    assert d["heartbeat"]["frames_processed"] == 182340
    assert d["campaign_ids"] and d["campaign_ids"][0].startswith("cmp-")


def test_home_detail_uses_latest_readiness_report(client):
    client.post(
        "/v1/events",
        json=[
            f.readiness(ts="2026-12-10T09:00:00Z", home_score=30),
            f.readiness(ts="2026-12-11T09:00:00Z", home_score=70),
            f.readiness(ts="2026-12-09T09:00:00Z", home_score=10),
        ],
    )
    d = client.get("/v1/homes/home-0001").json()
    assert d["readiness"]["home_score"] == 70
    assert [p["home_score"] for p in d["readiness_history"]] == [10, 30, 70]


def test_unknown_home_is_404(seeded):
    assert seeded.get("/v1/homes/home-9999").status_code == 404


def test_incident_filters(seeded):
    def ids(**params):
        r = seeded.get("/v1/incidents", params=params)
        assert r.status_code == 200, r.text
        return [i["event_id"][-2:] for i in r.json()["incidents"]]

    assert ids() == ["03", "02", "01"]
    assert ids(home_id="home-0043") == ["02"]
    assert ids(type="downgrade_attempt") == ["03"]
    assert ids(severity="critical") == ["03", "01"]
    assert ids(min_severity="warning") == ["03", "02", "01"]
    assert ids(attacker_fp="fp-9c41d2a7") == ["03", "02", "01"]
    assert ids(building_id="bldg-07", since="2026-12-11T10:16:00Z") == ["03", "02"]
    assert ids(until="2026-12-11T10:16:00Z") == ["01"]
    assert ids(limit=1) == ["03"]
    assert ids(kind="notice") == ["02"]
    assert ids(kind="alarm") == ["03", "01"]
    assert ids(kind="warning") == []


def test_incidents_carry_their_kind(seeded):
    kinds = {i["event_id"][-2:]: i["kind"] for i in seeded.get("/v1/incidents").json()["incidents"]}
    assert kinds == {"01": "alarm", "02": "notice", "03": "alarm"}


def test_incident_kind_filter_rejects_unknown_value(seeded):
    assert seeded.get("/v1/incidents", params={"kind": "panic"}).status_code == 422


def test_incident_filter_rejects_bad_type(seeded):
    assert seeded.get("/v1/incidents", params={"type": "heartbeat"}).status_code == 422


def test_open_incidents_use_fleet_clock(client):
    client.post(
        "/v1/events",
        json=[
            f.twin(home_id="home-0001", ts="2026-12-01T10:00:00Z"),
            f.heartbeat(home_id="home-0002", ts="2026-12-11T10:00:00Z"),
        ],
    )
    homes = {h["home_id"]: h for h in client.get("/v1/homes").json()["homes"]}
    assert homes["home-0001"]["incident_count"] == 1
    assert homes["home-0001"]["open_incidents"] == 0
    assert homes["home-0001"]["status"] == "ok"


def test_fleet_summary(seeded):
    s = seeded.get("/v1/fleet/summary").json()
    assert s["fleet_clock"] == "2026-12-11T10:20:11Z"
    assert s["homes_total"] == 2
    assert s["homes_protected"] == 2
    assert s["open_incidents"] == 2  # alarms and warnings; notices are counted separately
    assert s["open_critical"] == 2
    assert s["open_warning"] == 0
    assert s["open_notices"] == 1
    assert s["homes_with_open_incidents"] == 1
    assert s["homes_to_confirm"] == 1
    assert s["active_campaigns"] == 1
    assert s["active_unconfirmed_campaigns"] == 0
    assert s["buildings"] == 1


def test_health(client):
    assert client.get("/v1/health").json()["status"] == "ok"
