"""Privacy controls: data manifest, enforced retention, per-home export and erase (privacy.py)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from factories import downgrade, heartbeat, readiness, twin
from twinspotter_cloud import privacy
from twinspotter_cloud.queries import Queries
from twinspotter_cloud.api import create_app
from twinspotter_cloud.contract import format_utc
from twinspotter_cloud.store import Store

NOW = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)


def ago(days: float) -> str:
    return format_utc(NOW - timedelta(days=days))


def fixed_clock() -> float:
    return NOW.timestamp()


def policy(**over) -> privacy.RetentionPolicy:
    base = dict(heartbeat_days=7, incident_days=90, readiness_days=30, interval_s=3600, ingest_interval_s=0)
    base.update(over)
    return privacy.RetentionPolicy(**base)


def app_for(store: Store, read_only: bool = False) -> TestClient:
    return TestClient(create_app(store, read_only=read_only, clock=fixed_clock))


# ---- manifest ------------------------------------------------------------------------------------------------


def test_every_contract_field_has_a_category():
    paths = privacy.contract_paths()
    assert ("heartbeat", "cpu_pct") in {(t, p) for t, p, _ in paths}
    assert ("readiness_report", "devices[].caps.sae") in {(t, p) for t, p, _ in paths}
    missing = sorted({p for _, p, _ in paths} - set(privacy.FIELDS))
    assert missing == [], f"contract fields without a privacy category: {missing}"
    for path, info in privacy.FIELDS.items():
        assert info.category in privacy.CATEGORIES, path
        assert info.personal_data in privacy.PERSONAL_DATA, path
        assert info.leaves_home_as in ("clear", "hashed"), path
        assert info.purpose.strip(), path


def test_a_field_without_a_category_fails(monkeypatch):
    fields = dict(privacy.FIELDS)
    del fields["cpu_pct"]
    monkeypatch.setattr(privacy, "FIELDS", fields)
    with pytest.raises(KeyError, match="cpu_pct"):
        privacy.manifest(Store(":memory:"), policy())


def test_manifest_endpoint_lists_fields_tables_and_what_is_never_sent(store):
    c = app_for(store)
    m = c.get("/v1/privacy/manifest").json()
    by_type = {t["type"]: t for t in m["event_types"]}
    assert set(by_type) == {"twin_detected", "downgrade_attempt", "readiness_report", "heartbeat"}
    fields = {f["field"]: f for f in by_type["readiness_report"]["fields"]}
    dev = fields["devices[].device_id"]
    assert dev["category"] == "device_pseudonym" and dev["leaves_home_as"] == "hashed"
    assert dev["personal_data"] == "pseudonymous"
    assert fields["home_id"]["category"] == "home_identifier"
    assert fields["building_id"]["type"] == "string or null"
    assert fields["devices[].caps.sae"]["type"] == "boolean"
    inc = {f["field"]: f for f in by_type["twin_detected"]["fields"]}
    assert inc["subject_bssid"]["leaves_home_as"] == "clear"
    assert by_type["heartbeat"]["retention"]["days"] == 7
    assert by_type["twin_detected"]["retention"]["days"] == 90
    assert by_type["readiness_report"]["retention"]["keeps_latest_per_home"] is True
    assert all(f["visible_to"] for t in m["event_types"] for f in t["fields"])
    tables = {t["table"]: t for t in m["stored_tables"]}
    assert {"events", "triage", "translations", "assistant_usage", "erasure_log"} <= set(tables)
    for name in ("events", "triage", "translations", "assistant_usage", "erasure_log"):
        assert tables[name]["described"] is True, name
        assert all(col["description"] for col in tables[name]["columns"]), name
    never = " ".join(m["never_sent"]).lower()
    assert "payload" in never and "client addresses" in never
    assert m["wording"].startswith("Designed to support")
    assert "compliant" not in str(m).lower()


# ---- retention -----------------------------------------------------------------------------------------------


def seed_aged(store: Store) -> dict[str, list[str]]:
    """Events of every type aged 3, 10, 40, 100 and 200 days, for two homes."""
    ids: dict[str, list[str]] = {}
    evs = []
    for home in ("home-0001", "home-0002"):
        for days in (3, 10, 40, 100, 200):
            for make in (heartbeat, twin, downgrade, readiness):
                ev = make(home_id=home, ts=ago(days))
                evs.append(ev)
                ids.setdefault(f"{ev['type']}:{days}", []).append(ev["event_id"])
    # the fleet clock: the newest event received is "now"
    evs.append(heartbeat(home_id="home-0003", ts=ago(0)))
    r = store.ingest(evs)
    assert r.accepted == len(evs)
    return ids


def present(store: Store) -> set[str]:
    return {r["event_id"] for r in store.rows("SELECT event_id FROM events")}


def test_retention_deletes_each_type_outside_its_window(store):
    ids = seed_aged(store)
    ret = privacy.Retention(store, policy(), clock=fixed_clock)
    report = ret.run()
    kept = present(store)
    for key, eids in ids.items():
        etype, days = key.split(":")
        days = int(days)
        window = {"heartbeat": 7, "twin_detected": 90, "downgrade_attempt": 90, "readiness_report": 30}[etype]
        if days <= window:
            assert set(eids) <= kept, key
        elif etype == "readiness_report":
            continue  # checked below
        else:
            assert not set(eids) & kept, key
    # readiness: inside 30 days kept; older ones gone, except that each home keeps its newest report anyway
    assert not set(ids["readiness_report:40"] + ids["readiness_report:100"] + ids["readiness_report:200"]) & kept
    assert set(ids["readiness_report:3"]) <= kept
    d = report["deleted"]
    assert d["heartbeat"] == 2 * 4  # 10, 40, 100, 200 days, two homes
    assert d["twin_detected"] == 2 * 2 and d["downgrade_attempt"] == 2 * 2  # 100 and 200 days
    assert d["readiness_report"] == 2 * 3  # 40, 100, 200 days
    assert report["total"] == sum(d.values())
    assert ret.last == report


def test_retention_keeps_the_newest_readiness_report_of_each_home_however_old(store):
    old = readiness(home_id="home-0009", ts=ago(400))
    older = readiness(home_id="home-0009", ts=ago(500))
    store.ingest([old, older, heartbeat(home_id="home-0003", ts=ago(0))])
    privacy.Retention(store, policy(), clock=fixed_clock).run()
    kept = present(store)
    assert old["event_id"] in kept and older["event_id"] not in kept


def test_retention_measures_from_the_newest_event_capped_at_wall_clock(store):
    # a historical file: newest event 300 days ago; the cutoffs count back from it, not from today
    hist = [heartbeat(ts=ago(300)), heartbeat(ts=ago(305)), heartbeat(ts=ago(310))]
    store.ingest(hist)
    ret = privacy.Retention(store, policy(), clock=fixed_clock)
    report = ret.run()
    assert report["reference"] == ago(300)
    assert present(store) == {hist[0]["event_id"], hist[1]["event_id"]}
    # a future-dated event does not move the reference past the wall clock
    store.ingest([heartbeat(ts=format_utc(NOW + timedelta(days=30)))])
    assert ret.run()["reference"] == format_utc(NOW)


def test_retention_runs_on_ingest_through_the_api(store, monkeypatch):
    monkeypatch.setenv("TWINSPOTTER_RETENTION_INGEST_INTERVAL_S", "0")
    c = app_for(store)
    old = heartbeat(ts=ago(20))
    assert c.post("/v1/events", json=[old]).status_code == 200
    assert old["event_id"] in present(store)  # it is the newest event, so it is the reference
    assert c.post("/v1/events", json=[heartbeat(ts=ago(0))]).status_code == 200
    assert old["event_id"] not in present(store)
    r = c.get("/v1/privacy/retention").json()
    assert r["last_run"]["deleted"]["heartbeat"] == 1
    assert r["policy"]["heartbeat_days"] == 7


def test_retention_removes_orphaned_translations_and_triage(store):
    t_old = twin(ts=ago(120), severity="warning", bssid_cloned=False)
    store.ingest([t_old, heartbeat(ts=ago(0))])
    store.put_translation(t_old["event_id"], "bn", "v1", {"x": 1})
    store.put_triage({"event_id": t_old["event_id"], "home_id": "home-0001", "subject_bssid": None, "kind": "warning",
                      "state": "acknowledged", "note": None, "actor": "operator", "updated_at": ago(119)})
    report = privacy.Retention(store, policy(), clock=fixed_clock).run()
    assert store.get_translation(t_old["event_id"], "bn", "v1") is None
    assert store.triage_rows() == []
    assert report["deleted"]["triage"] == 1


def test_retention_keeps_known_neighbour_rows_on_the_allowlist(store):
    notice = twin(ts=ago(120), severity="warning", bssid_cloned=False, subject_bssid="02:00:00:00:00:99")
    store.ingest([notice, heartbeat(ts=ago(0))])
    store.put_triage({"event_id": notice["event_id"], "home_id": "home-0001", "subject_bssid": "02:00:00:00:00:99",
                      "kind": "notice", "state": "known_neighbour", "note": None, "actor": "operator",
                      "updated_at": ago(119)})
    privacy.Retention(store, policy(), clock=fixed_clock).run()
    assert notice["event_id"] not in present(store)
    assert [r["state"] for r in store.triage_rows()] == ["known_neighbour"]


def test_retention_coexists_with_replay_pruning(store):
    ids = seed_aged(store)
    store.prune(NOW.timestamp() - 8 * 86400, max_events=None)  # what the replay does: 192 h window
    privacy.Retention(store, policy(), clock=fixed_clock).run()
    kept = present(store)
    assert set(ids["heartbeat:3"]) <= kept and set(ids["twin_detected:3"]) <= kept
    assert not set(ids["twin_detected:10"]) & kept


def test_replay_pruning_an_alarm_does_not_put_its_bssid_back_on_the_allowlist(store):
    """The replay prunes on its own, shorter window. When it deletes the alarm that revoked an allowlist entry, the
    entry must go too: otherwise the BSSID returns to `known_neighbours` and the gateway skips it again."""
    bssid = "02:00:00:00:00:77"
    notice = twin(ts=ago(10), severity="warning", bssid_cloned=False, subject_bssid=bssid)
    alarm = twin(ts=ago(9), severity="critical", subject_bssid=bssid)
    store.ingest([notice, heartbeat(ts=ago(0))])
    store.put_triage({"event_id": notice["event_id"], "home_id": "home-0001", "subject_bssid": bssid,
                      "kind": "notice", "state": "known_neighbour", "note": None, "actor": "operator",
                      "updated_at": ago(10)})
    store.ingest([alarm])
    q = Queries(store)
    assert q.allowlist("home-0001")["known_neighbours"] == []  # revoked by the alarm
    store.prune(NOW.timestamp() - 8 * 86400, max_events=None)  # the replay's 192 h window drops both
    assert alarm["event_id"] not in present(store)
    assert bssid not in q.allowlist("home-0001")["known_neighbours"]


def test_replay_row_cap_dropping_an_alarm_does_not_restore_the_allowlist(store):
    bssid = "02:00:00:00:00:78"
    notice = twin(ts=ago(3), severity="warning", bssid_cloned=False, subject_bssid=bssid)
    alarm = twin(ts=ago(2), severity="critical", subject_bssid=bssid)
    store.ingest([notice, alarm, heartbeat(ts=ago(0)), twin(ts=ago(1), subject_bssid="02:00:00:00:00:79")])
    store.put_triage({"event_id": notice["event_id"], "home_id": "home-0001", "subject_bssid": bssid,
                      "kind": "notice", "state": "known_neighbour", "note": None, "actor": "operator",
                      "updated_at": ago(3)})
    store.prune(0.0, max_events=1)  # the cap: heartbeats go first, then the oldest events
    assert alarm["event_id"] not in present(store)
    assert bssid not in Queries(store).allowlist("home-0001")["known_neighbours"]


def test_retention_policy_from_env(monkeypatch):
    monkeypatch.setenv("TWINSPOTTER_RETENTION_HEARTBEAT_DAYS", "2")
    monkeypatch.setenv("TWINSPOTTER_RETENTION_INCIDENT_DAYS", "30")
    monkeypatch.setenv("TWINSPOTTER_RETENTION_READINESS_DAYS", "bad")
    p = privacy.RetentionPolicy.from_env()
    assert (p.heartbeat_days, p.incident_days, p.readiness_days) == (2, 30, 30)


# ---- export and erase ----------------------------------------------------------------------------------------


def two_homes(store: Store) -> dict[str, dict]:
    a_t = twin(home_id="home-0001", ts=ago(1))
    a_n = twin(home_id="home-0001", ts=ago(1.5), severity="warning", bssid_cloned=False,
               subject_bssid="02:00:00:00:00:42")
    a_r = readiness(home_id="home-0001", ts=ago(2))
    a_h = heartbeat(home_id="home-0001", ts=ago(0))
    b_t = twin(home_id="home-0002", ts=ago(1))
    b_h = heartbeat(home_id="home-0002", ts=ago(0))
    store.ingest([a_t, a_n, a_r, a_h, b_t, b_h])
    store.put_triage({"event_id": a_n["event_id"], "home_id": "home-0001", "subject_bssid": "02:00:00:00:00:42",
                      "kind": "notice", "state": "known_neighbour", "note": "flat 4B", "actor": "operator",
                      "updated_at": ago(1)})
    store.put_triage({"event_id": b_t["event_id"], "home_id": "home-0002", "subject_bssid": None,
                      "kind": "alarm", "state": "acknowledged", "note": None, "actor": "operator",
                      "updated_at": ago(1)})
    store.put_translation(a_t["event_id"], "bn", "v1", {"x": 1})
    return {"a_t": a_t, "a_n": a_n, "a_r": a_r, "a_h": a_h, "b_t": b_t, "b_h": b_h}


def test_export_returns_everything_held_for_the_home(store):
    evs = two_homes(store)
    c = app_for(store)
    r = c.get("/v1/homes/home-0001/export")
    assert r.status_code == 200
    body = r.json()
    assert body["home_id"] == "home-0001"
    assert {e["event_id"] for e in body["events"]} == {evs[k]["event_id"] for k in ("a_t", "a_n", "a_r", "a_h")}
    assert body["counts"]["events"] == 4
    assert [t["note"] for t in body["triage"]] == ["flat 4B"]
    assert body["allowlist"]["known_neighbours"] == ["02:00:00:00:00:42"]
    assert [t["lang"] for t in body["translations"]] == ["bn"]
    assert "home-0002" not in r.text
    assert "attachment" in r.headers.get("content-disposition", "")


def test_export_unknown_home_is_404(store):
    assert app_for(store).get("/v1/homes/home-9999/export").status_code == 404


def test_erase_deletes_the_home_and_writes_a_receipt(store):
    evs = two_homes(store)
    c = app_for(store)
    assert c.post("/v1/homes/home-0001/erase", json={}).status_code == 422  # confirmation required
    r = c.post("/v1/homes/home-0001/erase", json={"confirm": "home-0001"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["dry_run"] is False and body["erased"] is True
    assert body["counts"]["events"] == 4
    assert body["counts"]["events_by_type"] == {"twin_detected": 2, "readiness_report": 1, "heartbeat": 1}
    assert body["counts"]["triage"] == 1 and body["counts"]["allowlist_entries"] == 1
    assert body["counts"]["translations"] == 1
    receipt = body["receipt"]
    assert receipt["home_id"] == "home-0001" and receipt["counts"]["events"] == 4
    # nothing left for the home anywhere
    assert c.get("/v1/homes/home-0001").status_code == 404
    assert c.get("/v1/incidents", params={"home_id": "home-0001"}).json()["count"] == 0
    assert c.get("/v1/homes/home-0001/allowlist").status_code == 404
    assert store.get_translation(evs["a_t"]["event_id"], "bn", "v1") is None
    ex = c.get("/v1/homes/home-0001/export").json()
    assert ex["events"] == [] and ex["triage"] == [] and len(ex["erasure_receipts"]) == 1
    # the other home is untouched
    assert {e["event_id"] for e in store.query("SELECT body, ts FROM events WHERE home_id = 'home-0002'")} == {
        evs["b_t"]["event_id"], evs["b_h"]["event_id"]}
    assert len(store.triage_rows("home-0002")) == 1
    receipts = c.get("/v1/privacy/erasures").json()["erasures"]
    assert [x["home_id"] for x in receipts] == ["home-0001"]
    assert "flat 4B" not in str(receipts)  # receipts hold counts, never content


def test_erase_dry_run_on_a_writable_deployment(store):
    two_homes(store)
    c = app_for(store)
    before = store.count()
    r = c.post("/v1/homes/home-0001/erase?dry_run=true", json={"confirm": "home-0001"}).json()
    assert r["dry_run"] is True and r["erased"] is False and r["counts"]["events"] == 4
    assert store.count() == before and r["receipt"] is None


def test_erase_is_a_dry_run_on_the_read_only_demo(store):
    two_homes(store)
    c = app_for(store, read_only=True)
    before = (store.count(), len(store.triage_rows()))
    r = c.post("/v1/homes/home-0001/erase", json={"confirm": "home-0001"})
    assert r.status_code == 200
    body = r.json()
    assert body["dry_run"] is True and body["erased"] is False and body["read_only"] is True
    assert body["counts"]["events"] == 4
    assert "nothing was deleted" in body["message"].lower()
    assert (store.count(), len(store.triage_rows())) == before
    assert c.get("/v1/privacy/erasures").json()["erasures"] == []


def test_erase_and_export_are_rate_limited(store, monkeypatch):
    monkeypatch.setenv("TWINSPOTTER_PRIVACY_PER_MINUTE", "2")
    two_homes(store)
    c = app_for(store)
    assert c.get("/v1/homes/home-0001/export").status_code == 200
    assert c.get("/v1/homes/home-0001/export").status_code == 200
    r = c.get("/v1/homes/home-0001/export")
    assert r.status_code == 429 and "Retry-After" in r.headers
    assert c.post("/v1/homes/home-0001/erase?dry_run=true", json={"confirm": "home-0001"}).status_code == 200
    assert c.post("/v1/homes/home-0001/erase?dry_run=true", json={"confirm": "home-0001"}).status_code == 200
    assert c.post("/v1/homes/home-0001/erase?dry_run=true", json={"confirm": "home-0001"}).status_code == 429


def test_erase_unknown_home_is_404(store):
    assert app_for(store).post("/v1/homes/home-9999/erase", json={"confirm": "home-9999"}).status_code == 404


def test_erase_and_export_cover_household_links(store):
    from twinspotter_cloud import household

    store.ingest([twin(home_id="home-0001", severity="warning", bssid_cloned=False)])
    with store.transaction() as cur:
        cur.executescript(household.SCHEMA_SQL + privacy.ERASURE_SQL)
        cur.execute(
            "INSERT INTO household_prompts VALUES (?,?,?,?,?,?,?,?,?)",
            ("ev-x", "home-0001", "hash-x", "2026-12-11T10:00:00Z", "2026-12-14T10:00:00Z", 0.0, None, None, None),
        )
    assert privacy._counts(store, "home-0001")["household_prompts"] == 1
    assert privacy.erase_home(store, "home-0001", dry_run=True)["counts"]["household_prompts"] == 1
    assert store.scalar("SELECT COUNT(*) FROM household_prompts") == 1
    done = privacy.erase_home(store, "home-0001", dry_run=False)
    assert done["counts"]["household_prompts"] == 1
    assert store.scalar("SELECT COUNT(*) FROM household_prompts") == 0
    assert "household_prompts" in privacy.TABLES
