"""Ready and notices from the TR-181 data model (`twinspotter_edge.tr181`), on hand-made snapshots."""
import base64
import copy
import json
import os

import pytest

from fake_cloud import FakeCloud
from twinspotter_edge import events as E
from twinspotter_edge import tr181 as T
from twinspotter_edge.capture import DLT_IEEE802_11, PcapSource, parse_frame
from twinspotter_edge.cli import main
from twinspotter_edge.engine import run_home
from twinspotter_edge.params import Params
from twinspotter_edge.readiness import ReadinessCollector
from twinspotter_sim import devices as D
from twinspotter_sim.simulate import simulate

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "tr181")
SSID = "Sharma_Home"
GW, NODE, IOT = "a4:91:b1:22:33:44", "a4:91:b1:22:33:45", "a4:91:b1:22:33:46"
NEW, OPEN, KNOWN = "50:c7:bf:6e:01:9a", "00:c0:ca:5d:7e:21", "f4:f2:6d:51:22:01"


def fixture(name):
    with open(os.path.join(FIX, name)) as f:
        return json.load(f)


@pytest.fixture
def home():
    return fixture("home.json")


def run(home, name_or_doc, state=None, **kw):
    doc = fixture(name_or_doc) if isinstance(name_or_doc, str) else name_or_doc
    return T.from_snapshot(home, T.load_snapshot(doc), state=state, **kw)


def by_type(events, etype, severity=None):
    return [e for e in events if e["type"] == etype and (severity is None or e["severity"] == severity)]


def flat_with_scan(rows, mode="WPA3-Personal-Transition"):
    """A minimal flat snapshot: the home's SSID and access point, plus scan rows."""
    p = {"collected_at": "2026-12-11T12:00:00Z",
         "Device.WiFi.SSID.1.SSID": SSID, "Device.WiFi.SSID.1.BSSID": GW,
         "Device.WiFi.AccessPoint.1.SSIDReference": "Device.WiFi.SSID.1.",
         "Device.WiFi.AccessPoint.1.Security.ModeEnabled": mode,
         "Device.WiFi.NeighboringWiFiDiagnostic.Status": "Complete"}
    for i, r in enumerate(rows, 1):
        for k, v in r.items():
            p[f"Device.WiFi.NeighboringWiFiDiagnostic.Result.{i}.{k}"] = v
    return p


def row(bssid, sec="WPA2-PSK-WPA3-SAE", sig=-60, ssid=SSID, enc="AES"):
    return {"SSID": ssid, "BSSID": bssid, "SignalStrength": sig, "SecurityModeEnabled": sec, "EncryptionMode": enc}


# ------------------------------------------------------------------ input forms

def test_flat_and_nested_forms_give_the_same_parameters():
    flat = fixture("snapshot_home.json")
    nested = {}
    for path, v in flat.items():
        node = nested
        parts = path.split(".")
        for p in parts[:-1]:
            node = node.setdefault(p, {})
        node[parts[-1]] = v
    a, b = T.load_snapshot(flat), T.load_snapshot(nested)
    assert a.params == b.params and a.t == b.t
    assert a.params["Device.WiFi.AccessPoint.1.Security.ModeEnabled"] == "WPA3-Personal-Transition"
    assert all(k.startswith("Device.") for k in a.params)


def test_nested_instances_may_be_lists():
    doc = {"Device": {"WiFi": {"SSID": [{"SSID": "x", "BSSID": GW}, {"SSID": "y"}]}}}
    assert T.load_snapshot(doc).params == {"Device.WiFi.SSID.1.SSID": "x", "Device.WiFi.SSID.1.BSSID": GW,
                                           "Device.WiFi.SSID.2.SSID": "y"}


def test_usp_get_response_form():
    doc = {"collected_at": 1796976000, "requested_path_results": [{
        "requested_path": "Device.WiFi.SSID.", "err_code": 0,
        "resolved_path_results": [{"resolved_path": "Device.WiFi.SSID.1.", "result_params": {"SSID": SSID, "BSSID": GW}}]}]}
    s = T.load_snapshot(doc)
    assert s.params == {"Device.WiFi.SSID.1.SSID": SSID, "Device.WiFi.SSID.1.BSSID": GW}
    assert s.t == 1796976000.0


def test_operate_output_and_cwmp_object_forms_are_the_same_scan():
    usp = T.load_snapshot(fixture("snapshot_open_copy.json"))
    assert usp.params["Device.WiFi.NeighboringWiFiDiagnostic.Status"] == "Complete"
    rows = T.Tr181View(usp.params).scan_rows()
    assert {r["BSSID"] for r in rows} >= {NEW, OPEN, KNOWN}


@pytest.mark.parametrize("mode, expected", [
    ("WPA2-Personal", "WPA2"), ("WPA-WPA2-Personal", "WPA2"), ("WPA3-Personal-Transition", "WPA3-transition"),
    ("WPA3-Personal-Compatibility", "WPA3-transition"), ("WPA3-Personal", "WPA3"),
    ("None", None), ("WEP-128", None), ("WPA-Personal", None), ("OWE", None), ("WPA2-Enterprise", None),
    ("something-new", None),
])
def test_security_mode_enumerations_map_to_the_contract(mode, expected):
    assert T.contract_mode(mode) == expected
    if expected is not None:
        assert expected in E.SECURITY_MODES


# ------------------------------------------------------------------ Ready

def test_readiness_verdicts_match_the_device_profiles(home):
    res = run(home, "snapshot_home.json")
    (rep,) = by_type(res.events, "readiness_report")
    assert rep["security_mode"] == "WPA3-transition"
    clients = fixture("clients.json")
    main_clients = {mac: key for mac, key in clients.items() if key != "printer"}
    got = {d["device_id"]: d for d in rep["devices"]}
    assert len(got) == len(main_clients)           # the IoT network's printer is not on the main network
    for mac, key in main_clients.items():
        d = got[E.hashed_id(home["home_id"], mac)]
        prof = D.PROFILES_BY_KEY[key]
        assert d["verdict"] == prof.verdict, key
        assert d["vendor"] == prof.vendor and d["wifi_gen"] == prof.wifi_gen
        # what the device announced in its request (the home offers SAE-EXT-KEY and GCMP-256, so all of it shows)
        assert d["caps"] == prof.caps, key
    assert res.summary["sta_skipped"] == []


def frame_path_report(home, bodies):
    """Ready from the same association requests on the frame path: 802.11 header + body, parsed by capture.py."""
    col = ReadinessCollector(home)
    for mac, bssid, body, reassoc in bodies:
        hdr = bytes([0x20 if reassoc else 0x00, 0]) + b"\x00\x00" + bytes.fromhex(bssid.replace(":", "")) + \
            bytes.fromhex(mac.replace(":", "")) + bytes.fromhex(bssid.replace(":", "")) + b"\x10\x00"
        f = parse_frame(hdr + body, 1796976000.0, "gw", linktype=DLT_IEEE802_11)
        assert f is not None and f.kind == ("reassoc_req" if reassoc else "assoc_req")
        col.observe(f)
    return col.report()


def test_readiness_equals_the_frame_path_for_the_same_requests(home):
    snap = fixture("snapshot_home.json")
    view = T.Tr181View(T.load_snapshot(snap).params)
    bodies = []
    for sta in view.stations():
        if sta["ssid"] != SSID:
            continue
        body = base64.b64decode(sta["ClientCapabilities"])
        bodies.append((sta["MACAddress"], sta["bssid"], body, sta["MACAddress"] == "70:5a:0f:3a:10:07"))
    framehome = dict(home, security_mode="WPA3-transition")
    expect = frame_path_report(framehome, bodies)
    (rep,) = by_type(run(home, snap).events, "readiness_report")
    assert rep["devices"] == expect["devices"]
    assert rep["home_score"] == expect["home_score"]
    assert rep["plan"] == expect["plan"]       # MFP optional and Transition Disable off: nothing to drop


@pytest.mark.parametrize("scenario, seed", [("B0", 3), ("B5", 8)])
def test_readiness_equals_the_engine_on_a_simulated_home(tmp_path, scenario, seed):
    """Simulated home: the engine's report from the captures, and the report from a TR-181 snapshot whose
    ClientCapabilities are the association request bodies in the same captures (last one per client and BSS)."""
    r = simulate(scenario, seed, str(tmp_path), duration=120.0)
    with open(r["home"]) as f:
        home = json.load(f)
    engine = by_type(run_home(home, {w: PcapSource(p, w) for w, p in r["pcaps"].items()}, Params()).events,
                     "readiness_report")[0]
    own = {ap["bssid"].lower() for ap in home["aps"]}
    last = {}
    for w, p in r["pcaps"].items():
        for f in PcapSource(p, w):
            if f.kind in ("assoc_req", "reassoc_req") and f.addr1 in own:
                fixed = f.cap.to_bytes(2, "little") + b"\x0a\x00"
                if f.kind == "reassoc_req":
                    fixed += bytes.fromhex(f.addr1.replace(":", ""))
                last[(f.addr2, f.addr1)] = fixed + f.ie_blob
    assert last, "the simulated home has clients"
    tr_mode = {"WPA2": "WPA2-Personal", "WPA3-transition": "WPA3-Personal-Transition", "WPA3": "WPA3-Personal"}
    snap = {"collected_at": 1796976000, "Device.WiFi.SSID.1.SSID": home["ssid"],
            "Device.WiFi.AccessPoint.1.SSIDReference": "Device.WiFi.SSID.1",
            "Device.WiFi.AccessPoint.1.Security.ModeEnabled": tr_mode[home["security_mode"]]}
    for i, ap in enumerate(home["aps"], 1):
        snap[f"Device.WiFi.DataElements.Network.Device.{i}.Radio.1.BSS.1.BSSID"] = ap["bssid"]
        snap[f"Device.WiFi.DataElements.Network.Device.{i}.Radio.1.BSS.1.SSID"] = home["ssid"]
    idx = {ap["bssid"].lower(): i for i, ap in enumerate(home["aps"], 1)}
    n = {}
    for (mac, bssid), body in sorted(last.items()):
        d = idx[bssid]
        n[d] = n.get(d, 0) + 1
        pre = f"Device.WiFi.DataElements.Network.Device.{d}.Radio.1.BSS.1.STA.{n[d]}."
        snap[pre + "MACAddress"] = mac
        snap[pre + "ClientCapabilities"] = base64.b64encode(body).decode()
    cfg = {k: home[k] for k in ("home_id", "building_id", "ssid", "aps")}
    (rep,) = by_type(T.from_snapshot(cfg, T.load_snapshot(snap)).events, "readiness_report")
    assert rep["devices"] == engine["devices"]
    assert rep["home_score"] == engine["home_score"]
    assert rep["security_mode"] == engine["security_mode"]
    assert rep["plan"] == engine["plan"]


def test_hex_client_capabilities_are_accepted_and_garbage_is_skipped(home):
    snap = fixture("snapshot_home.json")
    key = "Device.WiFi.DataElements.Network.Device.1.Radio.1.BSS.1.STA.1.ClientCapabilities"
    b64 = snap[key]
    snap[key] = base64.b64decode(b64).hex()
    snap["Device.WiFi.DataElements.Network.Device.1.Radio.1.BSS.1.STA.9.MACAddress"] = "aa:00:00:00:00:09"
    snap["Device.WiFi.DataElements.Network.Device.1.Radio.1.BSS.1.STA.9.ClientCapabilities"] = "not a frame"
    res = run(home, snap)
    (rep,) = by_type(res.events, "readiness_report")
    ref = by_type(run(home, "snapshot_home.json").events, "readiness_report")[0]
    assert rep["devices"] == ref["devices"]
    assert [s["mac"] for s in res.summary["sta_skipped"]] == ["aa:00:00:00:00:09"]


def test_transition_disable_and_mfp_already_set_drop_those_plan_steps(home):
    snap = fixture("snapshot_home.json")
    base = by_type(run(home, snap).events, "readiness_report")[0]["plan"]
    assert [p["action"] for p in base] == ["move_to_iot_network", "require_pmf", "set_wpa3_only",
                                           "enable_transition_disable"]
    snap["Device.WiFi.AccessPoint.1.Security.TransitionDisableIndication"] = True
    snap["Device.WiFi.AccessPoint.1.Security.MFPConfig"] = "Required"
    plan = by_type(run(home, snap).events, "readiness_report")[0]["plan"]
    assert [(p["step"], p["action"]) for p in plan] == [(1, "move_to_iot_network"), (2, "set_wpa3_only")]


def test_unmapped_mode_falls_back_to_the_home_configuration_or_skips_ready(home):
    snap = fixture("snapshot_home.json")
    snap["Device.WiFi.AccessPoint.1.Security.ModeEnabled"] = "OWE"
    res = run(home, snap)
    assert by_type(res.events, "readiness_report") == []
    assert "OWE" in res.summary["readiness"]
    res = run(dict(home, security_mode="WPA2"), snap)
    assert by_type(res.events, "readiness_report")[0]["security_mode"] == "WPA2"


# ------------------------------------------------------------------ notices (scan data never raises an alarm)

def checks(ev):
    return [e["check"] for e in ev["evidence"]]


def no_alarm(events):
    return by_type(events, "downgrade_attempt") == [] and by_type(events, "twin_detected", "critical") == []

def test_first_snapshot_has_no_notice(home):
    res = run(home, "snapshot_home.json")
    # own mesh node, a known neighbour and a same-name network below the gate: nothing
    assert by_type(res.events, "twin_detected") == [] and no_alarm(res.events)


def test_notice_once_per_bssid_across_snapshots(home, tmp_path):
    state = T.NoticeState.load(tmp_path / "state.json", home["home_id"])
    run(home, "snapshot_home.json", state=state)
    res = run(home, "snapshot_neighbour.json", state=state)
    (n,) = by_type(res.events, "twin_detected")
    assert n["severity"] == "warning" and n["bssid_cloned"] is False and n["subject_bssid"] == NEW
    assert [e["check"] for e in n["evidence"]] == ["new_same_ssid_bssid"]
    assert n["evidence"][0]["weight"] == Params().w_new and n["score"] == Params().w_new
    assert n["advertised_security"] == "WPA2-PSK/WPA3-SAE" and n["client_id"] is None
    state.save()
    state2 = T.NoticeState.load(tmp_path / "state.json", home["home_id"])
    again = run(home, "snapshot_neighbour.json", state=state2)
    assert by_type(again.events, "twin_detected") == []


def test_without_a_state_file_a_snapshot_still_notices_each_bssid_once(home):
    snap = flat_with_scan([row(NEW), row(NEW, sig=-50)])
    res = run(home, snap)
    assert len(by_type(res.events, "twin_detected")) == 1


def test_known_neighbour_is_suppressed(home):
    res = run(dict(home, known_neighbours=[NEW, KNOWN]), "snapshot_neighbour.json")
    assert by_type(res.events, "twin_detected") == []


def test_notice_gate_is_the_frame_paths(home):
    gate = Params().notice_rssi_min
    res = run(home, flat_with_scan([row(NEW, sig=int(gate) - 1), row(OPEN, sec="WPA2", sig=int(gate))]))
    assert [e["subject_bssid"] for e in by_type(res.events, "twin_detected")] == [OPEN]


def test_open_copy_raises_a_notice_carrying_the_downgrade_evidence_not_an_alarm(home, tmp_path):
    state = T.NoticeState.load(tmp_path / "state.json", home["home_id"])
    for name in ("snapshot_home.json", "snapshot_neighbour.json"):
        run(home, name, state=state)
    res = run(home, "snapshot_open_copy.json", state=state)
    assert no_alarm(res.events)
    (n,) = by_type(res.events, "twin_detected")
    assert n["subject_bssid"] == OPEN and n["severity"] == "warning" and n["bssid_cloned"] is False
    assert n["advertised_security"] == "OPEN" and n["score"] == Params().w_new
    assert checks(n) == ["new_same_ssid_bssid", "rsn_downgrade"]
    rsn = n["evidence"][1]
    assert rsn["weight"] == Params().w_rsn == 0.7
    assert rsn["expected"] == "WPA3-transition, PMF capable"
    # on the frame path this item alone stays below both alarm thresholds
    assert Params().w_rsn < Params().theta_alarm and Params().w_rsn < Params().theta_downgrade
    again = run(home, "snapshot_open_copy.json", state=state)
    assert again.events == by_type(again.events, "readiness_report")


@pytest.mark.parametrize("mode, sec, enc, harmful", [
    ("WPA3-Personal-Transition", "None", "", True),
    ("WPA3-Personal-Transition", "WEP", "", True),
    ("WPA3-Personal-Transition", "WPA", "TKIP", True),
    ("WPA3-Personal-Transition", "WPA2", "TKIP", True),          # TKIP only
    ("WPA3-Personal-Transition", "WPA2", "TKIP,AES", False),
    ("WPA3-Personal-Transition", "WPA2", "AES", False),          # what an ordinary same-name neighbour advertises
    ("WPA3-Personal-Transition", "WPA3-SAE", "AES", False),
    ("WPA3-Personal", "WPA2", "AES", True),                      # no SAE when the home is WPA3-only
    ("WPA3-Personal", "WPA2-PSK-WPA3-SAE", "AES", False),
    ("WPA2-Personal", "WPA2", "AES", False),
])
def test_only_harmful_security_adds_the_downgrade_evidence(home, mode, sec, enc, harmful):
    res = run(home, flat_with_scan([row(NEW, sec=sec, enc=enc, sig=-60)], mode=mode))
    assert no_alarm(res.events)
    (n,) = by_type(res.events, "twin_detected")
    assert n["severity"] == "warning"
    assert checks(n) == (["new_same_ssid_bssid", "rsn_downgrade"] if harmful else ["new_same_ssid_bssid"])


def test_downgrade_evidence_gate_is_the_frame_paths(home):
    weak = int(Params().imp_rssi_min) - 1
    res = run(home, flat_with_scan([row(OPEN, sec="None", enc="", sig=weak)]))
    (n,) = by_type(res.events, "twin_detected")
    assert checks(n) == ["new_same_ssid_bssid"]


def test_open_network_on_a_home_bssid_is_logged_not_raised(home):
    res = run(home, flat_with_scan([row(GW, sec="None", enc="", sig=-50), row(NODE, sig=-55)]))
    assert res.events == by_type(res.events, "readiness_report")
    assert [w["bssid"] for w in res.summary["weak_home_bssids"]] == [GW]


def test_incomplete_scan_is_ignored(home):
    snap = flat_with_scan([row(NEW)])
    snap["Device.WiFi.NeighboringWiFiDiagnostic.Status"] = "Error"
    res = run(home, snap)
    assert res.events == by_type(res.events, "readiness_report")
    assert "Error" in res.summary["scan"]


def test_learn_records_existing_same_name_networks_without_notices(home, tmp_path):
    state = T.NoticeState.load(tmp_path / "state.json", home["home_id"])
    res = run(home, "snapshot_neighbour.json", state=state, learn=True)
    assert by_type(res.events, "twin_detected") == []
    assert NEW in state.learned
    assert by_type(run(home, "snapshot_open_copy.json", state=state).events, "twin_detected")[0]["subject_bssid"] == OPEN


def test_state_of_another_home_is_refused(home, tmp_path):
    p = tmp_path / "state.json"
    s = T.NoticeState.load(p, "home-0001")
    s.save()
    with pytest.raises(ValueError):
        T.NoticeState.load(p, home["home_id"])


def test_all_events_pass_the_contract_validator(home, tmp_path):
    state = T.NoticeState.load(tmp_path / "state.json", home["home_id"])
    seen = []
    for name in ("snapshot_home.json", "snapshot_neighbour.json", "snapshot_open_copy.json"):
        seen += run(home, name, state=state).events
    assert {e["type"] for e in seen} == {"readiness_report", "twin_detected"}
    assert no_alarm(seen)
    for ev in seen:
        assert E.validate_event(ev) == [], ev


def test_event_ids_are_deterministic(home):
    a = run(home, "snapshot_open_copy.json").events
    b = run(home, copy.deepcopy(fixture("snapshot_open_copy.json"))).events
    assert [e["event_id"] for e in a] == [e["event_id"] for e in b]


# ------------------------------------------------------------------ command line

def test_cli_end_to_end_with_state_out_and_uplink(tmp_path):
    cloud = FakeCloud()
    url = cloud.start()
    try:
        state, spool = tmp_path / "state.json", tmp_path / "spool.db"
        outs = []
        for i, name in enumerate(("snapshot_home.json", "snapshot_neighbour.json", "snapshot_open_copy.json")):
            out = tmp_path / f"events-{i}.jsonl"
            rc = main(["tr181", "--home", os.path.join(FIX, "home.json"), "--snapshot", os.path.join(FIX, name),
                       "--state", str(state), "--out", str(out), "--uplink", url, "--spool", str(spool),
                       "--flush-timeout", "5"])
            assert rc == 0
            outs.append([json.loads(line) for line in out.read_text().splitlines()])
        kinds = [sorted((e["type"], e["severity"]) for e in evs) for evs in outs]
        assert kinds == [[("readiness_report", "info")],
                         [("readiness_report", "info"), ("twin_detected", "warning")],
                         [("readiness_report", "info"), ("twin_detected", "warning")]]
        assert checks(outs[2][1] if outs[2][1]["type"] == "twin_detected" else outs[2][0]) == \
            ["new_same_ssid_bssid", "rsn_downgrade"]
        sent = [e for evs in outs for e in evs]
        assert cloud.wait_for(lambda: len(cloud.store) == len(sent))
        assert set(cloud.store) == {e["event_id"] for e in sent}
        st = json.loads(state.read_text())
        assert st["home_id"] == "home-0042" and st["noticed"] == sorted([NEW, OPEN]) and "alarmed" not in st
    finally:
        cloud.stop()


def test_cli_needs_an_output(tmp_path):
    with pytest.raises(SystemExit):
        main(["tr181", "--home", os.path.join(FIX, "home.json"), "--snapshot", os.path.join(FIX, "snapshot_home.json")])


def test_encryption_mode_may_be_a_json_list(home):
    snap = flat_with_scan([row(NEW, sec="WPA2", sig=-60)])
    snap["Device.WiFi.NeighboringWiFiDiagnostic.Result.1.EncryptionMode"] = ["TKIP"]
    (n,) = by_type(run(home, snap).events, "twin_detected")
    assert checks(n) == ["new_same_ssid_bssid", "rsn_downgrade"]
