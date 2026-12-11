from edge_helpers import AP, GW, HOME, N1, T0, assoc, beacon, stream

from twinspotter_edge.params import Params
from twinspotter_edge.witness import HomeState, Witness

P = Params()


def run(frames, wid="node-1", until=None, state=None):
    state = state or HomeState(HOME, P, learning_until=T0 + 60)
    w = Witness(wid, state, P)
    evs = []
    next_tick = T0 + 1
    for f in frames:
        while f.t >= next_tick:
            evs += w.tick(next_tick)
            next_tick += 1
        w.feed(f)
    end = until or (frames[-1].t + 1)
    while next_tick <= end:
        evs += w.tick(next_tick)
        next_tick += 1
    return evs, w


def checks(evs):
    return {e.check for e in evs}


def test_clean_home_gives_no_evidence():
    frames = stream(AP(GW, seed=1), AP(N1, rssi=-70, seed=2, off=7e11), end=200)
    evs, _ = run(frames, wid="node-2")
    assert evs == []


def test_self_check_fires_on_own_bssid():
    frames = stream(AP(N1, seed=1), end=200, wid="gw")
    frames += stream(AP(GW, seed=9, off=1e6, seq0=3000), start=100, end=110, wid="gw")
    frames.sort(key=lambda f: f.t)
    evs, _ = run(frames, wid="gw")
    assert "self_bssid" in checks(evs)
    e = next(e for e in evs if e.check == "self_bssid")
    assert e.subject == GW and e.weight >= 0.9
    assert abs(e.first_t - (T0 + 100)) < 0.2


def test_independent_twin_triggers_seq_skew_rssi():
    real = AP(GW, rssi=-70, seed=1)
    frames = stream(real, end=100)
    twin = AP(GW, rssi=-48, skew_ppm=-6, off=2e9, seq0=2000, seed=5)
    frames += stream(real, twin, start=100, end=140)
    frames.sort(key=lambda f: f.t)
    evs, _ = run(frames)
    got = checks(evs)
    assert {"seq_interleave", "skew_bimodal", "rssi_geometry"} <= got
    assert all(e.subject == GW for e in evs)
    assert min(e.first_t for e in evs) >= T0 + 100


def test_reboot_shift_is_benign():
    a = AP(GW, rssi=-65, seed=1)
    frames = stream(a, end=150)
    b = AP(GW, rssi=-65, seed=2, off=1000.0, seq0=0)  # clock and counter reset after 60 s down
    frames += stream(b, start=210, end=400)
    evs, w = run(frames)
    assert evs == []
    assert w.shifts  # the shift was noticed and re-based


def test_node_moved_signal_shift_is_benign():
    frames = stream(AP(N1, rssi=-60, seed=1), end=150, wid="gw")
    frames += stream(AP(N1, rssi=-78, seed=2, off=500.0, seq0=0), start=200, end=400, wid="gw")
    evs, _ = run(frames, wid="gw")
    assert evs == []


def test_cloned_elements_differ_gives_ie_mismatch():
    real = AP(GW, seed=1)
    twin = AP(GW, seed=2, rssi=-62, skew_ppm=10.0, off=4e11 + 30, seq0=None or 101, extra=b"\x7f\x03\x04\x00\x08")
    frames = stream(real, end=100) + stream(real, twin, start=100, end=130)
    frames.sort(key=lambda f: f.t)
    evs, _ = run(frames)
    assert "ie_mismatch" in checks(evs)


def test_unknown_bssid_with_home_ssid_strong():
    frames = stream(AP(GW, seed=1), end=200)
    frames += stream(AP("02:11:22:33:44:55", rssi=-50, seed=3, off=1e8, akms=(2,), mfpc=0), start=100, end=130)
    frames.sort(key=lambda f: f.t)
    evs, _ = run(frames)
    new = [e for e in evs if e.check == "new_same_ssid_bssid"]
    assert new and not new[0].gated and new[0].value > -55
    # a WPA2 advert in a WPA3-transition home is what a same-name neighbour sends: not evidence of harm
    assert not any(e.check == "rsn_downgrade" and e.subject == "02:11:22:33:44:55" for e in evs)


def test_same_ssid_neighbour_seen_while_learning_is_ignored():
    nb = AP("02:11:22:33:44:55", rssi=-80, seed=3, off=1e8)
    frames = stream(AP(GW, seed=1), nb, end=200)
    evs, _ = run(frames)
    assert evs == []


def test_rsn_downgrade_on_home_bssid():
    real = AP(GW, seed=1)
    twin = AP(GW, seed=2, rssi=-55, off=3e9, seq0=900, akms=(2,), mfpc=0)
    frames = stream(real, end=100) + stream(real, twin, start=100, end=120)
    frames.sort(key=lambda f: f.t)
    evs, _ = run(frames)
    rd = [e for e in evs if e.check == "rsn_downgrade"]
    assert rd and not rd[0].gated
    assert "WPA2-PSK only" in rd[0].observed


def test_client_downgrade():
    client = "8c:79:f5:00:00:09"
    frames = stream(AP(GW, seed=1), end=130, wid="gw" if False else "node-1")
    frames.append(assoc(10, client, GW, akm=8, wid="node-1"))
    frames.append(assoc(100, client, GW, akm=2, wid="node-1", seq=50))
    frames.sort(key=lambda f: f.t)
    evs, _ = run(frames)
    cd = [e for e in evs if e.check == "client_downgrade"]
    assert len(cd) == 1 and cd[0].client == client and cd[0].subject == GW


def test_readiness_collects_association_requests():
    state = HomeState(HOME, P, learning_until=T0 + 60)
    frames = [assoc(5, "8c:79:f5:00:00:09", GW, akm=8)]
    run(frames, wid="gw", state=state, until=T0 + 10)
    assert "8c:79:f5:00:00:09" in state.readiness.devices


# ---------------------------------------------------------------- own-BSSID twins: copy and neighbourhood baseline

OTHER_MODEL = b"\x2d\x04\x6e\x01\x17\xff" + b"\x7f\x03\x04\x00\x00"   # HT caps and ext caps of another vendor


def test_new_same_ssid_copy_of_home_elements_is_evidence():
    frames = stream(AP(GW, seed=1), end=200)
    # own BSSID, same elements as the home (WPA2-only RSN), appears after learning
    frames += stream(AP("02:11:22:33:44:55", rssi=-55, seed=3, off=1e8, akms=(2,), mfpc=0), start=100, end=130)
    frames.sort(key=lambda f: f.t)
    evs, _ = run(frames)
    cp = [e for e in evs if e.check == "element_copy"]
    assert cp and cp[0].gated and cp[0].weight >= 0.4
    assert "identical to the home access point" in cp[0].observed


def test_new_same_ssid_with_its_own_elements_is_not_a_copy():
    frames = stream(AP(GW, seed=1), end=200)
    t = 100.0
    while t < 130:
        f = beacon(t, "02:11:22:33:44:55", int(t * 10), 1e8 + t * 1e6, -55)
        f.ie_blob = b"\x00\x0b" + b"Sharma_Home" + b"\x01\x04\x8c\x12\x98\x24" + OTHER_MODEL
        frames.append(f)
        t += 0.1024
    frames.sort(key=lambda f: f.t)
    evs, _ = run(frames)
    assert not [e for e in evs if e.check == "element_copy"]


def test_stronger_than_every_learned_neighbour_is_evidence():
    nb1 = AP("06:aa:00:00:00:01", rssi=-78, seed=4, off=2e8, ssid="Other1")
    nb2 = AP("06:aa:00:00:00:02", rssi=-72, seed=5, off=3e8, ssid="Other2")
    frames = stream(AP(GW, seed=1), nb1, nb2, end=200)
    frames += stream(AP("02:11:22:33:44:55", rssi=-50, seed=3, off=1e8), start=100, end=130)
    frames.sort(key=lambda f: f.t)
    evs, w = run(frames)
    assert w.neighbour_ceiling is not None and -74 <= w.neighbour_ceiling <= -70
    pr = [e for e in evs if e.check == "stronger_than_neighbours"]
    assert pr and pr[0].gated and "-50 dBm" in pr[0].observed


def test_new_same_ssid_as_weak_as_neighbours_gets_no_proximity_evidence():
    nb = AP("06:aa:00:00:00:01", rssi=-60, seed=4, off=2e8, ssid="Other1")
    frames = stream(AP(GW, seed=1), nb, end=200)
    frames += stream(AP("02:11:22:33:44:55", rssi=-66, seed=3, off=1e8), start=100, end=130)
    frames.sort(key=lambda f: f.t)
    evs, _ = run(frames)
    assert not [e for e in evs if e.check == "stronger_than_neighbours"]
