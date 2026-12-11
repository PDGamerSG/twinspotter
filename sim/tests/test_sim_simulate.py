import hashlib
import json

import numpy as np
import pytest
from scapy.all import Dot11, Dot11Beacon, Dot11Elt, RadioTap, rdpcap

from twinspotter_sim import ATTACKS, BENIGN, build_run, simulate
from twinspotter_sim.simulate import _freq, prepare


def sha(path):
    return hashlib.sha256(open(path, "rb").read()).hexdigest()


def test_same_seed_same_bytes_and_different_seed_differs(tmp_path):
    a = simulate("A3", 7, str(tmp_path / "a"))
    b = simulate("A3", 7, str(tmp_path / "b"))
    c = simulate("A3", 8, str(tmp_path / "c"))
    for w in ("gw", "node-1", "node-2"):
        assert sha(a["pcaps"][w]) == sha(b["pcaps"][w])
        assert sha(a["pcaps"][w]) != sha(c["pcaps"][w])
    assert open(a["truth"]).read() == open(b["truth"]).read()


@pytest.mark.parametrize("scenario", BENIGN + ATTACKS)
def test_every_scenario_writes_outputs(tmp_path, scenario):
    r = simulate(scenario, 3, str(tmp_path))
    assert set(r["pcaps"]) == {"gw", "node-1", "node-2"}
    home = json.load(open(r["home"]))
    truth = json.load(open(r["truth"]))
    assert {ap["witness_id"] for ap in home["aps"]} == {"gw", "node-1", "node-2"}
    assert home["security_mode"] in ("WPA2", "WPA3-transition", "WPA3")
    assert truth["scenario"] == scenario
    assert (truth["attack"] is not None) == scenario.startswith("A")
    assert truth["clients"]


def test_pcap_is_valid_radiotap_and_witness_never_hears_itself(tmp_path):
    r = simulate("B0", 2, str(tmp_path))
    home = json.load(open(r["home"]))
    own = {ap["witness_id"]: ap["bssid"] for ap in home["aps"]}
    pkts = rdpcap(r["pcaps"]["gw"], count=400)
    assert all(RadioTap in p for p in pkts)
    bss = [p for p in pkts if p.haslayer(Dot11Beacon)]
    assert bss and all(-100 <= p.dBm_AntSignal <= -10 for p in bss)
    assert all(p[Dot11].addr2 != own["gw"] for p in bss)
    assert any(p[Dot11].addr2 == own["node-1"] and p[Dot11Elt].info.decode() == home["ssid"] for p in bss)
    assert all(p.ChannelFrequency in (5180, 5220, 5745) for p in bss)


def test_careful_attacker_copies_tracks_fakes_and_matches():
    run = build_run("A4", 11)
    em, env, _ = prepare(run)
    gw = next(t for t in run.txs if t.tid == "gw")
    twin = next(t for t in run.txs if t.tid == "twin")
    # copied elements: same beacon template bytes, same BSSID
    assert twin.mac == gw.mac
    assert run.templates[twin.epochs[0].beacon_tpl].tail == run.templates[gw.epochs[0].beacon_tpl].tail
    tw, g = em["twin"], em["gw"]
    # tracked sequence numbers: within a few of the last real frame before it
    idx = np.searchsorted(g["t"], tw["t"]) - 1
    d = (tw["seq"] - g["seq"][idx]) % 4096
    assert np.median(d) <= 2 and np.mean(d <= 3) > 0.8
    # faked clock: the twin's timestamps follow the real gateway clock within microseconds
    err = tw["tsf"] - gw.clock.tsf(tw["t"])
    assert np.max(np.abs(err)) < 20
    # power matched at one mesh node (mean signal equal there)
    m = run.a4["matched"]
    node = next(t for t in run.txs if t.tid == m)
    ch = twin.epochs[0].chan
    real = env.mean_rssi("gw", gw.epochs[0].pos, m, node.epochs[0].pos, ch, _freq(ch), gw.epochs[0].power)
    fake = env.mean_rssi("twin", twin.epochs[0].pos, m, node.epochs[0].pos, ch, _freq(ch), twin.epochs[0].power)
    if -10.0 < twin.epochs[0].power < 23.0:  # not clipped by the radio's power range
        assert fake == pytest.approx(real, abs=0.01)


def test_benign_confounders_present():
    b1 = build_run("B1", 4).truth
    assert any(e["type"] == "same_ssid_neighbour" for e in b1["benign_events"])
    b2 = build_run("B2", 4).truth
    assert b2["benign_events"][0]["type"] == "gateway_reboot"
    b3 = build_run("B3", 4).truth
    assert b3["benign_events"][0]["type"] == "channel_switch"
    b4 = build_run("B4", 4).truth
    assert b4["benign_events"][0]["type"] == "node_moved"
    b5 = build_run("B5", 4).truth
    assert any(e["type"] == "client_roam" for e in b5["benign_events"])


def test_reboot_resets_counter_and_clock():
    run = build_run("B2", 5)
    em, _, _ = prepare(run)
    g = em["gw"]
    ev = run.truth["benign_events"][0]
    before = g["t"] < ev["t"]
    after = g["t"] > ev["t"] + ev["down_s"]
    assert not np.any((g["t"] > ev["t"]) & (g["t"] < ev["t"] + ev["down_s"] - 1))
    assert g["tsf"][after][0] < 1e6 < g["tsf"][before][-1]


def test_channel_switch_announced_then_moved(tmp_path):
    run = build_run("B3", 6)
    assert run.chan_schedule[-1][1] == 149
    em, _, _ = prepare(run)
    g = em["gw"]
    t_sw = run.truth["benign_events"][0]["t"]
    assert set(g["chan"][g["t"] < t_sw].tolist()) != set(g["chan"][g["t"] > t_sw + 1].tolist())


def test_attacker_positions_vary_and_some_are_out_of_gateway_range():
    inside, outside, power = 0, 0, []
    for seed in range(40):
        a = build_run("A2", seed).truth["attack"]
        inside += a["inside_home"]
        outside += not a["inside_home"]
        power.append(a["tx_power_dbm"])
    assert inside >= 5 and outside >= 5
    assert min(power) < 15 <= max(power)


def test_command_line_writes_files(tmp_path, capsys):
    from twinspotter_sim.__main__ import main
    assert main(["--scenario", "B0", "--seed", "1", "--out", str(tmp_path), "--duration", "60"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert set(out["pcaps"]) == {"gw", "node-1", "node-2"}
    assert (tmp_path / "home.json").exists() and (tmp_path / "truth.json").exists()


def test_b6_neighbour_switches_on_after_learning_with_its_own_router():
    from twinspotter_sim.simulate import LEARNING_S
    same_model = 0
    for seed in range(30):
        run = build_run("B6", seed)
        ev = [e for e in run.truth["benign_events"] if e["type"] == "same_ssid_neighbour"]
        assert len(ev) == 1
        e = ev[0]
        assert e["t_on"] > LEARNING_S
        assert e["bssid"] not in {ap["bssid"] for ap in run.home["aps"]}
        assert e["security"] in ("WPA2", "WPA3-transition", "WPA2-PMF")
        same_model += e["same_model"]
    assert 5 <= same_model <= 25  # the hard case (same router model as the home) is well represented
