import random

from edge_helpers import GW, HOME, T0, beacon

from twinspotter_edge.consensus import Consensus
from twinspotter_edge.events import validate_event
from twinspotter_edge.params import Params
from twinspotter_edge.witness import Evidence, HomeState, Witness

P = Params(theta=0.6, theta_downgrade=0.6, imp_rssi_min=-70.0)


def mk(check, wid="node-1", subject=GW, t=T0 + 200, weight=0.5, **kw):
    return Evidence(check, wid, subject, t, kw.pop("first_t", t - 1.5), weight, "obs", "exp", **kw)


def setup(witnesses=("gw", "node-1")):
    state = HomeState(HOME, P, learning_until=T0 + 60)
    ws = {w: Witness(w, state, P) for w in witnesses}
    return state, ws, Consensus(state, ws, P)


def test_two_checks_cross_threshold_and_event_is_valid():
    _, _, c = setup()
    c.add([mk("seq_interleave", fp="abcd1234", security="WPA2-PSK"), mk("rssi_geometry", weight=0.5)])
    evs = c.decide(T0 + 200)
    assert len(evs) == 1
    ev = evs[0]
    assert ev["type"] == "twin_detected" and validate_event(ev) == []
    assert ev["score"] == 0.75 and ev["severity"] == "warning"
    assert ev["bssid_cloned"] is True and ev["witnesses_total"] == 2
    assert ev["witnesses_heard"] == ["node-1"]
    assert ev["time_to_detect_ms"] == 1500
    assert ev["attacker_fp"].startswith("fp-") and ev["advertised_security"] == "WPA2-PSK"


def test_single_weak_check_does_not_decide():
    _, _, c = setup()
    c.add([mk("seq_interleave")])
    assert c.decide(T0 + 200) == []


def test_one_event_per_incident_then_new_incident_after_quiet():
    _, _, c = setup()
    c.add([mk("self_bssid", wid="gw", weight=0.95)])
    assert len(c.decide(T0 + 200)) == 1
    c.add([mk("self_bssid", wid="gw", weight=0.95, t=T0 + 210)])
    assert c.decide(T0 + 210) == []
    later = T0 + 210 + P.incident_quiet_s + 5
    c.decide(later - 1)
    c.add([mk("self_bssid", wid="gw", weight=0.95, t=later)])
    assert len(c.decide(later)) == 1


def test_gated_evidence_needs_strong_signal():
    _, _, c = setup()
    sub1, sub2 = "02:00:00:00:00:01", "02:00:00:00:00:02"
    c.add([mk("element_copy", subject=sub1, weight=0.5, value=-80.0, gated=True, cloned=False),
           mk("rsn_downgrade", subject=sub1, weight=0.7, value=-80.0, gated=True, cloned=False)])
    assert c.decide(T0 + 200) == []
    c.add([mk("element_copy", subject=sub2, weight=0.5, value=-60.0, gated=True, cloned=False, security="OPEN"),
           mk("client_capture", subject=sub2, weight=0.6, cloned=False)])
    evs = c.decide(T0 + 200)
    assert len(evs) == 1 and evs[0]["bssid_cloned"] is False and evs[0]["advertised_security"] == "OPEN"
    assert evs[0]["severity"] == "critical"     # an alarm on a BSSID of its own is never a warning


def test_downgrade_event_carries_client_id():
    state, _, c = setup()
    c.add([mk("rsn_downgrade", weight=0.7, security="WPA2-PSK"),
           mk("client_downgrade", wid="gw", weight=0.5, client="8c:79:f5:00:00:09", security="WPA2-PSK")])
    evs = c.decide(T0 + 200)
    dg = [e for e in evs if e["type"] == "downgrade_attempt"]
    assert len(dg) == 1 and dg[0]["client_id"].startswith("dev-")
    assert validate_event(dg[0]) == []
    assert {e["check"] for e in dg[0]["evidence"]} == {"rsn_downgrade", "client_downgrade"}


def test_attacker_fp_stable_for_same_radio_and_differs_otherwise():
    _, _, c1 = setup()
    _, _, c2 = setup()
    c1.add([mk("self_bssid", wid="gw", weight=0.95, fp="11112222", security="WPA2-PSK")])
    c2.add([mk("self_bssid", wid="gw", weight=0.95, fp="11112222", security="WPA2-PSK", t=T0 + 500)])
    a = c1.decide(T0 + 200)[0]["attacker_fp"]
    b = c2.decide(T0 + 500)[0]["attacker_fp"]
    assert a == b
    _, _, c3 = setup()
    c3.add([mk("self_bssid", wid="gw", weight=0.95, fp="99998888", security="WPA2-PSK")])
    assert c3.decide(T0 + 200)[0]["attacker_fp"] != a


def _feed_two(ws, t, seq, tsf, r1, r2):
    ws["node-1"].feed(beacon(t, GW, seq, tsf, r1, wid="node-1"))
    ws["node-2"].feed(beacon(t + 0.00001, GW, seq, tsf, r2, wid="node-2"))


def test_vector_check_catches_twin_matched_at_one_witness():
    state, ws, c = setup(("node-1", "node-2"))
    rnd = random.Random(3)
    t, seq = 0.0, 0
    while t < 100:
        _feed_two(ws, t, seq, 4e11 + t * 1e6, round(rnd.gauss(-60, 2)), round(rnd.gauss(-70, 2)))
        seq += 1
        t += 0.1024
    for w in ws.values():
        w.tick(T0 + 61)
        w.tick(T0 + 99)
    tw = 2000
    t = 100.0
    while t < 120:
        _feed_two(ws, t, seq, 4e11 + t * 1e6, round(rnd.gauss(-60, 2)), round(rnd.gauss(-70, 2)))
        # twin: same level at node-1, 12 dB stronger at node-2; its own counter and clock
        _feed_two(ws, t + 0.05, tw, 9e9 + t * 1e6, round(rnd.gauss(-60, 2)), round(rnd.gauss(-58, 2)))
        seq += 1
        tw += 1
        t += 0.1024
    vec = c.vector_evidence(T0 + 120)
    assert vec and vec[0].check == "rssi_geometry" and vec[0].witness_id == "node-2"
    assert "node-1" in vec[0].observed and "node-2" in vec[0].observed


def test_vector_check_quiet_for_clean_home():
    state, ws, c = setup(("node-1", "node-2"))
    rnd = random.Random(4)
    t, seq = 0.0, 0
    while t < 200:
        _feed_two(ws, t, seq, 4e11 + t * 1e6, round(rnd.gauss(-60, 2)), round(rnd.gauss(-70, 2.5)))
        seq += 1
        t += 0.1024
        if abs(t - 61) < 0.06:
            for w in ws.values():
                w.tick(T0 + 61)
    assert c.vector_evidence(T0 + 200) == []


def test_time_to_detect_counts_from_the_deciding_evidence_only():
    _, _, c = setup()
    # weak benign-looking evidence opens an incident early but does not decide
    c.add([mk("rssi_geometry", t=T0 + 100, first_t=T0 + 95, weight=0.5)])
    assert c.decide(T0 + 100) == []
    c.add([mk("self_bssid", wid="gw", t=T0 + 200, first_t=T0 + 199.2, weight=0.95)])
    ev = c.decide(T0 + 200)[0]
    assert ev["time_to_detect_ms"] == 800


def test_unknown_bssid_incidents_use_their_own_threshold():
    state = HomeState(HOME, P, learning_until=T0 + 60)
    strict = P.with_tuned(theta=0.6, theta_alarm=0.9)
    c = Consensus(state, {"gw": None}, strict)
    sub = "02:00:00:00:00:09"
    c.add([mk("rsn_downgrade", subject=sub, weight=0.7, value=-50.0, gated=True, cloned=False),
           mk("element_copy", subject=sub, weight=0.5, value=-50.0, gated=True, cloned=False)])
    assert [e["type"] for e in c.decide(T0 + 200)] == ["downgrade_attempt"]   # harm 0.85 < theta_alarm 0.9
    c.add([mk("seq_interleave", weight=0.5), mk("rssi_geometry", weight=0.5)])
    evs = c.decide(T0 + 200)                 # home BSSID: 0.75 >= theta 0.6
    assert [e["subject_bssid"] for e in evs] == [GW]
