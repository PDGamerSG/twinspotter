import struct

from scapy.all import Dot11, Dot11AssoReq, Dot11Beacon, Dot11EltRSN, RadioTap, rdpcap

from twinspotter_sim import devices as D
from twinspotter_sim.frames import RadiotapPcapWriter, assoc_template, beacon_template, radiotap_header

BSSID = "a4:91:b1:01:02:03"


def test_radiotap_header_dissects_with_scapy():
    hdr = radiotap_header(123456789, 5180, -63)
    body = beacon_template(BSSID, D.ROUTER_MODELS["R1"].elements("Home", 36, "WPA3-transition")).render(77, 4242)
    p = RadioTap(hdr + body)
    assert p.mac_timestamp == 123456789 and p.ChannelFrequency == 5180 and p.dBm_AntSignal == -63
    assert p[Dot11].addr2 == BSSID and p[Dot11].SC >> 4 == 77
    assert p[Dot11Beacon].timestamp == 4242
    rsn = p[Dot11EltRSN]
    assert [a.suite for a in rsn.akm_suites] == [2, 8, 24] and rsn.mfp_capable == 1


def test_template_render_patches_only_seq_and_timestamp():
    tpl = beacon_template(BSSID, D.ROUTER_MODELS["R2"].elements("Home", 36, "WPA2"))
    a, b = tpl.render(1, 100), tpl.render(2, 200)
    assert len(a) == len(b)
    diff = [i for i in range(len(a)) if a[i] != b[i]]
    assert all(22 <= i < 32 for i in diff)


def test_assoc_request_carries_client_capabilities():
    prof = D.PROFILES_BY_KEY["phone_w7"]
    akm, pw = D.client_choice(prof, (2, 8, 24), (4, 9))
    assert (akm, pw) == (24, 9)
    body = assoc_template("8c:79:f5:00:00:01", BSSID, D.assoc_elements(prof, "Home", akm, pw)).render(5, 0)
    p = RadioTap(radiotap_header(1, 5180, -50) + body)
    assert p.haslayer(Dot11AssoReq)
    assert [a.suite for a in p[Dot11EltRSN].akm_suites] == [24]


def test_client_choice_falls_back_to_psk():
    assert D.client_choice(D.PROFILES_BY_KEY["smart_plug"], (2, 8), (4,)) == (2, 4)
    assert D.client_choice(D.PROFILES_BY_KEY["laptop_ax201"], (2,), (4,)) == (2, 4)


def test_pcap_writer_roundtrip(tmp_path):
    path = tmp_path / "x.pcap"
    tpl = beacon_template(BSSID, D.ROUTER_MODELS["R3"].elements("Home", 44, "WPA3"))
    with RadiotapPcapWriter(str(path)) as w:
        for i in range(3):
            w.write(1796976000.25 + i, radiotap_header(i, 5220, -70) + tpl.render(i, i))
    pk = rdpcap(str(path))
    assert len(pk) == 3 and abs(float(pk[1].time) - 1796976001.25) < 1e-6
    assert open(path, "rb").read(4) == struct.pack("<I", 0xA1B2C3D4)


def test_verdict_rule_matches_contract_examples():
    assert D.PROFILES_BY_KEY["phone_w7"].verdict == "wpa3_ready"
    assert D.PROFILES_BY_KEY["laptop_ax201"].verdict == "needs_transition"
    assert D.PROFILES_BY_KEY["smart_plug"].verdict == "legacy"
