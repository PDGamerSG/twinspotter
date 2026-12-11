"""Prometheus metrics: the text format, HELP and TYPE lines, fixed label sets, values that match the database, and
no home id, building id, event id or BSSID in any label."""

from __future__ import annotations

import math
import pathlib
import re
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from factories import heartbeat, readiness, twin
from twinspotter_cloud import __version__
from twinspotter_cloud.api import create_app
from twinspotter_cloud.health import HealthSettings, fleet_health
from twinspotter_cloud.household import GlobalPrompts
from twinspotter_cloud.metrics import CONTENT_TYPE, Family, collect, format_value, render
from twinspotter_cloud.queries import Queries
from twinspotter_cloud.replay import Replay, ReplaySettings, load_events

CLOCK = datetime(2026, 12, 11, 12, 0, tzinfo=timezone.utc)
SHOWCASE = pathlib.Path(__file__).resolve().parents[2] / "bench" / "results" / "showcase_events.jsonl"
MAC = re.compile(r"(?i)\b[0-9a-f]{2}([:-][0-9a-f]{2}){5}\b")
NAME = re.compile(r"^[a-zA-Z_:][a-zA-Z0-9_:]*$")


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- a small parser of the text format 0.0.4 -----------------------------------------------------------------

_SAMPLE = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)(?:\{(.*)\})? (\S+)$")
_LABEL = re.compile(r'([a-zA-Z_][a-zA-Z0-9_]*)="((?:[^"\\]|\\.)*)"(,|$)')


def parse(text: str) -> dict[str, dict]:
    """{family: {help, type, samples: [(name, labels, value)]}}. Fails on anything out of format."""
    assert text.endswith("\n")
    families: dict[str, dict] = {}
    for line in text.splitlines():
        assert line, "no blank lines"
        if line.startswith("# HELP ") or line.startswith("# TYPE "):
            _, kind, name, rest = line.split(" ", 3)
            fam = families.setdefault(name, {"help": None, "type": None, "samples": []})
            assert fam[kind.lower()] is None, f"second {kind} for {name}"
            assert not fam["samples"], f"{kind} after samples of {name}"
            fam[kind.lower()] = rest
            continue
        assert not line.startswith("#"), line
        m = _SAMPLE.match(line)
        assert m, f"bad sample line: {line!r}"
        name, label_text, raw = m.groups()
        labels: dict[str, str] = {}
        if label_text:
            pos = 0
            while pos < len(label_text):
                lm = _LABEL.match(label_text, pos)
                assert lm, f"bad labels: {label_text!r}"
                labels[lm.group(1)] = lm.group(2)
                pos = lm.end()
        value = float(raw.replace("+Inf", "inf").replace("-Inf", "-inf"))
        fam_name = name
        if name not in families:
            fam_name = re.sub(r"_(bucket|sum|count)$", "", name)
        assert fam_name in families, f"sample {name} before its HELP and TYPE"
        families[fam_name]["samples"].append((name, labels, value))
    return families


def values(fams: dict[str, dict], name: str, label: str | None = None) -> dict:
    samples = fams[name]["samples"]
    if label is None:
        assert len(samples) == 1
        return samples[0][2]
    return {s[1][label]: s[2] for s in samples}


# ---- the fixture: three homes, an alarm, a notice, triage, answers, one late delivery ---------------------------


def fixture_events() -> tuple[list[dict], dict]:
    t = CLOCK - timedelta(hours=2)
    alarm = twin("home-a", iso(t), building_id="bldg-01", subject_bssid="a4:91:b1:00:00:0a")
    notice = twin("home-b", iso(t), building_id="bldg-01", severity="warning", bssid_cloned=False,
                  subject_bssid="7e:22:10:aa:bb:cc", attacker_fp="fp-bbbb0002")
    old = twin("home-a", iso(CLOCK - timedelta(hours=40)), building_id="bldg-01", subject_bssid="a4:91:b1:00:00:0a")
    events = [alarm, notice, old]
    for home, n in (("home-a", 3), ("home-b", 2), ("home-c", 1)):
        for k in range(8):
            events.append(heartbeat(home, iso(CLOCK - timedelta(hours=3 * k)), witnesses_online=n, cpu_pct=0.3,
                                    mem_mb=40.0, building_id="bldg-02" if home == "home-c" else "bldg-01"))
        events.append(readiness(home, iso(CLOCK - timedelta(hours=30))))
    return events, {"alarm": alarm, "notice": notice, "old": old}


@pytest.fixture
def seeded_store(store):
    events, named = fixture_events()
    late = named["alarm"]["event_id"]

    def received(ev):  # the alarm arrived 40 minutes late (a WAN outage); the rest on time
        lag = timedelta(minutes=40) if ev["event_id"] == late else timedelta(0)
        return iso(datetime.strptime(ev["ts"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) + lag)

    r = store.ingest(events, received_at=received)
    assert not r.rejected
    store.put_triage({"event_id": named["alarm"]["event_id"], "home_id": "home-a", "subject_bssid": "a4:91:b1:00:00:0a",
                      "kind": "alarm", "state": "acknowledged", "note": None, "actor": "operator",
                      "updated_at": iso(CLOCK)})
    store.put_triage({"event_id": named["old"]["event_id"], "home_id": "home-a", "subject_bssid": "a4:91:b1:00:00:0a",
                      "kind": "alarm", "state": "resolved", "note": None, "actor": "operator", "updated_at": iso(CLOCK)})
    prompts = GlobalPrompts(store)
    for i, (eid, answer) in enumerate(((named["notice"]["event_id"], "no_not_ours"), ("x-1", None),
                                      ("x-2", "not_sure"), ("x-3", "not_sure"))):
        prompts.put({"event_id": eid, "home_id": "home-b", "token_hash": f"h{i}", "issued_at": iso(CLOCK),
                     "expires_at": iso(CLOCK), "expires_epoch": CLOCK.timestamp(), "answer": answer,
                     "answered_at": iso(CLOCK) if answer else None, "outcome": None})
    return store


class FakeWebhooks:
    destinations = ["demo", "siem"]

    def snapshot(self, limit=50):
        return {"stats": {"pending": 2, "delivered": 7, "failed": 1, "dropped": 0, "log_size": 200}}


# ---- format -------------------------------------------------------------------------------------------------------


def test_render_escapes_and_formats():
    f = Family("twinspotter_x", 'Help with \\ and\nnewline', "gauge")
    f.add(3, kind='a"b\\c\nd').add(0.25, kind="q")
    text = render([f, Family("twinspotter_y", "plain").add(math.nan)])
    assert text == (
        "# HELP twinspotter_x Help with \\\\ and\\nnewline\n"
        "# TYPE twinspotter_x gauge\n"
        'twinspotter_x{kind="a\\"b\\\\c\\nd"} 3\n'
        'twinspotter_x{kind="q"} 0.25\n'
        "# HELP twinspotter_y plain\n"
        "# TYPE twinspotter_y gauge\n"
        "twinspotter_y NaN\n"
    )
    assert [format_value(v) for v in (True, 7, 2.0, 0.5, math.inf, -math.inf)] == ["1", "7", "2", "0.5", "+Inf", "-Inf"]


def test_endpoint_serves_the_text_format(seeded_store):
    client = TestClient(create_app(seeded_store, mcp_http=False))
    r = client.get("/metrics")
    assert r.status_code == 200
    assert r.headers["content-type"] == CONTENT_TYPE
    assert r.headers["cache-control"] == "no-store"
    fams = parse(r.text)
    for name, fam in fams.items():
        assert name.startswith("twinspotter_") and NAME.match(name)
        assert fam["help"], name
        assert fam["type"] in {"gauge", "counter", "histogram"}, name
        assert fam["samples"], name
        if fam["type"] == "counter":
            assert name.endswith("_total")
    # the app's webhook router is reported: the built-in demo sink is a destination
    assert values(fams, "twinspotter_webhook_destinations") >= 1
    assert set(values(fams, "twinspotter_webhook_deliveries_total", "result")) == {"delivered", "failed", "dropped"}
    assert values(fams, "twinspotter_replay_enabled") == 0


def test_label_sets_are_fixed(seeded_store):
    fams = parse(render(collect(seeded_store, webhooks=FakeWebhooks(), health_settings=HealthSettings())))
    expected = {
        "twinspotter_build_info": {"version"},
        "twinspotter_replay_enabled": set(),
        "twinspotter_events": {"type", "severity"},
        "twinspotter_homes": {"status"},
        "twinspotter_open_incidents": {"kind"},
        "twinspotter_campaigns_active": {"confirmed"},
        "twinspotter_home_health": {"status"},
        "twinspotter_homes_degraded_reason": {"reason"},
        "twinspotter_witnesses_online": set(),
        "twinspotter_witnesses_installed": set(),
        "twinspotter_homes_witness_offline": set(),
        "twinspotter_homes_by_witness_tier": {"witness_tier"},
        "twinspotter_tier_reference_alarm_rate": {"witness_tier"},
        "twinspotter_heartbeat_delivery_ratio": set(),
        "twinspotter_event_delivery_lag_seconds": None,
        "twinspotter_delivery_delay_threshold_seconds": set(),
        "twinspotter_events_delayed": set(),
        "twinspotter_triage_outcomes": {"outcome"},
        "twinspotter_household_answers": {"answer"},
        "twinspotter_webhook_deliveries_total": {"result"},
        "twinspotter_webhook_deliveries_pending": set(),
        "twinspotter_webhook_destinations": set(),
    }
    assert set(fams) == set(expected)
    for name, labels in expected.items():
        for sample_name, got, _ in fams[name]["samples"]:
            if labels is None:  # histogram: le on buckets only
                assert set(got) == ({"le"} if sample_name.endswith("_bucket") else set())
            else:
                assert set(got) == labels, name
    assert set(values(fams, "twinspotter_homes", "status")) == {"ok", "info", "notice", "warning", "critical"}
    assert set(values(fams, "twinspotter_home_health", "status")) == {"healthy", "degraded", "stale"}
    assert set(values(fams, "twinspotter_homes_by_witness_tier", "witness_tier")) == {
        "gateway_only", "one_node", "two_nodes"}
    assert set(values(fams, "twinspotter_triage_outcomes", "outcome")) == {"acknowledged", "resolved", "known_neighbour"}
    assert set(values(fams, "twinspotter_household_answers", "answer")) == {"yes_known", "no_not_ours", "not_sure"}
    assert fams["twinspotter_build_info"]["samples"] == [("twinspotter_build_info", {"version": __version__}, 1.0)]


# ---- values match the database ------------------------------------------------------------------------------------


def test_values_match_the_database(seeded_store):
    s = seeded_store
    fams = parse(render(collect(s, webhooks=FakeWebhooks(), health_settings=HealthSettings())))

    events = {(x[1]["type"], x[1]["severity"]): x[2] for x in fams["twinspotter_events"]["samples"]}
    for row in s.rows("SELECT type, severity, COUNT(*) AS n FROM events GROUP BY type, severity"):
        assert events[(row["type"], row["severity"])] == row["n"]
    assert sum(events.values()) == s.count() == 3 + 24 + 3
    assert events[("twin_detected", "critical")] == 2
    assert events[("twin_detected", "warning")] == 1
    assert events[("downgrade_attempt", "critical")] == 0  # a zero series stays present

    homes = values(fams, "twinspotter_homes", "status")
    assert homes == {"ok": 1, "info": 0, "notice": 1, "warning": 0, "critical": 1}
    assert homes == {st: sum(1 for h in Queries(s).homes() if h["status"] == st) for st in homes}

    summary = Queries(s).summary()
    assert values(fams, "twinspotter_open_incidents", "kind") == {"alarm": 1, "warning": 0, "notice": 1}
    assert values(fams, "twinspotter_open_incidents", "kind")["alarm"] == summary["open_critical"]
    assert values(fams, "twinspotter_campaigns_active", "confirmed") == {
        "true": summary["active_campaigns"], "false": summary["active_unconfirmed_campaigns"]}

    h = fleet_health(s, HealthSettings())
    assert values(fams, "twinspotter_home_health", "status") == {
        "healthy": h["homes"]["healthy"], "degraded": h["homes"]["degraded"], "stale": h["homes"]["stale"]}
    assert values(fams, "twinspotter_witnesses_online") == 6 == h["witnesses"]["online"]
    assert values(fams, "twinspotter_witnesses_installed") == 6
    assert values(fams, "twinspotter_homes_by_witness_tier", "witness_tier") == {
        "gateway_only": 1, "one_node": 1, "two_nodes": 1}
    assert values(fams, "twinspotter_tier_reference_alarm_rate", "witness_tier") == {
        "gateway_only": 0.853, "one_node": 0.967, "two_nodes": 0.987}

    assert values(fams, "twinspotter_triage_outcomes", "outcome") == {
        "acknowledged": 1, "resolved": 1, "known_neighbour": 0}
    assert values(fams, "twinspotter_household_answers", "answer") == {
        "yes_known": 0, "no_not_ours": 1, "not_sure": 2}

    assert values(fams, "twinspotter_webhook_deliveries_total", "result") == {"delivered": 7, "failed": 1, "dropped": 0}
    assert values(fams, "twinspotter_webhook_deliveries_pending") == 2
    assert values(fams, "twinspotter_webhook_destinations") == 2


def test_delivery_lag_histogram(seeded_store):
    fams = parse(render(collect(seeded_store, health_settings=HealthSettings())))
    hist = fams["twinspotter_event_delivery_lag_seconds"]
    assert hist["type"] == "histogram"
    buckets = {x[1]["le"]: x[2] for x in hist["samples"] if x[0].endswith("_bucket")}
    total = seeded_store.count()
    assert buckets["1"] == total - 1          # every event on time but one
    assert buckets["900"] == total - 1        # the late one took 2400 s
    assert buckets["1800"] == total - 1
    assert buckets["3600"] == total
    assert buckets["+Inf"] == total
    les = [x[1]["le"] for x in hist["samples"] if x[0].endswith("_bucket")]
    assert les[-1] == "+Inf"
    counts = [buckets[le] for le in les]
    assert counts == sorted(counts)           # cumulative
    sums = {x[0]: x[2] for x in hist["samples"] if not x[0].endswith("_bucket")}
    assert sums["twinspotter_event_delivery_lag_seconds_count"] == total
    assert sums["twinspotter_event_delivery_lag_seconds_sum"] == pytest.approx(2400, abs=1)
    assert values(fams, "twinspotter_events_delayed") == 1
    assert values(fams, "twinspotter_delivery_delay_threshold_seconds") == 300
    assert "twinspotter_webhook_deliveries_total" not in fams  # no webhook router given


def test_empty_store(store):
    fams = parse(render(collect(store, health_settings=HealthSettings())))
    assert sum(values(fams, "twinspotter_homes", "status").values()) == 0
    assert values(fams, "twinspotter_household_answers", "answer") == {"yes_known": 0, "no_not_ours": 0, "not_sure": 0}
    assert math.isnan(values(fams, "twinspotter_heartbeat_delivery_ratio"))


# ---- privacy: no identifiers in labels ---------------------------------------------------------------------------


def _identifiers(store) -> set[str]:
    ids: set[str] = set()
    for r in store.rows("SELECT event_id, home_id, building_id, attacker_fp, "
                        "lower(json_extract(body, '$.subject_bssid')) AS bssid FROM events"):
        ids |= {v for v in r.values() if v}
    return ids


def _assert_no_identifiers(text: str, ids: set[str]) -> None:
    fams = parse(text)
    for fam in fams.values():
        for _, labels, _ in fam["samples"]:
            for value in labels.values():
                assert not MAC.search(value), value
                assert value.lower() not in ids, value
                assert not re.search(r"home|bldg|fp-", value), value
    for ident in ids:
        assert ident not in text


def test_no_identifier_in_any_label(seeded_store):
    text = render(collect(seeded_store, webhooks=FakeWebhooks(), health_settings=HealthSettings()))
    _assert_no_identifiers(text, _identifiers(seeded_store) | {"home-a", "home-b", "home-c"})


def test_showcase_replay(store, tmp_path):
    """The simulated week of the public demo: replay flag on, every home counted, no identifier in a label."""
    replay = Replay(store, load_events(SHOWCASE), ReplaySettings(file=SHOWCASE, wan_outages=3, health_issues=True))
    replay.seed()
    fams = parse(render(collect(store, replay=replay, health_settings=HealthSettings())))
    assert values(fams, "twinspotter_replay_enabled") == 1
    homes = store.scalar("SELECT COUNT(DISTINCT home_id) FROM events")
    assert sum(values(fams, "twinspotter_homes", "status").values()) == homes
    assert sum(values(fams, "twinspotter_home_health", "status").values()) == homes
    assert sum(values(fams, "twinspotter_homes_by_witness_tier", "witness_tier").values()) == homes
    assert sum(x[2] for x in fams["twinspotter_events"]["samples"]) == store.count()
    _assert_no_identifiers(render(collect(store, replay=replay, health_settings=HealthSettings())),
                           _identifiers(store))
