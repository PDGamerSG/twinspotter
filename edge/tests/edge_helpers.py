"""Frame factory for engine unit tests (builds Frame objects without a capture file)."""
import functools
import random

from scapy.all import AKMSuite, Dot11EltRSN, RSNCipherSuite, raw

from twinspotter_edge.capture import Frame

GW, N1, N2 = "a4:91:b1:00:00:01", "a4:91:b1:00:00:02", "a4:91:b1:00:00:03"
SSID = "Sharma_Home"
HOME = {
    "home_id": "home-0001", "building_id": "bldg-01", "ssid": SSID, "security_mode": "WPA3-transition",
    "aps": [{"witness_id": "gw", "bssid": GW, "role": "gateway"},
            {"witness_id": "node-1", "bssid": N1, "role": "mesh_node"},
            {"witness_id": "node-2", "bssid": N2, "role": "mesh_node"}],
    "learning_s": 60,
}
T0 = 1796976000.0


def elt(eid, body):
    return bytes([eid, len(body)]) + body


@functools.lru_cache(maxsize=None)
def rsn(akms=(2, 8), mfpc=1, mfpr=0, pairwise=(4,)):
    b = raw(Dot11EltRSN(akm_suites=[AKMSuite(suite=a) for a in akms],
                        pairwise_cipher_suites=[RSNCipherSuite(cipher=c) for c in pairwise],
                        mfp_capable=mfpc, mfp_required=mfpr))
    return b[2:2 + b[1]]


@functools.lru_cache(maxsize=None)
def blob(ssid=SSID, akms=(2, 8), mfpc=1, extra=b""):
    return (elt(0, ssid.encode()) + elt(1, b"\x8c\x12\x98\x24") + elt(3, b"\x24") + elt(5, b"\x00\x01\x00\x00")
            + elt(48, rsn(akms, mfpc)) + elt(221, b"\x00\x50\xf2\x02\x01\x01\x00") + extra)


def beacon(t, bssid, seq, tsf, rssi, wid="node-1", ssid=SSID, akms=(2, 8), mfpc=1, extra=b"", tsft=None):
    f = Frame()
    f.witness_id = wid
    f.t = T0 + t
    f.tsft = int(5e8 + t * 1e6) if tsft is None else tsft
    f.rssi = rssi
    f.freq = 5180
    f.kind = "beacon"
    f.addr1 = "ff:ff:ff:ff:ff:ff"
    f.addr2 = f.addr3 = bssid
    f.seq = seq % 4096
    f.beacon_ts = int(tsf)
    f.beacon_interval = 100
    f.cap = 0x0011
    f.ssid = ssid
    f.ie_blob = blob(ssid, akms, mfpc, extra)
    return f


def assoc(t, client, bssid, akm, wid="gw", seq=1):
    f = Frame()
    f.witness_id = wid
    f.t = T0 + t
    f.tsft = int(5e8 + t * 1e6)
    f.rssi = -55
    f.kind = "assoc_req"
    f.addr1 = f.addr3 = bssid
    f.addr2 = client
    f.seq = seq
    f.cap = 0x0011
    f.ssid = SSID
    f.ie_blob = elt(0, SSID.encode()) + elt(48, rsn((akm,), 1, 0))
    return f


class AP:
    """A transmitter stream: one clock, one counter, one mean level."""

    def __init__(self, bssid, rssi=-62.0, skew_ppm=10.0, off=4e11, seq0=100, sd=2.0, seed=1, **kw):
        self.bssid, self.rssi, self.skew, self.off, self.seq, self.sd = bssid, rssi, skew_ppm, off, seq0, sd
        self.rnd = random.Random(seed)
        self.kw = kw

    def frame(self, t, wid="node-1", **over):
        kw = dict(self.kw)
        kw.update(over)
        self.seq += 1
        tsf = self.off + t * 1e6 * (1 + self.skew * 1e-6) + self.rnd.gauss(0, 0.5)
        return beacon(t, self.bssid, self.seq, tsf, round(self.rnd.gauss(self.rssi, self.sd)), wid=wid, **kw)


def stream(*aps, start=0.0, end=60.0, wid="node-1", phase=0.05):
    """Interleave the beacon streams of several transmitters, one beacon each per 102.4 ms."""
    out = []
    for k, ap in enumerate(aps):
        t = start + k * phase
        while t < end:
            out.append(ap.frame(t, wid))
            t += 0.1024
    out.sort(key=lambda f: f.t)
    return out


def deauth(t, sender, client, seq, wid="node-1", retry=False, kind="deauth", rssi=-60):
    f = Frame()
    f.witness_id = wid
    f.t = T0 + t
    f.tsft = int(5e8 + t * 1e6)
    f.rssi = rssi
    f.kind = kind
    f.retry = retry
    f.addr1 = client
    f.addr2 = f.addr3 = sender
    f.seq = seq % 4096
    return f
