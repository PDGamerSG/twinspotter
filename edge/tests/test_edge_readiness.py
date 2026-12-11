import pytest
from edge_helpers import GW, SSID, elt, rsn

from twinspotter_edge.capture import Frame
from twinspotter_edge.readiness import ReadinessCollector, build_plan, home_score, parse_assoc, verdict


def assoc_frame(mac, akm=8, pairwise=4, mfpc=1, mfpr=1, h2e=True, bp=False, gen=6, mlo=False, wps=None):
    f = Frame()
    f.kind = "assoc_req"
    f.addr1 = f.addr3 = GW
    f.addr2 = mac
    f.t = 1.0
    blob = elt(0, SSID.encode()) + elt(48, rsn((akm,), mfpc, mfpr, (pairwise,)))
    if gen >= 4:
        blob += elt(45, b"\x6f\x01" + b"\x00" * 24)
    ext = bytearray(11)
    if bp:
        ext[10] |= 0x10
    blob += elt(127, bytes(ext))
    if gen >= 5:
        blob += elt(191, b"\x00" * 12)
    if gen >= 6:
        blob += elt(255, b"\x23" + b"\x00" * 10)
    if h2e:
        blob += elt(244, b"\x20")
    if gen >= 7:
        blob += elt(255, b"\x6c" + b"\x00" * 6)
    if mlo:
        blob += elt(255, b"\x6b" + b"\x00" * 6)
    if wps:
        man, model = wps
        attrs = b"\x10\x21" + len(man).to_bytes(2, "big") + man.encode() + b"\x10\x23" + len(model).to_bytes(2, "big") + model.encode()
        blob += elt(221, b"\x00\x50\xf2\x04" + attrs)
    f.ie_blob = blob
    return f


def test_parse_wifi7_phone():
    d = parse_assoc(assoc_frame("8c:79:f5:00:00:01", akm=24, pairwise=9, bp=True, gen=7, mlo=True))
    assert d.caps == dict(pmf_capable=True, pmf_required=True, sae=True, sae_ext_key=True, h2e=True, gcmp256=True,
                          beacon_protection=True, mlo=True)
    assert d.wifi_gen == 7 and d.vendor == "Samsung" and d.akm == 24
    assert verdict(d.caps) == "wpa3_ready"


def test_parse_legacy_plug_with_wps_model():
    d = parse_assoc(assoc_frame("24:0a:c4:00:00:02", akm=2, mfpc=0, mfpr=0, h2e=False, gen=4, wps=("Espressif", "smart plug")))
    assert not d.caps["sae"] and not d.caps["pmf_capable"]
    assert d.model_hint == "smart plug" and d.vendor == "Espressif" and d.wifi_gen == 4
    assert verdict(d.caps) == "legacy"


def test_private_address_vendor_unknown():
    d = parse_assoc(assoc_frame("da:00:00:00:00:03"))
    assert d.vendor == "unknown"


def test_needs_transition_like_contract_sample():
    caps = dict(pmf_capable=True, pmf_required=False, sae=True, sae_ext_key=False, h2e=True, gcmp256=False,
                beacon_protection=False, mlo=False)
    assert verdict(caps) == "needs_transition"


def test_home_score_matches_contract_sample():
    assert home_score(["wpa3_ready", "legacy", "needs_transition"]) == 62
    assert home_score([]) == 100


def test_plan_order_and_detail():
    devices = [{"vendor": "Espressif", "model_hint": "smart plug", "verdict": "legacy"},
               {"vendor": "Intel", "model_hint": "Wi-Fi 6 client", "verdict": "needs_transition"}]
    plan = build_plan(devices, "WPA3-transition")
    assert [p["action"] for p in plan] == ["move_to_iot_network", "require_pmf", "set_wpa3_only",
                                           "enable_transition_disable"]
    assert plan[0]["detail"] == "Move 1 legacy device (Espressif smart plug) to the IoT network"
    assert [p["step"] for p in plan] == [1, 2, 3, 4]
    assert [p["action"] for p in build_plan([], "WPA3")] == ["enable_transition_disable"]
    assert set(plan[-1]) == {"step", "action", "detail"}


def test_collector_merges_requests_per_client():
    c = ReadinessCollector({"home_id": "home-0001", "security_mode": "WPA3-transition"})
    c.observe(assoc_frame("8c:79:f5:00:00:01", akm=8))
    c.observe(assoc_frame("8c:79:f5:00:00:01", akm=8))
    c.observe(assoc_frame("24:0a:c4:00:00:02", akm=2, mfpc=0, mfpr=0, h2e=False, gen=4))
    rep = c.report()
    assert len(rep["devices"]) == 2
    assert rep["devices"][0]["device_id"].startswith("dev-")
    assert 0 <= rep["home_score"] <= 100


def test_downgraded_association_does_not_erase_seen_capabilities():
    c = ReadinessCollector({"home_id": "home-0001", "security_mode": "WPA3-transition"})
    c.observe(assoc_frame("8c:79:f5:00:00:01", akm=8))
    c.observe(assoc_frame("8c:79:f5:00:00:01", akm=2, mfpr=0))
    d = c.report()["devices"][0]
    assert d["caps"]["sae"] and d["caps"]["pmf_required"] and d["verdict"] == "wpa3_ready"
