"""A home's migration plan as a dry-run list of TR-369 USP Set operations on TR-181 parameters.

Nothing here talks to a device. The output is what an operator's USP controller *would* send to the gateway's USP
agent; it is marked ``dry_run: true`` and ``sent: false`` and is never transmitted. It has not been tested against a
USP agent.

Plan action -> TR-181 parameter (object ``Device.WiFi.AccessPoint.{i}.Security.``)

==============================  ==============================  ==================================  ========
Plan action                     Parameter                       Value                               Since
==============================  ==============================  ==================================  ========
``require_pmf``                 ``MFPConfig``                   ``Required``                        2.11
``set_wpa3_only``               ``ModeEnabled``                 ``WPA3-Personal``                   2.0
``enable_transition_disable``   ``TransitionDisableIndication`` ``true``                            2.16
``move_to_iot_network``         none: manual action (a second SSID and AccessPoint with ``WPA2-Personal``, and
                                each device re-joined to it, which the gateway cannot do)
==============================  ==============================  ==================================  ========

Target configurations (``target=`` other than ``plan``) set ``ModeEnabled`` to the target's value
(``WPA3-Personal-Transition``, ``WPA3-Personal-Compatibility`` since 2.20, ``WPA3-Personal``), ``MFPConfig`` =
``Required`` for WPA3-Personal (TR-181: "When in WPA3 modes, MUST be set to Required") and, for Wi-Fi 7,
``SAEGroupDependantHashEnable`` = ``Transition`` (2.20: "both AKM8 and AKM24 shall be used") and ``EncryptionMode`` =
``CCMP-128,GCMP-256`` (values added in 2.22). ``TransitionDisableIndication`` defaults to ``true`` in TR-181, so the
transition and compatibility targets set it to ``false`` explicitly: Cisco advises enabling it only when necessary.
Beacon protection has no parameter in ``Device.WiFi.AccessPoint.{i}.Security.`` (2.22), so it is a manual action.

The TwinSpotter allowlist (``known_neighbours``) is TwinSpotter's own home configuration; TR-181 has no standard
parameter for it, so it is carried next to the operations, not rendered as a Set.

USP message shape (TR-369 ``usp-msg-1-4.proto``): ``Msg { header { msg_id, msg_type: SET }, body { request { set {
allow_partial, update_objs [ { obj_path, param_settings [ { param, value, required } ] } ] } } } }``. Values are
strings, as in the schema. One Set message per plan step, in plan order, ``allow_partial`` false.

Sources (read 11 Dec 2026)
--------------------------
* TR-181 Device:2.22 Wi-Fi model, ``Device.WiFi.AccessPoint.{i}.Security.`` (spec
  ``urn:broadband-forum-org:tr-181-2-22-0-wifi-base``):
  https://github.com/BroadbandForum/device-data-model/blob/master/device2/tr-181-2-wifi-base.xml
* TR-369 USP message schema: https://github.com/BroadbandForum/usp/blob/master/specification/usp-msg-1-4.proto
* Cisco WPA3 Deployment Guide (Transition Disable advice):
  https://www.cisco.com/c/en/us/products/collateral/wireless/catalyst-9100ax-access-points/wpa3-dep-guide-og.html
"""

from __future__ import annotations

import re
from typing import Any

from .whatif import MODE_TARGET, TARGETS

SECURITY_OBJ = "Device.WiFi.AccessPoint.{i}.Security."
DATA_MODEL = "Device:2.22 (TR-181)"

# Checked-in list of the parameters this module may write, copied from the TR-181 2.22 Wi-Fi XML: generic path ->
# version the parameter appeared in and the values it accepts (None: free text). Every rendered operation is
# checked against it (`validate_operation`).
TR181_PARAMETERS: dict[str, dict[str, Any]] = {
    SECURITY_OBJ + "ModeEnabled": {
        "since": "2.0",
        "values": {"None", "WEP-64", "WEP-128", "WPA-Personal", "WPA2-Personal", "WPA3-Personal", "WPA-WPA2-Personal",
                   "WPA3-Personal-Transition", "WPA-Enterprise", "WPA2-Enterprise", "WPA3-Enterprise",
                   "WPA-WPA2-Enterprise", "OWE", "WPA3-Personal-Compatibility"},
    },
    SECURITY_OBJ + "MFPConfig": {"since": "2.11", "values": {"Disabled", "Optional", "Required"}},
    SECURITY_OBJ + "TransitionDisableIndication": {"since": "2.16", "values": {"true", "false"}},
    SECURITY_OBJ + "SAEGroupDependantHashEnable": {"since": "2.20", "values": {"Disabled", "Transition", "Enabled"}},
    SECURITY_OBJ + "EncryptionMode": {
        "since": "2.14",
        "list_of": {"TKIP", "AES", "CCMP-128", "CCMP-256", "GCMP-128", "GCMP-256"},
    },
}

PLAN_TARGETS = ("plan", *TARGETS)

TD_NOTE = (
    "TR-181 defines the indication for transition modes: stations that support the more secure mode always use it. "
    "In WPA3-only mode it tells stations to drop WPA2 from their saved profile of this network. Last step: Cisco "
    "advises enabling it only when necessary, since a device then refuses any WPA2-only network with this name."
)

STEP_MAP: dict[str, list[tuple[str, str, str]]] = {
    "require_pmf": [("MFPConfig", "Required",
                     "MFPConfig applies to WPA2-Personal and WPA3 modes; in WPA3 modes it MUST be Required. With "
                     "WPA2-Personal it locks out devices without PMF, so legacy devices move first.")],
    "set_wpa3_only": [("ModeEnabled", "WPA3-Personal",
                       "SAEPassphrase must be set before this; it is a secured parameter and never included here.")],
    "enable_transition_disable": [("TransitionDisableIndication", "true", TD_NOTE)],
}

MANUAL: dict[str, dict[str, Any]] = {
    "move_to_iot_network": {
        "note": "Not a single data-model parameter. Create (or reuse) a second network for legacy devices: a "
        "Device.WiFi.SSID.{i}. instance and a Device.WiFi.AccessPoint.{i}. referencing it with ModeEnabled "
        "WPA2-Personal, then re-join each listed device to it. Re-joining is done on the device, not the gateway.",
        "objects": ["Device.WiFi.SSID.{i}.", "Device.WiFi.AccessPoint.{i}."],
    },
    "enable_beacon_protection": {
        "note": "Wi-Fi 7 security needs beacon protection, but Device.WiFi.AccessPoint.{i}.Security. has no parameter "
        "for it in TR-181 2.22. Check the gateway's vendor setting (hostapd: beacon_prot=1).",
        "objects": [],
    },
    "configure_mlo": {
        "note": "Multi-link set-up (Device.WiFi.APMLD.{i}.) is outside this plan; only the security parameters are "
        "rendered.",
        "objects": ["Device.WiFi.APMLD.{i}."],
    },
}

TARGET_SETTINGS: dict[str, list[tuple[str, str, str]]] = {
    "wpa2": [("ModeEnabled", "WPA2-Personal", "")],
    "wpa3_transition": [
        ("ModeEnabled", "WPA3-Personal-Transition", "WPA2-PSK and SAE offered together."),
        ("TransitionDisableIndication", "false",
         "TR-181 default is true; keep it off until every device supports WPA3."),
    ],
    "wpa3_compatibility": [
        ("ModeEnabled", "WPA3-Personal-Compatibility",
         "Added in TR-181 2.20 (same as WPA2-PSK-WPA3-SAE-RSNO). The gateway firmware must support RSN Override."),
        ("TransitionDisableIndication", "false",
         "TR-181 default is true; keep it off until every device supports WPA3."),
    ],
    "wpa3_only": [
        ("ModeEnabled", "WPA3-Personal", "SAEPassphrase must be set; it is secured and never included here."),
        ("MFPConfig", "Required", "TR-181: in WPA3 modes MFPConfig MUST be Required."),
    ],
    "wifi7_mlo": [
        ("ModeEnabled", "WPA3-Personal", "SAEPassphrase must be set; it is secured and never included here."),
        ("MFPConfig", "Required", "TR-181: in WPA3 modes MFPConfig MUST be Required."),
        ("SAEGroupDependantHashEnable", "Transition",
         "AKM 8 and AKM 24 (SAE-EXT-KEY) together, so Wi-Fi 6 and older SAE clients still join."),
        ("EncryptionMode", "CCMP-128,GCMP-256", "GCMP-256 for Wi-Fi 7 clients, CCMP-128 for the rest (values from 2.22)."),
    ],
}

_INSTANCE = re.compile(r"\.\d+\.")


def generic_path(obj_path: str) -> str:
    """Device.WiFi.AccessPoint.3.Security. -> Device.WiFi.AccessPoint.{i}.Security."""
    prev = None
    while prev != obj_path:
        prev, obj_path = obj_path, _INSTANCE.sub(".{i}.", obj_path)
    return obj_path


def validate_operation(op: dict[str, Any]) -> None:
    """Raise ValueError unless the operation writes a known TR-181 parameter with an allowed value."""
    key = generic_path(op["obj_path"]) + op["param"]
    spec = TR181_PARAMETERS.get(key)
    if spec is None:
        raise ValueError(f"{key} is not in the checked-in TR-181 parameter list")
    value = op["value"]
    if "values" in spec and value not in spec["values"]:
        raise ValueError(f"{key}: {value!r} is not an allowed value")
    if "list_of" in spec and not set(value.split(",")) <= spec["list_of"]:
        raise ValueError(f"{key}: {value!r} has a value outside the enumeration")


def _op(seq: int, obj_path: str, param: str, value: str, step: int | None, action: str, note: str) -> dict[str, Any]:
    op = {
        "seq": seq,
        "op": "Set",
        "obj_path": obj_path,
        "param": param,
        "value": value,
        "required": True,
        "step": step,
        "action": action,
        "since": TR181_PARAMETERS[SECURITY_OBJ + param]["since"],
        "note": note,
    }
    validate_operation(op)
    return op


def _messages(home_id: str, ops: list[dict[str, Any]], tag: str) -> list[dict[str, Any]]:
    """One USP Set message per plan step (or one for a target), in the protobuf JSON field names of TR-369."""
    groups: dict[Any, list[dict[str, Any]]] = {}
    for o in ops:
        groups.setdefault(o["step"] if o["step"] is not None else tag, []).append(o)
    out = []
    for key, group in groups.items():
        by_obj: dict[str, list[dict[str, Any]]] = {}
        for o in group:
            by_obj.setdefault(o["obj_path"], []).append(
                {"param": o["param"], "value": o["value"], "required": o["required"]}
            )
        out.append({
            "header": {"msg_id": f"dryrun-{home_id}-{tag}-{key}", "msg_type": "SET"},
            "body": {"request": {"set": {
                "allow_partial": False,
                "update_objs": [{"obj_path": p, "param_settings": s} for p, s in by_obj.items()],
            }}},
        })
    return out


def render_plan(report: dict[str, Any], allowlist: dict[str, Any] | None, target: str = "plan",
                access_point: int = 1) -> dict[str, Any]:
    """Dry-run USP operations for a readiness report's plan (`target="plan"`) or for one what-if target."""
    if target not in PLAN_TARGETS:
        raise ValueError(f"target must be one of {', '.join(PLAN_TARGETS)}")
    home_id = report["home_id"]
    obj = f"Device.WiFi.AccessPoint.{access_point}.Security."
    ops: list[dict[str, Any]] = []
    manual: list[dict[str, Any]] = []
    if target == "plan":
        for step in report["plan"]:
            action = step["action"]
            if action in STEP_MAP:
                for param, value, note in STEP_MAP[action]:
                    if action == "require_pmf" and report["security_mode"] == "WPA3-transition":
                        note = ("TR-181 defines MFPConfig for WPA2-Personal and the WPA3 modes, not for "
                                "WPA3-Personal-Transition, where PMF is optional by design. Send it together with "
                                "the ModeEnabled step; in WPA3 modes it MUST be Required.")
                    ops.append(_op(len(ops) + 1, obj, param, value, step["step"], action, note))
            else:
                m = MANUAL.get(action, {"note": "No data-model mapping for this step; do it by hand.", "objects": []})
                manual.append({"step": step["step"], "action": action, "detail": step["detail"], **m})
    else:
        # "current" changes nothing; a target equal to the current mode is still rendered (re-asserts the settings).
        rule = MODE_TARGET[report["security_mode"]] if target == "current" else target
        if target != "current":
            for param, value, note in TARGET_SETTINGS[rule]:
                ops.append(_op(len(ops) + 1, obj, param, value, None, f"target:{target}", note))
        if rule == "wifi7_mlo":
            for action in ("enable_beacon_protection", "configure_mlo"):
                manual.append({"step": None, "action": action, "detail": "", **MANUAL[action]})
    return {
        "home_id": home_id,
        "available": True,
        "dry_run": True,
        "sent": False,
        "simulated": True,
        "message": "Dry run: nothing is sent to any device. These are the USP Set operations a controller would "
        "send to the gateway's USP agent. Not tested against a USP agent.",
        "protocol": "TR-369 USP Set",
        "data_model": DATA_MODEL,
        "target": target,
        "report_event_id": report["event_id"],
        "report_ts": report["ts"],
        "security_mode": report["security_mode"],
        "access_point": f"Device.WiFi.AccessPoint.{access_point}.",
        "assumptions": [
            f"AccessPoint instance {access_point} is the home's main network. A controller resolves the real "
            "instances (often one per band) from Device.WiFi.AccessPoint.{i}.SSIDReference and "
            "Device.WiFi.SSID.{i}.SSID first, and repeats the Set for each.",
            "Passphrases are secured parameters and are never part of this output.",
        ],
        "operations": ops,
        "manual_actions": manual,
        "usp_messages": _messages(home_id, ops, target),
        "allowlist": {
            "known_neighbours": (allowlist or {}).get("known_neighbours", []),
            "version": (allowlist or {}).get("version"),
            "updated_at": (allowlist or {}).get("updated_at"),
            "delivery": "TwinSpotter home configuration key known_neighbours. TR-181 has no standard parameter "
            "for it, so it is not a USP Set here; the controller delivers it with the TwinSpotter container's "
            "configuration.",
        },
        "sources": {
            "tr181": "https://github.com/BroadbandForum/device-data-model/blob/master/device2/tr-181-2-wifi-base.xml",
            "tr369": "https://github.com/BroadbandForum/usp/blob/master/specification/usp-msg-1-4.proto",
        },
    }
