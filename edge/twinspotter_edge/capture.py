"""Frame sources.

`PcapSource` reads a radiotap capture file. `LiveSource` reads passively from a
Linux monitor-mode interface. Both yield normalised `Frame` records. Nothing in
this module ever transmits a frame.

Two parsers produce the same `Frame`:

* `parse_frame` walks the radiotap and 802.11 bytes directly. It is the one the
  engine uses, because it is about two orders of magnitude faster than a full
  dissection, which matters on gateway-class CPUs.
* `parse_frame_scapy` uses scapy's dissector. It is the reference that the tests
  compare `parse_frame` against, and it can be selected with `parser="scapy"`.
"""
from __future__ import annotations

import platform
import struct
from typing import Callable, Iterator, Optional

from scapy.utils import RawPcapReader

DLT_IEEE802_11 = 105
DLT_IEEE802_11_RADIO = 127

# radiotap present bit -> (alignment, size). Bits 0..23 of the default namespace.
_RT_FIELDS = {
    0: (8, 8),   # TSFT
    1: (1, 1),   # Flags
    2: (1, 1),   # Rate
    3: (2, 4),   # Channel (freq, flags)
    4: (2, 2),   # FHSS
    5: (1, 1),   # dBm antenna signal
    6: (1, 1),   # dBm antenna noise
    7: (2, 2),   # lock quality
    8: (2, 2),   # TX attenuation
    9: (2, 2),   # dB TX attenuation
    10: (1, 1),  # dBm TX power
    11: (1, 1),  # antenna
    12: (1, 1),  # dB antenna signal
    13: (1, 1),  # dB antenna noise
    14: (2, 2),  # RX flags
    15: (2, 2),  # TX flags
    16: (1, 1),  # RTS retries
    17: (1, 1),  # data retries
    18: (4, 8),  # XChannel
    19: (1, 3),  # MCS
    20: (4, 8),  # A-MPDU status
    21: (2, 12),  # VHT
    22: (8, 12),  # timestamp
    23: (2, 12),  # HE
}
RT_FLAG_FCS = 0x10
RT_FLAG_BADFCS = 0x40

_KINDS = {0: "assoc_req", 1: "assoc_resp", 2: "reassoc_req", 3: "reassoc_resp", 4: "probe_req",
          5: "probe_resp", 8: "beacon", 10: "disassoc", 11: "auth", 12: "deauth", 13: "action"}
# management frames whose body starts with a fixed part before the elements
_FIXED_LEN = {"beacon": 12, "probe_resp": 12, "assoc_req": 4, "reassoc_req": 10, "probe_req": 0,
              "assoc_resp": 6, "reassoc_resp": 6}

_u16 = struct.Struct("<H").unpack_from
_u64 = struct.Struct("<Q").unpack_from


def _mac(b: bytes) -> str:
    return b.hex(":")


def walk_ies(blob: bytes) -> list[tuple[int, bytes]]:
    """Split an information-element blob into (element ID, element body) pairs.

    Stops at the first element that would run past the end of the blob.
    """
    out = []
    i, n = 0, len(blob)
    while i + 2 <= n:
        eid, ln = blob[i], blob[i + 1]
        if i + 2 + ln > n:
            break
        out.append((eid, blob[i + 2:i + 2 + ln]))
        i += 2 + ln
    return out


class Frame:
    """A normalised received 802.11 frame, as seen by one witness."""

    __slots__ = ("witness_id", "t", "tsft", "rssi", "freq", "bad_fcs", "tx_own", "kind", "retry",
                 "addr1", "addr2", "addr3", "seq", "beacon_ts", "beacon_interval", "cap", "ssid",
                 "ie_blob", "_ies")

    def __init__(self):
        self.witness_id = None
        self.t = 0.0                # receive time, seconds since the epoch (capture clock)
        self.tsft = None            # witness TSF at receive time, microseconds (radiotap TSFT)
        self.rssi = None            # dBm
        self.freq = None            # MHz
        self.bad_fcs = False
        self.tx_own = False         # radiotap says this witness transmitted it
        self.kind = "other"
        self.retry = False
        self.addr1 = self.addr2 = self.addr3 = None
        self.seq = None
        self.beacon_ts = None       # transmitter TSF in the beacon / probe response, microseconds
        self.beacon_interval = None
        self.cap = None
        self.ssid = None
        self.ie_blob = b""
        self._ies = None

    @property
    def ies(self) -> list[tuple[int, bytes]]:
        if self._ies is None:
            self._ies = walk_ies(self.ie_blob)
        return self._ies

    @property
    def privacy(self) -> bool:
        return bool(self.cap is not None and self.cap & 0x0010)

    def __repr__(self) -> str:
        return (f"Frame({self.witness_id} t={self.t:.6f} {self.kind} {self.addr2} seq={self.seq} "
                f"rssi={self.rssi} ssid={self.ssid!r})")


def _parse_radiotap(data: bytes, f: Frame) -> Optional[tuple[int, int]]:
    """Fill radiotap fields of `f`. Returns (802.11 offset, radiotap flags), or None if malformed."""
    if len(data) < 8 or data[0] != 0:
        return None
    rt_len = _u16(data, 2)[0]
    if rt_len > len(data):
        return None
    present = struct.unpack_from("<I", data, 4)[0]
    off = 8
    word = present
    while word & 0x80000000:  # extended presence bitmaps
        if off + 4 > rt_len:
            return None
        word = struct.unpack_from("<I", data, off)[0]
        off += 4
    flags = 0
    for bit in range(0, 24):
        if not present & (1 << bit):
            continue
        align, size = _RT_FIELDS[bit]
        off = (off + align - 1) & ~(align - 1)
        if off + size > rt_len:
            return None
        if bit == 0:
            f.tsft = _u64(data, off)[0]
        elif bit == 1:
            flags = data[off]
        elif bit == 3:
            f.freq = _u16(data, off)[0]
        elif bit == 5:
            v = data[off]
            f.rssi = v - 256 if v > 127 else v
        elif bit == 15:
            f.tx_own = True
        off += size
    # fields after bit 23 are not needed by the engine and are not parsed
    f.bad_fcs = bool(flags & RT_FLAG_BADFCS)
    return rt_len, flags


def _parse_dot11(data: bytes, off: int, f: Frame, has_fcs: bool = False) -> bool:
    end = len(data) - (4 if has_fcs else 0)
    if off + 10 > end:
        return False
    fc0, fc1 = data[off], data[off + 1]
    ftype = (fc0 >> 2) & 3
    sub = fc0 >> 4
    f.retry = bool(fc1 & 0x08)
    if ftype != 0:
        f.kind = "ctrl" if ftype == 1 else "data"
        f.addr1 = _mac(data[off + 4:off + 10])
        if ftype == 2 and off + 24 <= end:
            f.addr2 = _mac(data[off + 10:off + 16])
            f.addr3 = _mac(data[off + 16:off + 22])
            f.seq = _u16(data, off + 22)[0] >> 4
        return True
    if off + 24 > end:
        return False
    f.kind = _KINDS.get(sub, "mgmt_other")
    f.addr1 = _mac(data[off + 4:off + 10])
    f.addr2 = _mac(data[off + 10:off + 16])
    f.addr3 = _mac(data[off + 16:off + 22])
    f.seq = _u16(data, off + 22)[0] >> 4
    body = off + 24 + (4 if fc1 & 0x80 else 0)
    if fc1 & 0x40:  # protected management frame: body is encrypted
        return True
    fixed = _FIXED_LEN.get(f.kind)
    if fixed is None:
        return True
    if body + fixed > end:
        return False
    if f.kind in ("beacon", "probe_resp"):
        f.beacon_ts = _u64(data, body)[0]
        f.beacon_interval = _u16(data, body + 8)[0]
        f.cap = _u16(data, body + 10)[0]
    elif fixed:
        f.cap = _u16(data, body)[0]
    f.ie_blob = data[body + fixed:end]
    blob = f.ie_blob
    if len(blob) >= 2 and blob[0] == 0 and 2 + blob[1] <= len(blob):
        f.ssid = blob[2:2 + blob[1]].decode("utf-8", "replace")
    return True


def parse_frame(data: bytes, t: float, witness_id: Optional[str], linktype: int = DLT_IEEE802_11_RADIO) -> Optional[Frame]:
    """Parse one captured frame. Returns None when the bytes are malformed or truncated."""
    f = Frame()
    f.witness_id = witness_id
    f.t = t
    has_fcs = False
    if linktype == DLT_IEEE802_11_RADIO:
        rt = _parse_radiotap(data, f)
        if rt is None:
            return None
        off, has_fcs = rt[0], bool(rt[1] & RT_FLAG_FCS)
    elif linktype == DLT_IEEE802_11:
        off = 0
    else:
        raise ValueError(f"unsupported link type {linktype}")
    if not _parse_dot11(data, off, f, has_fcs):
        return None
    return f


def parse_frame_scapy(data: bytes, t: float, witness_id: Optional[str]) -> Optional[Frame]:
    """Reference parser built on scapy's RadioTap / Dot11 dissectors."""
    from scapy.layers.dot11 import Dot11, Dot11Elt, RadioTap
    from scapy.packet import Raw

    pkt = RadioTap(data)
    f = Frame()
    f.witness_id = witness_id
    f.t = t
    present = pkt.present
    if "TSFT" in present:
        f.tsft = int(pkt.mac_timestamp)
    if "Channel" in present:
        f.freq = int(pkt.ChannelFrequency)
    if "dBm_AntSignal" in present:
        f.rssi = int(pkt.dBm_AntSignal)
    if "TXFlags" in present:
        f.tx_own = True
    if "Flags" in present:
        f.bad_fcs = "badFCS" in pkt.Flags
    if Dot11 not in pkt:
        return None
    d = pkt[Dot11]
    f.retry = "retry" in d.FCfield
    if d.type != 0:
        f.kind = "ctrl" if d.type == 1 else "data"
        f.addr1 = d.addr1
        if d.type == 2:
            f.addr2, f.addr3, f.seq = d.addr2, d.addr3, d.SC >> 4
        return f
    f.kind = _KINDS.get(d.subtype, "mgmt_other")
    f.addr1, f.addr2, f.addr3 = d.addr1, d.addr2, d.addr3
    f.seq = d.SC >> 4
    body = d.payload
    if f.kind in ("beacon", "probe_resp"):
        f.beacon_ts = int(body.timestamp)
        f.beacon_interval = int(body.beacon_interval)
        f.cap = int(body.cap)
    elif f.kind in ("assoc_req", "reassoc_req", "assoc_resp", "reassoc_resp"):
        f.cap = int(body.cap)
    ies = []
    elt = pkt.getlayer(Dot11Elt)
    while elt is not None and isinstance(elt, Dot11Elt):
        ies.append((int(elt.ID), bytes(elt)[2:2 + int(elt.len)]))
        nxt = elt.payload
        elt = nxt if isinstance(nxt, Dot11Elt) else None
        if isinstance(nxt, Raw):
            break
    f._ies = ies
    if ies and ies[0][0] == 0:
        f.ssid = ies[0][1].decode("utf-8", "replace")
    return f


class PcapSource:
    """Reads a radiotap pcap (or pcapng) file and yields `Frame` records in file order.

    Frames with a bad FCS, frames this witness transmitted itself (radiotap TX flags)
    and malformed frames are counted and dropped. `keep`, if given, is called on each
    parsed frame and can drop frames the caller does not need.
    """

    def __init__(self, path: str, witness_id: Optional[str] = None, parser: str = "fast",
                 keep: Optional[Callable[[Frame], bool]] = None):
        if parser not in ("fast", "scapy"):
            raise ValueError("parser must be 'fast' or 'scapy'")
        self.path = path
        self.witness_id = witness_id
        self.parser = parser
        self.keep = keep
        self.frames_read = 0
        self.frames_dropped = 0

    def __iter__(self) -> Iterator[Frame]:
        reader = RawPcapReader(self.path)
        try:
            linktype = getattr(reader, "linktype", DLT_IEEE802_11_RADIO)
            nano = bool(getattr(reader, "nano", False))
            for data, meta in reader:
                self.frames_read += 1
                if hasattr(meta, "sec"):
                    t = meta.sec + meta.usec / (1e9 if nano else 1e6)
                else:  # pcapng
                    linktype = getattr(meta, "linktype", linktype)
                    t = ((meta.tshigh << 32) | meta.tslow) / float(meta.tsresol)
                if self.parser == "fast":
                    f = parse_frame(data, t, self.witness_id, linktype)
                else:
                    f = parse_frame_scapy(data, t, self.witness_id)
                if f is None or f.bad_fcs or f.tx_own:
                    self.frames_dropped += 1
                    continue
                if self.keep is not None and not self.keep(f):
                    continue
                yield f
        finally:
            reader.close()


class LiveSource:
    """Reads frames passively from a Linux monitor-mode interface.

    Uses a listen-only scapy socket. This class has no transmit path. It is meant
    for the hardware stage and is not exercised by the simulated benchmark.
    """

    def __init__(self, interface: str, witness_id: Optional[str] = None,
                 keep: Optional[Callable[[Frame], bool]] = None):
        self.interface = interface
        self.witness_id = witness_id
        self.keep = keep
        self.frames_read = 0
        self.frames_dropped = 0

    def __iter__(self) -> Iterator[Frame]:
        if platform.system() != "Linux":
            raise RuntimeError("LiveSource needs a Linux monitor-mode interface")
        from scapy.config import conf

        sock = conf.L2listen(iface=self.interface, monitor=True)
        try:
            while True:
                pkt = sock.recv()
                if pkt is None:
                    continue
                self.frames_read += 1
                f = parse_frame(bytes(pkt), float(pkt.time), self.witness_id)
                if f is None or f.bad_fcs or f.tx_own:
                    self.frames_dropped += 1
                    continue
                if self.keep is not None and not self.keep(f):
                    continue
                yield f
        finally:
            sock.close()
