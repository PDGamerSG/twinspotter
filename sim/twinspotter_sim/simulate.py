"""Home and attack simulator.

`build_run(scenario, seed)` draws every random choice of one run (floor plan,
positions, clocks, neighbours, clients, the benign change or the attacker).
`write_run(run, out_dir)` turns it into one radiotap pcap per witness, the home
configuration the engine reads, and a ground-truth JSON file.

All randomness comes from the seed. The simulator only writes files.
"""
from __future__ import annotations

import json
import math
import os
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import numpy as np

from . import devices as D
from .frames import (RT_FLAG_BADFCS, RadiotapPcapWriter, Template, assoc_template, beacon_template, deauth_template,
                     probe_resp_template, radiotap_header)
from .radio import FloorPlan, RadioEnv

BI_US = 102_400  # 100 TU
BENIGN = ("B0", "B1", "B2", "B3", "B4", "B5", "B6", "B7")
ATTACKS = ("A1", "A2", "A3", "A4", "A5", "A6", "A7", "A8")
# Scenarios whose access points also send genuine deauthentication / disassociation frames (band steering, idle
# clients). A1-A6 are left exactly as they were before this model existed, so their numbers stay comparable.
GENUINE_DEAUTH = BENIGN + ("A7", "A8")
BROADCAST = "ff:ff:ff:ff:ff:ff"
SCENARIOS = BENIGN + ATTACKS
DEFAULT_BASE_TIME = datetime(2026, 12, 11, 9, 0, 0, tzinfo=timezone.utc).timestamp()
LEARNING_S = 120.0
SURNAMES = ["Sharma", "Iyer", "Khan", "Das", "Reddy", "Patel", "Nair", "Gupta", "Singh", "Menon", "Rao", "Bose"]
ISP_DEFAULT_SSID = "FiberNet_5G"
# wall loss at 5 GHz per crossing (interior low, high; exterior low, high), dB
CONSTRUCTION = {
    "brick": (6.0, 10.0, 12.0, 20.0),   # brick partitions, brick or concrete outer walls (default)
    "light": (4.0, 8.0, 10.0, 16.0),    # lighter partitions (sensitivity check)
}


# ============================================================================ clocks

class Clock:
    """Piecewise TSF clock in microseconds: each segment has an offset and a skew (ppm)."""

    def __init__(self, offset_us: float, skew_ppm: float):
        self.t0 = [-1e18]
        self.off = [float(offset_us)]
        self.skew = [float(skew_ppm)]

    def reset(self, t: float, tsf_at_t: float = 0.0, skew_ppm: Optional[float] = None) -> None:
        s = self.skew[-1] if skew_ppm is None else skew_ppm
        self.t0.append(t)
        self.off.append(tsf_at_t - t * 1e6 * (1 + s * 1e-6))
        self.skew.append(s)

    def seg(self, t: float) -> int:
        return int(np.searchsorted(self.t0, t, side="right") - 1)

    def tsf(self, t: np.ndarray) -> np.ndarray:
        idx = np.searchsorted(self.t0, t, side="right") - 1
        off = np.asarray(self.off)[idx]
        sk = np.asarray(self.skew)[idx]
        return off + t * 1e6 * (1 + sk * 1e-6)


# ============================================================================ run description

@dataclass
class Epoch:
    t0: float
    t1: float
    pos: tuple
    chan: int
    power: float
    beacon_tpl: Optional[int]          # template index, None: no beacons
    probe_tpl: Optional[int] = None
    probe_rate: float = 0.0            # probe responses per second
    csa_tpls: tuple = ()               # templates for the last beacons before a channel switch
    seq_reset: bool = False            # sequence counter restarts at this epoch (reboot)


@dataclass
class Transmitter:
    tid: str
    role: str                          # gateway | mesh_node | neighbour | twin | client
    mac: str
    clock: Optional[Clock] = None
    epochs: list = field(default_factory=list)
    seq_lambda: float = 0.2            # hidden management frames per beacon interval
    seq_start: int = 0
    explicit: list = field(default_factory=list)   # client frames: (t, pos, chan, power, tpl)
    mgmt: list = field(default_factory=list)       # extra frames on the transmitter's own counter: (t, tpl, retry)


@dataclass
class Witness:
    wid: str
    tid: str                           # its own transmitter (never captured)
    epochs: list                       # (t0, t1, pos): active periods and positions
    clock: Clock
    host_skew_ppm: float
    host_offset_s: float


@dataclass
class Run:
    scenario: str
    seed: int
    duration: float
    base_time: float
    home: dict
    plan: FloorPlan
    exponent: float
    background_loss: float
    templates: list
    txs: list
    witnesses: list
    chan_schedule: list                # [(t, chan)] home channel over time
    truth: dict
    a4: Optional[dict] = None          # careful-attacker tracking parameters
    rng_seed: int = 0


# ============================================================================ helpers

def _rng(seed: int, scenario: str, salt: str = "") -> np.random.Generator:
    return np.random.default_rng([seed, zlib.crc32((scenario + salt).encode())])


def _mac(rng, oui: Optional[str]) -> str:
    tail = rng.integers(0, 256, 3)
    if oui is None:  # private (locally administered, unicast) address
        head = rng.integers(0, 256, 3)
        head[0] = (int(head[0]) | 0x02) & 0xFE
        return ":".join(f"{int(b):02x}" for b in list(head) + list(tail))
    return oui + ":" + ":".join(f"{int(b):02x}" for b in tail)


def _freq(chan: int) -> int:
    return D.CH_FREQ[chan]


class _TemplateBank:
    def __init__(self):
        self.items: list[Template] = []
        self.meta: list[str] = []

    def add(self, tpl: Template, label: str) -> int:
        self.items.append(tpl)
        self.meta.append(label)
        return len(self.items) - 1


def _privacy(mode: str) -> bool:
    return mode != "OPEN"


# ============================================================================ scenario construction

def build_run(scenario: str, seed: int, *, home_id: Optional[str] = None, building_id: Optional[str] = None,
              base_time: Optional[float] = None, duration: Optional[float] = None,
              attacker: Optional[dict] = None, home_model: Optional[str] = None,
              home_ssid: Optional[str] = None, security_mode: Optional[str] = None,
              construction: str = "brick") -> Run:
    """Draw one simulated run. `attacker` fixes attacker hardware across homes (for the fleet demo)."""
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario}")
    rng = _rng(seed, scenario)
    is_attack = scenario.startswith("A")
    dur = float(duration or (300.0 if is_attack else 600.0))
    base = float(DEFAULT_BASE_TIME if base_time is None else base_time)
    bank = _TemplateBank()

    # ---- floor plan and radio
    W, H = rng.uniform(9, 18), rng.uniform(8, 14)
    nx, ny = max(2, round(W / 4.5)), max(2, round(H / 4.5))
    lo, hi, elo, ehi = CONSTRUCTION[construction]
    plan = FloorPlan(W, H, W / nx, H / ny, wall_db=rng.uniform(lo, hi), ext_wall_db=rng.uniform(elo, ehi),
                     max_wall_db=50.0)
    exponent = rng.uniform(1.8, 2.4)
    background_loss = rng.uniform(0.01, 0.04) + (0.05 if scenario == "B1" else 0.0)

    # ---- home configuration
    model_key = home_model or str(rng.choice(list(D.ROUTER_MODELS)))
    model = D.ROUTER_MODELS[model_key]
    if security_mode:
        mode = security_mode
    elif scenario == "A6":
        mode = "WPA3-transition"
    elif scenario == "A5":
        mode = "WPA3-transition" if rng.random() < 0.8 else "WPA3"
    else:
        mode = str(rng.choice(["WPA3-transition", "WPA2", "WPA3"], p=[0.6, 0.25, 0.15]))
    if home_ssid:
        ssid = home_ssid
    elif scenario in ("B1", "B6", "B7"):
        ssid = ISP_DEFAULT_SSID
    else:
        ssid = f"{rng.choice(SURNAMES)}_Home" if rng.random() < 0.7 else f"{ISP_DEFAULT_SSID}_{rng.integers(0, 0xFFFF):04X}"
    chan = int(rng.choice([36, 44]))
    chan2 = 149
    home_id = home_id or f"home-{seed:04d}"

    gw_pos = (rng.uniform(0.5, 0.3 * W), rng.uniform(0.5, H - 0.5))
    node_pos = [(rng.uniform(0.6, 0.95) * W, rng.uniform(0.1, 0.45) * H),
                (rng.uniform(0.4, 0.95) * W, rng.uniform(0.55, 0.95) * H)]
    ap_ids = ["gw", "node-1", "node-2"]
    ap_pos = [gw_pos] + node_pos
    ap_bssid = [_mac(rng, model.oui) for _ in ap_ids]
    ap_power = [float(rng.uniform(17, 20)) for _ in ap_ids]

    chan_schedule = [(-1e18, chan)]
    t_switch = None
    if scenario == "B3":
        t_switch = float(rng.uniform(180, 420))
        chan_schedule.append((t_switch, chan2))

    truth = {"scenario": scenario, "seed": seed, "kind": "attack" if is_attack else "benign", "duration_s": dur,
             "base_time": base, "home_id": home_id, "security_mode": mode, "router_model": model_key,
             "construction": construction,
             "floor_plan": {"width_m": round(W, 2), "height_m": round(H, 2), "rooms": [nx, ny],
                            "wall_db": round(plan.wall_db, 1), "ext_wall_db": round(plan.ext_wall_db, 1),
                            "exponent": round(exponent, 2)},
             "aps": [{"witness_id": w, "bssid": b, "pos": [round(p[0], 2), round(p[1], 2)]}
                     for w, b, p in zip(ap_ids, ap_bssid, ap_pos)],
             "benign_events": [], "attack": None, "clients": []}

    txs: list[Transmitter] = []
    witnesses: list[Witness] = []

    def ap_templates(bssid, elts_by_chan, privacy=True, label=""):
        return {c: bank.add(beacon_template(bssid, e, privacy=privacy), f"{label}/beacon/{c}") for c, e in elts_by_chan.items()}

    # ---- home access points (gateway and two mesh nodes)
    ap_tx = {}
    for i, wid in enumerate(ap_ids):
        clock = Clock(rng.uniform(1e9, 5e12), rng.uniform(-20, 20))
        tx = Transmitter(wid, "gateway" if i == 0 else "mesh_node", ap_bssid[i], clock,
                         seq_lambda=float(rng.uniform(0.0, 0.6)), seq_start=int(rng.integers(0, 4096)))
        elts = {c: model.elements(ssid, c, mode) for c in (chan, chan2)}
        btpl = ap_templates(ap_bssid[i], elts, label=wid)
        ptpl = {c: bank.add(probe_resp_template(ap_bssid[i], _mac(rng, None), elts[c]), f"{wid}/probe/{c}") for c in (chan, chan2)}
        probe_rate = float(rng.uniform(0.05, 0.4))
        if scenario == "B3":
            csa = tuple(bank.add(beacon_template(ap_bssid[i], model.elements(ssid, chan, mode, csa=(chan2, k))), f"{wid}/csa{k}")
                        for k in (5, 4, 3, 2, 1))
            tx.epochs = [Epoch(0.0, t_switch, ap_pos[i], chan, ap_power[i], btpl[chan], ptpl[chan], probe_rate, csa),
                         Epoch(t_switch + 0.05, dur, ap_pos[i], chan2, ap_power[i], btpl[chan2], ptpl[chan2], probe_rate)]
        else:
            tx.epochs = [Epoch(0.0, dur, ap_pos[i], chan, ap_power[i], btpl[chan], ptpl[chan], probe_rate)]
        ap_tx[wid] = tx
        txs.append(tx)
        witnesses.append(Witness(wid, wid, [(0.0, dur, ap_pos[i])], clock,
                                 host_skew_ppm=float(rng.uniform(-0.5, 0.5)), host_offset_s=float(rng.uniform(-0.005, 0.005))))
    if scenario == "B3":
        truth["benign_events"].append({"type": "channel_switch", "t": round(t_switch, 3), "from": chan, "to": chan2})

    # ---- B2: gateway reboot
    if scenario == "B2":
        t_r = float(rng.uniform(180, 420))
        down = float(rng.uniform(40, 90))
        gw = ap_tx["gw"]
        firmware = bool(rng.random() < 0.3)
        e0 = gw.epochs[0]
        new_btpl = e0.beacon_tpl
        new_ptpl = e0.probe_tpl
        if firmware:
            fw_model = D.RouterModel(model.name + "-fw2", model.oui, model.sae_ext, model.layout + ("rm",) if "rm" not in model.layout else model.layout[:-1])
            elts = fw_model.elements(ssid, chan, mode)
            new_btpl = bank.add(beacon_template(gw.mac, elts), "gw/beacon/fw2")
            new_ptpl = bank.add(probe_resp_template(gw.mac, _mac(rng, None), elts), "gw/probe/fw2")
        gw.epochs = [Epoch(0.0, t_r, e0.pos, chan, e0.power, e0.beacon_tpl, e0.probe_tpl, e0.probe_rate),
                     Epoch(t_r + down, dur, e0.pos, chan, e0.power, new_btpl, new_ptpl, e0.probe_rate, seq_reset=True)]
        gw.clock.reset(t_r + down - 0.5, tsf_at_t=float(rng.uniform(0, 5e5)))
        witnesses[0].epochs = [(0.0, t_r, gw_pos), (t_r + down, dur, gw_pos)]
        truth["benign_events"].append({"type": "gateway_reboot", "t": round(t_r, 3), "down_s": round(down, 1),
                                       "firmware_changed": firmware})

    # ---- B4: mesh node moved to another room
    if scenario == "B4":
        idx = int(rng.integers(1, 3))
        wid = ap_ids[idx]
        t_m = float(rng.uniform(180, 420))
        down = float(rng.uniform(30, 60))
        old = ap_pos[idx]
        for _ in range(100):
            new = (rng.uniform(0.5, W - 0.5), rng.uniform(0.5, H - 0.5))
            if math.dist(new, old) >= 4.0 and math.dist(new, gw_pos) >= 3.0:
                break
        tx = ap_tx[wid]
        e0 = tx.epochs[0]
        tx.epochs = [Epoch(0.0, t_m, old, chan, e0.power, e0.beacon_tpl, e0.probe_tpl, e0.probe_rate),
                     Epoch(t_m + down, dur, new, chan, e0.power, e0.beacon_tpl, e0.probe_tpl, e0.probe_rate, seq_reset=True)]
        tx.clock.reset(t_m + down - 0.5, tsf_at_t=float(rng.uniform(0, 5e5)))
        witnesses[idx].epochs = [(0.0, t_m, old), (t_m + down, dur, new)]
        truth["benign_events"].append({"type": "node_moved", "t": round(t_m, 3), "node": wid, "down_s": round(down, 1),
                                       "from": [round(old[0], 2), round(old[1], 2)], "to": [round(new[0], 2), round(new[1], 2)]})

    # ---- neighbours
    n_nb = int(rng.integers(8, 15)) if scenario == "B1" else int(rng.integers(2, 6))
    nb_info = []
    for k in range(n_nb):
        pos = _outside_point(rng, W, H, 1.0, 14.0)
        nb_model = model if rng.random() < 0.4 else D.ROUTER_MODELS[str(rng.choice(list(D.ROUTER_MODELS)))]
        nb_mode = str(rng.choice(["WPA2", "WPA3-transition", "WPA2-PMF"], p=[0.6, 0.3, 0.1]))
        nb_ssid = f"{rng.choice(SURNAMES)}{rng.integers(1, 99)}" if rng.random() < 0.6 else f"{ISP_DEFAULT_SSID}_{rng.integers(0, 0xFFFF):04X}"
        nb_chan = chan if (scenario != "B3" or rng.random() < 0.5) else chan2
        nb_info.append(("nb", pos, nb_model, nb_mode, nb_ssid, nb_chan, 0.0))
    if scenario == "B1":
        pos = _outside_point(rng, W, H, 1.0, 10.0)
        same_model = bool(rng.random() < 0.5)
        nb_model = model if same_model else D.ROUTER_MODELS[str(rng.choice([m for m in D.ROUTER_MODELS if m != model_key]))]
        nb_mode = "WPA2" if rng.random() < 0.6 else "WPA3-transition"
        late = bool(rng.random() < 0.5)
        t_on = float(rng.uniform(LEARNING_S + 20, dur - 200)) if late else 0.0
        nb_info.append(("same_ssid", pos, nb_model, nb_mode, ssid, chan, t_on))
    if scenario == "B6":
        # a neighbour switches on a router with the same SSID after learning: own BSSID, own elements, own security;
        # half of them are the same router model as the home (the hard case: elements identical to the home's)
        pos = _outside_point(rng, W, H, 1.0, 10.0)
        same_model = bool(rng.random() < 0.5)
        nb_model = model if same_model else D.ROUTER_MODELS[str(rng.choice([m for m in D.ROUTER_MODELS if m != model_key]))]
        nb_mode = str(rng.choice(["WPA2", "WPA3-transition", "WPA2-PMF"], p=[0.5, 0.4, 0.1]))
        t_on = float(rng.uniform(LEARNING_S + 20, dur - 200))
        nb_info.append(("same_ssid", pos, nb_model, nb_mode, ssid, chan, t_on))
    if scenario == "B7":
        # a genuine neighbour switches on a same-name router after learning, close to the home and strong;
        # home clients sometimes try to join it and fail (wrong password), see below
        pos = _outside_point(rng, W, H, 0.5, 4.0)
        same_model = bool(rng.random() < 0.5)
        nb_model = model if same_model else D.ROUTER_MODELS[str(rng.choice([m for m in D.ROUTER_MODELS if m != model_key]))]
        nb_mode = str(rng.choice(["WPA2", "WPA3-transition", "WPA2-PMF"], p=[0.5, 0.4, 0.1]))
        t_on = float(rng.uniform(LEARNING_S + 20, dur - 200))
        nb_info.append(("same_ssid", pos, nb_model, nb_mode, ssid, chan, t_on))
    for k, (kind, pos, nb_model, nb_mode, nb_ssid, nb_chan, t_on) in enumerate(nb_info):
        tid = f"nb-{k}" if kind == "nb" else "nb-same-ssid"
        mac = _mac(rng, nb_model.oui if rng.random() < 0.5 else str(rng.choice(D.NEIGHBOUR_OUIS)))
        elts = nb_model.elements(nb_ssid, nb_chan, nb_mode)
        btpl = bank.add(beacon_template(mac, elts, privacy=_privacy(nb_mode)), f"{tid}/beacon")
        tx = Transmitter(tid, "neighbour", mac, Clock(rng.uniform(1e9, 5e12), rng.uniform(-20, 20)),
                         seq_lambda=float(rng.uniform(0, 0.8)), seq_start=int(rng.integers(0, 4096)))
        tx.epochs = [Epoch(t_on, dur, pos, nb_chan, float(rng.uniform(17, 20) if scenario == "B7" and kind == "same_ssid"
                                                       else rng.uniform(15, 20)), btpl)]
        txs.append(tx)
        if kind == "same_ssid":
            truth["benign_events"].append({"type": "same_ssid_neighbour", "bssid": mac, "t_on": round(t_on, 3),
                                           "same_model": nb_model.name == model.name, "security": nb_mode,
                                           "pos": [round(pos[0], 2), round(pos[1], 2)]})

    # ---- clients
    env_probe = RadioEnv(np.random.default_rng(0), plan, exponent, dur)  # deterministic mean-path-loss helper
    ap_rsn = _ap_rsn_offer(mode, model.sae_ext)
    eligible = [p for p in D.DEVICE_PROFILES if mode != "WPA3" or (p.caps["sae"] and p.caps["pmf_capable"])]
    n_cl = int(rng.integers(3, 8))
    clients = []
    for k in range(n_cl):
        prof = eligible[int(rng.integers(0, len(eligible)))]
        if scenario == "A6" and k == 0:
            prof = D.PROFILES_BY_KEY[str(rng.choice(["phone_w7", "phone_private_w6", "laptop_ax201", "tablet_w6"]))]
        mac = _mac(rng, prof.oui)
        pos = (rng.uniform(0.3, W - 0.3), rng.uniform(0.3, H - 0.3))
        akm, pw = D.client_choice(prof, *ap_rsn)
        clients.append({"tid": f"cl-{k}", "mac": mac, "profile": prof, "pos": pos, "akm": akm, "pairwise": pw})
        truth["clients"].append({"mac": mac, "profile": prof.key, "vendor": prof.vendor, "wifi_gen": prof.wifi_gen,
                                 "caps": prof.caps, "verdict": prof.verdict, "akm": akm})

    def nearest_ap(pos):
        return min(range(3), key=lambda i: env_probe.path_loss(pos, ap_pos[i], 5200) - ap_power[i])

    for c in clients:
        tx = Transmitter(c["tid"], "client", c["mac"], seq_start=int(rng.integers(0, 4096)))
        prof = c["profile"]
        elts = D.assoc_elements(prof, ssid, c["akm"], c["pairwise"])
        t0 = float(rng.uniform(2, 100))
        c["t0"] = t0
        ap = nearest_ap(c["pos"])
        tpl = bank.add(assoc_template(c["mac"], ap_bssid[ap], elts), f"{c['tid']}/assoc")
        tx.explicit.append((t0, c["pos"], chan, 15.0, tpl))
        if scenario == "B5" and c["tid"] in ("cl-0", "cl-1", "cl-2"):
            t = max(t0, LEARNING_S) + float(rng.uniform(10, 40))
            k = 0
            while t < dur - 5:
                target = ap_pos[(k % 2) * int(rng.integers(1, 3))]
                pos = (min(W - 0.3, max(0.3, target[0] + rng.normal(0, 1.5))), min(H - 0.3, max(0.3, target[1] + rng.normal(0, 1.5))))
                ap = nearest_ap(pos)
                rtpl = bank.add(assoc_template(c["mac"], ap_bssid[ap], elts, reassoc=True), f"{c['tid']}/reassoc{k}")
                tx.explicit.append((t, pos, chan, 15.0, rtpl))
                truth["benign_events"].append({"type": "client_roam", "t": round(t, 3), "client": c["mac"], "to": ap_ids[ap]})
                t += float(rng.uniform(20, 60))
                k += 1
        txs.append(tx)

    if scenario == "B7":
        _add_failed_neighbour_joins(rng, bank, txs, clients, ssid, chan, ap_bssid, nearest_ap, dur, truth)
    if scenario in GENUINE_DEAUTH:
        # own random stream, so the draws above (and every earlier scenario) are unchanged
        _add_genuine_deauths(_rng(seed, scenario, "mgmt"), bank, txs, clients, ssid, ap_ids, ap_bssid, ap_tx,
                             nearest_ap, chan_schedule, dur, truth)

    run = Run(scenario, seed, dur, base, {}, plan, exponent, background_loss, bank.items, txs, witnesses,
              chan_schedule, truth, rng_seed=int(rng.integers(0, 2**31)))

    # ---- attacks
    if scenario in ("A7", "A8"):
        _add_active_twin(run, rng, bank, scenario, attacker or {}, model, mode, ssid, chan, ap_pos, ap_bssid, ap_power,
                         ap_tx, clients)
    elif is_attack:
        _add_attacker(run, rng, bank, scenario, attacker or {}, model, mode, ssid, chan, ap_ids, ap_pos, ap_bssid,
                      ap_power, ap_tx, clients, env_probe)
    run.templates = bank.items
    run.home = {"home_id": home_id, "building_id": building_id, "ssid": ssid, "security_mode": mode,
                "aps": [{"witness_id": w, "bssid": b, "role": "gateway" if w == "gw" else "mesh_node"}
                        for w, b in zip(ap_ids, ap_bssid)],
                "learning_s": LEARNING_S}
    return run


def _ap_rsn_offer(mode: str, sae_ext: bool) -> tuple:
    if mode == "WPA2":
        return (2,), (4,)
    if mode == "WPA3-transition":
        return ((2, 8, 24), (4, 9)) if sae_ext else ((2, 8), (4,))
    return ((8, 24), (4, 9)) if sae_ext else ((8,), (4,))


def _outside_point(rng, W, H, dmin, dmax):
    side = int(rng.integers(0, 4))
    d = float(rng.uniform(dmin, dmax))
    if side == 0:
        return (-d, float(rng.uniform(-2, H + 2)))
    if side == 1:
        return (W + d, float(rng.uniform(-2, H + 2)))
    if side == 2:
        return (float(rng.uniform(-2, W + 2)), -d)
    return (float(rng.uniform(-2, W + 2)), H + d)


def _place_attacker(rng, plan: FloorPlan, v_pos) -> tuple[bool, tuple]:
    """Attacker position near the victim: inside the home (half the runs) or just outside the nearest wall."""
    W, H = plan.width, plan.height
    inside = bool(rng.random() < 0.5)
    if inside:
        for _ in range(100):
            ang, r = rng.uniform(0, 2 * math.pi), rng.uniform(1.0, 4.0)
            a_pos = (v_pos[0] + r * math.cos(ang), v_pos[1] + r * math.sin(ang))
            if plan.inside(a_pos):
                break
        else:
            a_pos = v_pos
    else:
        # nearest boundary to the victim, then outward into a corridor or neighbouring flat
        dists = [v_pos[0], W - v_pos[0], v_pos[1], H - v_pos[1]]
        side = int(np.argmin(dists))
        out = float(rng.uniform(0.5, 6.0))
        lat = float(rng.normal(0, 2.0))
        a_pos = [(-out, v_pos[1] + lat), (W + out, v_pos[1] + lat), (v_pos[0] + lat, -out), (v_pos[0] + lat, H + out)][side]
    return inside, (float(a_pos[0]), float(a_pos[1]))


def _chan_at(chan_schedule: list, t: float) -> int:
    return [c for t0, c in chan_schedule if t0 <= t][-1]


def _ap_up(tx: Transmitter, t: float) -> bool:
    return any(ep.t0 <= t < ep.t1 for ep in tx.epochs)


def _add_genuine_deauths(rng, bank, txs, clients, ssid, ap_ids, ap_bssid, ap_tx, nearest_ap, chan_schedule, dur, truth):
    """The home's own access points send deauthentication or disassociation frames now and then (band steering,
    idle clients). They use the access point's own sequence counter; some are retransmitted with the retry bit.
    Most clients come back with a reassociation request within seconds."""
    by_tid = {tx.tid: tx for tx in txs}
    cands = [c for c in clients if not (truth["scenario"] == "B5" and c["tid"] in ("cl-0", "cl-1", "cl-2"))]
    if not cands:
        return
    n = int(rng.poisson(0.5)) + int(rng.poisson(2.0))
    for _ in range(n):
        c = cands[int(rng.integers(0, len(cands)))]
        lo = c.get("t0", 0.0) + 5.0
        if lo >= dur - 10.0:
            continue
        t = float(rng.uniform(lo, dur - 10.0))
        ap = nearest_ap(c["pos"])
        aptx = ap_tx[ap_ids[ap]]
        if not _ap_up(aptx, t):
            continue
        disassoc = bool(rng.random() < 0.5)
        reason = int(rng.choice([5, 12])) if disassoc else int(rng.choice([3, 4]))
        aptx.mgmt.append((t, bank.add(deauth_template(ap_bssid[ap], c["mac"], reason, disassoc), "ap/deauth"), False))
        if rng.random() < 0.3:
            aptx.mgmt.append((t + float(rng.uniform(0.0005, 0.003)),
                              bank.add(deauth_template(ap_bssid[ap], c["mac"], reason, disassoc, retry=True), "ap/deauth-retry"),
                              True))
        back = bool(rng.random() < 0.85)
        if back:
            tb = t + float(rng.uniform(0.5, 5.0))
            elts = D.assoc_elements(c["profile"], ssid, c["akm"], c["pairwise"])
            tpl = bank.add(assoc_template(c["mac"], ap_bssid[ap], elts, reassoc=True), f"{c['tid']}/back")
            by_tid[c["tid"]].explicit.append((tb, c["pos"], _chan_at(chan_schedule, tb), 15.0, tpl))
        truth["benign_events"].append({"type": "genuine_deauth", "t": round(t, 3), "ap": ap_ids[ap], "client": c["mac"],
                                       "frame": "disassoc" if disassoc else "deauth", "reason": reason,
                                       "client_returned": back})


def _add_failed_neighbour_joins(rng, bank, txs, clients, ssid, chan, ap_bssid, nearest_ap, dur, truth):
    """B7: home clients now and then try the strong same-name neighbour, fail (wrong password) and come back."""
    nb = next(tx for tx in txs if tx.tid == "nb-same-ssid")
    t_on = nb.epochs[0].t0
    by_tid = {tx.tid: tx for tx in txs}
    for _ in range(int(rng.integers(1, 4))):
        c = clients[int(rng.integers(0, len(clients)))]
        t = float(rng.uniform(t_on + 10.0, dur - 30.0))
        elts = D.assoc_elements(c["profile"], ssid, c["akm"], c["pairwise"])
        tx = by_tid[c["tid"]]
        tx.explicit.append((t, c["pos"], chan, 15.0, bank.add(assoc_template(c["mac"], nb.mac, elts), f"{c['tid']}/try-nb")))
        if rng.random() < 0.5:   # a second attempt before giving up
            t += float(rng.uniform(0.5, 2.0))
            tx.explicit.append((t, c["pos"], chan, 15.0, bank.add(assoc_template(c["mac"], nb.mac, elts), f"{c['tid']}/try-nb2")))
        tb = t + float(rng.uniform(1.0, 8.0))
        ap = nearest_ap(c["pos"])
        tx.explicit.append((tb, c["pos"], chan, 15.0,
                            bank.add(assoc_template(c["mac"], ap_bssid[ap], elts, reassoc=True), f"{c['tid']}/back")))
        truth["benign_events"].append({"type": "client_tries_neighbour", "t": round(t, 3), "client": c["mac"],
                                       "neighbour": nb.mac, "returned_after_s": round(tb - t, 2)})


def _add_active_twin(run, rng, bank, scenario, hw_over, model, mode, ssid, chan, ap_pos, ap_bssid, ap_power, ap_tx,
                     clients):
    """A7: a twin with its own BSSID and the home SSID that sends spoofed deauthentication frames in the home
    access point's name to a home client; the client then joins the twin when the twin is the stronger signal at
    the client, otherwise it comes back to the home (sometimes after trying the twin). A8: the same twin without
    deauthentication: the client moves to it by itself when it is stronger (a lure)."""
    dur = run.duration
    hw = default_attacker_hw(rng)
    hw.update(hw_over)
    t_a = float(rng.uniform(150, 210))
    victim = clients[int(rng.integers(0, len(clients)))]
    v_pos = victim["pos"]
    inside, a_pos = _place_attacker(rng, run.plan, v_pos)
    env = RadioEnv(np.random.default_rng(run.rng_seed + 7), run.plan, run.exponent, dur)
    home_rx = [ap_power[i] - env.path_loss(ap_pos[i], v_pos, 5200) for i in range(3)]
    v_ap = int(np.argmax(home_rx))
    pl_av = env.path_loss(a_pos, v_pos, 5200)
    margin = float(rng.uniform(3, 12))
    power = float(np.clip(home_rx[v_ap] + margin + pl_av, 0.0, 20.0))
    stronger = power - pl_av > home_rx[v_ap]
    bssid = hw["mac"]
    a_mode = hw.get("twin_mode") or (mode if rng.random() < 0.8 else "OPEN")
    copied = bool(hw["twin_copy"]) if "twin_copy" in hw else bool(rng.random() < 0.5)
    elts = (model if copied else D.ATTACKER_MODEL).elements(ssid, chan, a_mode)
    tx = Transmitter("twin", "twin", bssid, Clock(rng.uniform(1e9, 5e12), hw["skew_ppm"]), seq_lambda=hw["seq_lambda"],
                     seq_start=int(rng.integers(0, 4096)))
    tx.epochs = [Epoch(t_a, dur, a_pos, chan, power, bank.add(beacon_template(bssid, elts, privacy=_privacy(a_mode)),
                                                              "twin/beacon"))]
    run.txs.append(tx)
    vtx = next(t for t in run.txs if t.tid == victim["tid"])
    v_elts = D.assoc_elements(victim["profile"], ssid, victim["akm"], victim["pairwise"])
    home_bssid = ap_bssid[v_ap]

    def join_twin(t):
        vtx.explicit.append((t, v_pos, chan, 15.0, bank.add(assoc_template(victim["mac"], bssid, v_elts), "victim/twin")))

    def back_home(t):
        vtx.explicit.append((t, v_pos, chan, 15.0,
                             bank.add(assoc_template(victim["mac"], home_bssid, v_elts, reassoc=True), "victim/home")))

    bursts, captured, tried = [], False, 0
    t = t_a + float(rng.uniform(5, 20))
    if scenario == "A7":
        for b in range(3):
            if t > dur - 25:
                break
            n = int(rng.integers(3, 9))
            dst = BROADCAST if rng.random() < 0.3 else victim["mac"]
            # spoofed: the home access point's address as sender, but the attacker radio's own sequence counter
            dtpl = bank.add(deauth_template(home_bssid, dst, 7), f"twin/deauth{b}")
            tk = t
            for _ in range(n):
                tx.mgmt.append((tk, dtpl, False))
                tk += float(rng.uniform(0.002, 0.01))
            bursts.append({"t": round(t, 3), "frames": n, "to": "broadcast" if dst == BROADCAST else "victim"})
            tc = tk + float(rng.uniform(0.5, 3.0))
            if stronger:
                join_twin(tc)
                captured = True
                break
            if rng.random() < 0.3:
                join_twin(tc)
                tried += 1
                tc += float(rng.uniform(1.0, 5.0))
            back_home(tc)
            t = tc + float(rng.uniform(20, 40))
    else:
        tc = t + float(rng.uniform(5, 40))
        if stronger:
            join_twin(tc)
            captured = True
        elif rng.random() < 0.5:
            join_twin(tc)
            tried += 1
            back_home(tc + float(rng.uniform(1.0, 5.0)))
    run.truth["attack"] = {
        "start_s": round(t_a, 3), "scenario": scenario, "pos": [round(a_pos[0], 2), round(a_pos[1], 2)],
        "inside_home": inside, "victim_pos": [round(v_pos[0], 2), round(v_pos[1], 2)],
        "tx_power_dbm": round(power, 1), "bssid": bssid, "cloned": False, "target_bssid": home_bssid,
        "advertised_mode": a_mode, "skew_ppm": round(hw["skew_ppm"], 2), "matched_witness": None,
        "victim_client": victim["mac"], "elements_copied": copied, "twin_stronger_at_victim": bool(stronger),
        "client_captured": captured, "client_tried_and_returned": tried, "deauth_bursts": bursts,
    }


def default_attacker_hw(rng) -> dict:
    return {"skew_ppm": float(rng.uniform(-25, 25)), "mac": _mac(rng, D.ATTACKER_MODEL.oui),
            "seq_lambda": float(rng.uniform(0.0, 0.3)), "naive_full_power": bool(rng.random() < 0.3)}


def _add_attacker(run, rng, bank, scenario, hw_over, model, mode, ssid, chan, ap_ids, ap_pos, ap_bssid, ap_power,
                  ap_tx, clients, env_probe):
    W, H = run.plan.width, run.plan.height
    dur = run.duration
    hw = default_attacker_hw(rng)
    hw.update(hw_over)
    t_a = float(rng.uniform(150, 210))
    gw_pos = ap_pos[0]
    # victim: a client for A6, otherwise a point in the home away from the gateway
    if scenario == "A6":
        victim = clients[0]
        v_pos = victim["pos"]
    else:
        victim = None
        for _ in range(100):
            v_pos = (rng.uniform(0.3, W - 0.3), rng.uniform(0.3, H - 0.3))
            if math.dist(v_pos, gw_pos) >= 3.0:
                break
    inside, a_pos = _place_attacker(rng, run.plan, v_pos)

    # what the victim hears from the home now (mean, oracle)
    env = RadioEnv(np.random.default_rng(run.rng_seed + 7), run.plan, run.exponent, dur)
    best_home = max(ap_power[i] - env.path_loss(ap_pos[i], v_pos, 5200) for i in range(3))
    pl_av = env.path_loss(a_pos, v_pos, 5200)
    margin = float(rng.uniform(3, 12))
    power = float(np.clip(best_home + margin + pl_av, 0.0, 20.0))
    if hw["naive_full_power"] and scenario in ("A1", "A2"):
        power = 20.0
    matched = None
    if scenario == "A4":
        # matched at the mesh node nearest to the attacker; power set later from the oracle mean (see write_run)
        matched = min(("node-1", "node-2"), key=lambda w: math.dist(a_pos, ap_pos[ap_ids.index(w)]))

    cloned = scenario in ("A2", "A3", "A4", "A6") or (scenario == "A5" and rng.random() < 0.5)
    bssid = ap_bssid[0] if cloned else hw["mac"]
    a_clock = Clock(rng.uniform(1e9, 5e12), hw["skew_ppm"])
    if scenario == "A1":
        a_mode = mode if rng.random() < 0.5 else "OPEN"
        a_mode = hw.get("a1_mode") or a_mode
        elts = D.ATTACKER_MODEL.elements(ssid, chan, a_mode)
    elif scenario == "A2":
        a_mode = mode
        elts = D.ATTACKER_MODEL.elements(ssid, chan, a_mode)
    elif scenario in ("A3", "A4"):
        a_mode = mode
        elts = model.elements(ssid, chan, mode)
    else:  # A5 / A6: copy the home's elements but advertise WPA2-PSK only
        a_mode = "WPA2"
        elts = model.elements(ssid, chan, "WPA2")
    tx = Transmitter("twin", "twin", bssid, a_clock, seq_lambda=hw["seq_lambda"], seq_start=int(rng.integers(0, 4096)))
    if scenario == "A6":
        ptpl = bank.add(probe_resp_template(bssid, victim["mac"], elts, privacy=True), "twin/probe")
        tx.epochs = [Epoch(t_a, dur, a_pos, chan, power, None, ptpl, probe_rate=float(rng.uniform(0.2, 0.5)))]
        # the victim, who used SAE before, now associates with the twin using WPA2-PSK
        prof = victim["profile"]
        v_elts = D.assoc_elements(prof, ssid, 2, 4)
        vtx = next(t for t in run.txs if t.tid == victim["tid"])
        t = t_a + float(rng.uniform(1, 5))
        k = 0
        while t < dur - 2:
            tpl = bank.add(assoc_template(victim["mac"], bssid, v_elts, reassoc=k > 0), f"victim/downgrade{k}")
            vtx.explicit.append((t, v_pos, chan, 15.0, tpl))
            t += float(rng.uniform(20, 60))
            k += 1
    else:
        btpl = bank.add(beacon_template(bssid, elts, privacy=_privacy(a_mode)), "twin/beacon")
        tx.epochs = [Epoch(t_a, dur, a_pos, chan, power, btpl)]
    run.txs.append(tx)
    if scenario == "A4":
        run.a4 = {"phase_s": float(rng.uniform(0.0005, 0.003)), "tsf_bias_us": float(rng.uniform(-3, 3)),
                  "tsf_sigma_us": float(rng.uniform(0.5, 3.0)), "matched": matched}
    run.truth["attack"] = {
        "start_s": round(t_a, 3), "scenario": scenario, "pos": [round(a_pos[0], 2), round(a_pos[1], 2)],
        "inside_home": inside, "victim_pos": [round(v_pos[0], 2), round(v_pos[1], 2)],
        "tx_power_dbm": round(power, 1), "bssid": bssid, "cloned": cloned, "target_bssid": ap_bssid[0],
        "advertised_mode": a_mode, "skew_ppm": round(hw["skew_ppm"], 2), "matched_witness": matched,
        "victim_client": victim["mac"] if victim else None,
    }


# ============================================================================ emission generation

def _ap_emissions(tx: Transmitter, rng: np.random.Generator) -> dict:
    """Beacons and probe responses of an access-point-like transmitter, with sequence numbers."""
    ts, tsf, tpl, pos_i, chan, pw, boot = [], [], [], [], [], [], []
    for ei, ep in enumerate(tx.epochs):
        seg = tx.clock.seg(ep.t0 + 1e-6)
        off, sk = tx.clock.off[seg], tx.clock.skew[seg]
        rate = 1e6 * (1 + sk * 1e-6)
        if ep.beacon_tpl is not None:
            k0 = math.ceil((off + ep.t0 * rate) / BI_US)
            k1 = math.floor((off + ep.t1 * rate) / BI_US)
            if k1 >= k0:
                k = np.arange(k0, k1 + 1, dtype=np.float64)
                t = (k * BI_US - off) / rate + rng.uniform(0.00005, 0.0015, len(k))
                tp = np.full(len(k), ep.beacon_tpl)
                if ep.csa_tpls:
                    n = min(len(ep.csa_tpls), len(k))
                    tp[-n:] = ep.csa_tpls[-n:]
                ts.append(t)
                tpl.append(tp)
        if ep.probe_tpl is not None and ep.probe_rate > 0:
            n = rng.poisson(ep.probe_rate * (ep.t1 - ep.t0))
            t = np.sort(rng.uniform(ep.t0, ep.t1, n))
            ts.append(t)
            tpl.append(np.full(n, ep.probe_tpl))
        nb = sum(len(a) for a in ts) - sum(len(a) for a in pos_i)
        pos_i.append(np.full(nb, ei))
        chan.append(np.full(nb, ep.chan))
        pw.append(np.full(nb, ep.power))
    retry = None
    if tx.mgmt:
        # deauthentication / disassociation frames on the same counter (only scenarios that have them)
        rows = [(tm, tp, rt, ei) for tm, tp, rt in sorted(tx.mgmt, key=lambda m: m[0])
                for ei, ep in enumerate(tx.epochs) if ep.t0 <= tm < ep.t1]
        n_before = sum(len(a) for a in ts)
        ts.append(np.array([r[0] for r in rows], dtype=np.float64))
        tpl.append(np.array([r[1] for r in rows], dtype=np.int64))
        pos_i.append(np.array([r[3] for r in rows], dtype=np.int64))
        chan.append(np.array([tx.epochs[r[3]].chan for r in rows], dtype=np.int64))
        pw.append(np.array([tx.epochs[r[3]].power for r in rows], dtype=np.float64))
        retry = np.concatenate([np.zeros(n_before, dtype=np.int8), np.array([2 if r[2] else 1 for r in rows], dtype=np.int8)])
    if not ts:
        return {"t": np.zeros(0)}
    t = np.concatenate(ts)
    tpl_a = np.concatenate(tpl)
    ep_i = np.concatenate(pos_i)
    order = np.argsort(t, kind="stable")
    t, tpl_a, ep_i = t[order], tpl_a[order], ep_i[order]
    chan_a = np.concatenate(chan)[order]
    pw_a = np.concatenate(pw)[order]
    if retry is not None:
        retry = retry[order]          # 0 beacon / probe response, 1 management frame, 2 its retransmission
    tsf_a = np.floor(tx.clock.tsf(t))
    # sequence numbers: one counter per boot, hidden management frames add gaps
    seq = np.empty(len(t), dtype=np.int64)
    start = tx.seq_start
    resets = [i for i, ep in enumerate(tx.epochs) if ep.seq_reset]
    boot_id = np.zeros(len(t), dtype=np.int64)
    for r in resets:
        boot_id[ep_i >= r] += 1
    for b in np.unique(boot_id):
        m = boot_id == b
        n = int(m.sum())
        inc = 1 + rng.poisson(tx.seq_lambda, n)
        if retry is not None:
            inc[retry[m] == 2] = 0
        s0 = start if b == 0 else int(rng.integers(0, 20))
        seq[m] = (s0 + np.cumsum(inc) - inc[0]) % 4096
    if retry is not None:
        last = None
        for i in np.nonzero(retry)[0].tolist():   # a retransmission repeats its original's sequence number
            if retry[i] == 1:
                last = seq[i]
            elif last is not None:
                seq[i] = last
    return {"t": t, "tsf": tsf_a, "tpl": tpl_a, "ep": ep_i, "chan": chan_a, "power": pw_a, "seq": seq}


def _client_emissions(tx: Transmitter, rng) -> dict:
    if not tx.explicit:
        return {"t": np.zeros(0)}
    ex = sorted(tx.explicit, key=lambda e: e[0])
    t = np.array([e[0] for e in ex])
    inc = 1 + rng.poisson(30, len(t))  # data frames in between use the same counter on many clients
    seq = (tx.seq_start + np.cumsum(inc)) % 4096
    return {"t": t, "tsf": np.zeros(len(t)), "tpl": np.array([e[4] for e in ex]), "ep": np.arange(len(t)),
            "chan": np.array([e[2] for e in ex]), "power": np.array([e[3] for e in ex]), "seq": seq,
            "positions": [e[1] for e in ex]}


def _careful_twin_emissions(run: Run, twin: Transmitter, gw: Transmitter, gw_em: dict, env: RadioEnv, rng) -> dict:
    """A4: transmit just after each real beacon, track the real sequence counter and fake the real clock."""
    p = run.a4
    ep = twin.epochs[0]
    gw_ep = gw.epochs[0]
    beacon = np.isin(gw_em["tpl"], [gw_ep.beacon_tpl])
    sel = beacon & (gw_em["t"] >= ep.t0) & (gw_em["t"] < ep.t1 - 0.01)
    t = gw_em["t"][sel] + p["phase_s"] + rng.uniform(0, 0.0003, int(sel.sum()))
    # what the attacker hears of the real access point
    mean = env.mean_rssi("gw", gw_ep.pos, "attacker", ep.pos, ep.chan, _freq(ep.chan), gw_ep.power)
    r = mean + env.varying("gw", "attacker", gw_em["t"])
    heard = env.receive(r)
    ht, hs = gw_em["t"][heard], gw_em["seq"][heard]
    idx = np.searchsorted(ht, t, side="left") - 1
    seq = np.empty(len(t), dtype=np.int64)
    lam = gw.seq_lambda
    for i, j in enumerate(idx):
        if j < 0:
            seq[i] = int(rng.integers(0, 4096))
            continue
        dt = t[i] - ht[j]
        extra = 0 if dt < 0.5 else int(round(dt / (BI_US / 1e6) * (1 + lam)))
        seq[i] = (hs[j] + 1 + extra) % 4096
    tsf = np.floor(gw.clock.tsf(t) + p["tsf_bias_us"] + rng.normal(0, p["tsf_sigma_us"], len(t)))
    n = len(t)
    return {"t": t, "tsf": tsf, "tpl": np.full(n, ep.beacon_tpl), "ep": np.zeros(n, dtype=np.int64),
            "chan": np.full(n, ep.chan), "power": np.full(n, ep.power), "seq": seq}


# ============================================================================ writing

def prepare(run: Run) -> tuple[dict, RadioEnv, np.random.Generator]:
    """All transmissions of the run: {transmitter id: arrays}, plus the radio environment."""
    rng = np.random.default_rng(run.rng_seed)
    env = RadioEnv(np.random.default_rng(run.rng_seed + 1), run.plan, run.exponent, run.duration,
                   background_loss=run.background_loss)
    em = {}
    by_id = {tx.tid: tx for tx in run.txs}
    for tx in run.txs:
        if tx.role == "client":
            em[tx.tid] = _client_emissions(tx, rng)
        elif tx.role == "twin" and run.a4 is not None:
            continue
        else:
            em[tx.tid] = _ap_emissions(tx, rng)
    if run.a4 is not None:
        twin = by_id["twin"]
        gw = by_id["gw"]
        mw = run.a4["matched"]
        node = by_id[mw]
        nep = node.epochs[0]
        ep = twin.epochs[0]
        # oracle power matching: the twin's mean level at the matched node equals the real gateway's
        target = env.mean_rssi("gw", gw.epochs[0].pos, mw, nep.pos, ep.chan, _freq(ep.chan), gw.epochs[0].power)
        loss = env.mean_rssi("twin", ep.pos, mw, nep.pos, ep.chan, _freq(ep.chan), 0.0)
        ep.power = float(np.clip(target - loss, -10.0, 23.0))
        run.truth["attack"]["tx_power_dbm"] = round(ep.power, 1)
        run.truth["attack"]["matched_target_dbm"] = round(target, 1)
        em["twin"] = _careful_twin_emissions(run, twin, gw, em["gw"], env, rng)
    return em, env, rng


def write_run(run: Run, out_dir: str, witnesses: Optional[list] = None) -> dict:
    """Write pcaps (one per witness), home.json and truth.json. Returns the paths."""
    os.makedirs(out_dir, exist_ok=True)
    em, env, rng = prepare(run)
    chan_t = np.array([c[0] for c in run.chan_schedule])
    chan_v = np.array([c[1] for c in run.chan_schedule])
    paths = {}
    heard_stats = {}
    for w in run.witnesses:
        if witnesses is not None and w.wid not in witnesses:
            continue
        rows = []
        for tx in run.txs:
            if tx.tid == w.tid:
                continue  # a witness never captures its own transmissions
            e = em.get(tx.tid)
            if e is None or len(e["t"]) == 0:
                continue
            t = e["t"]
            wchan = chan_v[np.searchsorted(chan_t, t, side="right") - 1]
            active = np.zeros(len(t), dtype=bool)
            wpos_i = np.full(len(t), -1)
            for k, (a, b, _) in enumerate(w.epochs):
                m = (t >= a) & (t < b)
                active |= m
                wpos_i[m] = k
            m = active & (wchan == e["chan"])
            if not m.any():
                continue
            idx = np.nonzero(m)[0]
            mean = np.empty(len(idx))
            positions = e.get("positions")
            code = e["ep"][idx] * 16 + wpos_i[idx]
            for u in np.unique(code):
                sel = code == u
                i = int(idx[np.argmax(sel)])
                tpos = positions[i] if positions is not None else tx.epochs[e["ep"][i]].pos
                ch, power = int(e["chan"][i]), float(e["power"][i])
                mean[sel] = env.mean_rssi(tx.tid, tpos, w.wid, w.epochs[wpos_i[i]][2], ch, _freq(ch), power)
            rssi = mean + env.varying(tx.tid, w.wid, t[idx])
            got = env.receive(rssi)
            idx, rssi = idx[got], rssi[got]
            if tx.role == "twin" and len(idx):
                heard_stats.setdefault(w.wid, {})["twin_frames"] = int(len(idx))
                heard_stats[w.wid]["twin_rssi_median"] = float(np.median(np.round(rssi)))
            if tx.tid == "gw" and len(idx):
                heard_stats.setdefault(w.wid, {})["gw_rssi_median"] = float(np.median(np.round(rssi)))
            for i, r in zip(idx.tolist(), rssi.tolist()):
                rows.append((float(t[i]), int(e["tpl"][i]), int(e["seq"][i]), int(e["tsf"][i]), int(round(r)), int(e["chan"][i])))
        rows.sort(key=lambda r: r[0])
        n = len(rows)
        tt = np.array([r[0] for r in rows]) if n else np.zeros(0)
        host = (run.base_time + tt * (1 + w.host_skew_ppm * 1e-6) + w.host_offset_s
                + 20e-6 + rng.exponential(60e-6, n))
        tsft = np.floor(w.clock.tsf(tt) + rng.normal(0, 0.5, n)).astype(np.int64)
        bad = rng.random(n) < 0.001
        order = np.argsort(host, kind="stable")
        path = os.path.join(out_dir, f"{w.wid}.pcap")
        with RadiotapPcapWriter(path) as pw:
            for k in order.tolist():
                _, tpl, seq, tsf, r, ch = rows[k]
                body = run.templates[tpl].render(seq, tsf)
                flags = 0
                if bad[k]:
                    flags = RT_FLAG_BADFCS
                    b = bytearray(body)
                    for _ in range(3):
                        j = int(rng.integers(0, len(b)))
                        b[j] ^= int(rng.integers(1, 256))
                    body = bytes(b)
                pw.write(float(host[k]), radiotap_header(int(tsft[k]), _freq(ch), max(-100, r), flags=flags) + body)
        paths[w.wid] = path
        heard_stats.setdefault(w.wid, {})["frames"] = n
    run.truth["witness_stats"] = heard_stats
    home_path = os.path.join(out_dir, "home.json")
    with open(home_path, "w") as f:
        json.dump(run.home, f, indent=2)
    truth_path = os.path.join(out_dir, "truth.json")
    with open(truth_path, "w") as f:
        json.dump(run.truth, f, indent=2)
    return {"pcaps": paths, "home": home_path, "truth": truth_path}


def simulate(scenario: str, seed: int, out_dir: str, **kw) -> dict:
    run = build_run(scenario, seed, **kw)
    return write_run(run, out_dir)
