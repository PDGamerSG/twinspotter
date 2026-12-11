"""Household confirmation: a short-lived link per notice, the household's answer and its effect on triage."""

from __future__ import annotations

import hashlib

import pytest
from fastapi.testclient import TestClient

import factories as f
from conftest import SAMPLE_FILE
from test_notices import notice
from twinspotter_cloud import household_text as ht
from twinspotter_cloud.api import create_app
from twinspotter_cloud.contract import ContractError, validate_event
from twinspotter_cloud.mcp_server import build_server

HOME = "home-0001"
NB = "9e:00:00:00:00:01"
SID_A = "sessionAAAAAAAAAAAAAAAA"
SID_B = "sessionBBBBBBBBBBBBBBBB"
ORIGIN = "https://twinspotter.pallabdas.me"
T0 = 1_797_000_000.0  # wall clock for the tests (December 2026)


class Clock:
    def __init__(self, t: float = T0):
        self.t = t

    def __call__(self) -> float:
        return self.t


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def app_client(store, clock):
    return TestClient(create_app(store, clock=clock))


@pytest.fixture
def one_notice(app_client):
    ev = notice(home_id=HOME, bssid=NB.upper())
    r = app_client.post("/v1/events", json=[ev, f.readiness(home_id=HOME, ts="2026-12-11T09:00:00Z")])
    assert r.status_code == 200, r.text
    return ev


def issue(client, event_id, **headers):
    return client.post(f"/v1/incidents/{event_id}/household", headers={"Origin": ORIGIN, **headers})


def answer(client, token, value, **headers):
    return client.post(f"/v1/household/{token}/answer", json={"answer": value}, headers=headers)


def homes(client, **headers):
    return {h["home_id"]: h for h in client.get("/v1/homes", headers=headers).json()["homes"]}


def incident(client, event_id, **headers):
    rows = client.get("/v1/incidents", headers=headers).json()["incidents"]
    return next(r for r in rows if r["event_id"] == event_id)


def prompts(client, **headers):
    return client.get(f"/v1/household?home_id={HOME}", headers=headers).json()["prompts"]


# ---- issuing a link ----------------------------------------------------------------------------------------


def test_issue_returns_a_link_and_three_messages_not_sent(app_client, one_notice):
    r = issue(app_client, one_notice["event_id"])
    assert r.status_code == 200, r.text
    body = r.json()
    token = body["token"]
    assert len(token) >= 20
    assert body["path"] == f"/h/{token}"
    assert body["link"] == f"{ORIGIN}/h/{token}"
    assert body["sent"] is False
    assert "not sent" in body["sent_note"].lower()
    assert body["expires_in_hours"] == 72
    assert set(body["messages"]) == {"en", "hi", "ta"}
    for lang, m in body["messages"].items():
        assert body["link"] in m["text"]
        assert m["chars"] <= m["limit"], (lang, m)
    # no personal or operator data in the link or the message
    for value in (HOME, NB, NB.upper(), one_notice["event_id"], "bldg"):
        assert value not in body["link"]
        assert all(value not in m["text"] for m in body["messages"].values())
    assert one_notice["ssid"] in body["messages"]["en"]["text"]


def test_only_open_notices_can_be_asked(app_client, one_notice):
    alarm = f.twin(home_id=HOME, subject_bssid="a4:91:b1:00:00:09")
    app_client.post("/v1/events", json=[alarm])
    assert issue(app_client, alarm["event_id"]).status_code == 422
    assert issue(app_client, "no-such-event").status_code == 404
    app_client.post(f"/v1/incidents/{one_notice['event_id']}/triage", json={"state": "resolved"})
    assert issue(app_client, one_notice["event_id"]).status_code == 409


def test_token_is_random_and_not_stored_in_clear(app_client, store, one_notice):
    t1 = issue(app_client, one_notice["event_id"]).json()["token"]
    t2 = issue(app_client, one_notice["event_id"]).json()["token"]
    assert t1 != t2
    dump = "\n".join(str(r) for r in store.rows("SELECT * FROM household_prompts"))
    assert t1 not in dump and t2 not in dump
    assert hashlib.sha256(t2.encode()).hexdigest() in dump


def test_a_new_link_replaces_the_old_one(app_client, one_notice):
    old = issue(app_client, one_notice["event_id"]).json()["token"]
    new = issue(app_client, one_notice["event_id"]).json()["token"]
    assert app_client.get(f"/v1/household/{old}").status_code == 404
    assert app_client.get(f"/v1/household/{new}").status_code == 200
    assert len(prompts(app_client)) == 1  # one notice per token, one live token per notice


# ---- the household page --------------------------------------------------------------------------------------


def test_page_shows_question_answers_and_safety_without_operator_data(app_client, one_notice):
    token = issue(app_client, one_notice["event_id"]).json()["token"]
    for lang in ("en", "hi", "ta"):
        r = app_client.get(f"/v1/household/{token}?lang={lang}")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["lang"] == lang
        assert body["status"] == "awaiting"
        assert one_notice["ssid"] in body["texts"]["question"]
        assert [a["id"] for a in body["answers"]] == ["yes_known", "no_not_ours", "not_sure"]
        assert len(body["texts"]["safety"]) >= 2
        flat = str(body)
        for value in (HOME, NB, NB.upper(), one_notice["event_id"], "bldg-01"):
            assert value not in flat
    assert app_client.get(f"/v1/household/{token}?lang=xx").status_code == 422


def test_tampered_or_unknown_token_is_404(app_client, one_notice):
    token = issue(app_client, one_notice["event_id"]).json()["token"]
    tampered = token[:-1] + ("A" if token[-1] != "A" else "B")
    for bad in (tampered, "x" * 22, "short", one_notice["event_id"]):
        assert app_client.get(f"/v1/household/{bad}").status_code == 404
        assert answer(app_client, bad, "yes_known").status_code == 404
    body = app_client.get(f"/v1/household/{tampered}?lang=hi").json()
    assert body["texts"]["error"]  # the page can still explain the error in the chosen language


def test_link_expires(app_client, clock, one_notice):
    token = issue(app_client, one_notice["event_id"]).json()["token"]
    clock.t += 71 * 3600
    assert app_client.get(f"/v1/household/{token}").status_code == 200
    clock.t += 2 * 3600
    r = app_client.get(f"/v1/household/{token}")
    assert r.status_code == 410
    assert "expired" in r.json()["texts"]["error"].lower()
    assert answer(app_client, token, "yes_known").status_code == 410
    assert incident(app_client, one_notice["event_id"])["state"] == "open"
    assert prompts(app_client)[0]["status"] == "expired"


# ---- answers ---------------------------------------------------------------------------------------------------


def test_yes_allowlists_the_bssid_as_household(app_client, one_notice):
    before = app_client.get("/v1/fleet/summary").json()["open_notices"]
    token = issue(app_client, one_notice["event_id"]).json()["token"]
    r = answer(app_client, token, "yes_known")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "answered"
    assert body["answer"] == "yes_known"
    assert body["outcome"] == "allowlisted"
    assert body["result"]

    assert app_client.get("/v1/fleet/summary").json()["open_notices"] == before - 1
    allow = app_client.get(f"/v1/homes/{HOME}/allowlist").json()
    assert allow["known_neighbours"] == [NB]
    assert allow["entries"][0]["actor"] == "household"
    row = incident(app_client, one_notice["event_id"])
    assert row["state"] == "known_neighbour"
    assert row["triage"]["actor"] == "household"
    p = prompts(app_client)[0]
    assert (p["status"], p["answer"], p["outcome"]) == ("answered", "yes_known", "allowlisted")
    # an answer is final; the operator can issue a new link
    assert answer(app_client, token, "no_not_ours").status_code == 409


def test_yes_is_overridden_by_an_alarm_from_that_bssid(app_client, one_notice):
    token = issue(app_client, one_notice["event_id"]).json()["token"]
    alarm = f.twin(home_id=HOME, ts="2026-12-11T10:30:00Z", subject_bssid=NB, bssid_cloned=False)
    app_client.post("/v1/events", json=[alarm])

    page = app_client.get(f"/v1/household/{token}").json()
    assert page["alarm"] is True
    r = answer(app_client, token, "yes_known")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["outcome"] == "alarm_overrides"
    assert "alarm" in body["result"].lower()
    assert app_client.get(f"/v1/homes/{HOME}/allowlist").json()["known_neighbours"] == []
    assert incident(app_client, one_notice["event_id"])["triage"] is None


def test_a_later_alarm_revokes_a_household_allowlist_entry(app_client, one_notice):
    token = issue(app_client, one_notice["event_id"]).json()["token"]
    answer(app_client, token, "yes_known")
    alarm = f.twin(home_id=HOME, ts="2026-12-11T11:00:00Z", subject_bssid=NB, bssid_cloned=False)
    app_client.post("/v1/events", json=[alarm])
    allow = app_client.get(f"/v1/homes/{HOME}/allowlist").json()
    assert allow["known_neighbours"] == []
    assert allow["entries"][0]["revoked"] is True
    assert allow["entries"][0]["actor"] == "household"
    assert app_client.get(f"/v1/household/{token}").json()["alarm"] is True


def test_no_flags_the_notice_for_the_operator_without_an_alarm(app_client, one_notice):
    token = issue(app_client, one_notice["event_id"]).json()["token"]
    r = answer(app_client, token, "no_not_ours")
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "flagged"
    row = incident(app_client, one_notice["event_id"])
    assert row["kind"] == "notice"
    assert row["state"] == "open"  # still waiting for the operator, still counted
    h = homes(app_client)[HOME]
    assert h["status"] == "notice"
    assert h["open_incidents"] == 0  # not an alarm
    assert app_client.get(f"/v1/homes/{HOME}/allowlist").json()["known_neighbours"] == []
    s = app_client.get("/v1/household/summary").json()
    assert s["household_says_unknown"] == 1
    assert s["queue"][0]["event_id"] == one_notice["event_id"]
    assert s["queue"][0]["home_id"] == HOME


def test_not_sure_keeps_the_notice_open_and_can_be_answered_again(app_client, one_notice):
    token = issue(app_client, one_notice["event_id"]).json()["token"]
    r = answer(app_client, token, "not_sure")
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "recorded"
    assert incident(app_client, one_notice["event_id"])["state"] == "open"
    assert prompts(app_client)[0]["answer"] == "not_sure"
    r = answer(app_client, token, "yes_known")
    assert r.status_code == 200
    assert r.json()["outcome"] == "allowlisted"


def test_bad_answer_is_422(app_client, one_notice):
    token = issue(app_client, one_notice["event_id"]).json()["token"]
    assert answer(app_client, token, "maybe").status_code == 422
    r = app_client.post(f"/v1/household/{token}/answer", content=b"not json")
    assert r.status_code == 422


def test_summary_counts_awaiting_and_answered(app_client, one_notice):
    other = notice(home_id="home-0002", bssid="9e:00:00:00:00:02")
    app_client.post("/v1/events", json=[other])
    s = app_client.get("/v1/household/summary").json()
    assert (s["awaiting"], s["answered"]) == (0, 0)
    t1 = issue(app_client, one_notice["event_id"]).json()["token"]
    issue(app_client, other["event_id"])
    s = app_client.get("/v1/household/summary").json()
    assert (s["awaiting"], s["answered"]) == (2, 0)
    answer(app_client, t1, "yes_known")
    s = app_client.get("/v1/household/summary").json()
    assert (s["awaiting"], s["answered"]) == (1, 1)
    assert s["by_answer"]["yes_known"] == 1


# ---- messages ----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("origin", ["https://twinspotter.pallabdas.me", "http://127.0.0.1:5273"])
def test_sms_fits_its_limit_with_the_longest_ssid(origin):
    link = origin + "/h/" + "A" * 22
    for ssid in ("x", "Sharma Family WiFi 5G", "W" * 32):
        for lang in ht.LANGS:
            m = ht.compose_sms(lang, ssid, link)
            assert m["chars"] <= m["limit"], (lang, ssid, m)
            assert link in m["text"]
        en = ht.compose_sms("en", ssid, link)
        assert en["limit"] == 160
        assert en["encoding"] == "GSM-7"
        assert en["segments"] == 1


def test_sms_shortens_a_long_ssid_instead_of_overflowing():
    link = "https://a-very-long-operator-domain.example.com/h/" + "A" * 22
    m = ht.compose_sms("en", "W" * 32, link)
    assert m["chars"] <= 160
    assert "..." in m["text"]
    assert link in m["text"]


def test_sms_limits_for_hindi_and_tamil_are_three_unicode_segments():
    assert ht.SMS_LIMITS["hi"] == ht.SMS_LIMITS["ta"] == 201
    m = ht.compose_sms("hi", "Home", "https://x.example/h/" + "A" * 22)
    assert m["encoding"] == "UCS-2"
    assert m["segments"] <= 3


def test_every_language_has_every_page_string():
    keys = set(ht.TEXTS["en"])
    for lang in ht.LANGS:
        assert set(ht.TEXTS[lang]) == keys, lang
        assert "{ssid}" in ht.SMS[lang] and "{link}" in ht.SMS[lang]


# ---- read-only public demo ---------------------------------------------------------------------------------------


@pytest.fixture
def demo(store, clock):
    ev = notice(home_id=HOME, bssid=NB)
    store.ingest([ev])
    return TestClient(create_app(store, read_only=True, clock=clock)), ev


def test_read_only_links_and_answers_stay_in_the_session(demo, store):
    c, ev = demo
    a = {"X-TwinSpotter-Session": SID_A}
    b = {"X-TwinSpotter-Session": SID_B}
    r = issue(c, ev["event_id"], **a)
    assert r.status_code == 200, r.text
    assert r.json()["scope"] == "session"
    token = r.json()["token"]

    # another browser cannot open or answer this visitor's link
    assert c.get(f"/v1/household/{token}", headers=b).status_code == 404
    assert answer(c, token, "yes_known", **b).status_code == 404
    assert c.get(f"/v1/household/{token}").status_code == 404

    assert answer(c, token, "yes_known", **a).status_code == 200
    assert homes(c, **a)[HOME]["status"] == "ok"
    assert c.get(f"/v1/homes/{HOME}/allowlist", headers=a).json()["known_neighbours"] == [NB]
    assert prompts(c, **a)[0]["answer"] == "yes_known"
    # nobody else sees it, and nothing was written to the shared database
    assert homes(c, **b)[HOME]["status"] == "notice"
    assert homes(c)[HOME]["status"] == "notice"
    assert prompts(c, **b) == []
    assert c.get("/v1/household/summary", headers=b).json()["answered"] == 0
    assert store.triage_rows() == []
    assert store.rows("SELECT * FROM household_prompts") == []


def test_read_only_issue_without_session_gets_one(demo):
    c, ev = demo
    r = issue(c, ev["event_id"])
    assert r.status_code == 200
    sid = r.json()["session_id"]
    assert r.headers["X-TwinSpotter-Session"] == sid
    assert c.get(f"/v1/household/{r.json()['token']}", headers={"X-TwinSpotter-Session": sid}).status_code == 200


def test_household_writes_are_rate_limited(store, clock, monkeypatch):
    monkeypatch.setenv("TWINSPOTTER_HOUSEHOLD_PER_MINUTE", "3")
    ev = notice(home_id=HOME, bssid=NB)
    store.ingest([ev])
    c = TestClient(create_app(store, read_only=True, clock=clock))
    a = {"X-TwinSpotter-Session": SID_A}
    codes = [issue(c, ev["event_id"], **a).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


# ---- MCP and contract ------------------------------------------------------------------------------------------


def test_mcp_reads_household_answer_state(app_client, store, one_notice):
    token = issue(app_client, one_notice["event_id"]).json()["token"]
    answer(app_client, token, "no_not_ours")
    from twinspotter_cloud.household import household_answers

    out = household_answers(store, home_id=HOME)
    assert out["household_says_unknown"] == 1
    item = out["prompts"][0]
    assert item["event_id"] == one_notice["event_id"]
    assert item["answer"] == "no_not_ours"
    assert item["incident_state"] == "open"
    assert "token" not in item and "token_hash" not in item


@pytest.mark.anyio
async def test_mcp_tool_is_listed(store):
    mcp = build_server(store)
    names = [t.name for t in await mcp.list_tools()]
    assert "household_answers" in names


def test_household_flow_leaves_events_and_contract_unchanged(app_client, store, one_notice):
    before = store.rows("SELECT event_id, body FROM events ORDER BY event_id")
    sample_hash = hashlib.sha256(SAMPLE_FILE.read_bytes()).hexdigest()
    token = issue(app_client, one_notice["event_id"]).json()["token"]
    answer(app_client, token, "yes_known")
    assert store.rows("SELECT event_id, body FROM events ORDER BY event_id") == before
    assert hashlib.sha256(SAMPLE_FILE.read_bytes()).hexdigest() == sample_hash
    # the contract still rejects any household field on an event
    with pytest.raises(ContractError):
        validate_event({**one_notice, "household_answer": "yes_known"})
    # the gateway-facing allowlist keeps its shape
    allow = app_client.get(f"/v1/homes/{HOME}/allowlist").json()
    assert allow["known_neighbours"] == [NB]
