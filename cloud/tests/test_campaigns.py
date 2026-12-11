"""Campaigns: one attacker fingerprint seen by two or more homes inside a time window."""

from __future__ import annotations

import factories as f


def campaigns(client, **params):
    r = client.get("/v1/fleet/campaigns", params=params)
    assert r.status_code == 200, r.text
    return r.json()["campaigns"]


def test_sample_has_one_campaign(seeded):
    cs = campaigns(seeded)
    assert len(cs) == 1
    c = cs[0]
    assert c["attacker_fp"] == "fp-9c41d2a7"
    assert [h["home_id"] for h in c["homes"]] == ["home-0042", "home-0043"]
    assert c["buildings"] == ["bldg-07"]
    assert c["first_seen"] == "2026-12-11T10:15:30Z"
    assert c["last_seen"] == "2026-12-11T10:20:11Z"
    assert c["span_minutes"] == 4.7
    assert c["event_count"] == 3
    assert c["max_severity"] == "critical"
    assert c["max_score"] == 0.97
    assert c["active"] is True
    h42 = c["homes"][0]
    assert h42["events"] == 2
    assert h42["first_seen"] == "2026-12-11T10:15:30Z"
    assert set(h42["event_ids"]) == {
        "7b0c2c4e-3a51-4c7e-9d50-0f3a5c1e8a01",
        "7b0c2c4e-3a51-4c7e-9d50-0f3a5c1e8a03",
    }


def test_single_home_is_not_a_campaign(client):
    client.post(
        "/v1/events",
        json=[f.twin(home_id="home-0001", ts="2026-12-11T10:00:00Z"), f.twin(home_id="home-0001", ts="2026-12-11T11:00:00Z")],
    )
    assert campaigns(client) == []


def test_homes_outside_window_are_not_a_campaign(client):
    client.post(
        "/v1/events",
        json=[f.twin(home_id="home-0001", ts="2026-12-08T10:00:00Z"), f.twin(home_id="home-0002", ts="2026-12-11T10:00:00Z")],
    )
    assert campaigns(client) == []
    assert len(campaigns(client, window_hours=96)) == 1


def test_different_fingerprints_are_different_campaigns(client):
    client.post(
        "/v1/events",
        json=[
            f.twin(home_id="home-0001", attacker_fp="fp-1"),
            f.twin(home_id="home-0002", attacker_fp="fp-1"),
            f.twin(home_id="home-0003", attacker_fp="fp-2"),
            f.twin(home_id="home-0004", attacker_fp="fp-2", building_id=None),
        ],
    )
    cs = campaigns(client)
    assert sorted(c["attacker_fp"] for c in cs) == ["fp-1", "fp-2"]
    fp2 = next(c for c in cs if c["attacker_fp"] == "fp-2")
    assert fp2["buildings"] == ["bldg-01"]
    assert fp2["homes_without_building"] == 1


def test_gap_splits_one_fingerprint_into_two_campaigns(client):
    client.post(
        "/v1/events",
        json=[
            f.twin(home_id="home-0001", ts="2026-12-01T10:00:00Z"),
            f.twin(home_id="home-0002", ts="2026-12-01T11:00:00Z"),
            f.twin(home_id="home-0001", ts="2026-12-05T10:00:00Z"),
            f.twin(home_id="home-0003", ts="2026-12-05T12:00:00Z"),
        ],
    )
    cs = campaigns(client, window_hours=24)
    assert len(cs) == 2
    assert cs[0]["campaign_id"] != cs[1]["campaign_id"]
    # newest first
    assert [h["home_id"] for h in cs[0]["homes"]] == ["home-0001", "home-0003"]
    assert [h["home_id"] for h in cs[1]["homes"]] == ["home-0001", "home-0002"]


def test_min_homes_parameter(client):
    client.post(
        "/v1/events",
        json=[f.twin(home_id=f"home-000{i}", ts=f"2026-12-11T10:0{i}:00Z") for i in range(1, 3)],
    )
    assert len(campaigns(client, min_homes=2)) == 1
    assert campaigns(client, min_homes=3) == []


def test_campaign_is_inactive_when_old_relative_to_fleet_clock(client):
    client.post(
        "/v1/events",
        json=[
            f.twin(home_id="home-0001", ts="2026-12-01T10:00:00Z"),
            f.twin(home_id="home-0002", ts="2026-12-01T10:30:00Z"),
            f.heartbeat(home_id="home-0003", ts="2026-12-11T10:00:00Z"),
        ],
    )
    (c,) = campaigns(client)
    assert c["active"] is False
    assert campaigns(client, active_only=True) == []


def test_campaign_id_is_stable(client):
    evs = [f.twin(home_id="home-0001"), f.twin(home_id="home-0002")]
    client.post("/v1/events", json=evs)
    a = campaigns(client)[0]["campaign_id"]
    b = campaigns(client)[0]["campaign_id"]
    assert a == b


def test_bad_window_is_rejected(client):
    assert client.get("/v1/fleet/campaigns", params={"window_hours": 0}).status_code == 422
