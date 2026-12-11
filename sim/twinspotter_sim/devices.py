"""Synthetic router models, attacker hardware and client capability profiles.

All models here are synthetic. Element contents are plausible byte strings, not
copies of any real product's beacons. OUIs are a small synthetic table: the
engine carries a matching vendor table, where a deployment would use the IEEE
OUI registry instead.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from scapy.layers.dot11 import AKMSuite, Dot11EltRSN, RSNCipherSuite
from scapy.packet import raw

# element ID constants
SSID, RATES, DS, TIM, COUNTRY, BSS_LOAD, PWR_CONSTRAINT, CSA = 0, 1, 3, 5, 7, 11, 32, 37
HT_CAP, HT_OP, RSN, RM_CAP, EXT_CAP, VHT_CAP, VHT_OP, VENDOR, EXT, RSNX = 45, 61, 48, 70, 127, 191, 192, 221, 255, 244
EXT_HE_CAP, EXT_HE_OP, EXT_MULTI_LINK, EXT_EHT_CAP, EXT_EHT_OP = 35, 36, 107, 108, 106

CH_FREQ = {36: 5180, 40: 5200, 44: 5220, 48: 5240, 149: 5745, 153: 5765, 157: 5785, 161: 5805}


def rsn_body(akms, pairwise=(4,), mfpc=False, mfpr=False) -> bytes:
    e = Dot11EltRSN(
        group_cipher_suite=RSNCipherSuite(cipher=4),
        pairwise_cipher_suites=[RSNCipherSuite(cipher=c) for c in pairwise],
        akm_suites=[AKMSuite(suite=a) for a in akms],
        mfp_capable=int(bool(mfpc)),
        mfp_required=int(bool(mfpr)),
    )
    b = raw(e)
    return b[2:2 + b[1]]


def ap_rsn(mode: str, sae_ext: bool) -> bytes | None:
    """RSN element body an access point advertises for a configured security mode."""
    if mode == "OPEN":
        return None
    if mode == "WPA2":
        return rsn_body((2,), (4,), mfpc=False, mfpr=False)
    if mode == "WPA2-PMF":
        return rsn_body((2,), (4,), mfpc=True, mfpr=False)
    if mode == "WPA3-transition":
        akms = (2, 8, 24) if sae_ext else (2, 8)
        return rsn_body(akms, (4, 9) if sae_ext else (4,), mfpc=True, mfpr=False)
    if mode == "WPA3":
        akms = (8, 24) if sae_ext else (8,)
        return rsn_body(akms, (4, 9) if sae_ext else (4,), mfpc=True, mfpr=True)
    raise ValueError(mode)


@dataclass(frozen=True)
class RouterModel:
    name: str
    oui: str
    sae_ext: bool
    layout: tuple  # element keys in transmit order

    def elements(self, ssid: str, channel: int, mode: str, csa: tuple | None = None) -> list[tuple[int, bytes]]:
        """Beacon elements for this model on `channel`. `csa` = (new_channel, count)."""
        out = []
        for key in self.layout:
            if key == "ssid":
                out.append((SSID, ssid.encode()))
            elif key == "rates":
                out.append((RATES, bytes([0x8C, 0x12, 0x98, 0x24, 0xB0, 0x48, 0x60, 0x6C])))
            elif key == "ds":
                out.append((DS, bytes([channel])))
            elif key == "tim":
                out.append((TIM, b"\x00\x01\x00\x00"))
            elif key == "country":
                out.append((COUNTRY, b"IN\x04\x24\x04\x17\x95\x05\x1e"))
                if csa is not None:
                    out.append((CSA, bytes([1, csa[0], csa[1]])))
            elif key == "bssload":
                out.append((BSS_LOAD, b"\x02\x00\x1a\x00\x00"))
            elif key == "pwr":
                out.append((PWR_CONSTRAINT, b"\x00"))
            elif key == "rsn":
                body = ap_rsn(mode, self.sae_ext)
                if body is not None:
                    out.append((RSN, body))
            elif key == "rm":
                out.append((RM_CAP, b"\x73\xd0\x00\x00\x0c"))
            elif key.startswith("ht_cap"):
                out.append((HT_CAP, (b"\xef\x09" if key == "ht_cap" else b"\x6e\x01") + b"\x17\xff\xff\x00" + b"\x00" * 20))
            elif key == "ht_op":
                out.append((HT_OP, bytes([channel, 0x05]) + b"\x00" * 20))
            elif key.startswith("ext_cap"):
                body = {"ext_cap": b"\x04\x00\x08\x00\x00\x00\x00\x40", "ext_cap_b": b"\x00\x00\x08\x00\x00\x00\x00\x40\x00\x10",
                        "ext_cap_h": b"\x04\x00\x00\x00"}[key]
                out.append((EXT_CAP, body))
            elif key == "vht_cap":
                out.append((VHT_CAP, b"\xb2\x01\x80\x33\xfa\xff\x0c\x03\xfa\xff\x0c\x03"))
            elif key == "vht_op":
                out.append((VHT_OP, bytes([1, channel + 6, 0]) + b"\xfc\xff"))
            elif key == "he_cap":
                out.append((EXT, bytes([EXT_HE_CAP]) + b"\x09\x00\x08\x12\x00\x10\x0c\x40\x02\xc0\x0f\x00\xfa\xff\xfa\xff\x79\x1c\xc7\x71\x1c\xc7\x71"))
            elif key == "he_op":
                out.append((EXT, bytes([EXT_HE_OP]) + b"\xf4\x01\x00\x0c\xfc\xff"))
            elif key == "eht_cap":
                out.append((EXT, bytes([EXT_EHT_CAP]) + b"\x00\x00\x44\x44\x44\x44\x44\x44"))
            elif key == "wmm":
                out.append((VENDOR, b"\x00\x50\xf2\x02\x01\x01\x80\x00\x03\xa4\x00\x00\x27\xa4\x00\x00\x42\x43\x5e\x00\x62\x32\x2f\x00"))
            elif key == "vendor":
                out.append((VENDOR, bytes.fromhex(self.oui.replace(":", "")) + b"\x04\x01\x10\x02"))
            else:
                raise KeyError(key)
        return out


ROUTER_MODELS = {
    "R1": RouterModel("R1", "a4:91:b1", True,
                      ("ssid", "rates", "ds", "tim", "country", "rsn", "ht_cap", "ht_op", "ext_cap", "vht_cap",
                       "vht_op", "he_cap", "he_op", "eht_cap", "wmm", "vendor")),
    "R2": RouterModel("R2", "5c:e9:31", False,
                      ("ssid", "rates", "ds", "tim", "country", "pwr", "rsn", "ht_cap", "ht_op", "vht_cap", "vht_op",
                       "ext_cap_b", "wmm", "vendor")),
    "R3": RouterModel("R3", "e4:c3:2a", False,
                      ("ssid", "rates", "ds", "tim", "bssload", "rsn", "rm", "ht_cap", "ht_op", "ext_cap", "vht_cap",
                       "vht_op", "he_cap", "he_op", "wmm", "vendor")),
}
# Attacker hardware: a USB adapter driven by an open-source access-point daemon.
ATTACKER_MODEL = RouterModel("ATK", "00:c0:ca", False,
                             ("ssid", "rates", "ds", "tim", "rsn", "ht_cap_b", "ht_op", "ext_cap_h", "wmm"))

NEIGHBOUR_OUIS = ["3c:84:6a", "f4:f2:6d", "50:c7:bf", "d8:07:b6", "c0:06:c3", "b0:be:76", "18:d6:c7"]


# ------------------------------------------------------------------------- clients

@dataclass(frozen=True)
class DeviceProfile:
    key: str
    vendor: str          # truth: vendor from the OUI table (or "unknown" for private addresses)
    oui: str | None      # None: the device uses a randomised (private) MAC address
    wps: tuple | None    # (manufacturer, model) carried in a WPS element, or None
    wifi_gen: int
    caps: dict = field(default_factory=dict)

    @property
    def verdict(self) -> str:
        c = self.caps
        if c["sae"] and c["pmf_capable"] and c["pmf_required"]:
            return "wpa3_ready"
        if c["sae"]:
            return "needs_transition"
        return "legacy"


def _caps(pmf_capable=False, pmf_required=False, sae=False, sae_ext_key=False, h2e=False, gcmp256=False,
          beacon_protection=False, mlo=False):
    return dict(pmf_capable=pmf_capable, pmf_required=pmf_required, sae=sae, sae_ext_key=sae_ext_key, h2e=h2e,
                gcmp256=gcmp256, beacon_protection=beacon_protection, mlo=mlo)


DEVICE_PROFILES = [
    DeviceProfile("phone_w7", "Samsung", "8c:79:f5", None, 7, _caps(True, True, True, True, True, True, True, True)),
    DeviceProfile("phone_private_w6", "unknown", None, None, 6, _caps(True, True, True, False, True, False, False, False)),
    DeviceProfile("laptop_ax201", "Intel", "f0:9e:4a", None, 6, _caps(True, False, True, False, True, False, False, False)),
    DeviceProfile("laptop_w7", "Qualcomm", "00:03:7f", None, 7, _caps(True, True, True, True, True, True, True, True)),
    DeviceProfile("usb_dongle_w5", "Realtek", "00:e0:4c", None, 5, _caps(True, False, False)),
    DeviceProfile("smart_plug", "Espressif", "24:0a:c4", ("Espressif", "smart plug"), 4, _caps()),
    DeviceProfile("smart_bulb_w6", "Espressif", "30:ae:a4", ("Espressif", "smart bulb C6"), 6,
                  _caps(True, False, True, False, True)),
    DeviceProfile("ip_camera", "Tuya", "68:57:2d", ("Tuya", "IP camera"), 4, _caps()),
    DeviceProfile("smart_tv_w5", "TCL", "9c:b2:e8", ("TCL", "smart TV"), 5, _caps(True, False, False)),
    DeviceProfile("phone_old_w5", "Xiaomi", "64:09:80", None, 5, _caps(True, False, False)),
    DeviceProfile("set_top_box", "MediaTek", "00:0c:e7", ("MediaTek", "set-top box"), 5, _caps()),
    DeviceProfile("printer", "HP", "3c:52:82", ("HP", "printer"), 4, _caps()),
    DeviceProfile("speaker_w5", "Amazon", "44:65:0d", ("Amazon", "smart speaker"), 5,
                  _caps(True, False, True, False, False)),
    DeviceProfile("tablet_w6", "Lenovo", "70:5a:0f", None, 6, _caps(True, True, True, False, True, False, True)),
]
PROFILES_BY_KEY = {p.key: p for p in DEVICE_PROFILES}


def client_choice(profile: DeviceProfile, ap_akms: tuple, ap_pairwise: tuple) -> tuple[int, int]:
    """AKM and pairwise cipher a client picks from what the access point offers."""
    c = profile.caps
    if c["sae_ext_key"] and 24 in ap_akms:
        return 24, (9 if c["gcmp256"] and 9 in ap_pairwise else 4)
    if c["sae"] and 8 in ap_akms:
        return 8, (9 if c["gcmp256"] and 9 in ap_pairwise else 4)
    if 2 in ap_akms:
        return 2, 4
    raise ValueError("no common AKM")


def assoc_elements(profile: DeviceProfile, ssid: str, akm: int, pairwise: int) -> list[tuple[int, bytes]]:
    """Elements of an association request from a client with this profile."""
    c = profile.caps
    sae = akm in (8, 24)
    out = [(SSID, ssid.encode()), (RATES, bytes([0x8C, 0x12, 0x98, 0x24, 0xB0, 0x48, 0x60, 0x6C]))]
    out.append((RSN, rsn_body((akm,), (pairwise,), mfpc=c["pmf_capable"], mfpr=c["pmf_required"] and sae)))
    if profile.wifi_gen >= 4:
        out.append((HT_CAP, b"\x6f\x01\x17\xff\xff\x00" + b"\x00" * 20))
    ext = bytearray(11)
    ext[2] = 0x08
    if c["beacon_protection"]:
        ext[10] |= 0x10  # bit 84: beacon protection enabled
    out.append((EXT_CAP, bytes(ext)))
    if profile.wifi_gen >= 5:
        out.append((VHT_CAP, b"\xb2\x01\x80\x33\xfa\xff\x0c\x03\xfa\xff\x0c\x03"))
    if profile.wifi_gen >= 6:
        out.append((EXT, bytes([EXT_HE_CAP]) + b"\x01\x00\x08\x12\x00\x10\x0c\x40\x02\xc0\x0f\x00\xfa\xff\xfa\xff"))
    if c["h2e"]:
        out.append((RSNX, b"\x20"))  # bit 5: SAE hash-to-element
    if profile.wifi_gen >= 7:
        out.append((EXT, bytes([EXT_EHT_CAP]) + b"\x00\x00\x44\x44\x44\x44"))
    if c["mlo"]:
        out.append((EXT, bytes([EXT_MULTI_LINK]) + b"\xb0\x01\x0d" + b"\x00" * 6))
    if profile.wps:
        man, model = profile.wps
        attrs = b"\x10\x4a\x00\x01\x10"  # version
        attrs += b"\x10\x21" + len(man).to_bytes(2, "big") + man.encode()
        attrs += b"\x10\x23" + len(model).to_bytes(2, "big") + model.encode()
        out.append((VENDOR, b"\x00\x50\xf2\x04" + attrs))
    out.append((VENDOR, b"\x00\x50\xf2\x02\x00\x01\x00"))
    return out
