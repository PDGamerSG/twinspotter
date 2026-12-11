"""Incident export: OCSF 1.10.0 Detection Finding, ArcSight CEF, RFC 5424 syslog and JSON Lines."""

from __future__ import annotations

import json
import re

import pytest

from factories import downgrade, heartbeat, twin
from twinspotter_cloud import export

# Required attributes of OCSF 1.10.0 Detection Finding (class 2004), from the compiled class at
# https://schema.ocsf.io/api/1.10.0/classes/detection_finding (no profiles) and the object files of tag 1.10.
REQUIRED_CLASS = {"activity_id", "category_uid", "class_uid", "finding_info", "metadata", "severity_id", "time", "type_uid"}
REQUIRED_FINDING_INFO = {"uid"}
REQUIRED_METADATA = {"product", "version"}
REQUIRED_DEVICE = {"type_id"}
REQUIRED_OBSERVABLE = {"type_id"}

TRICKY_SSID = "Flat|4B=Home\\net"


def _events():
    alarm = twin("home-0001", "2026-12-11T10:00:00Z", severity="critical", ssid=TRICKY_SSID)
    notice = twin("home-0002", "2026-12-11T10:01:00Z", severity="warning", bssid_cloned=False,
                  subject_bssid="9E:00:00:00:00:01", building_id="bldg-02")
    warn = downgrade("home-0003", "2026-12-11T10:02:00Z", severity="warning")
    return [alarm, notice, warn, heartbeat("home-0001", "2026-12-11T10:03:00Z")]


@pytest.fixture
def loaded(client):
    evs = _events()
    assert client.post("/v1/events", json=evs).status_code == 200
    return client, evs


def _export(client, fmt, **params):
    r = client.get("/v1/incidents/export", params={"format": fmt, **params})
    assert r.status_code == 200, r.text
    return r


def check_ocsf(obj: dict) -> None:
    assert REQUIRED_CLASS <= obj.keys()
    assert REQUIRED_FINDING_INFO <= obj["finding_info"].keys()
    assert REQUIRED_METADATA <= obj["metadata"].keys()
    assert obj["metadata"]["product"].get("name") or obj["metadata"]["product"].get("uid")
    assert REQUIRED_DEVICE <= obj["device"].keys()
    assert any(obj["device"].get(k) for k in ("ip", "mac", "uid", "name", "hostname"))
    for o in obj["observables"]:
        assert REQUIRED_OBSERVABLE <= o.keys()
    assert obj["class_uid"] == 2004 and obj["category_uid"] == 2
    assert obj["type_uid"] == obj["class_uid"] * 100 + obj["activity_id"]
    assert obj["severity_id"] in {0, 1, 2, 3, 4, 5, 6, 99}
    assert isinstance(obj["time"], int) and obj["time"] > 1_700_000_000_000  # milliseconds
    assert obj["metadata"]["version"] == "1.10.0"
    assert export.ocsf_missing(obj) == []


def test_ocsf_lines_carry_required_attributes_and_map_severity(loaded):
    client, evs = loaded
    r = _export(client, "ocsf")
    assert r.headers["content-type"].startswith("application/x-ndjson")
    assert "attachment" in r.headers["content-disposition"] and r.headers["x-twinspotter-count"] == "3"
    objs = [json.loads(line) for line in r.text.splitlines()]
    assert len(objs) == 3  # heartbeats are not incidents
    for obj in objs:
        check_ocsf(obj)
    by_id = {o["finding_info"]["uid"]: o for o in objs}
    alarm, notice, warn = (by_id[e["event_id"]] for e in evs[:3])
    assert (alarm["severity_id"], alarm["severity"], alarm["is_alert"]) == (5, "Critical", True)
    assert (warn["severity_id"], warn["is_alert"]) == (3, True)
    # a notice is a question, not a detection
    assert (notice["severity_id"], notice["severity"], notice["is_alert"]) == (2, "Low", False)
    assert notice["finding_info"]["title"].startswith("Notice (not an attack)")
    assert notice["finding_info"]["types"] == ["twin_detected", "notice"]
    assert alarm["type_uid"] == 200401 and alarm["status_id"] == 1
    assert alarm["confidence_score"] == 95
    mac = next(o for o in notice["observables"] if o["type_id"] == 3)
    assert mac["value"] == "9e:00:00:00:00:01" and mac["name"] == "unmapped.twinspotter.subject_bssid"
    assert notice["unmapped"]["twinspotter"]["subject_bssid"] == "9E:00:00:00:00:01"
    assert notice["device"] == {"type_id": 12, "type": "Router", "uid": "home-0002", "name": "home-0002"}
    assert alarm["unmapped"]["twinspotter"]["ssid"] == TRICKY_SSID
    assert alarm["metadata"]["original_time"] == "2026-12-11T10:00:00Z"
    assert isinstance(alarm["metadata"]["received_time"], int)


def test_ocsf_missing_reports_gaps():
    obj = export.ocsf_finding({**twin(), "kind": "alarm", "state": "open"})
    assert export.ocsf_missing(obj) == []
    del obj["finding_info"]["uid"]
    obj["type_uid"] = 1
    del obj["time"]
    gaps = export.ocsf_missing(obj)
    assert "time" in gaps and "finding_info.uid" in gaps and any("type_uid" in g for g in gaps)


def test_ocsf_status_follows_triage(loaded):
    client, evs = loaded
    r = client.post(f"/v1/incidents/{evs[1]['event_id']}/triage", json={"state": "known_neighbour"})
    assert r.status_code == 200
    r = client.post(f"/v1/incidents/{evs[0]['event_id']}/triage", json={"state": "acknowledged"})
    assert r.status_code == 200
    by_id = {json.loads(line)["finding_info"]["uid"]: json.loads(line) for line in _export(client, "ocsf").text.splitlines()}
    assert (by_id[evs[1]["event_id"]]["status_id"], by_id[evs[1]["event_id"]]["status"]) == (3, "Suppressed")
    assert by_id[evs[0]["event_id"]]["status_id"] == 2


CEF_HEADER = re.compile(r"^CEF:0\|((?:[^|\\]|\\.)*\|){6}")


def _cef_split(line: str) -> tuple[list[str], dict[str, str]]:
    """Parse one CEF line: header fields (unescaped) and extension pairs (unescaped)."""
    fields, cur, i = [], "", 0
    while len(fields) < 7:
        ch = line[i]
        if ch == "\\":
            cur += line[i + 1]
            i += 2
            continue
        if ch == "|":
            fields.append(cur)
            cur = ""
        else:
            cur += ch
        i += 1
    ext = line[i:]
    pairs: dict[str, str] = {}
    for m in re.finditer(r"(\w+)=((?:[^=\\]|\\.)*?)(?= \w+=|$)", ext):
        pairs[m.group(1)] = re.sub(r"\\(.)", lambda x: {"n": "\n", "r": "\r"}.get(x.group(1), x.group(1)), m.group(2))
    return fields, pairs


def test_cef_lines_escape_header_and_extension(loaded):
    client, evs = loaded
    r = _export(client, "cef")
    assert r.headers["content-type"].startswith("text/plain")
    lines = r.text.splitlines()
    assert len(lines) == 3
    alarm_line = next(line for line in lines if evs[0]["event_id"] in line)
    assert CEF_HEADER.match(alarm_line)
    # header: | and \ escaped; extension: = and \ escaped, | left alone
    assert "on Flat\\|4B=Home\\\\net|10|" in alarm_line  # header Name, then Severity
    assert "cs1=Flat|4B\\=Home\\\\net" in alarm_line
    header, ext = _cef_split(alarm_line)
    assert header[0] == "CEF:0" and header[1:3] == ["TwinSpotter", "Fleet"]
    assert header[4] == "twin_detected:alarm" and header[6] == "10"
    assert TRICKY_SSID in header[5]
    assert ext["externalId"] == evs[0]["event_id"] and ext["cs1"] == TRICKY_SSID and ext["cs1Label"] == "SSID"
    assert ext["deviceExternalId"] == "home-0001" and ext["cs4"] == "alarm" and ext["cn1"] == "95"
    assert ext["start"] == "1796983200000" and ext["smac"] == "a4:91:b1:00:00:01"
    notice_line = next(line for line in lines if evs[1]["event_id"] in line)
    h, e = _cef_split(notice_line)
    assert h[6] == "3" and h[5].startswith("Notice (not an attack)") and e["cs4"] == "notice"


def test_cef_escaping_rules_directly():
    assert export.cef_header_escape("a|b\\c=d\ne") == "a\\|b\\\\c=d e"
    assert export.cef_ext_escape("a|b\\c=d\ne\rf  ") == "a|b\\\\c\\=d\\ne\\rf"


def test_syslog_rfc5424_wraps_cef(loaded):
    client, evs = loaded
    text = _export(client, "syslog").text
    msgs = text.split("\n")[:-1]
    assert len(msgs) == 3
    pat = re.compile(
        r"^<(\d{1,3})>1 (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z) (\S{1,255}) (\S{1,48}) (\S{1,128}) (\S{1,32}) - \ufeffCEF:0\|"
    )
    pris = {}
    for m in msgs:
        mm = pat.match(m)
        assert mm, m[:120]
        pris[mm.group(6)] = int(mm.group(1))
        assert mm.group(3) == "twinspotter-fleet" and mm.group(4) == "twinspotter" and mm.group(5) == "-"
    # facility 10 (security/authorization) * 8 + severity: alarm Critical 2, notice Notice 5, warning 4
    assert pris == {"alarm": 82, "notice": 85, "warning": 84}


def test_syslog_octet_counting_frames(loaded):
    client, _ = loaded
    r = _export(client, "syslog", framing="octet")
    raw = r.content
    frames = []
    while raw:
        n, rest = raw.split(b" ", 1)
        frames.append(rest[: int(n)])
        raw = rest[int(n):]
    assert len(frames) == 3 and all(f.startswith(b"<") for f in frames)


def test_jsonl_and_filters_match_incidents(loaded):
    client, evs = loaded
    lines = _export(client, "jsonl", kind="notice").text.splitlines()
    assert [json.loads(line)["event_id"] for line in lines] == [evs[1]["event_id"]]
    assert json.loads(lines[0])["kind"] == "notice"
    assert len(_export(client, "ocsf", home_id="home-0003").text.splitlines()) == 1
    assert len(_export(client, "cef", building_id="bldg-02").text.splitlines()) == 1
    assert len(_export(client, "ocsf", since="2026-12-11T10:01:00Z", until="2026-12-11T10:01:30Z").text.splitlines()) == 1
    assert len(_export(client, "ocsf", limit=2).text.splitlines()) == 2
    same = client.get("/v1/incidents", params={"min_severity": "warning"}).json()["incidents"]
    exported = [json.loads(line)["event_id"] for line in _export(client, "jsonl", min_severity="warning").text.splitlines()]
    assert exported == [i["event_id"] for i in same]


def test_every_exported_line_parses_back_to_its_event_id(loaded):
    client, evs = loaded
    ids = {e["event_id"] for e in evs[:3]}
    assert {json.loads(line)["finding_info"]["uid"] for line in _export(client, "ocsf").text.splitlines()} == ids
    assert {_cef_split(line)[1]["externalId"] for line in _export(client, "cef").text.splitlines()} == ids


def test_export_rejects_bad_parameters(loaded):
    client, _ = loaded
    assert client.get("/v1/incidents/export", params={"format": "xml"}).status_code == 422
    assert client.get("/v1/incidents/export", params={"since": "yesterday"}).status_code == 422
    assert client.get("/v1/incidents/export", params={"kind": "attack"}).status_code == 422
    assert client.get("/v1/incidents/export", params={"limit": 0}).status_code == 422


def test_export_is_allowed_in_read_only_mode(store):
    from fastapi.testclient import TestClient

    from twinspotter_cloud.api import create_app

    store.ingest(_events())
    c = TestClient(create_app(store, read_only=True))
    r = c.get("/v1/incidents/export", params={"format": "ocsf", "download": "false"})
    assert r.status_code == 200 and "content-disposition" not in r.headers
    assert len(r.text.splitlines()) == 3
