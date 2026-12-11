"""802.11 frame templates and the radiotap pcap writer.

Each template is built once with scapy. Per frame, only the sequence number and
(for beacons and probe responses) the timestamp are patched into the bytes, and
a radiotap header is prepended. The writer only writes files.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from scapy.layers.dot11 import (Dot11, Dot11AssoReq, Dot11Beacon, Dot11Deauth, Dot11Disas, Dot11Elt, Dot11ProbeResp,
                                Dot11ReassoReq)
from scapy.packet import raw

LINKTYPE_RADIOTAP = 127
# radiotap present bits: TSFT, Flags, Rate, Channel, dBm_AntSignal, dBm_AntNoise
RT_PRESENT = 0x0000006F
_RT = struct.Struct("<BBHIQBBHHbb")
RT_LEN = _RT.size  # 24
RT_FLAG_BADFCS = 0x40
CHAN_FLAGS_5GHZ_OFDM = 0x0140

_REC = struct.Struct("<IIII")
_SC = struct.Struct("<H")
_TS = struct.Struct("<Q")


def radiotap_header(tsft: int, freq: int, rssi: int, noise: int = -95, flags: int = 0, rate_500k: int = 12) -> bytes:
    return _RT.pack(0, 0, RT_LEN, RT_PRESENT, tsft & 0xFFFFFFFFFFFFFFFF, flags, rate_500k, freq,
                    CHAN_FLAGS_5GHZ_OFDM, max(-127, min(0, rssi)), noise)


def _elements(elts):
    p = None
    for eid, body in elts:
        e = Dot11Elt(ID=eid, info=body)
        p = e if p is None else p / e
    return p


@dataclass(frozen=True)
class Template:
    """A frame without radiotap header, split around the fields patched per frame."""
    head: bytes      # bytes 0..21 of the 802.11 header
    has_ts: bool     # beacon / probe response timestamp at bytes 24..31
    tail: bytes      # everything after the patched fields

    def render(self, seq: int, tsf: int) -> bytes:
        if self.has_ts:
            return self.head + _SC.pack((seq & 0xFFF) << 4) + _TS.pack(tsf & 0xFFFFFFFFFFFFFFFF) + self.tail
        return self.head + _SC.pack((seq & 0xFFF) << 4) + self.tail


def _template(pkt, has_ts: bool) -> Template:
    b = raw(pkt)
    return Template(b[:22], has_ts, b[32:] if has_ts else b[24:])


def beacon_template(bssid: str, elts, beacon_interval: int = 100, privacy: bool = True) -> Template:
    cap = "ESS+privacy" if privacy else "ESS"
    pkt = (Dot11(type=0, subtype=8, addr1="ff:ff:ff:ff:ff:ff", addr2=bssid, addr3=bssid)
           / Dot11Beacon(timestamp=0, beacon_interval=beacon_interval, cap=cap) / _elements(elts))
    return _template(pkt, True)


def probe_resp_template(bssid: str, dst: str, elts, beacon_interval: int = 100, privacy: bool = True) -> Template:
    cap = "ESS+privacy" if privacy else "ESS"
    # probe responses carry no TIM element
    elts = [(i, b) for i, b in elts if i != 5]
    pkt = (Dot11(type=0, subtype=5, addr1=dst, addr2=bssid, addr3=bssid)
           / Dot11ProbeResp(timestamp=0, beacon_interval=beacon_interval, cap=cap) / _elements(elts))
    return _template(pkt, True)


def assoc_template(client: str, bssid: str, elts, reassoc: bool = False) -> Template:
    if reassoc:
        body = Dot11ReassoReq(cap="ESS+privacy", listen_interval=10, current_AP=bssid)
        pkt = Dot11(type=0, subtype=2, addr1=bssid, addr2=client, addr3=bssid) / body / _elements(elts)
    else:
        pkt = (Dot11(type=0, subtype=0, addr1=bssid, addr2=client, addr3=bssid)
               / Dot11AssoReq(cap="ESS+privacy", listen_interval=10) / _elements(elts))
    return _template(pkt, False)


def deauth_template(sender: str, dst: str, reason: int = 7, disassoc: bool = False, retry: bool = False) -> Template:
    """Deauthentication (subtype 12) or disassociation (subtype 10) in the name of `sender` (a BSSID).
    `retry` sets the retry bit of a retransmission, which keeps the original's sequence number."""
    body = Dot11Disas(reason=reason) if disassoc else Dot11Deauth(reason=reason)
    pkt = Dot11(type=0, subtype=10 if disassoc else 12, FCfield="retry" if retry else 0,
                addr1=dst, addr2=sender, addr3=sender) / body
    return _template(pkt, False)


class RadiotapPcapWriter:
    """Minimal pcap writer for radiotap frames (link type 127, microsecond timestamps)."""

    def __init__(self, path: str):
        self.path = path
        self._f = open(path, "wb", buffering=1 << 20)
        self._f.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, LINKTYPE_RADIOTAP))
        self.count = 0

    def write(self, t: float, data: bytes) -> None:
        sec = int(t)
        usec = int(round((t - sec) * 1e6))
        if usec >= 1000000:
            sec += 1
            usec -= 1000000
        n = len(data)
        self._f.write(_REC.pack(sec, usec, n, n))
        self._f.write(data)
        self.count += 1

    def close(self) -> None:
        self._f.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
