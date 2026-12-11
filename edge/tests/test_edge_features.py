import pytest
from scapy.all import AKMSuite, Dot11EltRSN, RSNCipherSuite, raw

from twinspotter_edge import features as F


def elt(eid, body):
    return bytes([eid, len(body)]) + body


def rsn_body(akms=(2, 8), mfpc=1, mfpr=0, pairwise=(4,)):
    e = Dot11EltRSN(
        akm_suites=[AKMSuite(suite=a) for a in akms],
        pairwise_cipher_suites=[RSNCipherSuite(cipher=c) for c in pairwise],
        mfp_capable=mfpc,
        mfp_required=mfpr,
    )
    b = raw(e)
    return b[2:2 + b[1]]


def blob(ssid=b"Home", channel=36, tim=b"\x00\x01\x00\x00", csa=None, rsn=None, extra=b""):
    out = elt(0, ssid) + elt(1, b"\x8c\x12\x98\x24") + elt(3, bytes([channel])) + elt(5, tim)
    if csa is not None:
        out += elt(37, csa)
    out += elt(48, rsn if rsn is not None else rsn_body())
    out += elt(61, bytes([channel]) + b"\x00" * 21)
    out += elt(221, b"\x00\x50\xf2\x02\x01\x01\x00")
    return out + extra


def test_fingerprint_ignores_dynamic_and_channel_dependent_content():
    a = F.ie_summary(blob())
    assert F.ie_summary(blob(tim=b"\x01\x03\x00\x00")).fp == a.fp
    assert F.ie_summary(blob(channel=149)).fp == a.fp
    assert F.ie_summary(blob(csa=b"\x01\x95\x05")).fp == a.fp
    assert F.ie_summary(blob(ssid=b"Other")).fp == a.fp


def test_fingerprint_changes_with_static_content_or_order():
    a = F.ie_summary(blob())
    assert F.ie_summary(blob(rsn=rsn_body(akms=(2,)))).fp != a.fp
    assert F.ie_summary(blob(extra=elt(127, b"\x04\x00\x08"))).fp != a.fp
    assert len(a.fp) == 8


def test_rsn_parse_matches_scapy_fields():
    r = F.parse_rsn(rsn_body(akms=(2, 8, 24), mfpc=1, mfpr=1, pairwise=(4, 9)))
    assert r.akms == (2, 8, 24)
    assert r.pairwise == (4, 9)
    assert r.mfpc and r.mfpr
    assert F.parse_rsn(b"\x01") is None


@pytest.mark.parametrize("akms,label", [
    ((2,), "WPA2-PSK"),
    ((8,), "WPA3-SAE"),
    ((2, 8), "WPA2-PSK/WPA3-SAE"),
    ((1,), "WPA2-Enterprise"),
])
def test_security_label(akms, label):
    s = F.ie_summary(blob(rsn=rsn_body(akms=akms)))
    assert F.security_label(s.rsn, privacy=True) == label


def test_security_label_open_and_wep():
    assert F.security_label(None, privacy=False) == "OPEN"
    assert F.security_label(None, privacy=True) == "WEP"


@pytest.mark.parametrize("mode,akms,mfpc,mfpr,weaker", [
    ("WPA3-transition", (2, 8), 1, 0, False),
    ("WPA3-transition", (2,), 1, 0, True),
    ("WPA3-transition", (2, 8), 0, 0, True),
    ("WPA3", (8,), 1, 1, False),
    ("WPA3", (2, 8), 1, 0, True),
    ("WPA2", (2,), 0, 0, False),
    ("WPA2", (2, 8), 1, 0, False),
])
def test_weaker_than_configuration(mode, akms, mfpc, mfpr, weaker):
    r = F.parse_rsn(rsn_body(akms=akms, mfpc=mfpc, mfpr=mfpr))
    assert F.is_weaker(r, True, mode) is weaker


def test_open_network_is_weaker_than_wpa2():
    assert F.is_weaker(None, False, "WPA2") is True


def test_describe_security():
    r = F.parse_rsn(rsn_body(akms=(2,), mfpc=0, mfpr=0))
    assert F.describe_security(r, True) == "WPA2-PSK only, PMF off"
    r = F.parse_rsn(rsn_body(akms=(2, 8), mfpc=1, mfpr=0))
    assert F.describe_security(r, True) == "WPA2-PSK/WPA3-SAE, PMF capable"


def test_seq_step_wraps_modulo_4096():
    assert F.seq_step(4095, 1) == 2
    assert F.seq_step(10, 10) == 0
    assert F.seq_step(10, 9) == 4095


def test_linfit_recovers_slope():
    xs = [0, 1, 2, 3, 4]
    ys = [1 + 2 * x for x in xs]
    a, b = F.linfit(xs, ys)
    assert a == pytest.approx(1) and b == pytest.approx(2)


def test_clock_skew_ppm():
    t = [i * 0.1024 for i in range(200)]
    tsf = [1e9 + x * 1e6 * (1 + 12e-6) for x in t]
    assert F.clock_skew_ppm(t, tsf) == pytest.approx(12.0, abs=0.01)


def test_robust_stats_and_alternations():
    assert F.median([3, 1, 2]) == 2
    assert F.mad([1, 1, 1, 1]) == 0
    assert F.alternations([True, True, False, True, False, False]) == 3
    assert F.alternations([]) == 0


def test_interval_jitter():
    times = [i * 0.1024 for i in range(50)]
    assert F.interval_jitter_ms(times, 102.4) == pytest.approx(0, abs=1e-6)


def test_interleaving_stats_separate_twin_from_body_shadowing():
    tau = 7.0
    # twin: every other frame 14 dB off, the real frames near the learned level
    twin = [0.5, 14.0, -1.0, 15.0, 0.0, 13.0, 1.0, 14.5, -0.5, 13.5, 0.8, 14.2]
    s = F.interleave_stats(twin, tau)
    assert s.n_out == 6 and s.isolated >= 0.8 and s.neighbour_in_dev <= tau / 2
    # body shadowing near the threshold: frames flicker around tau
    body = [0.5, 6.0, 8.0, 6.5, 7.5, 6.2, 8.1, 6.8, 7.4, 0.2]
    s = F.interleave_stats(body, tau)
    assert s.neighbour_in_dev > tau / 2
    # body shadowing well past the threshold: one contiguous run
    deep = [0.2, 0.1, 11, 12, 11.5, 12.2, 11.8, 0.3, 0.4]
    s = F.interleave_stats(deep, tau)
    assert s.isolated < 0.3


def test_sustained_start_ignores_isolated_early_outliers():
    assert F.sustained_start([1.0, 15.0, 15.1, 15.3, 16.0, 18.5]) == 15.0
    assert F.sustained_start([5.0]) == 5.0
