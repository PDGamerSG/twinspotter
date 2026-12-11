import json
import pathlib

import pytest

from twinspotter_edge import events as E

SAMPLES = pathlib.Path(__file__).resolve().parents[2] / "contracts" / "sample_events.jsonl"


def test_frozen_contract_samples_validate():
    lines = [json.loads(x) for x in SAMPLES.read_text().splitlines() if x.strip()]
    assert len(lines) == 5
    for ev in lines:
        assert E.validate_event(ev) == [], ev["type"]


def test_validator_catches_problems():
    ev = json.loads(SAMPLES.read_text().splitlines()[0])
    bad = dict(ev, score=1.5)
    assert any("score" in p for p in E.validate_event(bad))
    bad = dict(ev)
    del bad["attacker_fp"]
    assert any("attacker_fp" in p for p in E.validate_event(bad))
    bad = dict(ev, ts="2026-12-11 10:15:30")
    assert any("ts" in p for p in E.validate_event(bad))
    bad = dict(ev, evidence=[{"check": "x"}])
    assert E.validate_event(bad)
    bad = dict(ev, extra_field=1)
    assert any("extra_field" in p for p in E.validate_event(bad))


def test_iso_ts_and_ids_are_deterministic():
    assert E.iso_ts(1796984130.7) == "2026-12-11T10:15:30Z"
    a = E.event_id("home-0001", "heartbeat", 1.0, "x")
    assert a == E.event_id("home-0001", "heartbeat", 1.0, "x")
    assert a != E.event_id("home-0002", "heartbeat", 1.0, "x")
    assert len(a) == 36
    assert E.hashed_id("home-0001", "aa:bb:cc:dd:ee:ff").startswith("dev-")
    assert len(E.hashed_id("home-0001", "aa:bb:cc:dd:ee:ff")) == 10


def _home():
    return {"home_id": "home-0001", "building_id": "bldg-01"}


def test_incident_event_is_contract_valid():
    ev = E.incident_event(
        _home(), "twin_detected", t=1796979330.0, ssid="Sharma_Home", subject_bssid="a4:91:b1:22:33:44",
        bssid_cloned=True, score=0.934567, witnesses_total=3, witnesses_heard=["node-1", "gw"],
        evidence=[{"check": "seq_interleave", "witness_id": "node-1", "observed": "a", "expected": "b", "weight": 0.5}],
        attacker_fp="fp-12345678", time_to_detect_ms=1234.6, advertised_security="WPA2-PSK", client_id=None,
        severity="critical")
    assert E.validate_event(ev) == []
    assert ev["score"] == 0.93
    assert ev["time_to_detect_ms"] == 1235
    assert ev["witnesses_heard"] == ["gw", "node-1"]


def test_heartbeat_and_readiness_valid():
    hb = E.heartbeat_event(_home(), 1796979330.0, witnesses_online=2, frames_processed=10, cpu_pct=1.234, mem_mb=40.04)
    assert E.validate_event(hb) == []
    rr = E.readiness_event(_home(), 1796979330.0, home_score=50, security_mode="WPA2", devices=[], plan=[])
    assert E.validate_event(rr) == []


def test_validator_rejects_wrong_enum():
    hb = E.heartbeat_event(_home(), 1.0, 1, 1, 0.1, 1.0)
    hb["severity"] = "high"
    assert E.validate_event(hb)
