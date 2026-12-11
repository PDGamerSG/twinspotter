"""Migration what-if: per-device rules for each target configuration, the home and fleet endpoints."""

from __future__ import annotations

import pytest

import factories as f
from twinspotter_cloud.whatif import TARGETS, classify_device, fleet_whatif, home_whatif

ALL = {k: True for k in f.READY_CAPS}
NONE = {k: False for k in f.READY_CAPS}

# The six synthetic profiles of the acceptance check.
PROFILES = {
    "legacy_plug": dict(wifi_gen=4, caps=dict(NONE), verdict="legacy"),
    "wpa3_phone_no_ext_key": dict(
        wifi_gen=6,
        caps={**NONE, "pmf_capable": True, "pmf_required": True, "sae": True, "h2e": True, "beacon_protection": True},
        verdict="wpa3_ready",
    ),
    "wifi7_phone_full": dict(wifi_gen=7, caps=dict(ALL), verdict="wpa3_ready"),
    "wifi7_no_gcmp256": dict(wifi_gen=7, caps={**ALL, "gcmp256": False}, verdict="wpa3_ready"),
    "wpa3_no_pmf": dict(wifi_gen=6, caps={**NONE, "sae": True, "h2e": True}, verdict="needs_transition"),
    "wpa2_with_pmf": dict(wifi_gen=5, caps={**NONE, "pmf_capable": True}, verdict="legacy"),
}

# Expected status per target for a home that runs WPA3 transition mode today.
EXPECTED = {
    "legacy_plug": dict(
        current="degraded", wpa3_transition="degraded", wpa3_compatibility="degraded", wpa3_only="blocked",
        wifi7_mlo="blocked",
    ),
    "wpa3_phone_no_ext_key": dict(
        current="fine", wpa3_transition="fine", wpa3_compatibility="degraded", wpa3_only="fine", wifi7_mlo="fine",
    ),
    "wifi7_phone_full": dict(
        current="fine", wpa3_transition="fine", wpa3_compatibility="degraded", wpa3_only="fine", wifi7_mlo="fine",
    ),
    "wifi7_no_gcmp256": dict(
        current="fine", wpa3_transition="fine", wpa3_compatibility="degraded", wpa3_only="fine",
        wifi7_mlo="degraded",
    ),
    "wpa3_no_pmf": dict(
        current="degraded", wpa3_transition="degraded", wpa3_compatibility="degraded", wpa3_only="blocked",
        wifi7_mlo="blocked",
    ),
    "wpa2_with_pmf": dict(
        current="degraded", wpa3_transition="degraded", wpa3_compatibility="degraded", wpa3_only="blocked",
        wifi7_mlo="blocked",
    ),
}


def dev(name: str, vendor: str = "Acme") -> dict:
    p = PROFILES[name]
    return {"device_id": f"dev-{name}", "vendor": vendor, "model_hint": name, **p}


@pytest.mark.parametrize("name", sorted(PROFILES))
@pytest.mark.parametrize("target", TARGETS)
def test_six_profiles(name, target):
    r = classify_device(dev(name), target, "WPA3-transition")
    assert r["status"] == EXPECTED[name][target], r
    assert r["reason"]
    assert r["confidence"] in ("high", "medium", "low")


def test_blocked_devices_name_the_missing_capability():
    r = classify_device(dev("legacy_plug"), "wpa3_only", "WPA3-transition")
    assert r["missing"] == ["sae", "pmf_capable"]
    assert r["confidence"] == "high"
    r = classify_device(dev("wpa3_no_pmf"), "wpa3_only", "WPA3-transition")
    assert r["missing"] == ["pmf_capable"]


def test_wifi7_degraded_lists_the_missing_wifi7_capabilities():
    r = classify_device(dev("wifi7_no_gcmp256"), "wifi7_mlo", "WPA3-transition")
    assert r["missing"] == ["gcmp256"]
    assert "multi-link" in r["reason"]
    r = classify_device(dev("wifi7_phone_full"), "wifi7_mlo", "WPA3-transition")
    assert r["missing"] == []


def test_compatibility_mode_says_rsn_override_support_is_unknown():
    r = classify_device(dev("wpa3_phone_no_ext_key"), "wpa3_compatibility", "WPA3-transition")
    assert r["confidence"] == "low"
    assert "RSN Override" in r["reason"]


def test_sae_is_not_visible_in_a_wpa2_home():
    """A WPA2-only network offers no SAE, so the association request cannot show SAE support."""
    r = classify_device(dev("wpa2_with_pmf"), "wpa3_only", "WPA2")
    assert r["status"] == "blocked"
    assert r["confidence"] == "low"
    assert any("not visible" in n for n in r["notes"])


def test_needs_transition_device_with_pmf_capability_is_fine_for_wpa3_only():
    d = {"device_id": "dev-x", "vendor": "Intel", "model_hint": "AX201", "wifi_gen": 6,
         "caps": dict(f.TRANSITION_CAPS), "verdict": "needs_transition"}
    r = classify_device(d, "wpa3_only", "WPA3-transition")
    assert r["status"] == "fine"
    assert any("needs_transition" in n for n in r["notes"])


def test_current_target_uses_the_home_mode():
    wpa2 = classify_device(dev("legacy_plug"), "current", "WPA2")
    assert wpa2["status"] == "fine"
    only = classify_device(dev("wifi7_no_gcmp256"), "current", "WPA3")
    assert only["status"] == "fine"


def mixed_home(home_id="home-0001", mode="WPA3-transition", names=None):
    names = names or ["legacy_plug", "wpa3_phone_no_ext_key", "wifi7_no_gcmp256"]
    return f.readiness(home_id=home_id, security_mode=mode, devices=[dev(n) for n in names])


def test_home_whatif_summary(store):
    store.ingest([mixed_home()])
    w = home_whatif(store, "home-0001")
    assert w["available"] is True
    assert w["simulated"] is True
    by = {t["target"]: t for t in w["targets"]}
    assert list(by) == list(TARGETS)
    assert by["wpa3_only"]["summary"] == {"fine": 2, "degraded": 0, "blocked": 1, "uncertain": 0}
    assert by["wpa3_only"]["can_move"] is False
    assert by["wpa3_compatibility"]["can_move"] is True
    assert by["wpa3_compatibility"]["summary"]["uncertain"] >= 2
    assert by["current"]["tr181_mode_enabled"] == "WPA3-Personal-Transition"
    assert by["wpa3_transition"]["is_current"] is True
    assert by["wifi7_mlo"]["summary"]["degraded"] == 1
    for t in w["targets"]:
        assert len(t["devices"]) == 3
    assert w["sources"]


def test_home_whatif_without_report(store):
    store.ingest([f.heartbeat(home_id="home-0009")])
    w = home_whatif(store, "home-0009")
    assert w["available"] is False


def test_fleet_totals_equal_the_sum_of_home_results(store):
    store.ingest([
        mixed_home("home-0001"),
        mixed_home("home-0002", names=["wpa3_phone_no_ext_key", "wifi7_phone_full"]),
        mixed_home("home-0003", mode="WPA2", names=["wpa2_with_pmf", "legacy_plug"]),
        mixed_home("home-0004", mode="WPA3", names=["wifi7_no_gcmp256"]),
    ])
    fleet = fleet_whatif(store)
    assert fleet["homes_evaluated"] == 4
    homes = [home_whatif(store, h) for h in ("home-0001", "home-0002", "home-0003", "home-0004")]
    for ft in fleet["targets"]:
        per_home = [next(t for t in h["targets"] if t["target"] == ft["target"]) for h in homes]
        assert ft["homes_ready"] == sum(1 for t in per_home if t["summary"]["blocked"] == 0)
        for status in ("fine", "degraded", "blocked"):
            assert ft["devices"][status] == sum(t["summary"][status] for t in per_home)
    by = {t["target"]: t for t in fleet["targets"]}
    assert by["wpa3_only"]["homes_ready"] == 2
    assert by["wpa3_compatibility"]["homes_ready"] == 4
    # RSN Override support is unknown for the five WPA3-capable devices; the four without SAE are medium
    assert by["wpa3_compatibility"]["devices_low_confidence"] == 5
    top = by["wpa3_only"]["blocking_models"][0]
    assert (top["vendor"], top["model_hint"]) == ("Acme", "legacy_plug")
    assert top["homes"] == 2
    assert top["missing"]["sae"] == 2
    # home-0003 is WPA2: its blockers are only low-confidence (SAE not visible)
    assert by["wpa3_only"]["homes_blocked_low_confidence_only"] == 1
    assert by["wpa3_only"]["homes_already_on"] == 1


def test_whatif_endpoints(client):
    client.post("/v1/events", json=[mixed_home()])
    r = client.get("/v1/homes/home-0001/whatif")
    assert r.status_code == 200, r.text
    assert {t["target"] for t in r.json()["targets"]} == set(TARGETS)
    assert client.get("/v1/homes/nope/whatif").status_code == 404
    r = client.get("/v1/fleet/whatif?limit=3")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["homes_evaluated"] == 1
    assert all(len(t["blocking_models"]) <= 3 for t in body["targets"])
    assert body["rules"]
