"""Two-tier handling of twins with their own BSSID: a notice on first sight, an alarm on evidence of harm."""
import copy

from edge_helpers import AP, GW, HOME, N1, T0, assoc, beacon, deauth, stream

from twinspotter_edge import features as F
from twinspotter_edge.consensus import Consensus
from twinspotter_edge.events import validate_event
from twinspotter_edge.params import Params
from twinspotter_edge.witness import HomeState, Witness

P = Params()
TWIN = "02:11:22:33:44:55"
CLIENT = "8c:79:f5:00:00:09"


def run(frames, wid="node-1", home=HOME, until=None, P=P):
    state = HomeState(home, P, learning_until=T0 + 60)
    w = Witness(wid, state, P)
    evs, next_tick = [], T0 + 1
    for f in sorted(frames, key=lambda f: f.t):
        while f.t >= next_tick:
            evs += w.tick(next_tick)
            next_tick += 1
        w.feed(f)
    end = until or (max(f.t for f in frames) + 1)
    while next_tick <= end:
        evs += w.tick(next_tick)
        next_tick += 1
    return evs, w, state


def checks(evs, subject=None):
    return {e.check for e in evs if subject is None or e.subject == subject}


# ---------------------------------------------------------------- features

def test_harmful_downgrade_rule():
    import edge_helpers as H
    open_ = None
    wpa2 = F.parse_rsn(H.rsn((2,), 0, 0))
    assert F.is_harmful_downgrade(open_, False, "WPA3-transition")
    assert not F.is_harmful_downgrade(wpa2, True, "WPA3-transition")   # a WPA2 advert alone is not enough
    assert F.is_harmful_downgrade(wpa2, True, "WPA3")
    assert F.is_harmful_downgrade(open_, False, "WPA2")
    assert not F.is_harmful_downgrade(wpa2, True, "WPA2")


# ---------------------------------------------------------------- tier one: notice

def test_new_same_ssid_bssid_evidence_replaces_impersonation():
    frames = stream(AP(GW, seed=1), end=200)
    frames += stream(AP(TWIN, rssi=-60, seed=3, off=1e8), start=100, end=130)
    evs, _, _ = run(frames)
    got = checks(evs, TWIN)
    assert "new_same_ssid_bssid" in got and "ssid_impersonation" not in got
    e = next(e for e in evs if e.check == "new_same_ssid_bssid")
    assert not e.gated and "first seen after learning" in e.observed


def test_known_neighbour_from_configuration_never_raises_anything():
    home = dict(HOME, known_neighbours=[TWIN.upper()])
    frames = stream(AP(GW, seed=1), end=200)
    frames += stream(AP(TWIN, rssi=-50, seed=3, off=1e8, akms=(2,), mfpc=0), start=100, end=130)
    evs, _, _ = run(frames, home=home)
    assert not [e for e in evs if e.subject == TWIN]


def test_weak_new_bssid_below_notice_gate_is_silent():
    frames = stream(AP(GW, seed=1), end=200)
    frames += stream(AP(TWIN, rssi=-88, sd=0.5, seed=3, off=1e8), start=100, end=130)
    evs, _, _ = run(frames)
    assert "new_same_ssid_bssid" not in checks(evs, TWIN)


def test_foreign_wpa2_advert_in_transition_home_is_not_harm_but_open_is():
    frames = stream(AP(GW, seed=1), end=200)
    frames += stream(AP(TWIN, rssi=-55, seed=3, off=1e8, akms=(2,), mfpc=0), start=100, end=130)
    evs, _, _ = run(frames)
    assert "rsn_downgrade" not in checks(evs, TWIN)
    frames = stream(AP(GW, seed=1), end=200)
    t = 100.0
    while t < 130:
        f = beacon(t, TWIN, int(t * 10), 1e8 + t * 1e6, -55)
        f.cap = 0x0001
        f.ie_blob = b"\x00\x0b" + b"Sharma_Home" + b"\x01\x04\x8c\x12\x98\x24"
        frames.append(f)
        t += 0.1024
    evs, _, _ = run(frames)
    rd = [e for e in evs if e.check == "rsn_downgrade" and e.subject == TWIN]
    assert rd and rd[0].security == "OPEN"


# ---------------------------------------------------------------- tier two: spoofed deauthentication

def test_access_point_witness_flags_deauth_in_its_own_name():
    frames = stream(AP(N1, seed=1), end=200, wid="gw")
    frames += [deauth(150 + 0.01 * k, GW, CLIENT, 7, wid="gw") for k in range(5)]
    evs, _, _ = run(frames, wid="gw")
    sd = [e for e in evs if e.check == "spoofed_deauth"]
    assert sd and sd[0].subject == GW and not sd[0].gated


def test_genuine_deauth_matches_the_access_point_counter():
    real = AP(GW, seed=1, seq0=100)
    frames = stream(real, end=150)
    last = frames[-1]
    # the real access point sends a deauthentication with its next sequence number, plus one retry
    frames.append(deauth(last.t - T0 + 0.03, GW, CLIENT, last.seq + 1))
    frames.append(deauth(last.t - T0 + 0.035, GW, CLIENT, last.seq + 1, retry=True))
    real.seq += 1
    frames += stream(real, start=last.t - T0 + 0.1024, end=200)
    evs, _, _ = run(frames)
    assert "spoofed_deauth" not in checks(evs)
    assert "seq_interleave" not in checks(evs)


def test_genuine_retry_after_an_intervening_beacon_is_not_spoofed():
    real = AP(GW, seed=1, seq0=100)
    frames = stream(real, end=150)
    last = frames[-1]
    frames.append(deauth(last.t - T0 + 0.03, GW, CLIENT, last.seq + 1))
    real.seq += 1
    nxt = real.frame(last.t - T0 + 0.1024)          # a beacon between the deauthentication and its retry
    frames.append(nxt)
    frames.append(deauth(nxt.t - T0 + 0.001, GW, CLIENT, last.seq + 1, retry=True))
    frames += stream(real, start=nxt.t - T0 + 0.1024, end=200)
    evs, _, _ = run(frames)
    assert "spoofed_deauth" not in checks(evs)


def test_deauth_with_a_second_counter_is_spoofed_and_names_the_new_twin():
    frames = stream(AP(GW, seed=1, seq0=100), end=200)
    frames += stream(AP(TWIN, rssi=-55, seed=3, off=1e8), start=100, end=200)
    frames += [deauth(150 + 0.02 * k, GW, CLIENT, 3000 + k) for k in range(8)]
    evs, _, _ = run(frames)
    sd = [e for e in evs if e.check == "spoofed_deauth"]
    assert sd and {e.subject for e in sd} == {TWIN}


# ---------------------------------------------------------------- tier two: client capture

def _client_frames(return_after=None, spoof=False):
    frames = stream(AP(GW, seed=1), end=220)
    frames += stream(AP(TWIN, rssi=-55, seed=3, off=1e8), start=100, end=220)
    frames.append(assoc(10, CLIENT, GW, akm=8, wid="node-1"))
    if spoof:
        frames += [deauth(149 + 0.02 * k, GW, CLIENT, 3000 + k) for k in range(5)]
    frames.append(assoc(151, CLIENT, TWIN, akm=8, wid="node-1", seq=40))
    if return_after is not None:
        frames.append(assoc(151 + return_after, CLIENT, GW, akm=8, wid="node-1", seq=41))
    return frames


def test_home_client_staying_on_the_twin_is_captured():
    evs, _, _ = run(_client_frames())
    cc = [e for e in evs if e.check == "client_capture"]
    assert cc and cc[0].subject == TWIN and cc[0].client == CLIENT
    assert cc[0].weight == P.w_capture


def test_capture_after_spoofed_deauth_is_stronger():
    evs, _, _ = run(_client_frames(spoof=True))
    cc = [e for e in evs if e.check == "client_capture"]
    assert cc and cc[0].weight == P.w_capture_deauth > P.w_capture
    assert "deauthentication" in cc[0].observed


def test_client_that_tries_and_comes_back_is_not_captured():
    evs, _, _ = run(_client_frames(return_after=4))
    assert "client_capture" not in checks(evs)


# ---------------------------------------------------------------- consensus: notice and alarm

def _cons(**kw):
    state = HomeState(HOME, P, learning_until=T0 + 60)
    return Consensus(state, {"gw": None, "node-1": None}, P.with_tuned(**kw))


def _ev(check, weight, t=T0 + 200, **kw):
    from twinspotter_edge.witness import Evidence
    return Evidence(check, kw.pop("wid", "node-1"), kw.pop("subject", TWIN), t, t - 1, weight, "obs", "exp",
                    cloned=False, **kw)


def test_notice_once_per_bssid_as_warning():
    c = _cons()
    c.add([_ev("new_same_ssid_bssid", P.w_new, value=-60.0)])
    evs = c.decide(T0 + 200)
    assert len(evs) == 1
    n = evs[0]
    assert n["type"] == "twin_detected" and n["severity"] == "warning" and n["bssid_cloned"] is False
    assert n["subject_bssid"] == TWIN and [e["check"] for e in n["evidence"]] == ["new_same_ssid_bssid"]
    assert validate_event(n) == []
    c.add([_ev("new_same_ssid_bssid", P.w_new, t=T0 + 700, value=-60.0)])
    assert c.decide(T0 + 700) == []          # one notice per BSSID per home, even after the incident ends


def test_alarm_on_harm_names_the_foreign_bssid():
    c = _cons(theta_alarm=0.75)
    c.add([_ev("new_same_ssid_bssid", P.w_new, value=-60.0),
           _ev("spoofed_deauth", P.w_deauth, wid="gw"),
           _ev("client_capture", P.w_capture_deauth, client=CLIENT)])
    evs = c.decide(T0 + 200)
    kinds = [(e["severity"], e["subject_bssid"]) for e in evs]
    assert ("warning", TWIN) in kinds and ("critical", TWIN) in kinds
    alarm = next(e for e in evs if e["severity"] == "critical")
    assert {"spoofed_deauth", "client_capture"} <= {e["check"] for e in alarm["evidence"]}
    assert alarm["bssid_cloned"] is False and validate_event(alarm) == []


def test_element_copy_alone_does_not_alarm_at_a_high_threshold():
    c = _cons(theta_alarm=0.75)
    c.add([_ev("new_same_ssid_bssid", P.w_new, value=-60.0), _ev("element_copy", 0.5, value=-60.0, gated=True)])
    evs = c.decide(T0 + 200)
    assert [e["severity"] for e in evs] == ["warning"]
