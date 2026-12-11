"""Fleet readiness: score distribution and ranking of device models that block WPA3-only."""

from __future__ import annotations

import factories as f


def readiness(client):
    r = client.get("/v1/fleet/readiness")
    assert r.status_code == 200, r.text
    return r.json()


def test_sample_distribution(seeded):
    d = readiness(seeded)
    assert d["homes_with_report"] == 1
    buckets = {b["range"]: b["homes"] for b in d["distribution"]}
    assert buckets == {"0-19": 0, "20-39": 0, "40-59": 0, "60-79": 1, "80-100": 0}
    assert d["median_score"] == 62
    assert d["homes_ready_for_wpa3_only"] == 0
    assert d["security_modes"] == {"WPA2": 0, "WPA3-transition": 1, "WPA3": 0}
    assert d["device_verdicts"] == {"wpa3_ready": 1, "needs_transition": 1, "legacy": 1}
    models = [(m["vendor"], m["model_hint"]) for m in d["blocking_models"]]
    assert ("Samsung", "Galaxy S24") not in models
    assert set(models) == {("Espressif", "smart plug"), ("Intel", "laptop AX201")}


def test_only_latest_report_per_home_counts(client):
    client.post(
        "/v1/events",
        json=[
            f.readiness(ts="2026-12-10T09:00:00Z", home_score=10, devices=[f.device("Tuya", "bulb", "legacy")]),
            f.readiness(ts="2026-12-11T09:00:00Z", home_score=95, devices=[f.device("Apple", "iPhone 15", "wpa3_ready")]),
        ],
    )
    d = readiness(client)
    assert d["homes_with_report"] == 1
    assert d["median_score"] == 95
    assert d["blocking_models"] == []
    assert d["homes_ready_for_wpa3_only"] == 1


def test_blocking_models_are_ranked_by_homes_blocked(client):
    plug = lambda: f.device("Espressif", "smart plug", "legacy", wifi_gen=4)  # noqa: E731
    echo = lambda: f.device("Amazon", "Echo Dot 3", "needs_transition")  # noqa: E731
    cam = lambda: f.device("Hikvision", "camera", "legacy", wifi_gen=4)  # noqa: E731
    events = [
        # home 1: two plugs and an echo
        f.readiness(home_id="home-0001", devices=[plug(), plug(), echo()]),
        # home 2: plug only -> plug is the sole blocker
        f.readiness(home_id="home-0002", devices=[plug(), f.device("Apple", "iPhone 15", "wpa3_ready")]),
        # home 3: plug and camera
        f.readiness(home_id="home-0003", devices=[plug(), cam()]),
        # home 4: echo only -> echo is the sole blocker
        f.readiness(home_id="home-0004", devices=[echo()]),
    ]
    client.post("/v1/events", json=events)
    ranked = readiness(client)["blocking_models"]
    assert [(m["vendor"], m["model_hint"]) for m in ranked] == [
        ("Espressif", "smart plug"),
        ("Amazon", "Echo Dot 3"),
        ("Hikvision", "camera"),
    ]
    plug_row = ranked[0]
    assert plug_row["rank"] == 1
    assert plug_row["homes_blocked"] == 3
    assert plug_row["devices"] == 4
    assert plug_row["legacy"] == 4
    assert plug_row["needs_transition"] == 0
    assert plug_row["sole_blocker_homes"] == 1
    assert plug_row["wifi_gens"] == [4]
    assert plug_row["share_of_homes"] == 0.75
    echo_row = ranked[1]
    assert echo_row["homes_blocked"] == 2
    assert echo_row["sole_blocker_homes"] == 1
    assert echo_row["needs_transition"] == 2


def test_ranking_tie_breaks_by_devices_then_name(client):
    client.post(
        "/v1/events",
        json=[
            f.readiness(home_id="home-0001", devices=[f.device("Zeta", "a", "legacy"), f.device("Alpha", "b", "legacy")]),
            f.readiness(home_id="home-0002", devices=[f.device("Zeta", "a", "legacy")]),
            f.readiness(home_id="home-0003", devices=[f.device("Alpha", "b", "legacy")]),
            f.readiness(home_id="home-0004", devices=[f.device("Mid", "c", "legacy"), f.device("Mid", "c", "legacy")]),
        ],
    )
    ranked = readiness(client)["blocking_models"]
    # Alpha b and Zeta a both block 2 homes with 2 devices -> alphabetical; Mid c blocks 1 home.
    assert [m["vendor"] for m in ranked] == ["Alpha", "Zeta", "Mid"]


def test_limit_parameter(client):
    client.post(
        "/v1/events",
        json=[f.readiness(home_id="home-0001", devices=[f.device(f"V{i}", "m", "legacy") for i in range(5)])],
    )
    assert len(client.get("/v1/fleet/readiness", params={"limit": 2}).json()["blocking_models"]) == 2


def test_empty_fleet(client):
    d = readiness(client)
    assert d["homes_with_report"] == 0
    assert d["median_score"] is None
    assert d["blocking_models"] == []
