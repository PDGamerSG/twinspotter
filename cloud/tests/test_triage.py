"""Operator triage: known neighbour, acknowledge, resolve, the home allowlist and session-scoped writes."""

from __future__ import annotations

import pathlib
import sys

import pytest
from fastapi.testclient import TestClient

import factories as f
from test_notices import notice
from twinspotter_cloud.api import create_app
from twinspotter_cloud.triage import SessionTriage

HOME = "home-0001"
NB = "9e:00:00:00:00:01"
SID_A = "sessionAAAAAAAAAAAAAAAA"
SID_B = "sessionBBBBBBBBBBBBBBBB"


def homes(client, **headers):
    return {h["home_id"]: h for h in client.get("/v1/homes", headers=headers).json()["homes"]}


def incident(client, event_id, **headers):
    rows = client.get("/v1/incidents", headers=headers).json()["incidents"]
    return next(r for r in rows if r["event_id"] == event_id)


def triage(client, event_id, state, note=None, **headers):
    body = {"state": state}
    if note is not None:
        body["note"] = note
    return client.post(f"/v1/incidents/{event_id}/triage", json=body, headers=headers)


@pytest.fixture
def one_notice(client):
    ev = notice(home_id=HOME, bssid=NB.upper())
    client.post("/v1/events", json=[ev, f.readiness(home_id=HOME, ts="2026-12-11T09:00:00Z")])
    return ev


# ---- known neighbour -----------------------------------------------------------------------------------------


def test_untouched_incident_is_open_without_triage(client, one_notice):
    row = incident(client, one_notice["event_id"])
    assert row["state"] == "open"
    assert row["triage"] is None


def test_known_neighbour_closes_the_notice_and_allowlists_the_bssid(client, one_notice):
    before = client.get("/v1/fleet/summary").json()
    assert homes(client)[HOME]["status"] == "notice"

    r = triage(client, one_notice["event_id"], "known_neighbour", note="Flat 4B's router, confirmed by phone")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["state"] == "known_neighbour"
    assert body["scope"] == "global"
    assert body["session_scoped"] is False
    assert body["home"]["status"] == "ok"
    assert body["allowlist"]["known_neighbours"] == [NB]

    h = homes(client)[HOME]
    assert h["status"] == "ok"
    assert h["open_notices"] == 0
    after = client.get("/v1/fleet/summary").json()
    assert after["open_notices"] == before["open_notices"] - 1
    assert after["homes_to_confirm"] == before["homes_to_confirm"] - 1

    row = incident(client, one_notice["event_id"])
    assert row["state"] == "known_neighbour"
    assert row["triage"]["note"] == "Flat 4B's router, confirmed by phone"
    assert row["triage"]["suppressed"] is False
    assert row["triage"]["scope"] == "global"


def test_allowlist_has_the_edge_home_config_shape(client, one_notice):
    empty = client.get(f"/v1/homes/{HOME}/allowlist").json()
    assert empty["known_neighbours"] == []
    assert empty["entries"] == []

    triage(client, one_notice["event_id"], "known_neighbour", note="neighbour")
    a = client.get(f"/v1/homes/{HOME}/allowlist").json()
    assert a["home_id"] == HOME
    assert a["known_neighbours"] == [NB]
    assert all(isinstance(b, str) and b == b.lower() for b in a["known_neighbours"])
    assert a["version"] != empty["version"]
    assert a["updated_at"]
    [entry] = a["entries"]
    assert entry["bssid"] == NB
    assert entry["event_id"] == one_notice["event_id"]
    assert entry["note"] == "neighbour"
    assert entry["actor"]
    assert entry["added_at"]
    assert entry["revoked"] is False


def test_allowlist_of_unknown_home_is_404(client, one_notice):
    assert client.get("/v1/homes/home-9999/allowlist").status_code == 404


def test_allowlist_feeds_the_edge_home_state():
    """The served list goes straight into the edge home configuration under `known_neighbours`."""
    root = pathlib.Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / "edge"))
    try:
        witness = pytest.importorskip("twinspotter_edge.witness")
        params = pytest.importorskip("twinspotter_edge.params")
    finally:
        sys.path.remove(str(root / "edge"))
    from twinspotter_cloud.store import Store

    store = Store(":memory:")
    ev = notice(home_id=HOME, bssid=NB)
    store.ingest([ev])
    c = TestClient(create_app(store))
    triage(c, ev["event_id"], "known_neighbour")
    allow = c.get(f"/v1/homes/{HOME}/allowlist").json()
    home = {
        "home_id": HOME, "ssid": "Test_Home", "security_mode": "WPA3-transition",
        "aps": [{"witness_id": "gw", "bssid": "a4:91:b1:00:00:01", "role": "gateway"}],
        "known_neighbours": allow["known_neighbours"],
    }
    state = witness.HomeState(home, params.Params())
    assert NB in state.known_neighbours


def test_later_notice_from_an_allowlisted_bssid_is_suppressed(client, one_notice):
    triage(client, one_notice["event_id"], "known_neighbour")
    later = notice(home_id=HOME, bssid=NB, ts="2026-12-11T11:00:00Z")
    elsewhere = notice(home_id="home-0002", bssid=NB, ts="2026-12-11T11:00:00Z")
    client.post("/v1/events", json=[later, elsewhere])

    row = incident(client, later["event_id"])
    assert row["state"] == "known_neighbour"
    assert row["triage"]["suppressed"] is True
    assert row["triage"]["allowlisted_by"] == one_notice["event_id"]
    h = homes(client)
    assert h[HOME]["open_notices"] == 0
    assert h[HOME]["status"] == "ok"
    # the allowlist is per home: the same BSSID elsewhere is still a question
    assert incident(client, elsewhere["event_id"])["state"] == "open"
    assert h["home-0002"]["open_notices"] == 1


def test_alarm_cannot_be_marked_known_neighbour(client):
    alarm = f.twin(home_id=HOME)
    client.post("/v1/events", json=[alarm])
    r = triage(client, alarm["event_id"], "known_neighbour")
    assert r.status_code == 422
    assert "notice" in r.json()["detail"]


def test_bssid_that_raised_an_alarm_cannot_be_allowlisted(client, one_notice):
    alarm = f.twin(home_id=HOME, subject_bssid=NB, bssid_cloned=False, ts="2026-12-11T10:30:00Z")
    client.post("/v1/events", json=[alarm])
    r = triage(client, one_notice["event_id"], "known_neighbour")
    assert r.status_code == 422
    assert "alarm" in r.json()["detail"]


def test_an_alarm_revokes_an_allowlist_entry(client, one_notice):
    triage(client, one_notice["event_id"], "known_neighbour")
    alarm = f.twin(home_id=HOME, subject_bssid=NB, bssid_cloned=False, ts="2026-12-11T12:00:00Z")
    client.post("/v1/events", json=[alarm])

    a = client.get(f"/v1/homes/{HOME}/allowlist").json()
    assert a["known_neighbours"] == []
    [entry] = a["entries"]
    assert entry["revoked"] is True
    assert entry["revoked_by"] == alarm["event_id"]
    assert homes(client)[HOME]["status"] == "critical"


def test_reopen_undoes_known_neighbour(client, one_notice):
    triage(client, one_notice["event_id"], "known_neighbour")
    r = triage(client, one_notice["event_id"], "open")
    assert r.status_code == 200
    assert r.json()["state"] == "open"
    assert client.get(f"/v1/homes/{HOME}/allowlist").json()["known_neighbours"] == []
    assert homes(client)[HOME]["status"] == "notice"
    assert incident(client, one_notice["event_id"])["triage"] is None


# ---- acknowledge and resolve ---------------------------------------------------------------------------------


def test_acknowledged_alarm_stays_open(client):
    alarm = f.twin(home_id=HOME)
    client.post("/v1/events", json=[alarm])
    r = triage(client, alarm["event_id"], "acknowledged")
    assert r.status_code == 200
    h = homes(client)[HOME]
    assert h["status"] == "critical"
    assert h["open_incidents"] == 1
    assert h["open_acknowledged"] == 1
    s = client.get("/v1/fleet/summary").json()
    assert s["open_incidents"] == 1
    assert s["open_acknowledged"] == 1
    assert incident(client, alarm["event_id"])["state"] == "acknowledged"


def test_resolved_alarm_leaves_open_counts(client, one_notice):
    alarm = f.twin(home_id=HOME, ts="2026-12-11T10:10:00Z")
    client.post("/v1/events", json=[alarm])
    assert homes(client)[HOME]["status"] == "critical"

    r = triage(client, alarm["event_id"], "resolved", note="Rogue AP removed by field team")
    assert r.status_code == 200
    h = homes(client)[HOME]
    assert h["open_incidents"] == 0
    assert h["status"] == "notice"  # the notice is still a question
    s = client.get("/v1/fleet/summary").json()
    assert s["open_incidents"] == 0
    assert s["open_critical"] == 0
    assert incident(client, alarm["event_id"])["triage"]["note"] == "Rogue AP removed by field team"


def test_resolved_notice_leaves_open_notices_without_allowlisting(client, one_notice):
    triage(client, one_notice["event_id"], "resolved")
    assert homes(client)[HOME]["open_notices"] == 0
    assert client.get(f"/v1/homes/{HOME}/allowlist").json()["known_neighbours"] == []


def test_home_detail_carries_states_and_allowlist(client, one_notice):
    triage(client, one_notice["event_id"], "known_neighbour")
    d = client.get(f"/v1/homes/{HOME}").json()
    assert d["incidents"][0]["state"] == "known_neighbour"
    assert d["allowlist"]["known_neighbours"] == [NB]


@pytest.mark.parametrize(
    "body,status",
    [
        ({"state": "investigate"}, 422),
        ({}, 422),
        ({"state": "resolved", "note": "x" * 281}, 422),
        ({"state": "resolved", "note": 5}, 422),
        ([], 422),
    ],
)
def test_bad_triage_bodies(client, one_notice, body, status):
    r = client.post(f"/v1/incidents/{one_notice['event_id']}/triage", json=body)
    assert r.status_code == status


def test_triage_of_unknown_event_is_404_and_of_a_heartbeat_is_422(client, sample_events):
    client.post("/v1/events", json=sample_events)
    assert triage(client, "no-such-event", "resolved").status_code == 404
    hb = next(e for e in sample_events if e["type"] == "heartbeat")
    assert triage(client, hb["event_id"], "resolved").status_code == 422


def test_triage_status_global(client, one_notice):
    triage(client, one_notice["event_id"], "resolved")
    s = client.get("/v1/triage").json()
    assert s["mode"] == "global"
    assert s["session_scoped"] is False
    assert [a["event_id"] for a in s["actions"]] == [one_notice["event_id"]]


# ---- read-only deployment: session-scoped writes ----------------------------------------------------------------


@pytest.fixture
def demo(store):
    ev = notice(home_id=HOME, bssid=NB)
    store.ingest([ev])
    return TestClient(create_app(store, read_only=True)), ev


def test_read_only_writes_are_session_scoped(demo, store):
    c, ev = demo
    a = {"X-TwinSpotter-Session": SID_A}
    b = {"X-TwinSpotter-Session": SID_B}

    r = triage(c, ev["event_id"], "known_neighbour", **a)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["scope"] == "session"
    assert body["session_scoped"] is True
    assert "only" in body["message"].lower()

    assert homes(c, **a)[HOME]["status"] == "ok"
    assert c.get(f"/v1/homes/{HOME}/allowlist", headers=a).json()["known_neighbours"] == [NB]
    assert incident(c, ev["event_id"], **a)["triage"]["scope"] == "session"
    # other visitors, and visitors without a session, see the fleet unchanged
    assert homes(c, **b)[HOME]["status"] == "notice"
    assert homes(c)[HOME]["status"] == "notice"
    assert c.get(f"/v1/homes/{HOME}/allowlist").json()["known_neighbours"] == []
    # nothing was written to the shared database
    assert store.triage_rows() == []
    assert c.get("/v1/triage", headers=a).json()["mode"] == "session"


def test_read_only_write_without_session_gets_one(demo):
    c, ev = demo
    r = triage(c, ev["event_id"], "resolved")
    assert r.status_code == 200
    sid = r.json()["session_id"]
    assert sid and r.headers["X-TwinSpotter-Session"] == sid
    assert homes(c, **{"X-TwinSpotter-Session": sid})[HOME]["open_notices"] == 0
    assert homes(c)[HOME]["open_notices"] == 1


def test_read_only_reopen_in_session(demo):
    c, ev = demo
    a = {"X-TwinSpotter-Session": SID_A}
    triage(c, ev["event_id"], "known_neighbour", **a)
    triage(c, ev["event_id"], "open", **a)
    assert homes(c, **a)[HOME]["status"] == "notice"
    assert c.get(f"/v1/homes/{HOME}/allowlist", headers=a).json()["known_neighbours"] == []


def test_read_only_still_rejects_ingest(demo, sample_events):
    c, _ = demo
    assert c.post("/v1/events", json=sample_events).status_code == 403


def test_triage_writes_are_rate_limited(store):
    ev = notice(home_id=HOME, bssid=NB)
    store.ingest([ev])
    c = TestClient(create_app(store, triage_per_minute=2))
    assert triage(c, ev["event_id"], "acknowledged").status_code == 200
    assert triage(c, ev["event_id"], "open").status_code == 200
    r = triage(c, ev["event_id"], "resolved")
    assert r.status_code == 429
    assert int(r.headers["Retry-After"]) >= 1


def test_session_store_expires_and_caps():
    now = [1000.0]
    s = SessionTriage(ttl_s=60, max_sessions=2, max_actions=2, clock=lambda: now[0])
    row = {"event_id": "e1", "home_id": HOME, "subject_bssid": NB, "kind": "notice", "state": "resolved",
           "note": None, "actor": "demo visitor", "updated_at": "2026-12-11T10:00:00Z"}
    s.put("s1", row)
    assert s.rows("s1")["e1"]["state"] == "resolved"
    now[0] += 61
    assert s.rows("s1") == {}

    s.put("s1", row)
    now[0] += 1
    s.put("s2", row)
    now[0] += 1
    s.put("s3", row)  # over the cap: the least recently used session goes
    assert s.rows("s1") == {}
    assert s.rows("s2") and s.rows("s3")

    s.put("s3", {**row, "event_id": "e2"})
    with pytest.raises(OverflowError):
        s.put("s3", {**row, "event_id": "e3"})
    s.put("s3", {**row, "state": "acknowledged"})  # replacing an existing action is fine


# ---- MCP: operator agents see the state, read-only ------------------------------------------------------------


@pytest.mark.anyio
async def test_mcp_tools_report_state_and_allowlist(store):
    from mcp import Client

    from test_mcp import TOOLS
    from twinspotter_cloud.mcp_server import build_server

    ev = notice(home_id=HOME, bssid=NB)
    store.ingest([ev])
    store.put_triage({"event_id": ev["event_id"], "home_id": HOME, "subject_bssid": NB, "kind": "notice",
                      "state": "known_neighbour", "note": "neighbour", "actor": "operator",
                      "updated_at": "2026-12-11T10:05:00Z"})
    async with Client(build_server(store), raise_exceptions=True) as c:
        assert {t.name for t in (await c.list_tools()).tools} == TOOLS
        s = (await c.call_tool("home_security_status", {"home_id": HOME})).structured_content
        assert s["status"] == "ok"
        assert s["allowlist"]["known_neighbours"] == [NB]
        assert s["latest_incident"]["state"] == "known_neighbour"
        rows = (await c.call_tool("fleet_incidents", {"home_id": HOME})).structured_content["incidents"]
        assert rows[0]["state"] == "known_neighbour"
        assert rows[0]["triage"]["note"] == "neighbour"
