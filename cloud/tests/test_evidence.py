"""Incident evidence bundle: deterministic ZIP, integrity manifest, optional HMAC signature, verification."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile

import pytest
from fastapi.testclient import TestClient

from factories import heartbeat, twin
from twinspotter_cloud import evidence as EV
from twinspotter_cloud.api import create_app
from twinspotter_cloud.export import ocsf_missing
from twinspotter_cloud.queries import Queries

KEY = "test-bundle-key-0123456789abcdef"
NAMES = ["MANIFEST.json", "context.json", "event.json", "evidence.json", "explanation.en.json", "ocsf.json"]


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.delenv(EV.KEY_ENV, raising=False)


@pytest.fixture
def events() -> dict[str, dict]:
    alarm = twin("home-0001", "2026-12-11T10:00:00Z", client_id="dev-3fa2c1")
    notice = twin("home-0001", "2026-12-11T11:00:00Z", severity="warning", bssid_cloned=False,
                  subject_bssid="12:34:56:aa:bb:cc", attacker_fp="fp-bbbb0002")
    near = heartbeat("home-0001", "2026-12-11T10:05:00Z", witnesses_online=2)
    far = heartbeat("home-0001", "2026-12-11T10:30:00Z", witnesses_online=2)
    other = heartbeat("home-0002", "2026-12-11T10:01:00Z", witnesses_online=1)
    return {"alarm": alarm, "notice": notice, "near": near, "far": far, "other": other}


@pytest.fixture
def app(store, events):
    r = store.ingest(list(events.values()), received_at=lambda e: e["ts"])
    assert not r.rejected, r.rejected
    return TestClient(create_app(store))


def bundle(client: TestClient, event_id: str) -> bytes:
    r = client.get(f"/v1/incidents/{event_id}/bundle")
    assert r.status_code == 200, r.text
    return r.content


def entries(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


def rezip(files: dict[str, bytes]) -> bytes:
    return EV.zip_bytes(files)


# ---- the bundle ------------------------------------------------------------------------------------------------


def test_bundle_is_a_zip_with_every_file_and_a_download_name(app, events):
    eid = events["alarm"]["event_id"]
    r = app.get(f"/v1/incidents/{eid}/bundle")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/zip"
    assert r.headers["content-disposition"] == f"attachment; filename=twinspotter-incident-{eid}.zip"
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        assert zf.namelist() == NAMES  # sorted
        assert all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in zf.infolist())
    m = json.loads(entries(r.content)["MANIFEST.json"])
    assert r.headers["x-twinspotter-bundle-sha256"] == m["bundle_sha256"]


def test_same_incident_gives_identical_bytes(app, events):
    eid = events["alarm"]["event_id"]
    assert bundle(app, eid) == bundle(app, eid)


def test_event_json_is_the_stored_body_exactly(app, store, events):
    eid = events["alarm"]["event_id"]
    stored = store.scalar("SELECT body FROM events WHERE event_id = ?", (eid,))
    assert entries(bundle(app, eid))["event.json"] == stored.encode()
    assert json.loads(stored)["client_id"] == "dev-3fa2c1"


def test_manifest_hashes_every_file_and_itself(app, events):
    files = entries(bundle(app, events["alarm"]["event_id"]))
    m = json.loads(files["MANIFEST.json"])
    listed = {f["name"]: f for f in m["files"]}
    assert sorted(listed) == [n for n in NAMES if n != "MANIFEST.json"]
    for name, f in listed.items():
        assert f["sha256"] == hashlib.sha256(files[name]).hexdigest()
        assert f["bytes"] == len(files[name])
    body = {k: v for k, v in m.items() if k not in ("bundle_sha256", "signature")}
    canon = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    assert m["bundle_sha256"] == hashlib.sha256(canon).hexdigest()
    assert m["signature"] == {"status": "unsigned"}
    assert m["title"] == "Integrity manifest"
    assert "not a legal chain of custody" in m["wording"]
    assert "chain of custody" not in m["title"].lower()


def test_manifest_states_the_pseudonymisation(app, events):
    m = app.get(f"/v1/incidents/{events['alarm']['event_id']}/bundle/manifest").json()
    p = m["privacy"]
    assert p["device_pseudonym_fields"] == ["attacker_fp", "client_id"]
    assert p["clear_identifier_fields"] == ["ssid", "subject_bssid"]
    assert "HMAC-SHA256" in p["device_addresses"] and "never receives a device address in clear" in p["device_addresses"]


def test_contents_explanation_evidence_ocsf_and_context(app, events):
    eid = events["alarm"]["event_id"]
    c = app.get(f"/v1/incidents/{eid}/bundle/contents").json()
    f = c["files"]
    assert f["explanation.en.json"]["lang"] == "en" and f["explanation.en.json"]["kind"] == "alarm"
    assert f["evidence.json"]["checks"] == events["alarm"]["evidence"]
    assert f["evidence.json"]["kind"] == "alarm"
    assert ocsf_missing(f["ocsf.json"]) == []
    assert f["ocsf.json"]["finding_info"]["uid"] == eid
    ctx = f["context.json"]
    assert ctx["home_id"] == "home-0001" and ctx["building_id"] == "bldg-01"
    assert ctx["witnesses"]["tier"] == "one_node" and ctx["witnesses"]["heard"] == ["node-1"]
    # only the heartbeat of this home within 10 minutes of the event
    assert [b["event_id"] for b in ctx["heartbeats"]] == [events["near"]["event_id"]]
    assert ctx["triage"]["state"] == "open" and ctx["triage"]["action"] is None
    assert ctx["household"] is None
    assert ctx["delivery"] == {"received_at": "2026-12-11T10:00:00Z", "delivery_lag_s": 0, "delayed": False}
    assert ctx["simulated"] is False
    assert c["manifest"]["bundle_sha256"] == app.get(f"/v1/incidents/{eid}/bundle/manifest").json()["bundle_sha256"]


def test_notice_bundle_and_triage_change_the_hash(app, events):
    eid = events["notice"]["event_id"]
    before = app.get(f"/v1/incidents/{eid}/bundle/manifest").json()
    c = app.get(f"/v1/incidents/{eid}/bundle/contents").json()
    assert c["files"]["evidence.json"]["kind"] == "notice"
    assert c["files"]["ocsf.json"]["severity"] == "Low"
    r = app.post(f"/v1/incidents/{eid}/triage", json={"state": "known_neighbour", "note": "flat 3B"})
    assert r.status_code == 200, r.text
    after = app.get(f"/v1/incidents/{eid}/bundle/contents").json()
    assert after["files"]["context.json"]["triage"]["state"] == "known_neighbour"
    assert after["files"]["context.json"]["triage"]["action"]["note"] == "flat 3B"
    assert after["manifest"]["bundle_sha256"] != before["bundle_sha256"]
    # event.json is unchanged by triage
    def of(m):
        return next(f for f in m["files"] if f["name"] == "event.json")

    assert of(after["manifest"]) == of(before)


def test_household_answer_is_in_the_context(app, store, events):
    eid = events["notice"]["event_id"]
    r = app.post(f"/v1/incidents/{eid}/household", headers={"Origin": "http://localhost:5273"})
    assert r.status_code == 200, r.text
    token = r.json()["token"]
    assert app.post(f"/v1/household/{token}/answer", json={"answer": "no_not_ours"}).status_code == 200
    hh = app.get(f"/v1/incidents/{eid}/bundle/contents").json()["files"]["context.json"]["household"]
    assert hh["answer"] == "no_not_ours" and hh["outcome"] == "flagged"
    assert "token" not in json.dumps(hh)


def test_unknown_and_non_incident_events(app, events):
    assert app.get("/v1/incidents/nope/bundle").status_code == 404
    assert app.get("/v1/incidents/nope/bundle/manifest").status_code == 404
    assert app.get(f"/v1/incidents/{events['near']['event_id']}/bundle").status_code == 422


def test_signed_with_a_key_from_the_environment(app, events, monkeypatch):
    monkeypatch.setenv(EV.KEY_ENV, KEY)
    m = app.get(f"/v1/incidents/{events['alarm']['event_id']}/bundle/manifest").json()
    sig = m["signature"]
    assert sig["status"] == "signed" and sig["algorithm"] == "HMAC-SHA256"
    import hmac
    expected = hmac.new(KEY.encode(), m["bundle_sha256"].encode(), hashlib.sha256).hexdigest()
    assert sig["value"] == expected
    assert sig["key_id"] == hashlib.sha256(KEY.encode()).hexdigest()[:8]


def test_a_short_key_is_ignored(app, events, monkeypatch):
    monkeypatch.setenv(EV.KEY_ENV, "short")
    m = app.get(f"/v1/incidents/{events['alarm']['event_id']}/bundle/manifest").json()
    assert m["signature"] == {"status": "unsigned"}


def test_no_key_is_built_in():
    with open(EV.__file__) as fh:
        src = fh.read()
    assert "os.environ.get(KEY_ENV" in src
    assert EV.signing_key() is None


def test_replay_marks_the_bundle_simulated(store, events):
    store.ingest([events["alarm"]], received_at=lambda e: e["ts"])

    class FakeReplay:
        def status(self):
            return {}

    router = EV.build_router(store, lambda _r: Queries(store), replay=FakeReplay())
    from fastapi import FastAPI

    app = FastAPI()
    app.include_router(router)
    c = TestClient(app).get(f"/v1/incidents/{events['alarm']['event_id']}/bundle/contents").json()
    assert c["manifest"]["simulated"] is True and c["files"]["context.json"]["simulated"] is True


# ---- verify_bundle (pure) --------------------------------------------------------------------------------------


def test_verify_a_good_bundle(app, events):
    out = EV.verify_bundle(bundle(app, events["alarm"]["event_id"]))
    assert out["ok"] and out["readable"] and out["bundle_hash"]["match"]
    assert [f["status"] for f in out["files"]] == ["ok"] * 5
    assert out["signature"] == {"status": "unsigned"}
    assert out["event_id"] == events["alarm"]["event_id"]


def test_verify_a_tampered_file(app, events):
    files = entries(bundle(app, events["alarm"]["event_id"]))
    ev = json.loads(files["event.json"])
    ev["severity"] = "info"
    files["event.json"] = json.dumps(ev).encode()
    out = EV.verify_bundle(rezip(files))
    assert not out["ok"]
    status = {f["name"]: f["status"] for f in out["files"]}
    assert status["event.json"] == "mismatch"
    assert all(s == "ok" for n, s in status.items() if n != "event.json")
    assert out["bundle_hash"]["match"]  # the manifest itself was not touched


def test_verify_a_tampered_manifest(app, events):
    files = entries(bundle(app, events["alarm"]["event_id"]))
    m = json.loads(files["MANIFEST.json"])
    m["home_id"] = "home-9999"
    files["MANIFEST.json"] = json.dumps(m).encode()
    out = EV.verify_bundle(rezip(files))
    assert not out["ok"] and not out["bundle_hash"]["match"]


def test_verify_missing_and_unexpected_files(app, events):
    files = entries(bundle(app, events["alarm"]["event_id"]))
    del files["ocsf.json"]
    files["extra.txt"] = b"hello"
    out = EV.verify_bundle(rezip(files))
    status = {f["name"]: f["status"] for f in out["files"]}
    assert status["ocsf.json"] == "missing" and status["extra.txt"] == "unexpected"
    assert not out["ok"]


def test_a_rewritten_manifest_passes_the_hash_but_fails_the_signature(app, events, monkeypatch):
    monkeypatch.setenv(EV.KEY_ENV, KEY)
    files = entries(bundle(app, events["alarm"]["event_id"]))
    files["event.json"] = files["event.json"].replace(b'"critical"', b'"info"')
    m = json.loads(files["MANIFEST.json"])
    for f in m["files"]:
        if f["name"] == "event.json":
            f["sha256"] = hashlib.sha256(files["event.json"]).hexdigest()
            f["bytes"] = len(files["event.json"])
    m["bundle_sha256"] = hashlib.sha256(EV.canonical_manifest(m)).hexdigest()
    files["MANIFEST.json"] = json.dumps(m).encode()
    forged = rezip(files)
    assert EV.verify_bundle(forged)["signature"]["status"] == "not_checked"
    out = EV.verify_bundle(forged, KEY.encode())
    assert out["bundle_hash"]["match"] and out["signature"]["status"] == "invalid" and not out["ok"]
    good = EV.verify_bundle(bundle(app, events["alarm"]["event_id"]), KEY.encode())
    assert good["ok"] and good["signature"]["status"] == "valid"


@pytest.mark.parametrize("data, error", [
    (b"not a zip", "not a ZIP file"),
    (EV.zip_bytes({"a.txt": b"x"}), "no MANIFEST.json"),
    (EV.zip_bytes({"MANIFEST.json": b"{"}), "not valid JSON"),
    (EV.zip_bytes({"MANIFEST.json": b"{}"}), "no list of files"),
])
def test_verify_rejects_what_is_not_a_bundle(data, error):
    out = EV.verify_bundle(data)
    assert not out["ok"] and not out["readable"] and error in out["error"]


def test_verify_refuses_too_many_entries():
    out = EV.verify_bundle(EV.zip_bytes({f"f{i}": b"" for i in range(EV.MAX_ENTRIES + 1)}))
    assert not out["readable"] and "entries" in out["error"]


# ---- POST /v1/bundles/verify -----------------------------------------------------------------------------------


def test_verify_endpoint_good_and_tampered(app, events):
    data = bundle(app, events["alarm"]["event_id"])
    r = app.post("/v1/bundles/verify", files={"file": ("b.zip", data, "application/zip")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["ok"] and body["server_copy"]["available"] and body["server_copy"]["match"]
    files = entries(data)
    files["evidence.json"] = files["evidence.json"].replace(b"node-1", b"node-9")
    r = app.post("/v1/bundles/verify", files={"file": ("b.zip", rezip(files), "application/zip")})
    body = r.json()
    assert not body["ok"]
    assert {f["name"]: f["status"] for f in body["files"]}["evidence.json"] == "mismatch"


def test_verify_endpoint_size_cap_and_bad_requests(app):
    big = b"0" * (EV.MAX_UPLOAD_BYTES + 1)
    r = app.post("/v1/bundles/verify", files={"file": ("b.zip", big, "application/zip")})
    assert r.status_code == 413
    assert app.post("/v1/bundles/verify", content=b"x", headers={"content-type": "application/zip"}).status_code == 422
    assert app.post("/v1/bundles/verify", data={"other": "x"}).status_code == 422
    r = app.post("/v1/bundles/verify", files={"file": ("b.zip", b"nope", "application/zip")})
    assert r.status_code == 200 and r.json()["readable"] is False


def test_verify_endpoint_works_on_a_read_only_deployment(store, events):
    store.ingest([events["alarm"]], received_at=lambda e: e["ts"])
    c = TestClient(create_app(store, read_only=True))
    data = c.get(f"/v1/incidents/{events['alarm']['event_id']}/bundle").content
    r = c.post("/v1/bundles/verify", files={"file": ("b.zip", data, "application/zip")})
    assert r.status_code == 200 and r.json()["ok"]


# ---- hostile uploads (found in a review) -----------------------------------------------------------------------


def test_verify_a_deeply_nested_manifest_is_unreadable_not_a_crash(app):
    """A few hundred bytes of nested brackets made json.loads raise RecursionError: a 500 on the public demo."""
    data = EV.zip_bytes({"MANIFEST.json": b"[" * 200_000})
    out = EV.verify_bundle(data)
    assert not out["readable"] and "not valid JSON" in out["error"]
    r = app.post("/v1/bundles/verify", files={"file": ("b.zip", data, "application/zip")})
    assert r.status_code == 200 and r.json()["readable"] is False


@pytest.mark.parametrize("claimed, value", [
    ("é" * 64, "0" * 64),   # non-ASCII bundle_sha256: sign() could not encode it
    ("a" * 64, "é" * 64),   # non-ASCII signature value: compare_digest refuses non-ASCII str
    ("a" * 64, None),            # no value at all
], ids=["non-ascii-hash", "non-ascii-signature", "no-signature-value"])
def test_verify_a_signed_manifest_with_garbage_hash_or_signature(app, monkeypatch, claimed, value):
    monkeypatch.setenv(EV.KEY_ENV, KEY)
    manifest = {"format": EV.BUNDLE_FORMAT, "files": [], "bundle_sha256": claimed,
                "signature": {"status": "signed", "algorithm": "HMAC-SHA256", "value": value}}
    data = EV.zip_bytes({"MANIFEST.json": json.dumps(manifest).encode("utf-8")})
    out = EV.verify_bundle(data, KEY.encode("utf-8"))
    assert out["readable"] and not out["ok"] and out["signature"]["status"] == "invalid"
    r = app.post("/v1/bundles/verify", files={"file": ("b.zip", data, "application/zip")})
    assert r.status_code == 200, r.text
    assert r.json()["signature"]["status"] == "invalid"


@pytest.mark.anyio
async def test_verify_stops_reading_a_chunked_upload_at_the_cap(store):
    """Without Content-Length (chunked transfer) the whole body used to be parsed, and spooled to disk, before the
    2 MB cap was checked. Now the body is read with a cap and the request is refused as soon as it passes it."""
    asgi = create_app(store, read_only=True, mcp_http=False)
    boundary = "x" * 16
    head = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"b.zip\"\r\n"
            "Content-Type: application/zip\r\n\r\n").encode()
    chunk = b"0" * (256 * 1024)
    total_chunks = 64  # 16 MB on offer
    served = 0

    async def receive():
        nonlocal served
        if served == 0:
            served += 1
            return {"type": "http.request", "body": head, "more_body": True}
        if served <= total_chunks:
            served += 1
            return {"type": "http.request", "body": chunk, "more_body": True}
        return {"type": "http.request", "body": f"\r\n--{boundary}--\r\n".encode(), "more_body": False}

    sent: list[dict] = []

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST", "scheme": "http",
        "path": "/v1/bundles/verify", "raw_path": b"/v1/bundles/verify", "query_string": b"", "root_path": "",
        "headers": [(b"host", b"testserver"), (b"transfer-encoding", b"chunked"),
                    (b"content-type", f"multipart/form-data; boundary={boundary}".encode())],
        "client": ("127.0.0.1", 1234), "server": ("testserver", 80),
    }
    await asgi(scope, receive, send)
    start = next(m for m in sent if m["type"] == "http.response.start")
    assert start["status"] == 413
    # at most the cap (2 MB plus framing room) was read: 2 MB is 8 chunks of 256 KB
    assert served <= 1 + 10, served
