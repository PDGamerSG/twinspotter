"""Webhook routing: Standard Webhooks v1 signatures, filters, retries with backoff, the bounded log, SSRF
checks on configured URLs, the in-process demo sink and GET /v1/webhooks."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import socket

import pytest
from fastapi.testclient import TestClient

from factories import heartbeat, twin
from twinspotter_cloud import webhooks as wh
from twinspotter_cloud.api import create_app

SECRET = "whsec_" + base64.b64encode(b"k" * 32).decode()
KEY = b"k" * 32


class Clock:
    def __init__(self, t: float = 1_800_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


class FakeTransport:
    def __init__(self, answers: list[int | None] | None = None):
        self.answers = list(answers or [])
        self.calls: list[tuple[str, bytes, dict, int]] = []

    def __call__(self, dest, body, headers, attempt):
        self.calls.append((dest.name, body, dict(headers), attempt))
        status = self.answers.pop(0) if self.answers else 200
        return status, None if status and status < 300 else "down"


def dest(name="soc", **kw) -> wh.Destination:
    return wh.Destination(name, "https://hooks.example.com/twinspotter", KEY, **kw)


def router(dests, transport, clock=None, **kw) -> wh.WebhookRouter:
    return wh.WebhookRouter(dests, transport=transport, clock=clock or Clock(), autostart=False, **kw)


def received(ev, received_at="2026-12-11T10:00:05Z"):
    return {**ev, "received_at": received_at}


# ---- signatures -------------------------------------------------------------------------------------------


def test_signature_matches_standard_webhooks_v1_reference_computation():
    body = b'{"a":1}'
    sig = wh.sign(KEY, "msg_1", 1_800_000_000, body)
    mac = hmac.new(KEY, b"msg_1.1800000000." + body, hashlib.sha256).digest()
    assert sig == "v1," + base64.b64encode(mac).decode()
    headers = {"webhook-id": "msg_1", "webhook-timestamp": "1800000000", "webhook-signature": "v0,xx " + sig}
    assert wh.verify(KEY, headers, body, now=1_800_000_010) == (True, "signature valid")
    assert not wh.verify(KEY, headers, body + b" ", now=1_800_000_010)[0]
    assert not wh.verify(b"x" * 32, headers, body, now=1_800_000_010)[0]
    assert "tolerance" in wh.verify(KEY, headers, body, now=1_800_000_000 + 301)[1]
    assert not wh.verify(KEY, {"webhook-id": "msg_1"}, body)[0]


def test_secret_format():
    assert wh.secret_key(SECRET) == KEY
    assert len(wh.secret_key(wh.new_secret())) == 32
    for bad in ("k" * 40, "whsec_!!!", "whsec_" + base64.b64encode(b"short").decode()):
        with pytest.raises(wh.ConfigError):
            wh.secret_key(bad)


# ---- routing ----------------------------------------------------------------------------------------------


def test_new_incidents_are_signed_and_sent_to_matching_destinations():
    t = FakeTransport()
    clock = Clock()
    r = router([dest("alarms", kinds=frozenset({"alarm"})), dest("bldg2", buildings=frozenset({"bldg-02"})),
                dest("all-warn", min_severity="warning")], t, clock)
    alarm = twin("home-0001", severity="critical")
    notice = twin("home-0002", severity="warning", bssid_cloned=False, building_id="bldg-02")
    info = twin("home-0003", severity="info")
    assert r.submit([received(alarm), received(notice), received(info), received(heartbeat())]) == 4
    assert r.process_due() == 4
    sent = {(name, json.loads(body)["data"]["event_id"]) for name, body, _, _ in t.calls}
    assert sent == {("alarms", alarm["event_id"]), ("all-warn", alarm["event_id"]),
                    ("bldg2", notice["event_id"]), ("all-warn", notice["event_id"])}
    for _, body, headers, _ in t.calls:
        assert wh.verify(KEY, headers, body, now=clock())[0]
        payload = json.loads(body)
        assert payload["type"] == "incident.created" and payload["id"] == headers["webhook-id"]
        assert payload["data"]["kind"] in ("alarm", "notice")
    notice_body = next(json.loads(b) for n, b, _, _ in t.calls if n == "bldg2")
    assert notice_body["data"]["title"].startswith("Notice (not an attack)")
    assert notice_body["data"]["delivery_lag_s"] is not None


def test_ocsf_payload_option():
    t = FakeTransport()
    r = router([dest(payload="ocsf")], t)
    r.submit([received(twin())])
    r.process_due()
    body = json.loads(t.calls[0][1])
    assert body["class_uid"] == 2004 and body["finding_info"]["uid"]


def test_failed_attempts_retry_with_backoff_then_give_up():
    t = FakeTransport([500, None, 503, 502, 500])
    clock = Clock()
    r = router([dest()], t, clock, rng=__import__("random").Random(1))
    r.submit([received(twin())])
    assert r.process_due() == 1
    d = r.log[0]
    assert d.status == "retrying" and len(d.attempts) == 1
    assert 5.0 <= d.due - clock() <= 5.5  # 5 s plus up to 10 % jitter
    assert r.process_due() == 0  # not due yet
    for expected in (300.0, 1800.0, 7200.0):
        clock.t = d.due
        assert r.process_due() == 1
        if d.status == "retrying":
            assert expected <= d.due - clock() <= expected * 1.1
    clock.t = d.due
    r.process_due()
    assert d.status == "failed" and len(d.attempts) == 5 and r.failed == 1
    ids = {h["webhook-id"] for _, _, h, _ in t.calls}
    assert len(ids) == 1  # the same message id on every retry, so receivers can drop duplicates
    assert [a["attempt"] for a in d.attempts] == [1, 2, 3, 4, 5]


def test_retry_succeeds_and_log_is_bounded():
    t = FakeTransport([500])
    clock = Clock()
    r = router([dest()], t, clock)
    r.submit([received(twin())])
    r.process_due()
    clock.t += 10
    r.process_due()
    assert r.log[0].status == "delivered" and r.sent == 1
    for _ in range(wh.LOG_SIZE + 20):
        r.submit([received(twin())])
    assert len(r.log) == wh.LOG_SIZE
    snap = r.snapshot(limit=5)
    assert len(snap["deliveries"]) == 5 and snap["stats"]["log_size"] == wh.LOG_SIZE


def test_a_transport_exception_counts_as_a_failed_attempt():
    def boom(*_):
        raise RuntimeError("socket gone")

    r = router([dest()], boom)
    r.submit([received(twin())])
    r.process_due()
    assert r.log[0].status == "retrying" and "socket gone" in r.log[0].attempts[0]["error"]


# ---- demo sink --------------------------------------------------------------------------------------------


def test_demo_sink_verifies_signatures_and_simulates_one_retry():
    clock = Clock()
    sink = wh.DemoSink(KEY, clock, fail_one_in=1)  # every first attempt fails, to make the retry certain
    d = wh.Destination(wh.DEMO_SINK, wh.DEMO_URL, KEY, demo=True)
    r = wh.WebhookRouter([d], demo_sink=sink, clock=clock, autostart=False, transport=FakeTransport())
    r.submit([received(twin())])
    r.process_due()
    first = r.log[0]
    assert first.status == "retrying" and first.attempts[0]["status"] == 503
    assert "simulated" in first.attempts[0]["error"]
    clock.t += wh.DEMO_BACKOFF_S[0]
    r.process_due()
    assert first.status == "delivered"
    got = sink.snapshot()
    assert len(got) == 1 and got[0]["verified"] and got[0]["attempt"] == 2
    assert got[0]["payload"]["data"]["event_id"] == first.event_id
    # a forged request is refused
    body = b"{}"
    assert sink(d, body, {"webhook-id": "x", "webhook-timestamp": str(int(clock())), "webhook-signature": "v1,AAAA"}, 1)[0] == 401


def test_app_routes_ingested_incidents_to_the_demo_sink(store):
    app = create_app(store)
    hooks = app.state.webhooks
    hooks.autostart = False
    c = TestClient(app)
    alarm = twin(severity="critical")
    assert c.post("/v1/events", json=[alarm, heartbeat()]).status_code == 200
    hooks.process_due()
    hooks.process_due(hooks.clock() + 10)
    body = c.get("/v1/webhooks").json()
    assert body["destinations"][0]["name"] == "demo-sink" and body["destinations"][0]["secret"].endswith("(redacted)")
    assert body["signature"]["headers"] == ["webhook-id", "webhook-timestamp", "webhook-signature"]
    assert body["deliveries"][0]["event_id"] == alarm["event_id"]
    assert body["deliveries"][0]["status"] == "delivered"
    assert body["demo_sink"]["received"][0]["verified"] is True
    assert "there is no endpoint to add a destination" in body["configured_by"]
    # visitors cannot add destinations
    assert c.post("/v1/webhooks", json={"url": "https://evil.example"}).status_code in (404, 405)


def test_no_demo_sink_when_switched_off(monkeypatch):
    monkeypatch.setenv("TWINSPOTTER_WEBHOOK_DEMO_SINK", "0")
    r = wh.WebhookRouter.from_env(autostart=False)
    assert r.destinations == [] and r.snapshot()["demo_sink"] is None


# ---- configuration and SSRF -------------------------------------------------------------------------------


def test_destinations_from_env_redacts_and_reports_errors(monkeypatch):
    monkeypatch.setenv("SOC_SECRET", SECRET)
    env = {
        "SOC_SECRET": SECRET,
        "TWINSPOTTER_WEBHOOKS": json.dumps([
            {"name": "soc", "url": "https://hooks.example.com/abc/very-secret-token", "secret_env": "SOC_SECRET",
             "kinds": ["alarm"], "min_severity": "critical", "buildings": ["bldg-01"]},
            {"name": "meta", "url": "https://169.254.169.254/latest", "secret": SECRET},
            {"name": "plain", "url": "http://hooks.example.com/x", "secret": SECRET},
            {"name": "nosecret", "url": "https://hooks.example.com/x"},
            {"name": "badkind", "url": "https://hooks.example.com/x", "secret": SECRET, "kinds": ["attack"]},
        ]),
    }
    dests, errors = wh.destinations_from_env(env)
    assert [d.name for d in dests] == ["soc"]
    assert len(errors) == 4
    red = dests[0].redacted()
    assert red["target"] == "https://hooks.example.com/…" and "very-secret-token" not in json.dumps(red)
    assert red["filters"] == {"kinds": ["alarm"], "min_severity": "critical", "buildings": ["bldg-01"]}
    assert wh.destinations_from_env({"TWINSPOTTER_WEBHOOKS": "not json"})[1]


@pytest.mark.parametrize("url", [
    "https://127.0.0.1/x", "https://10.0.0.5/x", "https://192.168.1.1/x", "https://172.16.0.1/x",
    "https://169.254.169.254/latest/meta-data", "https://100.64.0.1/x", "https://[::1]/x", "https://[fe80::1]/x",
    "https://[fd00:ec2::254]/x", "https://[::ffff:127.0.0.1]/x", "https://0.0.0.0/x", "https://localhost/x",
    "https://metadata.google.internal/x", "https://printer.local/x", "https://intranet/x",
    "http://hooks.example.com/x", "https://user:pw@hooks.example.com/x", "file:///etc/passwd",
])
def test_check_url_refuses_internal_targets(url):
    with pytest.raises(wh.ConfigError):
        wh.check_url(url)


def test_check_url_accepts_public_https():
    wh.check_url("https://hooks.example.com:8443/path?q=1")
    wh.check_url("https://93.184.216.34/x")


def test_http_transport_refuses_names_that_resolve_to_private_addresses():
    def resolver(host, port, proto=0):
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.1.2.3", port))]

    status, error = wh.HttpTransport(resolver=resolver)(dest(), b"{}", {}, 1)
    assert status is None and "not a public address" in error


def test_http_transport_does_not_follow_redirects():
    assert wh._NoRedirect().redirect_request() is None
