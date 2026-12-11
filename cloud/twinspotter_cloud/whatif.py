"""Migration what-if: what happens to each device if a home's main network moves to another security configuration.

Computed in the cloud from the latest stored `readiness_report` of each home (the capabilities a client announced
in its association request). No contract change: only the existing `caps`, `wifi_gen`, `verdict` and the home's
`security_mode` are read.

Targets
-------
``current``             the home's mode today (WPA2, WPA3-transition or WPA3), as a baseline
``wpa3_transition``     TR-181 ``ModeEnabled`` = ``WPA3-Personal-Transition`` (WPA2-PSK and SAE in one RSN element)
``wpa3_compatibility``  TR-181 ``ModeEnabled`` = ``WPA3-Personal-Compatibility`` (TR-181 2.20; WPA2-Personal in the
                        RSN element, WPA3 in RSN Override elements)
``wpa3_only``           TR-181 ``ModeEnabled`` = ``WPA3-Personal`` with ``MFPConfig`` = ``Required``
``wifi7_mlo``           WPA3-Personal with the Wi-Fi 7 security set: SAE-EXT-KEY (AKM 24), GCMP-256, PMF required and
                        beacon protection, which a Wi-Fi 7 client needs to use multi-link operation

Each device gets ``fine`` (joins and gets what the target offers it), ``degraded`` (joins but with less: WPA2 instead
of WPA3, or one link instead of multi-link) or ``blocked`` (cannot join), the capabilities it is missing, a reason,
and a ``confidence``: ``high`` when the rule and the observed capabilities settle it, ``medium`` when the rule rests on
one vendor's reading or on capabilities the current network may hide, ``low`` when the deciding fact is not
observable at all (RSN Override support; SAE support in a WPA2-only home).

Rules (also in ``RULES``, returned by the API, and in cloud/README.md)
---------------------------------------------------------------------
1. WPA3-Personal needs SAE and protected management frames. A device without ``sae`` or without ``pmf_capable``
   cannot join a WPA3-only network: blocked. TR-181 ``MFPConfig``: "When in WPA3 modes, MUST be set to Required";
   hostapd ``sae_require_mfp``: SAE stations "are required to negotiate MFP". A device that announced SAE and PMF
   capability but not PMF *required* (edge verdict ``needs_transition``) still joins; in the simulated fleet such
   devices are associated in WPA3-only homes.
2. Transition mode offers WPA2-PSK and SAE together. SAE + PMF devices use SAE (fine); others join with WPA2-PSK
   (degraded). hostapd notes that some deployed clients "may fail to connect" to a transition-mode RSN element; for a
   device that has only been seen on a WPA2 network this is unverified (confidence medium).
3. Compatibility Mode puts WPA2-Personal in the RSN element and WPA3 in RSN Override elements (hostapd
   ``rsn_override_*``; CableLabs, 18 Aug 2026). Devices without SAE join with WPA2-PSK (degraded). WPA3-capable
   devices use WPA3 only if they support RSN Override; CableLabs: clients without it connect in "Wi-Fi 6 mode" with
   WPA2-Personal. RSN Override support is not in the contract's ``caps``, so these devices are degraded with
   confidence low: they may in fact be fine.
4. Wi-Fi 7 security: WPA3-Personal with SAE-EXT-KEY, GCMP-256, PMF and beacon protection (Cisco WPA3 deployment
   guide, "WPA3 Requirements in Wi-Fi 7"; hostapd's example Wi-Fi 7 override set uses SAE-EXT-KEY, GCMP-256,
   ``mfp=2``, ``beacon_prot=1``). Rule 1 applies first. A Wi-Fi 7 client lacking ``sae_ext_key``, ``gcmp256``,
   ``beacon_protection`` or ``mlo`` joins with SAE on one link without multi-link (degraded; Cisco: such a client is
   rejected for MLO, not for association). Confidence medium: one vendor's reading, and an association request only
   shows AKM 24 and GCMP-256 if the current network offers them. Wi-Fi 6 and older SAE + PMF clients are fine
   (the AP keeps AKM 8 next to AKM 24: TR-181 ``SAEGroupDependantHashEnable`` = ``Transition``).
5. An association request shows only what the client chose from what the network offered (edge ``readiness.py``).
   In a WPA2-only home no SAE is offered, so ``sae`` false means "not visible", not "unsupported": such devices are
   blocked for WPA3 targets with confidence low.

Everything here is derived from capabilities announced in simulated association requests. Real devices sometimes
misreport or mishandle them, which is CableLabs' point; the what-if is a planning aid, not a guarantee.

Sources (read 11 Dec 2026)
--------------------------
* Broadband Forum TR-181 Device:2.22, ``Device.WiFi.AccessPoint.{i}.Security.`` (``ModesSupported``, ``ModeEnabled``,
  ``MFPConfig``, ``SAEGroupDependantHashEnable``, ``EncryptionMode``, ``TransitionDisableIndication``):
  https://github.com/BroadbandForum/device-data-model/blob/master/device2/tr-181-2-wifi-base.xml
* hostapd reference configuration (RSNE/RSNXE override, ``transition_disable``, ``beacon_prot``, ``sae_require_mfp``):
  https://git.w1.fi/cgit/hostap/plain/hostapd/hostapd.conf
* CableLabs, Wi-Fi 7 and WPA3 security compatibility (18 Aug 2026):
  https://www.cablelabs.com/blog/wi-fi-7-wpa3-security-compatibility-device-manufacturers
* Cisco, WPA3 Deployment Guide: https://www.cisco.com/c/en/us/products/collateral/wireless/catalyst-9100ax-access-points/wpa3-dep-guide-og.html
* The Wi-Fi Alliance WPA3 Specification (v3.4 added RSN Overriding) needs a sign-in to download and was not read.
"""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from .store import Store

TARGETS = ("current", "wpa3_transition", "wpa3_compatibility", "wpa3_only", "wifi7_mlo")
STATUSES = ("fine", "degraded", "blocked")

# Contract security_mode -> the target that describes it.
MODE_TARGET = {"WPA2": "wpa2", "WPA3-transition": "wpa3_transition", "WPA3": "wpa3_only"}

TARGET_INFO: dict[str, dict[str, Any]] = {
    "wpa2": {"label": "WPA2", "tr181_mode_enabled": "WPA2-Personal"},
    "wpa3_transition": {
        "label": "WPA3 transition",
        "tr181_mode_enabled": "WPA3-Personal-Transition",
        "summary": "WPA2-PSK and SAE offered together; each device uses the best it supports.",
    },
    "wpa3_compatibility": {
        "label": "WPA3 Compatibility Mode",
        "tr181_mode_enabled": "WPA3-Personal-Compatibility",
        "summary": "WPA2-Personal in the RSN element, WPA3 in RSN Override elements: legacy devices see plain WPA2, "
        "devices that support RSN Override use WPA3.",
    },
    "wpa3_only": {
        "label": "WPA3-only",
        "tr181_mode_enabled": "WPA3-Personal",
        "summary": "SAE only, protected management frames required.",
    },
    "wifi7_mlo": {
        "label": "Wi-Fi 7 (MLO)",
        "tr181_mode_enabled": "WPA3-Personal",
        "summary": "WPA3-Personal with SAE-EXT-KEY (AKM 24), GCMP-256, PMF required and beacon protection; "
        "Wi-Fi 7 clients need all of them for multi-link operation.",
    },
}

SOURCES: dict[str, dict[str, str]] = {
    "tr181": {
        "title": "Broadband Forum TR-181 Device:2.22, Device.WiFi.AccessPoint.{i}.Security.",
        "url": "https://github.com/BroadbandForum/device-data-model/blob/master/device2/tr-181-2-wifi-base.xml",
    },
    "hostapd": {
        "title": "hostapd reference configuration: RSN override (Compatibility Mode), transition_disable, beacon_prot",
        "url": "https://git.w1.fi/cgit/hostap/plain/hostapd/hostapd.conf",
    },
    "cablelabs": {
        "title": "CableLabs: Wi-Fi 7 and WPA3 security compatibility (18 Aug 2026)",
        "url": "https://www.cablelabs.com/blog/wi-fi-7-wpa3-security-compatibility-device-manufacturers",
    },
    "cisco": {
        "title": "Cisco WPA3 Deployment Guide: WPA3 requirements in Wi-Fi 7, Transition Disable, H2E",
        "url": "https://www.cisco.com/c/en/us/products/collateral/wireless/catalyst-9100ax-access-points/"
        "wpa3-dep-guide-og.html",
    },
}

RULES: dict[str, dict[str, Any]] = {
    "wpa3_only": {
        "rule": "Blocked without sae or without pmf_capable (WPA3-Personal requires SAE and PMF). Fine otherwise, "
        "including devices that did not ask for PMF themselves (edge verdict needs_transition).",
        "sources": ["tr181", "hostapd"],
    },
    "wpa3_transition": {
        "rule": "SAE + PMF devices use SAE (fine); every other device joins with WPA2-PSK (degraded). Some older "
        "clients fail on a transition-mode RSN element: unverified for devices only seen on WPA2 (confidence medium).",
        "sources": ["hostapd"],
    },
    "wpa3_compatibility": {
        "rule": "Devices without SAE see plain WPA2-Personal and join with WPA2-PSK (degraded). WPA3-capable devices "
        "use WPA3 only with RSN Override support, which the association request does not show: degraded, "
        "confidence low (they may be fine).",
        "sources": ["hostapd", "cablelabs"],
    },
    "wifi7_mlo": {
        "rule": "As WPA3-only, then: a Wi-Fi 7 client needs sae_ext_key, gcmp256, beacon_protection and mlo for "
        "multi-link; lacking any, it joins on one link (degraded, confidence medium). Wi-Fi 6 and older SAE + PMF "
        "clients are fine.",
        "sources": ["cisco", "hostapd", "tr181"],
    },
    "visibility": {
        "rule": "An association request shows only what the client chose from what the network offered. In a "
        "WPA2-only home SAE is not offered, so sae false means not visible: WPA3 targets mark such devices blocked "
        "with confidence low.",
        "sources": [],
    },
}

CAVEATS = [
    "Simulated data: capabilities come from simulated association requests, not from real devices.",
    "Derived from what devices announced. Real devices sometimes misreport or mishandle WPA3 signalling "
    "(CableLabs, Aug 2026); test on a few homes before a fleet change.",
    "RSN Override support (needed for WPA3 in Compatibility Mode) is not in the readiness report.",
]

_WPA3_NEEDS = ("sae", "pmf_capable")
_WIFI7_NEEDS = ("sae_ext_key", "gcmp256", "beacon_protection", "mlo")


def _result(status: str, reason: str, confidence: str = "high", missing: list[str] | None = None,
            notes: list[str] | None = None) -> dict[str, Any]:
    return {"status": status, "reason": reason, "confidence": confidence, "missing": missing or [],
            "notes": notes or []}


def _wpa3_gate(caps: dict[str, bool], home_mode: str) -> dict[str, Any] | None:
    """Rule 1 and 5: blocked when SAE or PMF capability is missing; None when the device can join WPA3-Personal."""
    missing = [c for c in _WPA3_NEEDS if not caps.get(c)]
    if not missing:
        return None
    notes = []
    confidence = "high"
    if not caps.get("sae") and home_mode == "WPA2":
        confidence = "low"
        notes.append("SAE support is not visible: this home's network offers only WPA2, so the association "
                     "request cannot show SAE.")
        if caps.get("h2e"):
            notes.append("It announced SAE hash-to-element, which suggests it supports SAE.")
    names = {"sae": "SAE (WPA3-Personal)", "pmf_capable": "protected management frames"}
    return _result("blocked", "Cannot join: no " + " and no ".join(names[c] for c in missing) + ".",
                   confidence, missing, notes)


def _sae_ok(caps: dict[str, bool]) -> bool:
    return bool(caps.get("sae") and caps.get("pmf_capable"))


def classify_device(device: dict[str, Any], target: str, home_mode: str) -> dict[str, Any]:
    """Status of one device (fine, degraded, blocked) if the home's main network used `target`."""
    caps = device["caps"]
    rule = MODE_TARGET[home_mode] if target == "current" else target
    unseen_sae = home_mode == "WPA2" and not caps.get("sae")

    if rule == "wpa2":
        return _result("fine", "Joins with WPA2-PSK, as it does now. No device gets WPA3 protection.")

    if rule == "wpa3_transition":
        if _sae_ok(caps):
            return _result("fine", "Uses SAE (WPA3) with protected management frames.")
        missing = [c for c in _WPA3_NEEDS if not caps.get(c)]
        notes = []
        confidence = "high"
        if home_mode == "WPA2":
            confidence = "medium"
            notes.append("Only seen on a WPA2 network. Some older clients fail on a transition-mode RSN element "
                         "(hostapd); not verified for this device.")
        if unseen_sae:
            notes.append("SAE support is not visible in a WPA2-only home; it may use SAE.")
        return _result("degraded", "Joins with WPA2-PSK, not WPA3.", confidence, missing, notes)

    if rule == "wpa3_compatibility":
        if not caps.get("sae"):
            notes = ["Compatibility Mode exists so legacy clients see a plain WPA2 element; CableLabs reports some "
                     "legacy clients still misread new elements."]
            if unseen_sae:
                notes.append("SAE support is not visible in a WPA2-only home; it may use WPA3.")
            return _result("degraded", "Sees WPA2-Personal and joins with WPA2-PSK, as before.", "medium", ["sae"],
                           notes)
        if not caps.get("pmf_capable"):
            return _result("degraded", "Joins with WPA2-PSK: WPA3 needs protected management frames.", "high",
                           ["pmf_capable"])
        return _result(
            "degraded",
            "Uses WPA3 only if it supports RSN Override; otherwise it stays on WPA2-PSK. RSN Override support is "
            "not visible in the association request.",
            "low",
            [],
            ["May be fine: a device that supports RSN Override gets WPA3 (and Wi-Fi 7 features if capable)."],
        )

    gate = _wpa3_gate(caps, home_mode)
    if rule == "wpa3_only":
        if gate:
            return gate
        notes = []
        if device.get("verdict") == "needs_transition":
            notes.append("Edge verdict needs_transition: it did not ask for PMF itself, but it is PMF capable, "
                         "which is what WPA3-Personal needs.")
        if not caps.get("h2e"):
            notes.append("No SAE hash-to-element: it cannot join on 6 GHz, where WPA3 requires H2E.")
        return _result("fine", "Joins with SAE and protected management frames.", notes=notes)

    if rule == "wifi7_mlo":
        if gate:
            gate["notes"].append("If the Wi-Fi 7 network runs in Compatibility Mode, this device joins with "
                                 "WPA2-PSK instead (see wpa3_compatibility).")
            return gate
        is_wifi7 = device.get("wifi_gen", 0) >= 7 or caps.get("mlo")
        if not is_wifi7:
            return _result("fine", f"Joins as a Wi-Fi {device.get('wifi_gen')} client with SAE; multi-link does "
                           "not apply.")
        missing = [c for c in _WIFI7_NEEDS if not caps.get(c)]
        if not missing:
            return _result("fine", "Can use multi-link with SAE-EXT-KEY, GCMP-256 and beacon protection.")
        return _result(
            "degraded",
            "Joins with SAE on one link, without multi-link: Wi-Fi 7 security needs "
            + ", ".join(missing) + ".",
            "medium",
            missing,
            ["SAE-EXT-KEY and GCMP-256 show in an association request only if the current network offers them."],
        )

    raise ValueError(f"unknown target {target!r}")


# ---- homes and fleet ------------------------------------------------------------------------------------------


def latest_report(store: Store, home_id: str) -> dict[str, Any] | None:
    rows = store.query(
        "SELECT body, ts FROM events WHERE home_id = ? AND type = 'readiness_report' "
        "ORDER BY ts_epoch DESC, event_id DESC LIMIT 1",
        (home_id,),
    )
    return rows[0] if rows else None


def home_exists(store: Store, home_id: str) -> bool:
    return bool(store.scalar("SELECT 1 FROM events WHERE home_id = ? LIMIT 1", (home_id,)))


def _target_meta(target: str, home_mode: str | None) -> dict[str, Any]:
    rule = MODE_TARGET.get(home_mode or "", "") if target == "current" else target
    info = TARGET_INFO.get(rule, {})
    meta = {
        "target": target,
        "label": f"Current ({home_mode})" if target == "current" and home_mode else info.get("label", target),
        "tr181_mode_enabled": info.get("tr181_mode_enabled"),
    }
    if target == "current":
        meta["summary"] = "The home's security mode today, as a baseline."
    else:
        meta["summary"] = info.get("summary")
    return meta


def evaluate_report(report: dict[str, Any], targets: tuple[str, ...] = TARGETS) -> list[dict[str, Any]]:
    mode = report["security_mode"]
    out = []
    for target in targets:
        devices = []
        for d in report["devices"]:
            r = classify_device(d, target, mode)
            devices.append({k: d[k] for k in ("device_id", "vendor", "model_hint", "wifi_gen", "verdict")} | r)
        summary = {s: sum(1 for d in devices if d["status"] == s) for s in STATUSES}
        summary["uncertain"] = sum(1 for d in devices if d["confidence"] != "high")
        out.append({
            **_target_meta(target, mode),
            "is_current": target == "current" or MODE_TARGET[mode] == target,
            "can_move": summary["blocked"] == 0,
            "summary": summary,
            "rule": RULES.get(MODE_TARGET[mode] if target == "current" else target, {}).get("rule"),
            "devices": devices,
        })
    return out


def home_whatif(store: Store, home_id: str, targets: tuple[str, ...] = TARGETS) -> dict[str, Any]:
    """Per target: each device's status, the counts and whether the home could move with no device blocked.
    Raises KeyError for an unknown home."""
    rep = latest_report(store, home_id)
    if rep is None:
        if not home_exists(store, home_id):
            raise KeyError(home_id)
        return {"home_id": home_id, "available": False, "simulated": True,
                "reason": "No readiness report received for this home."}
    return {
        "home_id": home_id,
        "available": True,
        "simulated": True,
        "report_ts": rep["ts"],
        "report_event_id": rep["event_id"],
        "security_mode": rep["security_mode"],
        "home_score": rep["home_score"],
        "device_count": len(rep["devices"]),
        "targets": evaluate_report(rep, targets),
        "caveats": CAVEATS,
        "sources": SOURCES,
    }


def _latest_reports(store: Store) -> dict[str, dict[str, Any]]:
    latest: dict[str, dict[str, Any]] = {}
    for ev in store.query("SELECT body, ts FROM events WHERE type = 'readiness_report' ORDER BY ts_epoch, event_id"):
        latest[ev["home_id"]] = ev
    return latest


def fleet_whatif(store: Store, limit: int = 10) -> dict[str, Any]:
    """Per target: homes that could move with zero blocked devices, homes with one blocker, device counts and the
    device models that block the target, ranked by homes blocked."""
    reports = _latest_reports(store)
    acc: dict[str, dict[str, Any]] = {
        t: {"ready": 0, "one": 0, "low_only": 0, "already": 0, "devices": dict.fromkeys(STATUSES, 0),
            "uncertain": 0, "low": 0, "models": {}}
        for t in TARGETS
    }
    modes: dict[str, int] = defaultdict(int)
    for hid, rep in sorted(reports.items()):
        modes[rep["security_mode"]] += 1
        for t in evaluate_report(rep):
            a = acc[t["target"]]
            s = t["summary"]
            for st in STATUSES:
                a["devices"][st] += s[st]
            a["uncertain"] += s["uncertain"]
            a["low"] += sum(1 for d in t["devices"] if d["confidence"] == "low")
            if t["is_current"]:
                a["already"] += 1
            blocked = [d for d in t["devices"] if d["status"] == "blocked"]
            if not blocked:
                a["ready"] += 1
                continue
            if len(blocked) == 1:
                a["one"] += 1
            if all(d["confidence"] == "low" for d in blocked):
                a["low_only"] += 1
            keys = {(d["vendor"], d["model_hint"]) for d in blocked}
            for d in blocked:
                key = (d["vendor"], d["model_hint"])
                m = a["models"].setdefault(key, {"vendor": key[0], "model_hint": key[1], "homes": set(),
                                                  "sole": set(), "devices": 0, "missing": defaultdict(int),
                                                  "low_confidence_devices": 0})
                m["homes"].add(hid)
                if keys == {key}:
                    m["sole"].add(hid)
                m["devices"] += 1
                m["low_confidence_devices"] += d["confidence"] == "low"
                for c in d["missing"]:
                    m["missing"][c] += 1
    n = len(reports)
    targets = []
    for t in TARGETS:
        a = acc[t]
        ranked = sorted(a["models"].values(), key=lambda m: (-len(m["homes"]), -m["devices"], m["vendor"],
                                                             m["model_hint"]))
        targets.append({
            **_target_meta(t, None),
            "homes_ready": a["ready"],
            "homes_ready_pct": round(100.0 * a["ready"] / n, 1) if n else None,
            "homes_one_blocker": a["one"],
            "homes_blocked_low_confidence_only": a["low_only"],
            "homes_already_on": a["already"],
            "devices": a["devices"],
            "devices_uncertain": a["uncertain"],
            "devices_low_confidence": a["low"],
            "rule": RULES.get(t, {}).get("rule") if t != "current" else "Each home's own mode, as a baseline.",
            "blocking_models": [
                {"vendor": m["vendor"], "model_hint": m["model_hint"], "homes": len(m["homes"]),
                 "sole_blocker_homes": len(m["sole"]), "devices": m["devices"], "missing": dict(m["missing"]),
                 "low_confidence_devices": m["low_confidence_devices"]}
                for m in ranked[:limit]
            ],
        })
    if targets:
        targets[0]["label"] = "Current mode"
    return {
        "simulated": True,
        "homes_evaluated": n,
        "security_modes": {m: modes.get(m, 0) for m in MODE_TARGET},
        "targets": targets,
        "rules": RULES,
        "caveats": CAVEATS,
        "sources": SOURCES,
    }
