"""Event builders and a validator for the frozen event contract (schema 1).

Events are JSON objects, one per line. Field names, types and enumerations follow
section 8 of the design and `contracts/sample_events.jsonl`.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

SCHEMA = 1
TYPES = ("twin_detected", "downgrade_attempt", "readiness_report", "heartbeat")
SEVERITIES = ("info", "warning", "critical")
SECURITY_MODES = ("WPA2", "WPA3-transition", "WPA3")
VERDICTS = ("wpa3_ready", "needs_transition", "legacy")
CAP_KEYS = ("pmf_capable", "pmf_required", "sae", "sae_ext_key", "h2e", "gcmp256", "beacon_protection", "mlo")
_NS = uuid.UUID("5f0c8a52-6a4e-4d1e-9b0e-6c7e2f1d3a90")
_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

COMMON = {"schema": int, "event_id": str, "home_id": str, "building_id": (str, type(None)), "ts": str, "type": str,
          "severity": str}
INCIDENT = {"ssid": str, "subject_bssid": str, "bssid_cloned": bool, "score": (int, float), "witnesses_total": int,
            "witnesses_heard": list, "evidence": list, "attacker_fp": str, "time_to_detect_ms": int,
            "advertised_security": str, "client_id": (str, type(None))}
READINESS = {"home_score": int, "security_mode": str, "devices": list, "plan": list}
HEARTBEAT = {"witnesses_online": int, "frames_processed": int, "cpu_pct": (int, float), "mem_mb": (int, float)}
EVIDENCE = {"check": str, "witness_id": str, "observed": str, "expected": str, "weight": (int, float)}
DEVICE = {"device_id": str, "vendor": str, "model_hint": str, "wifi_gen": int, "caps": dict, "verdict": str}
PLAN = {"step": int, "action": str, "detail": str}
BY_TYPE = {"twin_detected": INCIDENT, "downgrade_attempt": INCIDENT, "readiness_report": READINESS,
           "heartbeat": HEARTBEAT}


# ------------------------------------------------------------------ helpers

def iso_ts(t: float) -> str:
    return datetime.fromtimestamp(int(t), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def event_id(home_id: str, etype: str, t: float, key: str = "") -> str:
    """Deterministic UUID, so reruns of the same capture produce the same event IDs."""
    return str(uuid.uuid5(_NS, f"{home_id}|{etype}|{t:.6f}|{key}"))


def hashed_id(home_id: str, mac: str, prefix: str = "dev-", key: Optional[bytes] = None) -> str:
    """Hashed client address. Salted with the home ID, so it cannot be joined across homes. With `key` (the home's
    pseudonym key, see pseudonym.py) it is an HMAC, which cannot be recomputed without the key; same shape."""
    msg = f"{home_id}|{mac.lower()}".encode()
    digest = hmac.new(key, msg, hashlib.sha256) if key else hashlib.sha256(msg)
    return prefix + digest.hexdigest()[:6]


def _common(home: dict, etype: str, t: float, severity: str, key: str) -> dict:
    return {"schema": SCHEMA, "event_id": event_id(home["home_id"], etype, t, key), "home_id": home["home_id"],
            "building_id": home.get("building_id"), "ts": iso_ts(t), "type": etype, "severity": severity}


# ------------------------------------------------------------------ builders

def incident_event(home: dict, etype: str, *, t: float, ssid: str, subject_bssid: str, bssid_cloned: bool,
                   score: float, witnesses_total: int, witnesses_heard: list, evidence: list, attacker_fp: str,
                   time_to_detect_ms: float, advertised_security: str, client_id: Optional[str],
                   severity: str) -> dict:
    ev = _common(home, etype, t, severity, subject_bssid)
    ev.update({
        "ssid": ssid, "subject_bssid": subject_bssid, "bssid_cloned": bool(bssid_cloned),
        "score": round(min(1.0, max(0.0, float(score))), 2), "witnesses_total": int(witnesses_total),
        "witnesses_heard": sorted(set(witnesses_heard)),
        "evidence": [{"check": e["check"], "witness_id": e["witness_id"], "observed": e["observed"],
                      "expected": e["expected"], "weight": round(float(e["weight"]), 2)} for e in evidence],
        "attacker_fp": attacker_fp, "time_to_detect_ms": int(round(max(0.0, time_to_detect_ms))),
        "advertised_security": advertised_security, "client_id": client_id,
    })
    return ev


def readiness_event(home: dict, t: float, *, home_score: int, security_mode: str, devices: list, plan: list) -> dict:
    ev = _common(home, "readiness_report", t, "info", "readiness")
    ev.update({"home_score": int(home_score), "security_mode": security_mode, "devices": devices, "plan": plan})
    return ev


def heartbeat_event(home: dict, t: float, witnesses_online: int, frames_processed: int, cpu_pct: float,
                    mem_mb: float) -> dict:
    ev = _common(home, "heartbeat", t, "info", "heartbeat")
    ev.update({"witnesses_online": int(witnesses_online), "frames_processed": int(frames_processed),
               "cpu_pct": round(float(cpu_pct), 2), "mem_mb": round(float(mem_mb), 1)})
    return ev


def dumps(ev: dict) -> str:
    return json.dumps(ev, separators=(",", ":"), ensure_ascii=False)


# ------------------------------------------------------------------ validation

def _check_fields(obj: Any, spec: dict, where: str, problems: list, exact: bool = True) -> None:
    if not isinstance(obj, dict):
        problems.append(f"{where}: not an object")
        return
    for k, typ in spec.items():
        if k not in obj:
            problems.append(f"{where}.{k}: missing")
            continue
        v = obj[k]
        if isinstance(v, bool) and typ is not bool and (typ in (int, float) or (isinstance(typ, tuple) and bool not in typ)):
            problems.append(f"{where}.{k}: boolean where {typ} expected")
        elif not isinstance(v, typ):
            problems.append(f"{where}.{k}: {type(v).__name__} where {typ} expected")
    if exact:
        for k in obj:
            if k not in spec:
                problems.append(f"{where}.{k}: field not in the contract")


def validate_event(ev: Any) -> list[str]:
    """Return a list of contract problems; empty when the event is valid."""
    problems: list[str] = []
    if not isinstance(ev, dict):
        return ["event: not an object"]
    etype = ev.get("type")
    if etype not in BY_TYPE:
        return [f"type: {etype!r} not one of {TYPES}"]
    spec = dict(COMMON)
    spec.update(BY_TYPE[etype])
    _check_fields(ev, spec, "event", problems)
    if problems:
        return problems
    if ev["schema"] != 1:
        problems.append("schema: must be 1")
    if not _UUID_RE.match(ev["event_id"]):
        problems.append("event_id: not a UUID")
    if not _TS_RE.match(ev["ts"]):
        problems.append("ts: not ISO 8601 UTC (YYYY-MM-DDTHH:MM:SSZ)")
    if ev["severity"] not in SEVERITIES:
        problems.append(f"severity: {ev['severity']!r}")
    if etype in ("twin_detected", "downgrade_attempt"):
        if not 0 <= ev["score"] <= 1:
            problems.append("score: outside 0..1")
        if ev["witnesses_total"] < 1:
            problems.append("witnesses_total: < 1")
        if not all(isinstance(w, str) for w in ev["witnesses_heard"]):
            problems.append("witnesses_heard: not all strings")
        if ev["time_to_detect_ms"] < 0:
            problems.append("time_to_detect_ms: negative")
        for i, e in enumerate(ev["evidence"]):
            _check_fields(e, EVIDENCE, f"evidence[{i}]", problems)
    elif etype == "readiness_report":
        if not 0 <= ev["home_score"] <= 100:
            problems.append("home_score: outside 0..100")
        if ev["security_mode"] not in SECURITY_MODES:
            problems.append(f"security_mode: {ev['security_mode']!r}")
        for i, d in enumerate(ev["devices"]):
            _check_fields(d, DEVICE, f"devices[{i}]", problems)
            if isinstance(d, dict) and isinstance(d.get("caps"), dict):
                _check_fields(d["caps"], {k: bool for k in CAP_KEYS}, f"devices[{i}].caps", problems)
                if d.get("verdict") not in VERDICTS:
                    problems.append(f"devices[{i}].verdict: {d.get('verdict')!r}")
        for i, p in enumerate(ev["plan"]):
            _check_fields(p, PLAN, f"plan[{i}]", problems)
    return problems
