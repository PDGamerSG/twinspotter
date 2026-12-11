import json
import random

from scapy.all import AKMSuite, Dot11, Dot11Beacon, Dot11Elt, Dot11EltRSN, RadioTap, wrpcap

from twinspotter_edge.cli import main
from twinspotter_edge.engine import run_home
from twinspotter_edge.events import validate_event
from twinspotter_edge.params import Params

GW, N1 = "a4:91:b1:00:00:01", "a4:91:b1:00:00:02"
HOME = {"home_id": "home-0007", "building_id": None, "ssid": "Iyer_Home", "security_mode": "WPA3-transition",
        "aps": [{"witness_id": "gw", "bssid": GW, "role": "gateway"},
                {"witness_id": "node-1", "bssid": N1, "role": "mesh_node"}],
        "learning_s": 30}
T0 = 1796976000.0


def beacons(bssid, start, end, rssi, seq0, off, skew, seed, phase=0.0, ssid="Iyer_Home"):
    rnd = random.Random(seed)
    elts = (Dot11Elt(ID="SSID", info=ssid.encode()) / Dot11Elt(ID="Rates", info=b"\x8c\x12\x98\x24")
            / Dot11EltRSN(akm_suites=[AKMSuite(suite=2), AKMSuite(suite=8)], mfp_capable=1, mfp_required=0))
    out, t, seq = [], start + phase, seq0
    while t < end:
        p = (RadioTap(present="TSFT+Flags+dBm_AntSignal", mac_timestamp=int(1e9 + t * 1e6), Flags=0,
                      dBm_AntSignal=round(rnd.gauss(rssi, 2)))
             / Dot11(type=0, subtype=8, addr1="ff:ff:ff:ff:ff:ff", addr2=bssid, addr3=bssid, SC=(seq % 4096) << 4)
             / Dot11Beacon(timestamp=int(off + t * 1e6 * (1 + skew * 1e-6)), beacon_interval=100, cap="ESS+privacy")
             / elts)
        p.time = T0 + t
        out.append(p)
        t += 0.1024
        seq += 1
    return out


def make_capture(tmp_path):
    real = beacons(GW, 0, 50, -66, 100, 4e11, 9.0, 1)
    twin = beacons(GW, 35, 50, -47, 3000, 7e9, -14.0, 2, phase=0.04)
    node1 = sorted(real + twin, key=lambda p: p.time)
    gw = beacons(N1, 0, 50, -58, 10, 9e11, -3.0, 3)
    wrpcap(str(tmp_path / "node-1.pcap"), node1)
    wrpcap(str(tmp_path / "gw.pcap"), gw)
    (tmp_path / "home.json").write_text(json.dumps(HOME))


def test_cli_emits_contract_valid_events(tmp_path):
    make_capture(tmp_path)
    out = tmp_path / "events.jsonl"
    rc = main(["run", "--home", str(tmp_path / "home.json"), "--pcap", f"gw={tmp_path / 'gw.pcap'}",
               "--pcap", f"node-1={tmp_path / 'node-1.pcap'}", "--out", str(out)])
    assert rc == 0
    evs = [json.loads(x) for x in out.read_text().splitlines()]
    assert all(validate_event(e) == [] for e in evs)
    types = [e["type"] for e in evs]
    assert "twin_detected" in types and "heartbeat" in types and "readiness_report" in types
    twin = next(e for e in evs if e["type"] == "twin_detected")
    assert twin["subject_bssid"] == GW and twin["bssid_cloned"] and twin["witnesses_heard"] == ["node-1"]
    assert twin["witnesses_total"] == 2


def test_engine_clean_capture_has_no_incident(tmp_path):
    from twinspotter_edge.capture import PcapSource
    real = beacons(GW, 0, 60, -66, 100, 4e11, 9.0, 1)
    wrpcap(str(tmp_path / "n.pcap"), real)
    res = run_home(HOME, {"node-1": PcapSource(str(tmp_path / "n.pcap"), "node-1")}, Params())
    assert [e["type"] for e in res.events] == ["readiness_report", "heartbeat"]
    assert res.frames == len(real)
