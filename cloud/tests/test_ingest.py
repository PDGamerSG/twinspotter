"""Event ingest: contract validation and idempotency on event_id."""

from __future__ import annotations

import copy

import pytest

import factories as f


def post(client, events):
    r = client.post("/v1/events", json=events)
    assert r.status_code == 200, r.text
    return r.json()


def incident_count(client) -> int:
    return len(client.get("/v1/incidents").json()["incidents"])


def test_sample_file_is_accepted(client, sample_events):
    body = post(client, sample_events)
    assert body["accepted"] == 5
    assert body["duplicates"] == 0
    assert body["rejected"] == []


def test_reingest_is_idempotent(client, sample_events):
    post(client, sample_events)
    body = post(client, sample_events)
    assert body["accepted"] == 0
    assert body["duplicates"] == 5
    assert incident_count(client) == 3


def test_duplicate_inside_one_batch_is_stored_once(client):
    ev = f.twin()
    body = post(client, [ev, copy.deepcopy(ev)])
    assert body["accepted"] == 1
    assert body["duplicates"] == 1
    assert incident_count(client) == 1


def test_same_event_id_with_different_content_is_a_conflict(client):
    ev = f.twin()
    post(client, [ev])
    changed = copy.deepcopy(ev)
    changed["score"] = 0.1
    body = post(client, [changed])
    assert body["accepted"] == 0
    assert body["conflicts"] == [ev["event_id"]]
    stored = client.get("/v1/incidents").json()["incidents"][0]
    assert stored["score"] == 0.95  # first write wins


def test_partial_batch_keeps_valid_events(client):
    good = f.twin()
    bad = f.twin()
    del bad["ssid"]
    body = post(client, [good, bad])
    assert body["accepted"] == 1
    assert len(body["rejected"]) == 1
    rej = body["rejected"][0]
    assert rej["index"] == 1
    assert rej["event_id"] == bad["event_id"]
    assert any("ssid" in e for e in rej["errors"])


def _rejected(client, ev) -> list[str]:
    body = post(client, [ev])
    assert body["accepted"] == 0, body
    assert len(body["rejected"]) == 1
    return body["rejected"][0]["errors"]


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda e: e.update(schema=2), id="schema-version"),
        pytest.param(lambda e: e.update(event_id="not-a-uuid"), id="bad-uuid"),
        pytest.param(lambda e: e.update(ts="2026-12-11T10:15:30+05:30"), id="non-utc-ts"),
        pytest.param(lambda e: e.update(ts="2026-12-11T10:15:30"), id="naive-ts"),
        pytest.param(lambda e: e.update(ts="yesterday"), id="unparseable-ts"),
        pytest.param(lambda e: e.update(type="port_scan"), id="unknown-type"),
        pytest.param(lambda e: e.update(severity="high"), id="unknown-severity"),
        pytest.param(lambda e: e.update(score=1.2), id="score-above-1"),
        pytest.param(lambda e: e.update(witnesses_total="2"), id="string-for-int"),
        pytest.param(lambda e: e.update(bssid_cloned="yes"), id="string-for-bool"),
        pytest.param(lambda e: e.update(witnesses_heard=["gw", "node-1", "node-2"]), id="heard-more-than-total"),
        pytest.param(lambda e: e.update(extra_field=1), id="field-outside-contract"),
        pytest.param(lambda e: e.pop("client_id"), id="nullable-field-missing"),
        pytest.param(lambda e: e.update(attacker_fp=""), id="empty-attacker-fp"),
        pytest.param(lambda e: e.update(time_to_detect_ms=-5), id="negative-time"),
        pytest.param(lambda e: e["evidence"][0].pop("expected"), id="evidence-missing-expected"),
        pytest.param(lambda e: e["evidence"][0].update(weight=2), id="evidence-weight-above-1"),
        pytest.param(lambda e: e.update(home_id=""), id="empty-home-id"),
    ],
)
def test_twin_event_violations_are_rejected(client, mutate):
    ev = f.twin()
    mutate(ev)
    errors = _rejected(client, ev)
    assert errors and all(isinstance(e, str) for e in errors)
    assert incident_count(client) == 0


@pytest.mark.parametrize(
    "mutate",
    [
        pytest.param(lambda e: e.update(home_score=101), id="score-above-100"),
        pytest.param(lambda e: e.update(security_mode="WEP"), id="unknown-mode"),
        pytest.param(lambda e: e["devices"][0]["caps"].pop("mlo"), id="caps-incomplete"),
        pytest.param(lambda e: e["devices"][0].update(verdict="maybe"), id="unknown-verdict"),
        pytest.param(lambda e: e["plan"][0].update(step="1"), id="plan-step-string"),
        pytest.param(lambda e: e.update(ssid="Home"), id="twin-field-on-readiness"),
    ],
)
def test_readiness_violations_are_rejected(client, mutate):
    ev = f.readiness()
    mutate(ev)
    _rejected(client, ev)


def test_heartbeat_violation_is_rejected(client):
    ev = f.heartbeat()
    ev["frames_processed"] = -1
    _rejected(client, ev)


def test_null_building_id_is_allowed(client):
    body = post(client, [f.twin(building_id=None)])
    assert body["accepted"] == 1


def test_non_object_items_are_rejected_not_crashing(client):
    body = post(client, ["hello", 3, None])
    assert body["accepted"] == 0
    assert [r["index"] for r in body["rejected"]] == [0, 1, 2]


def test_body_must_be_a_list(client):
    r = client.post("/v1/events", json={"events": []})
    assert r.status_code == 422


def test_batch_size_is_limited(client):
    from twinspotter_cloud.api import MAX_BATCH

    r = client.post("/v1/events", json=[{}] * (MAX_BATCH + 1))
    assert r.status_code == 413


def test_integer_score_is_accepted_as_number(client):
    body = post(client, [f.twin(score=1)])
    assert body["accepted"] == 1
