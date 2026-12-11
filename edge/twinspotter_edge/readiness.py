"""Ready: WPA3 readiness from association requests.

Each client's association (or reassociation) request shows what it chose from
what the access point offered, plus capability elements:

* RSN element: the AKM and pairwise cipher chosen, PMF capable / required bits
* RSNX element: SAE hash-to-element
* Extended Capabilities bit 84: beacon protection
* HT / VHT / HE / EHT capability elements: Wi-Fi generation
* Multi-Link element: multi-link operation
* WPS element (some devices): manufacturer and model name

Limit: an association request shows only what the client chose from what the
access point offers. If the home advertises no SAE (WPA2-only), SAE support is
not visible and is reported as false.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from . import features as F
from .capture import Frame
from .events import hashed_id

# Small synthetic OUI table shared with the simulator's device models. A deployment
# would use the IEEE OUI registry instead.
OUI_VENDORS = {
    "8c:79:f5": "Samsung", "f0:9e:4a": "Intel", "00:03:7f": "Qualcomm", "00:e0:4c": "Realtek",
    "24:0a:c4": "Espressif", "30:ae:a4": "Espressif", "68:57:2d": "Tuya", "9c:b2:e8": "TCL",
    "64:09:80": "Xiaomi", "00:0c:e7": "MediaTek", "3c:52:82": "HP", "44:65:0d": "Amazon", "70:5a:0f": "Lenovo",
}
VERDICT_WEIGHT = {"wpa3_ready": 1.0, "needs_transition": 0.85, "legacy": 0.0}


@dataclass
class DeviceRecord:
    mac: str
    t: float
    akm: Optional[int]
    caps: dict
    wifi_gen: int
    vendor: str
    model_hint: str


def _wps(body: bytes) -> tuple[Optional[str], Optional[str]]:
    man = model = None
    i = 4
    while i + 4 <= len(body):
        typ = int.from_bytes(body[i:i + 2], "big")
        ln = int.from_bytes(body[i + 2:i + 4], "big")
        val = body[i + 4:i + 4 + ln]
        if typ == 0x1021:
            man = val.decode("utf-8", "replace")
        elif typ == 0x1023:
            model = val.decode("utf-8", "replace")
        i += 4 + ln
    return man, model


def parse_assoc(f: Frame) -> DeviceRecord:
    akm = pairwise = None
    mfpc = mfpr = h2e = bp = mlo = False
    ht = vht = he = eht = False
    wps_man = wps_model = None
    for eid, body in f.ies:
        if eid == 48:
            r = F.parse_rsn(body)
            if r is not None:
                akm = r.akms[0] if r.akms else None
                pairwise = r.pairwise[0] if r.pairwise else None
                mfpc, mfpr = r.mfpc, r.mfpr
        elif eid == 244 and body:
            h2e = bool(body[0] & 0x20)
        elif eid == 127:
            bp = len(body) > 10 and bool(body[10] & 0x10)
        elif eid == 45:
            ht = True
        elif eid == 191:
            vht = True
        elif eid == 255 and body:
            if body[0] == 35:
                he = True
            elif body[0] == 108:
                eht = True
            elif body[0] == 107:
                mlo = True
        elif eid == 221 and body[:4] == b"\x00\x50\xf2\x04":
            wps_man, wps_model = _wps(body)
    caps = {"pmf_capable": mfpc, "pmf_required": mfpr, "sae": akm in F.AKM_SAE, "sae_ext_key": akm in F.AKM_SAE_EXT,
            "h2e": h2e, "gcmp256": pairwise == F.CIPHER_GCMP256, "beacon_protection": bp, "mlo": mlo}
    gen = 7 if eht else 6 if he else 5 if vht else 4 if ht else 3
    mac = f.addr2.lower()
    private = bool(int(mac[:2], 16) & 0x02)
    vendor = "unknown" if private else OUI_VENDORS.get(mac[:8], "unknown")
    if vendor == "unknown" and wps_man:
        vendor = wps_man
    model = wps_model or f"Wi-Fi {gen} client"
    return DeviceRecord(mac, f.t, akm, caps, gen, vendor, model)


def verdict(caps: dict) -> str:
    """wpa3_ready: SAE with PMF required. needs_transition: SAE without PMF required. legacy: no SAE."""
    if caps["sae"] and caps["pmf_capable"] and caps["pmf_required"]:
        return "wpa3_ready"
    if caps["sae"]:
        return "needs_transition"
    return "legacy"


def home_score(verdicts: list) -> int:
    """0..100: share of devices ready for WPA3-only, with transition-capable devices weighted 0.85."""
    if not verdicts:
        return 100
    return int(round(100.0 * sum(VERDICT_WEIGHT[v] for v in verdicts) / len(verdicts)))


def build_plan(devices: list, mode: str) -> list:
    plan = []
    legacy = [d for d in devices if d["verdict"] == "legacy"]
    trans = [d for d in devices if d["verdict"] == "needs_transition"]
    if legacy:
        names = ", ".join(f"{d['vendor']} {d['model_hint']}" for d in legacy[:3]) + (", ..." if len(legacy) > 3 else "")
        n = len(legacy)
        plan.append({"action": "move_to_iot_network",
                     "detail": f"Move {n} legacy device{'s' if n != 1 else ''} ({names}) to the IoT network"})
    if mode != "WPA3":
        plan.append({"action": "require_pmf", "detail": "Require protected management frames on the main network"})
        detail = "Switch the main network to WPA3-only"
        if trans:
            k = len(trans)
            detail += f" after checking {k} device{'s' if k != 1 else ''} that still need transition mode"
        plan.append({"action": "set_wpa3_only", "detail": detail})
    plan.append({"action": "enable_transition_disable",
                 "detail": "Turn on Transition Disable so devices refuse a WPA2 copy of this network "
                           "(last step: check that every device supports it first)"})
    for i, p in enumerate(plan, 1):
        p["step"] = i
    return [{"step": p["step"], "action": p["action"], "detail": p["detail"]} for p in plan]


class ReadinessCollector:
    """Merges association requests per client and builds the readiness report."""

    def __init__(self, home: dict):
        self.home = home
        self.devices: dict[str, DeviceRecord] = {}

    def observe(self, f: Frame) -> DeviceRecord:
        """Capabilities seen in an association request are lower bounds (a client shows only what it chose
        from what was offered, and a downgrade attack makes it show less), so they are merged with OR."""
        d = parse_assoc(f)
        old = self.devices.get(d.mac)
        if old is None:
            self.devices[d.mac] = DeviceRecord(d.mac, d.t, d.akm, dict(d.caps), d.wifi_gen, d.vendor, d.model_hint)
        else:
            old.caps = {k: old.caps[k] or d.caps[k] for k in old.caps}
            old.wifi_gen = max(old.wifi_gen, d.wifi_gen)
            old.t = max(old.t, d.t)
            if old.vendor == "unknown":
                old.vendor = d.vendor
            if old.model_hint.startswith("Wi-Fi ") and not d.model_hint.startswith("Wi-Fi "):
                old.model_hint = d.model_hint
            elif old.model_hint.startswith("Wi-Fi "):
                old.model_hint = f"Wi-Fi {old.wifi_gen} client"
        return d

    def report(self) -> dict:
        devs = []
        for d in sorted(self.devices.values(), key=lambda r: r.mac):
            devs.append({"device_id": hashed_id(self.home["home_id"], d.mac), "vendor": d.vendor,
                         "model_hint": d.model_hint, "wifi_gen": d.wifi_gen, "caps": dict(d.caps),
                         "verdict": verdict(d.caps)})
        mode = self.home["security_mode"]
        return {"home_score": home_score([d["verdict"] for d in devs]), "security_mode": mode, "devices": devs,
                "plan": build_plan(devs, mode)}
