"""Deauthentication, client capture and the same-name neighbour that clients try (A7, A8, B7, genuine deauths)."""
import hashlib
import json

import numpy as np

from twinspotter_edge.capture import PcapSource
from twinspotter_sim import build_run, simulate
from twinspotter_sim.simulate import LEARNING_S, prepare


def frames(path):
    return list(PcapSource(path))


def test_earlier_attack_scenarios_are_byte_identical(tmp_path):
    # A1-A6 must not change when deauthentication and capture are modelled, so earlier numbers stay comparable.
    # Fingerprints taken from the simulator before the change (same scapy templates, same seeds).
    want = {("A1", 9100): "aade8d3c6f25c2ba", ("A5", 9101): "626444ec3bc35339", ("A4", 9103): "63aeffba74c911e1"}
    for (sc, seed), digest in want.items():
        r = simulate(sc, seed, str(tmp_path / f"{sc}-{seed}"))
        h = hashlib.sha256()
        for w in ("gw", "node-1", "node-2"):
            h.update(open(r["pcaps"][w], "rb").read())
        assert h.hexdigest()[:16] == digest, sc


def test_genuine_deauth_uses_the_access_point_counter_and_retries_keep_it():
    seen_retry = False
    for seed in range(12):
        run = build_run("B0", seed)
        em, _, _ = prepare(run)
        for tx in run.txs:
            if tx.role not in ("gateway", "mesh_node") or not tx.mgmt:
                continue
            e = em[tx.tid]
            tpl = e["tpl"]
            mg = np.isin(tpl, [m[1] for m in tx.mgmt])
            original = None
            for i in np.nonzero(mg)[0]:
                assert i > 0
                retry = any(m[1] == tpl[i] and m[2] for m in tx.mgmt)
                if retry:
                    seen_retry = True
                    assert e["seq"][i] == original      # retransmission: the original's sequence number
                else:
                    d = (e["seq"][i] - e["seq"][i - 1]) % 4096
                    assert 1 <= d <= 8     # the access point's next number (plus its hidden frames)
                    original = e["seq"][i]
    assert seen_retry


def test_genuine_deauth_round_trips_through_the_capture_reader(tmp_path):
    r = simulate("B0", 1, str(tmp_path))
    truth = json.load(open(r["truth"]))
    home = json.load(open(r["home"]))
    aps = {ap["bssid"] for ap in home["aps"]}
    assert any(e["type"] == "genuine_deauth" for e in truth["benign_events"])
    got = [f for w in ("gw", "node-1", "node-2") for f in frames(r["pcaps"][w]) if f.kind in ("deauth", "disassoc")]
    assert got and all(f.addr2 in aps and f.addr3 == f.addr2 for f in got)


def test_active_twin_sends_spoofed_deauth_and_captures_when_stronger(tmp_path):
    captured = returned = 0
    for seed in range(40):
        a = build_run("A7", seed).truth["attack"]
        assert a["cloned"] is False and a["deauth_bursts"]
        captured += a["client_captured"]
        returned += not a["client_captured"]
        assert a["client_captured"] == a["twin_stronger_at_victim"]
    assert captured >= 5 and returned >= 5
    # one run, through the capture files: deauthentication in the home access point's name, victim joins the twin
    seed = next(s for s in range(40) if build_run("A7", s).truth["attack"]["client_captured"])
    r = simulate("A7", seed, str(tmp_path))
    a = json.load(open(r["truth"]))["attack"]
    fs = [f for w in ("gw", "node-1", "node-2") for f in frames(r["pcaps"][w])]
    de = [f for f in fs if f.kind == "deauth"]
    assert de and {f.addr2 for f in de} == {a["target_bssid"]}
    joins = [f for f in fs if f.kind == "assoc_req" and f.addr2 == a["victim_client"] and f.addr1 == a["bssid"]]
    assert joins and min(f.t for f in joins) > min(f.t for f in de)


def test_lure_twin_sends_no_deauth():
    for seed in range(10):
        run = build_run("A8", seed)
        assert not run.truth["attack"]["deauth_bursts"]
        twin = next(t for t in run.txs if t.tid == "twin")
        assert not twin.mgmt


def test_active_twin_positions_include_out_of_gateway_range():
    outside = sum(not build_run("A7", s).truth["attack"]["inside_home"] for s in range(30))
    assert 5 <= outside <= 25


def test_b7_clients_try_the_neighbour_and_come_back(tmp_path):
    for seed in range(10):
        t = build_run("B7", seed).truth
        nb = next(e for e in t["benign_events"] if e["type"] == "same_ssid_neighbour")
        tries = [e for e in t["benign_events"] if e["type"] == "client_tries_neighbour"]
        assert nb["t_on"] > LEARNING_S and tries
        assert all(e["t"] > nb["t_on"] and 1.0 <= e["returned_after_s"] <= 8.0 for e in tries)
    r = simulate("B7", 0, str(tmp_path))
    t = json.load(open(r["truth"]))
    nb = next(e for e in t["benign_events"] if e["type"] == "same_ssid_neighbour")["bssid"]
    fs = [f for w in ("gw", "node-1", "node-2") for f in frames(r["pcaps"][w])]
    assert any(f.kind == "assoc_req" and f.addr1 == nb for f in fs)


def test_clients_associate_during_learning():
    for sc in ("B0", "A7", "B7"):
        run = build_run(sc, 3)
        cl = [tx for tx in run.txs if tx.role == "client"]
        assert cl and all(min(e[0] for e in tx.explicit) < LEARNING_S for tx in cl)
