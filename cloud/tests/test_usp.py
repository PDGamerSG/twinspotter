"""Dry-run rendering of a home's migration plan as TR-369 USP Set operations on TR-181 parameters."""

from __future__ import annotations

import re

import pytest

import factories as f
from twinspotter_cloud.usp import TR181_PARAMETERS, generic_path, render_plan, validate_operation
from twinspotter_cloud.whatif import TARGETS

FULL_PLAN = [
    {"step": 1, "action": "move_to_iot_network", "detail": "Move 1 legacy device (Espressif smart plug) to the IoT network"},
    {"step": 2, "action": "require_pmf", "detail": "Require protected management frames on the main network"},
    {"step": 3, "action": "set_wpa3_only", "detail": "Switch the main network to WPA3-only"},
    {"step": 4, "action": "enable_transition_disable", "detail": "Turn on Transition Disable"},
]


def report(plan=None, **over):
    return f.readiness(
        devices=[f.device("Espressif", "smart plug", "legacy", wifi_gen=4), f.device("Samsung", "S24", "wpa3_ready")],
        plan=plan if plan is not None else FULL_PLAN,
        **over,
    )


def ops_by_action(out):
    return {o["action"]: o for o in out["operations"]}


def test_plan_steps_map_to_tr181_parameters():
    out = render_plan(report(), allowlist=None)
    assert out["dry_run"] is True
    assert out["sent"] is False
    assert "nothing is sent" in out["message"].lower()
    ops = ops_by_action(out)
    assert ops["require_pmf"]["obj_path"] == "Device.WiFi.AccessPoint.1.Security."
    assert ops["require_pmf"]["param"] == "MFPConfig"
    assert ops["require_pmf"]["value"] == "Required"
    assert ops["set_wpa3_only"]["param"] == "ModeEnabled"
    assert ops["set_wpa3_only"]["value"] == "WPA3-Personal"
    assert ops["enable_transition_disable"]["param"] == "TransitionDisableIndication"
    assert ops["enable_transition_disable"]["value"] == "true"
    for o in out["operations"]:
        assert o["op"] == "Set"
        assert o["required"] is True
        assert o["step"] in (2, 3, 4)


def test_iot_move_is_a_manual_action():
    out = render_plan(report(), allowlist=None)
    assert "move_to_iot_network" not in ops_by_action(out)
    manual = {m["action"]: m for m in out["manual_actions"]}
    assert manual["move_to_iot_network"]["step"] == 1
    assert manual["move_to_iot_network"]["note"]


def test_usp_messages_follow_the_set_message_structure():
    out = render_plan(report(), allowlist=None)
    msgs = out["usp_messages"]
    assert len(msgs) == 3  # one Set per data-model step, in plan order
    for m in msgs:
        assert m["header"]["msg_type"] == "SET"
        assert m["header"]["msg_id"]
        s = m["body"]["request"]["set"]
        assert s["allow_partial"] is False
        for uo in s["update_objs"]:
            assert uo["obj_path"].startswith("Device.WiFi.AccessPoint.")
            for ps in uo["param_settings"]:
                assert set(ps) == {"param", "value", "required"}
                assert isinstance(ps["value"], str)


def test_every_path_is_a_known_tr181_parameter():
    seen = []
    for target in ("plan", *TARGETS):
        out = render_plan(report(security_mode="WPA2"), allowlist=None, target=target)
        for o in out["operations"]:
            validate_operation(o)
            seen.append(generic_path(o["obj_path"]) + o["param"])
    assert seen
    assert set(seen) <= set(TR181_PARAMETERS)


def test_unknown_parameter_fails_validation():
    with pytest.raises(ValueError):
        validate_operation({"obj_path": "Device.WiFi.AccessPoint.1.Security.", "param": "BeaconProtection", "value": "true"})
    with pytest.raises(ValueError):
        validate_operation({"obj_path": "Device.WiFi.AccessPoint.1.Security.", "param": "ModeEnabled", "value": "WPA4"})


def test_target_configurations():
    compat = render_plan(report(), allowlist=None, target="wpa3_compatibility")
    ops = {o["param"]: o["value"] for o in compat["operations"]}
    assert ops["ModeEnabled"] == "WPA3-Personal-Compatibility"
    assert ops["TransitionDisableIndication"] == "false"
    w7 = render_plan(report(), allowlist=None, target="wifi7_mlo")
    ops = {o["param"]: o["value"] for o in w7["operations"]}
    assert ops == {
        "ModeEnabled": "WPA3-Personal",
        "MFPConfig": "Required",
        "SAEGroupDependantHashEnable": "Transition",
        "EncryptionMode": "CCMP-128,GCMP-256",
    }
    assert any(m["action"] == "enable_beacon_protection" for m in w7["manual_actions"])
    current = render_plan(report(), allowlist=None, target="current")
    assert current["operations"] == []


def test_allowlist_is_carried_but_not_as_a_tr181_set():
    al = {"known_neighbours": ["9e:00:00:00:00:01"], "version": "abc", "updated_at": "2026-12-11T10:00:00Z"}
    out = render_plan(report(), allowlist=al)
    assert out["allowlist"]["known_neighbours"] == ["9e:00:00:00:00:01"]
    assert "no standard" in out["allowlist"]["delivery"].lower()
    assert all("known" not in o["param"].lower() for o in out["operations"])


def test_no_secret_values_are_rendered():
    out = render_plan(report(), allowlist=None)
    text = repr(out)
    assert not re.search(r"'param': '(KeyPassphrase|SAEPassphrase|PreSharedKey)'", text)


def test_plan_usp_endpoint(client):
    client.post("/v1/events", json=[report()])
    r = client.get("/v1/homes/home-0001/plan/usp")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["dry_run"] is True
    assert body["allowlist"]["known_neighbours"] == []
    assert client.get("/v1/homes/home-0001/plan/usp?target=wifi7_mlo").json()["target"] == "wifi7_mlo"
    assert client.get("/v1/homes/home-0001/plan/usp?target=bogus").status_code == 422
    assert client.get("/v1/homes/nope/plan/usp").status_code == 404
    r = client.get("/v1/homes/home-0001/plan/usp?access_point=3")
    assert r.json()["operations"][0]["obj_path"] == "Device.WiFi.AccessPoint.3.Security."


def test_plan_usp_endpoint_without_report(client):
    client.post("/v1/events", json=[f.heartbeat(home_id="home-0005")])
    r = client.get("/v1/homes/home-0005/plan/usp")
    assert r.status_code == 200
    assert r.json()["available"] is False
    assert r.json()["dry_run"] is True
