"""Notices (an unconfirmed same-name network) are counted apart from alarms and warnings."""

from __future__ import annotations

import pytest

import factories as f
from twinspotter_cloud.queries import incident_kind


def notice(home_id="home-0001", ts="2026-12-11T10:00:00Z", bssid="9e:00:00:00:00:01", **over):
    ev = f.twin(
        home_id=home_id,
        ts=ts,
        severity="warning",
        bssid_cloned=False,
        subject_bssid=bssid,
        score=0.6,
        evidence=[
            {"check": "new_same_ssid_bssid", "witness_id": "gw", "observed": f"home SSID from {bssid} at -55 dBm",
             "expected": "home SSID only from home access points", "weight": 1.0}
        ],
        **over,
    )
    return ev


def homes(client):
    return {h["home_id"]: h for h in client.get("/v1/homes").json()["homes"]}


@pytest.mark.parametrize(
    "event,kind",
    [
        (notice(), "notice"),
        (f.twin(severity="warning", bssid_cloned=True), "warning"),
        (f.twin(severity="critical", bssid_cloned=False), "alarm"),
        (f.twin(severity="info", bssid_cloned=False), "info"),
        (f.downgrade(severity="warning", bssid_cloned=False), "warning"),
        (f.downgrade(severity="critical"), "alarm"),
    ],
)
def test_incident_kind(event, kind):
    assert incident_kind(event) == kind


def test_home_with_only_a_notice_is_to_confirm_not_under_attack(client):
    client.post("/v1/events", json=[notice()])
    h = homes(client)["home-0001"]
    assert h["status"] == "notice"
    assert h["open_incidents"] == 0
    assert h["open_notices"] == 1
    assert h["notice_count"] == 1
    assert h["incident_count"] == 1


def test_a_real_warning_outranks_a_notice(client):
    client.post("/v1/events", json=[notice(), f.twin(severity="warning", bssid_cloned=True, ts="2026-12-11T09:00:00Z")])
    h = homes(client)["home-0001"]
    assert h["status"] == "warning"
    assert h["open_incidents"] == 1
    assert h["open_notices"] == 1


def test_notice_escalated_by_a_later_alarm_on_the_same_bssid(client):
    bssid = "9e:00:00:00:00:01"
    alarm = f.twin(ts="2026-12-11T10:06:00Z", severity="critical", bssid_cloned=False, subject_bssid=bssid)
    client.post("/v1/events", json=[notice(bssid=bssid), alarm])
    h = homes(client)["home-0001"]
    assert h["status"] == "critical"
    assert h["open_incidents"] == 1
    assert h["open_notices"] == 0  # no longer a question: the same transmitter did harm
    incs = {i["event_id"]: i for i in client.get("/v1/incidents").json()["incidents"]}
    n = next(i for i in incs.values() if i["kind"] == "notice")
    assert n["escalated"] is True


def test_alarm_on_another_bssid_does_not_escalate_the_notice(client):
    alarm = f.twin(ts="2026-12-11T10:06:00Z", severity="critical", subject_bssid="a4:91:b1:00:00:01")
    client.post("/v1/events", json=[notice(bssid="9e:00:00:00:00:01"), alarm])
    h = homes(client)["home-0001"]
    assert h["open_notices"] == 1
    n = next(i for i in client.get("/v1/incidents").json()["incidents"] if i["kind"] == "notice")
    assert n["escalated"] is False


def test_old_notice_is_no_longer_open(client):
    client.post("/v1/events", json=[notice(ts="2026-12-01T10:00:00Z"), f.heartbeat(ts="2026-12-11T10:00:00Z")])
    h = homes(client)["home-0001"]
    assert h["status"] == "ok"
    assert h["open_notices"] == 0
    assert h["notice_count"] == 1


def test_campaign_of_notices_only_is_unconfirmed(client):
    client.post(
        "/v1/events",
        json=[
            notice(home_id="home-0001", attacker_fp="fp-n", ssid="Sharma_Home"),
            notice(home_id="home-0002", ts="2026-12-11T11:00:00Z", attacker_fp="fp-n", ssid="Iyer_WiFi"),
        ],
    )
    (c,) = client.get("/v1/fleet/campaigns").json()["campaigns"]
    assert c["confirmed"] is False
    assert c["notice_events"] == 2
    assert c["distinct_ssids"] == 2
    assert all(h["notice_only"] for h in c["homes"])
    s = client.get("/v1/fleet/summary").json()
    assert s["active_campaigns"] == 0
    assert s["active_unconfirmed_campaigns"] == 1
    assert s["campaigns_total"] == 1


def test_campaign_with_an_alarm_is_confirmed_and_links_the_notice_homes(client):
    client.post(
        "/v1/events",
        json=[
            notice(home_id="home-0001", attacker_fp="fp-x"),
            f.twin(home_id="home-0002", ts="2026-12-11T10:30:00Z", attacker_fp="fp-x", severity="critical"),
        ],
    )
    (c,) = client.get("/v1/fleet/campaigns").json()["campaigns"]
    assert c["confirmed"] is True
    assert c["notice_events"] == 1
    assert {h["home_id"]: h["notice_only"] for h in c["homes"]} == {"home-0001": True, "home-0002": False}
    # The notice home stays "to confirm"; it is linked to the campaign so the operator sees the connection.
    h = homes(client)["home-0001"]
    assert h["status"] == "notice"
    assert h["campaign_ids"] == [c["campaign_id"]]
    assert h["notice_in_confirmed_campaign"] is True


def test_summary_counts(client):
    client.post(
        "/v1/events",
        json=[
            notice(home_id="home-0001"),
            notice(home_id="home-0002", bssid="9e:00:00:00:00:02"),
            f.twin(home_id="home-0003", severity="critical"),
            f.twin(home_id="home-0004", severity="warning", bssid_cloned=True),
        ],
    )
    s = client.get("/v1/fleet/summary").json()
    assert s["open_incidents"] == 2
    assert s["open_critical"] == 1
    assert s["open_warning"] == 1
    assert s["open_notices"] == 2
    assert s["homes_with_open_incidents"] == 2
    assert s["homes_to_confirm"] == 2
    assert s["open_by_type"] == {"twin_detected": 2, "downgrade_attempt": 0}
