"""Per-frame and per-BSSID beacon features.

* information-element fingerprint: order of element IDs plus a hash of the static
  elements (elements whose content changes in normal operation are left out)
* RSN parsing and security labels
* sequence-number steps, clock skew, beacon-interval jitter
* small robust-statistics helpers (pure Python, so the engine needs no numpy)
"""
from __future__ import annotations

import hashlib
import math
import struct
from dataclasses import dataclass
from typing import Optional, Sequence

from .capture import walk_ies

# Elements that change in normal operation: left out of the order and of the hash.
DYNAMIC_IDS = {5, 6, 11, 37, 40, 42, 60, 66}  # TIM, IBSS, BSS load, CSA, quiet, ERP, ECSA, multi-BSSID index
# Elements whose presence is static but whose content depends on the channel or the SSID:
# kept in the order, left out of the hash.
VOLATILE_CONTENT_IDS = {0, 3, 61, 192, 74}  # SSID, DS parameter set, HT operation, VHT operation, OBSS scan
VOLATILE_EXT_IDS = {36, 106}  # HE operation, EHT operation
DYNAMIC_EXT_IDS = {37}  # MU EDCA parameter set (changes with load on some APs)

AKM_PSK = {2, 4, 6}
AKM_SAE = {8, 9, 24, 25}
AKM_SAE_EXT = {24, 25}
AKM_EAP = {1, 3, 5, 11, 12, 13}
AKM_OWE = {18}
CIPHER_TKIP = 2
CIPHER_CCMP = 4
CIPHER_GCMP256 = 9


@dataclass(frozen=True)
class RsnInfo:
    version: int
    group: int
    pairwise: tuple
    akms: tuple
    mfpc: bool
    mfpr: bool


@dataclass(frozen=True)
class IeSummary:
    fp: str                      # 8 hex digits
    order: str
    rsn: Optional[RsnInfo]
    channel: Optional[int]
    csa: bool                    # a channel switch announcement is present


def parse_rsn(body: bytes) -> Optional[RsnInfo]:
    """Parse the body of an RSN element (ID 48). Returns None if truncated."""
    try:
        version = struct.unpack_from("<H", body, 0)[0]
        group = body[5]
        i = 6
        n = struct.unpack_from("<H", body, i)[0]
        i += 2
        pairwise = tuple(body[i + 4 * k + 3] for k in range(n))
        i += 4 * n
        n = struct.unpack_from("<H", body, i)[0]
        i += 2
        akms = tuple(body[i + 4 * k + 3] for k in range(n))
        i += 4 * n
        if i > len(body):
            return None
        caps = struct.unpack_from("<H", body, i)[0] if i + 2 <= len(body) else 0
    except (struct.error, IndexError):
        return None
    return RsnInfo(version, group, pairwise, akms, bool(caps & 0x80), bool(caps & 0x40))


_SUMMARY_CACHE: dict[bytes, IeSummary] = {}
_CACHE_MAX = 4096


def ie_summary(blob: bytes) -> IeSummary:
    """Fingerprint and security summary of an element blob. Results are cached by content."""
    hit = _SUMMARY_CACHE.get(blob)
    if hit is not None:
        return hit
    order = []
    h = hashlib.sha1()
    rsn = None
    channel = None
    csa = False
    for eid, body in walk_ies(blob):
        if eid == 37 or eid == 60:
            csa = True
        if eid == 3 and body:
            channel = body[0]
        if eid == 48:
            rsn = parse_rsn(body)
        if eid in DYNAMIC_IDS:
            continue
        if eid == 255 and body:
            ext = body[0]
            if ext in DYNAMIC_EXT_IDS:
                continue
            key = f"255.{ext}"
            volatile = ext in VOLATILE_EXT_IDS
        elif eid == 221 and len(body) >= 4:
            key = f"221.{body[:3].hex()}.{body[3]}"
            volatile = False
        else:
            key = str(eid)
            volatile = eid in VOLATILE_CONTENT_IDS
        order.append(key)
        if not volatile:
            h.update(key.encode())
            h.update(body)
    order_s = ",".join(order)
    fp = hashlib.sha1((order_s + "|" + h.hexdigest()).encode()).hexdigest()[:8]
    s = IeSummary(fp, order_s, rsn, channel, csa)
    if len(_SUMMARY_CACHE) >= _CACHE_MAX:
        _SUMMARY_CACHE.clear()
    _SUMMARY_CACHE[blob] = s
    return s


def security_label(rsn: Optional[RsnInfo], privacy: bool) -> str:
    if rsn is None:
        return "WEP" if privacy else "OPEN"
    akms = set(rsn.akms)
    psk, sae = bool(akms & AKM_PSK), bool(akms & AKM_SAE)
    if psk and sae:
        return "WPA2-PSK/WPA3-SAE"
    if sae:
        return "WPA3-SAE"
    if psk:
        return "WPA2-PSK"
    if akms & AKM_EAP:
        return "WPA2-Enterprise"
    if akms & AKM_OWE:
        return "OWE"
    return "RSN-OTHER"


def describe_security(rsn: Optional[RsnInfo], privacy: bool) -> str:
    label = security_label(rsn, privacy)
    if rsn is None:
        return label
    pmf = "required" if rsn.mfpr else ("capable" if rsn.mfpc else "off")
    only = " only" if "/" not in label else ""
    return f"{label}{only}, PMF {pmf}"


def expected_security(mode: str) -> str:
    return {
        "WPA2": "WPA2-PSK",
        "WPA3-transition": "WPA3-transition, PMF capable",
        "WPA3": "WPA3-SAE only, PMF required",
    }[mode]


def is_weaker(rsn: Optional[RsnInfo], privacy: bool, mode: str) -> bool:
    """True if the advertised security is weaker than the home's configured mode."""
    if rsn is None:
        return True  # open or WEP is weaker than any configured mode
    akms = set(rsn.akms)
    if mode == "WPA2":
        if not (akms & (AKM_PSK | AKM_SAE | AKM_EAP)):
            return True
        return set(rsn.pairwise) == {CIPHER_TKIP}
    if mode == "WPA3-transition":
        return not (akms & AKM_SAE) or not rsn.mfpc
    if mode == "WPA3":
        return not (akms & AKM_SAE) or bool(akms & AKM_PSK) or not rsn.mfpr
    raise ValueError(f"unknown security mode {mode}")


def is_harmful_downgrade(rsn: Optional[RsnInfo], privacy: bool, mode: str) -> bool:
    """Security weak enough that a home device joining it is harmed: open (or WEP) in any home, TKIP only,
    or anything without SAE when the home is WPA3-only. In a transition-mode home a WPA2 advert alone
    is not enough, because that is what an ordinary same-name neighbour advertises."""
    if rsn is None:
        return True
    if set(rsn.pairwise) == {CIPHER_TKIP}:
        return True
    if mode == "WPA3":
        return not (set(rsn.akms) & AKM_SAE)
    if mode == "WPA2":
        return is_weaker(rsn, privacy, mode)
    return False


# ---------------------------------------------------------------- sequence numbers

def seq_step(prev: int, cur: int) -> int:
    """Forward distance from prev to cur in the 12-bit sequence space."""
    return (cur - prev) % 4096


# ---------------------------------------------------------------- statistics

def median(xs: Sequence[float]) -> float:
    s = sorted(xs)
    n = len(s)
    if n == 0:
        return float("nan")
    m = n // 2
    return float(s[m]) if n % 2 else (s[m - 1] + s[m]) / 2.0


def mad(xs: Sequence[float]) -> float:
    """Median absolute deviation (not scaled)."""
    if not xs:
        return float("nan")
    m = median(xs)
    return median([abs(x - m) for x in xs])


def robust_sigma(xs: Sequence[float]) -> float:
    return 1.4826 * mad(xs)


def linfit(xs: Sequence[float], ys: Sequence[float]) -> tuple[float, float]:
    """Least-squares line y = a + b x. Returns (a, b)."""
    n = len(xs)
    if n < 2:
        return (float(ys[0]) if n else 0.0), 0.0
    mx = sum(xs) / n
    my = sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        return my, 0.0
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    b = sxy / sxx
    return my - b * mx, b


def clock_skew_ppm(rx_times_s: Sequence[float], tsf_us: Sequence[float]) -> float:
    """Clock skew of a transmitter in ppm: slope of its TSF against receive time, minus one."""
    if len(rx_times_s) < 2:
        return float("nan")
    t0, s0 = rx_times_s[0], tsf_us[0]
    xs = [t - t0 for t in rx_times_s]
    ys = [(s - s0) / 1e6 for s in tsf_us]
    _, b = linfit(xs, ys)
    return (b - 1.0) * 1e6


def interval_jitter_ms(times_s: Sequence[float], nominal_ms: float) -> float:
    """Standard deviation of beacon inter-arrival error, allowing for missed beacons."""
    errs = []
    for a, b in zip(times_s, times_s[1:]):
        d = (b - a) * 1000.0
        k = max(1, round(d / nominal_ms))
        errs.append(d - k * nominal_ms)
    if len(errs) < 2:
        return 0.0
    m = sum(errs) / len(errs)
    return math.sqrt(sum((e - m) ** 2 for e in errs) / (len(errs) - 1))


def alternations(labels: Sequence[bool]) -> int:
    """Number of label changes in a time-ordered sequence."""
    return sum(1 for a, b in zip(labels, labels[1:]) if a != b)


@dataclass(frozen=True)
class Interleave:
    n_out: int
    n_in: int
    alternations: int
    isolated: float          # share of outliers whose previous frame is an inlier
    neighbour_in_dev: float  # median |deviation| of inliers next to an outlier


def interleave_stats(devs: Sequence[float], tau: float) -> Interleave:
    """Two interleaved populations or one moving population?

    `devs` are time-ordered deviations from the learned value (absolute or signed).
    A second transmitter shows up as isolated outliers between inliers that sit
    near the learned value. A person or a door shows up as a contiguous run of
    outliers, or as frames flickering around the threshold.
    """
    out = [abs(d) > tau for d in devs]
    n_out = sum(out)
    n = len(out)
    if n_out == 0:
        return Interleave(0, n, 0, 0.0, 0.0)
    iso = sum(1 for i in range(1, n) if out[i] and not out[i - 1]) / n_out
    nb = [abs(devs[j]) for i in range(n) if out[i] for j in (i - 1, i + 1) if 0 <= j < n and not out[j]]
    return Interleave(n_out, n - n_out, alternations(out), iso, median(nb) if nb else float("inf"))


def sustained_start(times: Sequence[float], max_gap: float = 3.0) -> float:
    """Start of the latest sustained run of suspicious frames (no gap longer than max_gap).

    Used for "first suspicious frame": an isolated outlier long before the run (a person walking
    past, a lost frame) is not counted as the start of the attack."""
    if not times:
        return float("nan")
    start = times[-1]
    for a, b in zip(reversed(times[:-1]), reversed(times[1:])):
        if b - a > max_gap:
            break
        start = a
    return start


_STATIC_CACHE: dict[bytes, dict] = {}


def static_elements(blob: bytes) -> dict:
    """The elements a router model sends unchanged: {element key: body}. Leaves out dynamic and
    channel- or SSID-dependent elements, and the RSN element (security is compared separately)."""
    hit = _STATIC_CACHE.get(blob)
    if hit is not None:
        return hit
    out = {}
    for eid, body in walk_ies(blob):
        if eid in DYNAMIC_IDS or eid in VOLATILE_CONTENT_IDS or eid == 48:
            continue
        if eid == 255 and body:
            if body[0] in DYNAMIC_EXT_IDS or body[0] in VOLATILE_EXT_IDS:
                continue
            key = f"255.{body[0]}"
        elif eid == 221 and len(body) >= 4:
            key = f"221.{body[:3].hex()}.{body[3]}"
        else:
            key = str(eid)
        out.setdefault(key, body)
    if len(_STATIC_CACHE) >= _CACHE_MAX:
        _STATIC_CACHE.clear()
    _STATIC_CACHE[blob] = out
    return out


def copy_fraction(home: dict, other: dict) -> tuple[int, int]:
    """(identical, total): how many of the home access point's static elements the other transmitter
    sends byte for byte, and how many there are. Extra elements the other one sends count against it."""
    if not home:
        return 0, 0
    same = sum(1 for k, v in home.items() if other.get(k) == v)
    total = len(set(home) | set(other))
    return same, total
