"""Engine on a simulated capture, delivering through the uplink while the (fake or real) cloud goes away and returns."""
import dataclasses
import json

import pytest

from fake_cloud import FakeCloud, free_port
from twinspotter_edge.capture import PcapSource
from twinspotter_edge.cli import main
from twinspotter_edge.engine import run_home
from twinspotter_edge.params import Params
from twinspotter_edge.uplink import Spool, Uplink
from twinspotter_sim.simulate import simulate


@pytest.fixture(scope="module")
def capture(tmp_path_factory):
    d = tmp_path_factory.mktemp("a4")
    r = simulate("A4", 7, str(d))           # careful attacker, 300 s, three witnesses
    with open(r["home"]) as f:
        home = json.load(f)
    return home, r["pcaps"], d


def sources(pcaps):
    return {w: PcapSource(p, w) for w, p in pcaps.items()}


P10 = dataclasses.replace(Params(), heartbeat_s=10.0)     # more heartbeats, so the outage spans many events


def test_engine_run_with_the_cloud_down_for_part_of_it(capture, tmp_path):
    home, pcaps, _ = capture
    cloud = FakeCloud()
    url = cloud.start()
    sp = Spool(tmp_path / "spool.db")
    up = Uplink(sp, url, batch=5, backoff_base=0.01, backoff_max=0.05, timeout=2.0, idle_s=0.05)
    up.start()
    emitted = []

    def on_event(ev):
        emitted.append(ev)
        sp.append(ev)
        up.notify()
        if len(emitted) == 5:
            assert cloud.wait_for(lambda: len(cloud.store) == 5)
            cloud.mode = "drop"                     # WAN goes down mid-run
        if len(emitted) == 25:
            assert cloud.wait_for(lambda: cloud.failed_requests() >= 2)
            assert len(cloud.store) == 5            # nothing got through while it was down
            cloud.mode = "up"                       # ... and comes back

    res = run_home(home, sources(pcaps), P10, on_event=on_event)
    try:
        assert up.stop(flush_timeout=10.0) == 0
        assert [e["event_id"] for e in res.events] == [e["event_id"] for e in emitted]
        assert len(emitted) >= 30 and any(e["severity"] == "critical" for e in emitted)
        assert cloud.accept_order == [e["event_id"] for e in emitted]      # all of them, in order
        assert set(cloud.accept_count.values()) == {1}                     # exactly once
        assert up.stats["network_errors"] >= 2
    finally:
        cloud.stop()
        sp.close()


def test_on_event_does_not_change_engine_output(capture):
    home, pcaps, _ = capture
    a = run_home(home, sources(pcaps), P10).events
    seen = []
    b = run_home(home, sources(pcaps), P10, on_event=seen.append).events
    assert b == seen

    def strip(evs):     # heartbeats carry measured CPU and memory, which differ between any two runs
        return [{k: v for k, v in e.items() if k not in ("cpu_pct", "mem_mb")} for e in evs]
    assert strip(a) == strip(b)


def _run_args(home_path, pcaps):
    args = ["run", "--home", str(home_path)]
    for w, p in pcaps.items():
        args += ["--pcap", f"{w}={p}"]
    return args


def test_cli_run_spools_while_down_then_uplink_mode_drains(capture, tmp_path):
    home, pcaps, d = capture
    port = free_port()
    spool = tmp_path / "spool.db"
    out = tmp_path / "events.jsonl"
    rc = main(_run_args(d / "home.json", pcaps) + ["--out", str(out), "--uplink", f"http://127.0.0.1:{port}",
                                                   "--spool", str(spool), "--flush-timeout", "0.3"])
    assert rc == 0
    written = [json.loads(x)["event_id"] for x in out.read_text().splitlines()]     # --out still works
    sp = Spool(spool)
    assert [it.event_id for it in sp.peek(1000)] == written                        # all waiting on disk
    sp.close()

    cloud = FakeCloud()
    cloud.start(port=port)
    try:
        assert main(["uplink", "--spool", str(spool), "--url", f"http://127.0.0.1:{port}", "--timeout", "10"]) == 0
        assert cloud.accept_order == written
    finally:
        cloud.stop()
    sp = Spool(spool)
    assert len(sp) == 0
    sp.close()


def test_cli_run_with_the_cloud_up_delivers_and_writes_the_file(capture, tmp_path, monkeypatch):
    home, pcaps, d = capture
    cloud = FakeCloud()
    url = cloud.start()
    monkeypatch.setenv("TWINSPOTTER_UPLINK_TOKEN", "edge-secret")
    try:
        rc = main(_run_args(d / "home.json", pcaps) + ["--uplink", url, "--spool", str(tmp_path / "s.db")])
        assert rc == 0
        assert len(cloud.store) >= 2
        assert {r["authorization"] for r in cloud.requests} == {"Bearer edge-secret"}
    finally:
        cloud.stop()


def test_cli_uplink_mode_exits_3_when_events_remain(tmp_path, capture):
    home, pcaps, d = capture
    spool = tmp_path / "spool.db"
    assert main(_run_args(d / "home.json", pcaps) + ["--spool", str(spool)]) == 0      # spool only, no sender
    port = free_port()
    assert main(["uplink", "--spool", str(spool), "--url", f"http://127.0.0.1:{port}", "--timeout", "0.2"]) == 3
    assert main(["uplink", "--spool", str(spool), "--status"]) == 0


def test_cli_run_needs_an_output(capture):
    home, pcaps, d = capture
    with pytest.raises(SystemExit):
        main(_run_args(d / "home.json", pcaps))


# ------------------------------------------------------------------ the real cloud app, in-process (optional)

def _real_cloud():
    try:    # cloud[test] is not an edge dependency; CI's edge job does not install it
        from fastapi.testclient import TestClient
        from twinspotter_cloud.api import create_app
        from twinspotter_cloud.store import Store
    except ImportError as exc:
        pytest.skip(f"the cloud app is not installed ({exc})")
    store = Store(":memory:")
    return TestClient(create_app(store)), store


def _transport(client, lose_first_reply=False):
    state = {"calls": 0}

    def post(url, body, headers, timeout):
        state["calls"] += 1
        r = client.post("/v1/events", content=body, headers=headers)
        if lose_first_reply and state["calls"] == 1:
            raise ConnectionResetError("reply lost")      # the cloud stored the batch; the gateway never heard
        return r.status_code, dict(r.headers), r.content
    return post, state


def test_real_cloud_accepts_then_counts_a_resend_as_duplicates(capture, tmp_path):
    client, store = _real_cloud()
    home, pcaps, _ = capture
    evs = run_home(home, sources(pcaps), P10).events
    sp = Spool(tmp_path / "s.db")
    sp.extend(evs)
    post, _ = _transport(client)
    up = Uplink(sp, "http://cloud.invalid", transport=post, backoff_base=0.01, backoff_max=0.02)
    assert up.flush(timeout=10) == 0
    assert up.stats["accepted"] == len(evs) and up.stats["rejected"] == 0
    sp.extend(evs)                                          # the gateway sends the same events again
    assert up.flush(timeout=10) == 0
    assert up.stats["duplicates"] == len(evs) and up.stats["accepted"] == len(evs)
    assert client.get("/v1/health").json()["events"] == len(evs)
    sp.close()
    store.close()


def test_real_cloud_lost_reply_is_resent_without_a_double_count(capture, tmp_path):
    client, store = _real_cloud()
    home, pcaps, _ = capture
    evs = run_home(home, sources(pcaps), P10).events
    sp = Spool(tmp_path / "s.db")
    sp.extend(evs)
    post, state = _transport(client, lose_first_reply=True)
    up = Uplink(sp, "http://cloud.invalid", batch=500, transport=post, backoff_base=0.01, backoff_max=0.02)
    assert up.flush(timeout=10) == 0
    assert state["calls"] == 2
    assert up.stats["duplicates"] == len(evs) and up.stats["accepted"] == 0
    assert client.get("/v1/health").json()["events"] == len(evs)
    sp.close()
    store.close()
