"""Builders for contract events used in tests."""

from __future__ import annotations

import uuid
from typing import Any


def _id() -> str:
    return str(uuid.uuid4())


def twin(
    home_id: str = "home-0001",
    ts: str = "2026-12-11T10:00:00Z",
    attacker_fp: str = "fp-aaaa0001",
    building_id: str | None = "bldg-01",
    severity: str = "critical",
    **over: Any,
) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "schema": 1,
        "event_id": _id(),
        "home_id": home_id,
        "building_id": building_id,
        "ts": ts,
        "type": "twin_detected",
        "severity": severity,
        "ssid": "Test_Home",
        "subject_bssid": "a4:91:b1:00:00:01",
        "bssid_cloned": True,
        "score": 0.95,
        "witnesses_total": 2,
        "witnesses_heard": ["node-1"],
        "evidence": [
            {
                "check": "rssi_geometry",
                "witness_id": "node-1",
                "observed": "-48 dBm and -71 dBm interleaved",
                "expected": "-70 dBm +/- 3",
                "weight": 1.0,
            }
        ],
        "attacker_fp": attacker_fp,
        "time_to_detect_ms": 2000,
        "advertised_security": "WPA2-PSK",
        "client_id": None,
    }
    ev.update(over)
    return ev


def downgrade(home_id: str = "home-0001", ts: str = "2026-12-11T10:05:00Z", **over: Any) -> dict[str, Any]:
    ev = twin(home_id=home_id, ts=ts, **over)
    ev["type"] = "downgrade_attempt"
    ev["evidence"] = [
        {
            "check": "rsn_downgrade",
            "witness_id": "node-1",
            "observed": "WPA2-PSK only, PMF off",
            "expected": "WPA3-transition, PMF capable",
            "weight": 1.0,
        }
    ]
    ev.update(over)
    return ev


READY_CAPS = {
    "pmf_capable": True,
    "pmf_required": True,
    "sae": True,
    "sae_ext_key": True,
    "h2e": True,
    "gcmp256": True,
    "beacon_protection": True,
    "mlo": False,
}
LEGACY_CAPS = {k: False for k in READY_CAPS}
TRANSITION_CAPS = {**LEGACY_CAPS, "pmf_capable": True, "sae": True, "h2e": True}


def device(vendor: str, model: str, verdict: str, device_id: str | None = None, wifi_gen: int = 5) -> dict[str, Any]:
    caps = {"wpa3_ready": READY_CAPS, "needs_transition": TRANSITION_CAPS, "legacy": LEGACY_CAPS}[verdict]
    return {
        "device_id": device_id or "dev-" + uuid.uuid4().hex[:6],
        "vendor": vendor,
        "model_hint": model,
        "wifi_gen": wifi_gen,
        "caps": dict(caps),
        "verdict": verdict,
    }


def readiness(
    home_id: str = "home-0001",
    ts: str = "2026-12-11T09:00:00Z",
    home_score: int = 50,
    devices: list[dict[str, Any]] | None = None,
    building_id: str | None = "bldg-01",
    **over: Any,
) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "schema": 1,
        "event_id": _id(),
        "home_id": home_id,
        "building_id": building_id,
        "ts": ts,
        "type": "readiness_report",
        "severity": "info",
        "home_score": home_score,
        "security_mode": "WPA3-transition",
        "devices": devices if devices is not None else [device("Samsung", "Galaxy S24", "wpa3_ready")],
        "plan": [
            {"step": 1, "action": "require_pmf", "detail": "Require protected management frames on the main network"},
            {"step": 2, "action": "set_wpa3_only", "detail": "Switch the main network to WPA3-only"},
        ],
    }
    ev.update(over)
    return ev


def heartbeat(home_id: str = "home-0001", ts: str = "2026-12-11T10:00:00Z", **over: Any) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "schema": 1,
        "event_id": _id(),
        "home_id": home_id,
        "building_id": "bldg-01",
        "ts": ts,
        "type": "heartbeat",
        "severity": "info",
        "witnesses_online": 2,
        "frames_processed": 1000,
        "cpu_pct": 1.5,
        "mem_mb": 30.0,
    }
    ev.update(over)
    return ev
