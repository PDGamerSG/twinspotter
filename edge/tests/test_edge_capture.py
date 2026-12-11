"""Capture: the fast byte parser must agree with scapy's own dissector."""
import platform

import pytest
from scapy.all import (
    AKMSuite,
    Dot11,
    Dot11AssoReq,
    Dot11Beacon,
    Dot11Elt,
    Dot11EltDSSSet,
    Dot11EltRates,
    Dot11EltRSN,
    RadioTap,
    raw,
    wrpcap,
)

from twinspotter_edge.capture import (
    Frame,
    LiveSource,
    PcapSource,
    parse_frame,
    parse_frame_scapy,
)

GW = "a4:91:b1:22:33:44"


def beacon(seq=100, ts=987654321, rssi=-57, tsft=123456789, flags=0, ssid=b"Sharma_Home"):
    return (
        RadioTap(
            present="TSFT+Flags+Rate+Channel+dBm_AntSignal+dBm_AntNoise",
            mac_timestamp=tsft,
            Flags=flags,
            Rate=12,
            ChannelFrequency=5180,
            ChannelFlags="OFDM+5GHz",
            dBm_AntSignal=rssi,
            dBm_AntNoise=-95,
        )
        / Dot11(type=0, subtype=8, addr1="ff:ff:ff:ff:ff:ff", addr2=GW, addr3=GW, SC=seq << 4)
        / Dot11Beacon(timestamp=ts, beacon_interval=100, cap="ESS+privacy")
        / Dot11Elt(ID="SSID", info=ssid)
        / Dot11EltRates(rates=[0x8C, 0x12, 0x98, 0x24])
        / Dot11EltDSSSet(channel=36)
        / Dot11EltRSN(akm_suites=[AKMSuite(suite=2), AKMSuite(suite=8)], mfp_capable=1, mfp_required=0)
    )


def assoc_req():
    return (
        RadioTap(present="TSFT+Flags+dBm_AntSignal", mac_timestamp=5, Flags=0, dBm_AntSignal=-61)
        / Dot11(type=0, subtype=0, addr1=GW, addr2="3c:22:fb:00:00:01", addr3=GW, SC=7 << 4)
        / Dot11AssoReq(cap="ESS+privacy", listen_interval=10)
        / Dot11Elt(ID="SSID", info=b"Sharma_Home")
        / Dot11EltRSN(akm_suites=[AKMSuite(suite=8)], mfp_capable=1, mfp_required=1)
    )


def test_beacon_fields_parsed():
    f = parse_frame(raw(beacon()), 1000.5, "gw")
    assert isinstance(f, Frame)
    assert f.kind == "beacon"
    assert f.rssi == -57
    assert f.tsft == 123456789
    assert f.freq == 5180
    assert f.addr2 == GW and f.addr3 == GW
    assert f.seq == 100
    assert f.beacon_ts == 987654321
    assert f.beacon_interval == 100
    assert f.ssid == "Sharma_Home"
    assert f.privacy is True
    ids = [e[0] for e in f.ies]
    assert ids == [0, 1, 3, 48]
    assert f.witness_id == "gw" and f.t == 1000.5


@pytest.mark.parametrize("pkt", [beacon(), beacon(seq=4095, rssi=-90), assoc_req()])
def test_fast_parser_matches_scapy(pkt):
    b = raw(pkt)
    fast = parse_frame(b, 1.0, "w")
    ref = parse_frame_scapy(b, 1.0, "w")
    for name in ("kind", "rssi", "tsft", "addr1", "addr2", "addr3", "seq", "beacon_ts", "ssid", "bad_fcs"):
        assert getattr(fast, name) == getattr(ref, name), name
    assert fast.ies == ref.ies


def test_bad_fcs_flag_is_reported():
    f = parse_frame(raw(beacon(flags="badFCS")), 1.0, "gw")
    assert f.bad_fcs is True


def test_fcs_at_end_is_stripped():
    pkt = beacon(flags="FCS")
    b = raw(pkt) + b"\x01\x02\x03\x04"
    f = parse_frame(b, 1.0, "gw")
    assert [e[0] for e in f.ies] == [0, 1, 3, 48]


def test_truncated_frame_returns_none():
    assert parse_frame(raw(beacon())[:30], 1.0, "gw") is None
    assert parse_frame(b"", 1.0, "gw") is None


def test_pcap_source_reads_file(tmp_path):
    pkts = [beacon(seq=i) for i in range(5)]
    for i, p in enumerate(pkts):
        p.time = 1796970000 + i * 0.1024
    path = tmp_path / "gw.pcap"
    wrpcap(str(path), pkts)
    frames = list(PcapSource(str(path), witness_id="gw"))
    assert [f.seq for f in frames] == [0, 1, 2, 3, 4]
    assert frames[1].t == pytest.approx(1796970000.1024, abs=1e-5)
    assert all(f.witness_id == "gw" for f in frames)
    scapy_frames = list(PcapSource(str(path), witness_id="gw", parser="scapy"))
    assert [f.seq for f in scapy_frames] == [0, 1, 2, 3, 4]


def test_pcap_source_drops_bad_fcs(tmp_path):
    good, bad = beacon(seq=1), beacon(seq=2, flags="badFCS")
    good.time, bad.time = 10.0, 10.1
    path = tmp_path / "x.pcap"
    wrpcap(str(path), [good, bad])
    src = PcapSource(str(path), witness_id="gw")
    assert [f.seq for f in src] == [1]
    assert src.frames_read == 2 and src.frames_dropped == 1


def test_live_source_is_passive_and_linux_only():
    src = LiveSource("mon0", witness_id="gw")
    assert not hasattr(src, "send")
    if platform.system() != "Linux":
        with pytest.raises(RuntimeError):
            next(iter(src))
