"""Store-and-forward uplink: spool, cap, batch sender, backoff, rejections, restarts (fake cloud on a local port)."""
import logging
import random
import threading
import time

import pytest

from fake_cloud import FakeCloud, free_port
from twinspotter_edge import events as E
from twinspotter_edge.uplink import Spool, Uplink, backoff_delay

HOME = {"home_id": "home-0042", "building_id": "bldg-07", "ssid": "Sharma_Home"}
T0 = 1796976000.0


def heartbeat(i: int) -> dict:
    return E.heartbeat_event(HOME, T0 + 60 * i, 3, 1000 * i, 1.5, 40.0)


def incident(i: int, severity: str = "critical") -> dict:
    return E.incident_event(
        HOME, "twin_detected", t=T0 + 60 * i + 1, ssid="Sharma_Home", subject_bssid=f"a4:91:b1:00:00:{i % 256:02x}",
        bssid_cloned=severity == "critical", score=0.9, witnesses_total=3, witnesses_heard=["gw", "node-1"],
        evidence=[{"check": "seq_interleave", "witness_id": "node-1", "observed": "two runs", "expected": "one",
                   "weight": 0.5}],
        attacker_fp="fp-1234", time_to_detect_ms=1500, advertised_security="WPA3-SAE", client_id=None,
        severity=severity)


def readiness(i: int, home=HOME) -> dict:
    return E.readiness_event(home, T0 + 60 * i + 2, home_score=50, security_mode="WPA3-transition", devices=[],
                             plan=[])


def mixed(n: int) -> list[dict]:
    out = []
    for i in range(n):
        out.append(incident(i) if i % 7 == 3 else heartbeat(i))
    return out


class Sleeps:
    """Records backoff waits instead of sleeping."""

    def __init__(self):
        self.delays = []

    def __call__(self, seconds, stop=None):
        self.delays.append(seconds)


@pytest.fixture
def cloud():
    c = FakeCloud()
    yield c
    c.stop()


def make_uplink(spool, url, **kw):
    kw.setdefault("backoff_base", 0.01)
    kw.setdefault("backoff_max", 0.05)
    kw.setdefault("timeout", 2.0)
    return Uplink(spool, url, **kw)


# ------------------------------------------------------------------ spool

def test_spool_append_peek_ack_keeps_order(tmp_path):
    sp = Spool(tmp_path / "s.db")
    evs = mixed(10)
    for e in evs:
        assert sp.append(e)
    assert len(sp) == 10
    items = sp.peek(4)
    assert [it.event_id for it in items] == [e["event_id"] for e in evs[:4]]
    assert items[0].body == E.dumps(evs[0])
    sp.ack([it.event_id for it in items])
    assert [it.event_id for it in sp.peek(100)] == [e["event_id"] for e in evs[4:]]
    sp.close()


def test_spool_ignores_an_event_it_already_holds(tmp_path):
    sp = Spool(tmp_path / "s.db")
    e = heartbeat(1)
    assert sp.append(e) and not sp.append(dict(e))
    assert len(sp) == 1
    assert sp.extend(mixed(5) + mixed(5)) == 4  # heartbeat(1) is already there; the second copy adds nothing
    sp.close()


def test_spool_survives_a_restart(tmp_path, cloud):
    path = tmp_path / "s.db"
    evs = mixed(30)
    sp = Spool(path, max_rows=20)
    sp.extend(evs)
    held = [it.event_id for it in sp.peek(100)]
    dropped = sp.stats()["counters"]
    sp.close()                       # the process ends with the link down

    sp2 = Spool(path, max_rows=20)   # the gateway restarts
    assert [it.event_id for it in sp2.peek(100)] == held
    assert sp2.stats()["counters"] == dropped and dropped["cap_dropped.heartbeat"] == 10
    url = cloud.start()
    up = make_uplink(sp2, url)
    assert up.flush(timeout=5) == 0
    assert cloud.accept_order == held
    sp2.close()
    sp3 = Spool(path)
    assert len(sp3) == 0 and sp3.stats()["counters"]["delivered"] == 20
    sp3.close()


def test_a_spool_directory_gets_a_file_inside(tmp_path):
    sp = Spool(tmp_path)
    sp.append(heartbeat(1))
    assert (tmp_path / "spool.db").exists()
    sp.close()


# ------------------------------------------------------------------ cap

def test_cap_drops_oldest_heartbeats_and_never_an_alarm_before_them(tmp_path):
    sp = Spool(tmp_path / "s.db", max_rows=10)
    every, alarms, beats = [], [], []
    for i in range(40):
        e = incident(i) if i % 8 == 0 else heartbeat(i)
        (alarms if e["type"] == "twin_detected" else beats).append(e)
        every.append(e)
        sp.append(e)
    held = [it.event_id for it in sp.peek(100)]
    kept = {e["event_id"] for e in alarms + beats[-5:]}      # all 5 alarms and the 5 newest heartbeats
    assert held == [e["event_id"] for e in every if e["event_id"] in kept]
    st = sp.stats()
    assert st["counters"]["cap_dropped.heartbeat"] == 30
    assert "cap_dropped.incident_critical" not in st["counters"]
    sp.close()


def test_cap_drop_order_across_kinds(tmp_path):
    other = dict(HOME, home_id="home-0043")
    sp = Spool(tmp_path / "s.db", max_rows=100)
    alarm, notice = incident(1, "critical"), incident(2, "warning")
    r_old, r_new, r_other = readiness(3), readiness(4), readiness(5, other)
    hb = heartbeat(6)
    for e in (alarm, r_old, notice, hb, r_new, r_other):
        sp.append(e)
    expected_drop_order = [hb, r_old, notice, r_new, r_other]    # heartbeat, superseded report, notice, reports
    for k, victim in enumerate(expected_drop_order):
        sp.set_cap(max_rows=6 - k - 1)
        ids = {it.event_id for it in sp.peek(100)}
        assert victim["event_id"] not in ids, k
        assert alarm["event_id"] in ids
    sp.set_cap(max_rows=0)                                   # only alarms are left; the last resort drops them too
    assert len(sp) == 0
    c = sp.stats()["counters"]
    assert c["cap_dropped.heartbeat"] == 1 and c["cap_dropped.readiness_report"] == 3
    assert c["cap_dropped.incident_warning"] == 1 and c["cap_dropped.incident_critical"] == 1
    sp.close()


def test_cap_by_bytes(tmp_path):
    one = len(E.dumps(heartbeat(1)).encode())
    sp = Spool(tmp_path / "s.db", max_bytes=one * 5 + 10)
    sp.extend([heartbeat(i) for i in range(1, 20)])
    st = sp.stats()
    assert st["rows"] == 5 and st["bytes"] <= one * 5 + 10
    assert [it.event_id for it in sp.peek(10)] == [heartbeat(i)["event_id"] for i in range(15, 20)]
    sp.close()


# ------------------------------------------------------------------ delivery

def test_link_down_then_up_delivers_everything_once_in_order(tmp_path):
    port = free_port()
    sp = Spool(tmp_path / "s.db")
    evs = mixed(50)
    sp.extend(evs)
    up = make_uplink(sp, f"http://127.0.0.1:{port}", batch=20)
    assert up.flush(timeout=0.3) == 50                       # connection refused: everything waits
    assert up.stats["network_errors"] >= 1 and up.stats["delivered"] == 0

    cloud = FakeCloud()
    cloud.start(port=port)                                   # the link comes back
    try:
        assert up.flush(timeout=5) == 0
        assert cloud.accept_order == [e["event_id"] for e in evs]
        assert set(cloud.accept_count.values()) == {1}
        assert up.stats["delivered"] == 50 and up.stats["accepted"] == 50
        assert [r["n"] for r in cloud.requests] == [20, 20, 10]
    finally:
        cloud.stop()
    sp.close()


def test_dropped_connections_are_retried(tmp_path, cloud):
    url = cloud.start()
    cloud.script = ["drop", "drop", "drop"]
    sp = Spool(tmp_path / "s.db")
    evs = mixed(12)
    sp.extend(evs)
    up = make_uplink(sp, url)
    assert up.flush(timeout=5) == 0
    assert up.stats["network_errors"] == 3
    assert cloud.accept_order == [e["event_id"] for e in evs]
    sp.close()


def test_a_lost_reply_is_resent_and_counted_once(tmp_path, cloud):
    url = cloud.start()
    cloud.script = ["store_then_drop"]          # the cloud stored the batch, the reply never arrived
    sp = Spool(tmp_path / "s.db")
    evs = mixed(15)
    sp.extend(evs)
    up = make_uplink(sp, url)
    assert up.flush(timeout=5) == 0
    assert len(cloud.requests) == 2
    assert cloud.requests[0]["event_ids"] == cloud.requests[1]["event_ids"]
    assert set(cloud.accept_count.values()) == {1} and len(cloud.store) == 15
    assert up.stats["duplicates"] == 15 and up.stats["accepted"] == 0 and up.stats["delivered"] == 15
    sp.close()


def test_5xx_and_429_back_off_with_jitter_and_honour_retry_after(tmp_path, cloud):
    url = cloud.start()
    cloud.script = [(503, {}), (500, {}), (502, {}), (429, {"Retry-After": "7"}), (503, {"Retry-After": "9999"})]
    sp = Spool(tmp_path / "s.db")
    sp.extend(mixed(5))
    sleeps = Sleeps()
    up = Uplink(sp, url, backoff_base=1.0, backoff_max=60.0, sleep=sleeps, rng=random.Random(3))
    assert up.flush() == 0
    d = sleeps.delays
    assert len(d) == 5 and len(cloud.requests) == 6
    assert 0.5 <= d[0] <= 1.0 and 1.0 <= d[1] <= 2.0 and 2.0 <= d[2] <= 4.0
    assert d[3] >= 7.0                      # Retry-After is a floor
    assert d[4] == 60.0                     # ... capped at the maximum interval
    assert up.stats["http_errors"] == 5 and up.stats["delivered"] == 5
    sp.close()


def test_backoff_schedule_is_exponential_jittered_and_capped():
    rng = random.Random(1)
    for attempt, (lo, hi) in enumerate([(0.5, 1), (1, 2), (2, 4), (4, 8), (8, 16)]):
        for _ in range(50):
            assert lo <= backoff_delay(attempt, 1.0, 300.0, rng) <= hi
    for _ in range(50):
        assert 150.0 <= backoff_delay(30, 1.0, 300.0, rng) <= 300.0
    assert len({round(backoff_delay(3, 1.0, 300.0, rng), 6) for _ in range(20)}) > 1


def test_contract_rejection_is_dropped_with_a_log_line(tmp_path, cloud, caplog):
    url = cloud.start()
    sp = Spool(tmp_path / "s.db")
    good = mixed(6)
    bad = dict(heartbeat(99), schema=2)
    sp.extend(good[:3] + [bad] + good[3:])
    up = make_uplink(sp, url)
    with caplog.at_level(logging.WARNING, logger="twinspotter_edge.uplink"):
        assert up.flush(timeout=5) == 0
    assert cloud.accept_order == [e["event_id"] for e in good]
    assert up.stats["rejected"] == 1
    assert any(bad["event_id"] in r.getMessage() and "rejected" in r.getMessage() for r in caplog.records)
    assert sp.stats()["counters"]["rejected"] == 1
    sp.close()


def test_whole_batch_422_is_split_until_the_bad_event_is_found(tmp_path, cloud, caplog):
    url = cloud.start()
    cloud.mode = "strict"
    sp = Spool(tmp_path / "s.db")
    good = mixed(16)
    bad = dict(heartbeat(99), severity="loud")
    sp.extend(good[:9] + [bad] + good[9:])
    up = make_uplink(sp, url, batch=200)
    with caplog.at_level(logging.WARNING, logger="twinspotter_edge.uplink"):
        assert up.flush(timeout=5) == 0
    assert sorted(cloud.store) == sorted(e["event_id"] for e in good)
    assert set(cloud.accept_count.values()) == {1}
    assert up.stats["rejected"] == 1
    assert any(bad["event_id"] in r.getMessage() for r in caplog.records)
    sp.close()


@pytest.mark.parametrize("status", [401, 403, 404, 400])
def test_configuration_errors_keep_the_events(tmp_path, cloud, status):
    url = cloud.start()
    cloud.mode = (status, {})
    sp = Spool(tmp_path / "s.db")
    sp.extend(mixed(4))
    up = make_uplink(sp, url)
    assert up.flush(timeout=0.2) == 4          # a wrong token, URL or a read-only cloud never loses events
    assert up.stats["rejected"] == 0
    cloud.mode = "up"
    assert up.flush(timeout=5) == 0
    sp.close()


def test_a_captive_portal_page_is_not_an_acknowledgement(tmp_path, cloud):
    url = cloud.start()
    cloud.script = ["html", "html"]
    sp = Spool(tmp_path / "s.db")
    sp.extend(mixed(3))
    up = make_uplink(sp, url)
    assert up.flush(timeout=5) == 0
    assert len(cloud.requests) == 3 and up.stats["bad_replies"] == 2
    sp.close()


def test_bearer_token_is_sent_when_set(tmp_path, cloud):
    url = cloud.start()
    sp = Spool(tmp_path / "s.db")
    sp.append(heartbeat(1))
    make_uplink(sp, url, token="t0ken").flush(timeout=5)
    sp.append(heartbeat(2))
    make_uplink(sp, url).flush(timeout=5)
    assert [r["authorization"] for r in cloud.requests] == ["Bearer t0ken", None]
    sp.close()


@pytest.mark.parametrize("suffix", ["", "/", "/v1/events"])
def test_url_may_be_the_base_or_the_endpoint(tmp_path, cloud, suffix):
    url = cloud.start()
    sp = Spool(tmp_path / "s.db")
    sp.append(heartbeat(1))
    assert make_uplink(sp, url + suffix).flush(timeout=5) == 0
    assert cloud.requests[0]["path"] == "/v1/events"
    sp.close()


def test_background_sender_follows_the_spool_and_stops_cleanly(tmp_path, cloud):
    url = cloud.start()
    sp = Spool(tmp_path / "s.db")
    up = make_uplink(sp, url, backoff_max=300.0, idle_s=5.0)
    up.start()
    first = mixed(5)
    for e in first:
        sp.append(e)
        up.notify()
    assert cloud.wait_for(lambda: len(cloud.store) == 5)
    cloud.mode = "drop"                                    # link goes down; the sender sits in backoff
    late = [heartbeat(100 + i) for i in range(3)]
    for e in late:
        sp.append(e)
        up.notify()
    assert cloud.wait_for(lambda: cloud.failed_requests() >= 1)
    cloud.mode = "up"
    t = time.monotonic()
    remaining = up.stop(flush_timeout=5.0)                 # shutdown interrupts the backoff wait and flushes
    assert time.monotonic() - t < 3.0
    assert remaining == 0 and len(cloud.store) == 8
    assert not any(th.name == "twinspotter-uplink" for th in threading.enumerate())
    sp.close()
