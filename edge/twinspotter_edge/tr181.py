"""Ready and notices from the TR-181 data model, without a capture.

An ISP controller already reads the gateway's TR-181 Device:2 data model over TR-369 (USP). Two parts of that model
carry enough for TwinSpotter's Ready audit and its notice tier:

* the frame body of each client's most recent (re)association request, which the existing association-request
  parser (`readiness.py`) reads exactly as it reads a captured frame; and
* the results of a neighbouring-network scan (SSID, BSSID, signal strength, security mode, encryption).

This module turns a snapshot of those parameters into contract events: one `readiness_report`, a notice
(`twin_detected`, severity `warning`, `bssid_cloned` false, check `new_same_ssid_bssid`) per BSSID that advertises
the home's network name and is not the home's. When that network offers security weak enough to harm a home
device, the notice also carries an `rsn_downgrade` evidence item (weight `w_rsn`, 0.7), as the frame path's notice
does.

TR-181 data alone never raises an alarm. A scan result is a summary of beacons, not the frames: the frame-level twin
checks (sequence numbers, clocks, signal geometry, element copies), spoofed deauthentication and client capture all
need the container on the gateway, and nothing here replaces them. On the evaluated frame path a harmful-security
advert on its own (`rsn_downgrade`, 0.7) stays below the alarm thresholds (`theta_alarm` 0.75, `theta_downgrade`
0.8) and needs a second item of evidence, which a scan cannot supply; so the two paths agree on a notice.

Data model
----------
TR-181 Issue 2 Amendment 22, root data model `Device:2.22` (published 2026-11-09). Names, types and enumerations
were checked against the USP full XML `tr-181-2-22-0-usp-full.xml`
(https://github.com/BroadbandForum/usp-data-models, served at https://usp-data-models.broadband-forum.org/) and the
component sources in https://github.com/BroadbandForum/device-data-model (`device2/tr-181-2-wifi-*.xml`, tag
v2.21.0, where the same objects already exist). Parameters read:

* `Device.WiFi.SSID.{i}.SSID`, `.BSSID`, `.MACAddress`, `.Enable`
* `Device.WiFi.AccessPoint.{i}.SSIDReference`, `.Enable`
* `Device.WiFi.AccessPoint.{i}.Security.ModeEnabled` (enumeration from `ModesSupported`), `.MFPConfig`
  (`Disabled`, `Optional`, `Required`), `.TransitionDisableIndication` (boolean, since 2.16)
* `Device.WiFi.DataElements.Network.Device.{i}.Radio.{i}.BSS.{i}.BSSID`, `.SSID`
* `Device.WiFi.DataElements.Network.Device.{i}.Radio.{i}.BSS.{i}.STA.{i}.MACAddress`, `.ClientCapabilities`
  (base64: "the frame body of the most recently received (Re)Association Request frame from this client", since 2.15)
* `Device.WiFi.NeighboringWiFiDiagnostic()` output (USP command, since 2.12): `Status`, `Result.{i}.SSID`,
  `.BSSID`, `.SignalStrength` (dBm), `.SecurityModeEnabled`, `.EncryptionMode` (list of `TKIP`, `AES`). The CWMP
  form of the same results, object `Device.WiFi.NeighboringWiFiDiagnostic.Result.{i}.`, is read the same way.

Security modes. `ModeEnabled` maps to the contract's `security_mode` as follows; anything else (`None`, `WEP-64`,
`WEP-128`, `WPA-Personal`, `OWE`, the Enterprise modes) has no contract value, and the home configuration's
`security_mode` is used if present, otherwise no readiness report is produced.

    WPA2-Personal, WPA-WPA2-Personal     -> WPA2
    WPA3-Personal-Transition             -> WPA3-transition   (the spec: "the same as WPA2-PSK-WPA3-SAE")
    WPA3-Personal-Compatibility          -> WPA3-transition   (WPA2-PSK plus SAE through RSN Override; closest)
    WPA3-Personal                        -> WPA3

Input forms (all give the same flat `{"Device.WiFi....": value}` map):

* flat parameter map, as a USP Get response lists it;
* nested objects (`{"Device": {"WiFi": {"SSID": {"1": {...}}}}}`; a list stands for instances 1, 2, ...);
* a USP GetResp body (`requested_path_results[].resolved_path_results[]`);
* `NeighboringWiFiDiagnostic()` output arguments under the key `Device.WiFi.NeighboringWiFiDiagnostic()`, with
  relative keys (`Result.1.SSID`) as a USP OperateResp returns them.

An optional top-level `collected_at` (ISO 8601 UTC or epoch seconds) is the snapshot time; it sets the event
timestamps (and so the deterministic event IDs). Without it, the current time is used.

Status: tested only on hand-made snapshots (`edge/tests/fixtures/tr181/`), never against a real controller or USP
agent. Whether a given gateway populates `ClientCapabilities` and offers `NeighboringWiFiDiagnostic()` to an
operator controller is not verified.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from . import events as E
from . import features as F
from .capture import Frame, walk_ies
from .consensus import attacker_fingerprint
from .params import Params
from .readiness import ReadinessCollector

DATA_MODEL = "Device:2.22"

MODE_TO_CONTRACT = {
    "WPA2-Personal": "WPA2",
    "WPA-WPA2-Personal": "WPA2",
    "WPA3-Personal-Transition": "WPA3-transition",
    "WPA3-Personal-Compatibility": "WPA3-transition",
    "WPA3-Personal": "WPA3",
}

# NeighboringWiFiDiagnostic Result.{i}.SecurityModeEnabled -> (security label, AKM suites it stands for).
# AKMs None: no RSN element (open, WEP, or WPA version 1), which the frame path treats the same way.
SCAN_SECURITY = {
    "None": ("OPEN", None),
    "WEP": ("WEP", None),
    "WPA": ("WPA-PSK", None),
    "WPA-Enterprise": ("WPA-Enterprise", None),
    "WPA2": ("WPA2-PSK", (2,)),
    "WPA-WPA2": ("WPA2-PSK", (2,)),
    "WPA2-Enterprise": ("WPA2-Enterprise", (1,)),
    "WPA-WPA2-Enterprise": ("WPA2-Enterprise", (1,)),
    "WPA3-SAE": ("WPA3-SAE", (8,)),
    "WPA2-PSK-WPA3-SAE": ("WPA2-PSK/WPA3-SAE", (2, 8)),
    "WPA3-Enterprise": ("WPA3-Enterprise", (5,)),
    "OWE": ("OWE", (18,)),
    "WPA2-PSK-WPA3-SAE-RSNO": ("WPA2-PSK/WPA3-SAE", (2, 8)),   # compatibility mode: SAE through RSN Override
}
ENCRYPTION = {"TKIP": F.CIPHER_TKIP, "AES": F.CIPHER_CCMP}

_SCAN = "Device.WiFi.NeighboringWiFiDiagnostic."
_RE_SSID = re.compile(r"^Device\.WiFi\.SSID\.(\d+)\.(\w+)$")
_RE_AP = re.compile(r"^Device\.WiFi\.AccessPoint\.(\d+)\.((?:Security\.)?\w+)$")
_RE_BSS = re.compile(r"^Device\.WiFi\.DataElements\.Network\.Device\.(\d+)\.Radio\.(\d+)\.BSS\.(\d+)\.(\w+)$")
_RE_STA = re.compile(r"^Device\.WiFi\.DataElements\.Network\.Device\.(\d+)\.Radio\.(\d+)\.BSS\.(\d+)\.STA\.(\d+)\.(\w+)$")
_RE_SCAN = re.compile(r"^Device\.WiFi\.NeighboringWiFiDiagnostic\.Result\.(\d+)\.(\w+)$")
_HEX = re.compile(r"^(?:[0-9a-fA-F]{2})+$")


# ------------------------------------------------------------------ snapshot input

def _join(prefix: str, key: str) -> str:
    key = str(key)
    return f"{prefix}.{key}" if prefix else key


def _flatten(node: Any, prefix: str, out: dict) -> None:
    if isinstance(node, dict):
        for k, v in node.items():
            _flatten(v, _join(prefix, str(k).rstrip(".")), out)
    elif isinstance(node, list) and prefix and any(isinstance(v, (dict, list)) for v in node):
        for i, v in enumerate(node, 1):     # instances 1, 2, ...; a list of plain values is a list-valued parameter
            _flatten(v, _join(prefix, str(i)), out)
    else:
        out[prefix] = node


def _normalise(path: str) -> str:
    # USP command output and CWMP diagnostic object name the same results
    return path.replace("NeighboringWiFiDiagnostic().", "NeighboringWiFiDiagnostic.")


def flatten(doc: Any) -> dict:
    """Any accepted input form -> `{"Device.WiFi....": value}`. Keys outside `Device.` are dropped."""
    out: dict = {}
    if isinstance(doc, dict) and "requested_path_results" in doc:
        for req in doc["requested_path_results"] or []:
            for res in req.get("resolved_path_results") or []:
                base = str(res.get("resolved_path", "")).rstrip(".")
                _flatten(res.get("result_params") or {}, base, out)
    else:
        _flatten(doc, "", out)
    return {_normalise(k): v for k, v in out.items() if k.startswith("Device.")}


def _parse_time(v: Any) -> Optional[float]:
    if v is None:
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    s = str(v).strip()
    try:
        return float(s)
    except ValueError:
        pass
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc).timestamp()


@dataclass
class Snapshot:
    params: dict
    t: float


def load_snapshot(src: Any) -> Snapshot:
    """A path to a JSON file, or an already parsed document."""
    if isinstance(src, (str, os.PathLike)):
        with open(src) as f:
            src = json.load(f)
    t = _parse_time(src.get("collected_at")) if isinstance(src, dict) else None
    return Snapshot(flatten(src), t if t is not None else time.time())


# ------------------------------------------------------------------ helpers

def contract_mode(mode_enabled: Optional[str]) -> Optional[str]:
    """`AccessPoint.{i}.Security.ModeEnabled` -> contract `security_mode`, or None when it has no contract value."""
    return MODE_TO_CONTRACT.get(str(mode_enabled)) if mode_enabled is not None else None


def _mac(v: Any) -> str:
    return str(v or "").strip().lower()


def _bool(v: Any) -> Optional[bool]:
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    return True if s in ("true", "1") else False if s in ("false", "0") else None


def _list(v: Any) -> list:
    if v is None:
        return []
    if isinstance(v, list):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in str(v).split(",") if x.strip()]


def _int(v: Any) -> Optional[int]:
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _table(params: dict, rx: re.Pattern) -> dict:
    out: dict = {}
    for k, v in params.items():
        m = rx.match(k)
        if m:
            *idx, name = m.groups()
            out.setdefault(tuple(int(i) for i in idx), {})[name] = v
    return dict(sorted(out.items()))


def scan_security(row: dict, home_mode: Optional[str]) -> tuple[str, str, bool]:
    """(label, description, harmful) for one scan result. Harmful uses the frame path's rule
    (`features.is_harmful_downgrade`): open, WEP or no RSN at all, TKIP only, or no SAE when the home is WPA3-only.
    With the home's mode unknown, only the first two count."""
    raw = str(row.get("SecurityModeEnabled", ""))
    if raw not in SCAN_SECURITY:
        return (raw or "UNKNOWN"), (raw or "unknown security"), False
    label, akms = SCAN_SECURITY[raw]
    if akms is None:
        rsn = None
        desc = label
    else:
        pairwise = tuple(sorted({ENCRYPTION[e] for e in _list(row.get("EncryptionMode")) if e in ENCRYPTION})) or \
            (F.CIPHER_CCMP,)
        rsn = F.RsnInfo(1, F.CIPHER_CCMP, pairwise, akms, False, False)
        desc = label + (", TKIP only" if pairwise == (F.CIPHER_TKIP,) else "")
    harmful = F.is_harmful_downgrade(rsn, label != "OPEN", home_mode or "WPA2")
    return label, desc, harmful


def decode_client_capabilities(value: Any, ssid: Optional[str] = None) -> tuple[str, int, bytes]:
    """`ClientCapabilities` -> (frame kind, capability field, element blob).

    TR-181 types the parameter as base64; a hex string is accepted too. The value does not say whether the body is
    an association request (4 fixed bytes) or a reassociation request (10), so both are tried: the element list
    must start with the SSID element and end exactly at the end of the body, and if `ssid` is given, an SSID element
    carrying it decides between the two."""
    s = re.sub(r"\s+", "", str(value or ""))
    bodies = []
    try:
        bodies.append(base64.b64decode(s, validate=True))
    except (binascii.Error, ValueError):
        pass
    if _HEX.match(s):
        bodies.append(bytes.fromhex(s))
    fits = []
    for body in bodies:
        for kind, fixed in (("assoc_req", 4), ("reassoc_req", 10)):
            blob = body[fixed:]
            ies = walk_ies(blob)
            if not ies or ies[0][0] != 0 or sum(2 + len(b) for _, b in ies) != len(blob):
                continue
            named = ssid is not None and ies[0][1] == ssid.encode()
            fits.append((not named, len(fits), kind, int.from_bytes(body[:2], "little"), blob))
    if not fits:
        raise ValueError("not a (re)association request body")
    _, _, kind, cap, blob = min(fits)
    return kind, cap, blob


# ------------------------------------------------------------------ view of a snapshot

class Tr181View:
    """The parts of a flat parameter map this module reads."""

    def __init__(self, params: dict):
        self.params = params
        self.ssids = _table(params, _RE_SSID)
        self.aps = _table(params, _RE_AP)
        self.bss = _table(params, _RE_BSS)
        self.sta = _table(params, _RE_STA)

    def _ssid_of(self, ap: dict) -> Optional[dict]:
        ref = str(ap.get("SSIDReference") or "").rstrip(".")
        m = re.match(r"^Device\.WiFi\.SSID\.(\d+)$", ref)
        return self.ssids.get((int(m.group(1)),)) if m else None

    def main_access_point(self, ssid: Optional[str]) -> tuple[Optional[str], Optional[dict]]:
        """(home SSID, its access point). The configured SSID decides; without one, the first enabled access point."""
        for _, ap in self.aps.items():
            s = self._ssid_of(ap)
            if s is None or _bool(ap.get("Enable")) is False:
                continue
            if ssid is None or s.get("SSID") == ssid:
                return s.get("SSID"), ap
        return ssid, None

    def own_bssids(self) -> set:
        out = set()
        for s in self.ssids.values():
            out.update(_mac(s.get(k)) for k in ("BSSID", "MACAddress") if s.get(k))
        out.update(_mac(b.get("BSSID")) for b in self.bss.values() if b.get("BSSID"))
        return out

    def stations(self) -> list[dict]:
        out = []
        for (d, r, b, _), sta in self.sta.items():
            bss = self.bss.get((d, r, b), {})
            out.append({"MACAddress": _mac(sta.get("MACAddress")), "ClientCapabilities": sta.get("ClientCapabilities"),
                        "bssid": _mac(bss.get("BSSID")), "ssid": bss.get("SSID")})
        return out

    def scan_status(self) -> Optional[str]:
        v = self.params.get(_SCAN + "Status")
        return None if v is None else str(v)

    def scan_rows(self) -> list[dict]:
        rows = []
        for _, r in _table(self.params, _RE_SCAN).items():
            r = dict(r)
            r["BSSID"] = _mac(r.get("BSSID"))
            rows.append(r)
        return rows


# ------------------------------------------------------------------ notice state

@dataclass
class NoticeState:
    """BSSIDs that already raised their notice, kept between snapshots (once per BSSID per home, ever,
    as on the frame path), and BSSIDs recorded with `learn`."""
    path: Optional[str]
    home_id: str
    noticed: set = field(default_factory=set)
    learned: set = field(default_factory=set)

    @classmethod
    def load(cls, path: Any, home_id: str) -> "NoticeState":
        path = os.fspath(path) if path is not None else None
        st = cls(path, home_id)
        if path and os.path.exists(path):
            with open(path) as f:
                d = json.load(f)
            if d.get("home_id") != home_id:
                raise ValueError(f"state file {path} belongs to {d.get('home_id')!r}, not {home_id!r}")
            st.noticed, st.learned = (set(d.get(k) or []) for k in ("noticed", "learned"))
        return st

    def save(self) -> None:
        if not self.path:
            return
        d = {"home_id": self.home_id, "noticed": sorted(self.noticed), "learned": sorted(self.learned),
             "updated_at": E.iso_ts(time.time())}
        tmp = f"{self.path}.tmp"
        with open(tmp, "w") as f:
            json.dump(d, f, indent=1)
            f.write("\n")
        os.replace(tmp, self.path)


# ------------------------------------------------------------------ events

@dataclass
class Tr181Result:
    events: list
    summary: dict


def _gateway_witness(home: dict) -> str:
    aps = home.get("aps") or []
    gw = next((a for a in aps if a.get("role") == "gateway"), aps[0] if aps else None)
    return gw["witness_id"] if gw else "gw"


def _plan_done(plan: list, mfp: Optional[str], tdi: Optional[bool]) -> list:
    """Drop plan steps the data model shows are already done, and renumber."""
    done = set()
    if mfp == "Required":
        done.add("require_pmf")
    if tdi is True:
        done.add("enable_transition_disable")
    kept = [p for p in plan if p["action"] not in done]
    return [{"step": i, "action": p["action"], "detail": p["detail"]} for i, p in enumerate(kept, 1)]


def from_snapshot(home: dict, snap: Snapshot, state: Optional[NoticeState] = None, P: Optional[Params] = None,
                  learn: bool = False) -> Tr181Result:
    """Contract events from one TR-181 snapshot of one home.

    `home` is the home configuration the frame path reads (`home_id`, `building_id`, optional `ssid`,
    `security_mode`, `aps`, `known_neighbours`); what the snapshot says about the SSID, BSSIDs and security mode
    is added to it. `state` carries notices across snapshots; `learn` records the same-SSID networks in this scan as
    already present (like the frame path's learning window) and raises nothing for them."""
    P = P or Params()
    view = Tr181View(snap.params)
    state = state or NoticeState(None, home["home_id"])
    t = snap.t
    summary: dict = {"data_model": DATA_MODEL, "ts": E.iso_ts(t)}

    ssid, ap = view.main_access_point(home.get("ssid"))
    if ssid is None:
        raise ValueError("no home SSID: set `ssid` in the home configuration or include Device.WiFi.SSID and "
                         "Device.WiFi.AccessPoint in the snapshot")
    sec = {k.split(".", 1)[1]: v for k, v in (ap or {}).items() if k.startswith("Security.")}
    mode_enabled = sec.get("ModeEnabled")
    mode = contract_mode(mode_enabled)
    mode_source = "data model" if mode else None
    if mode is None and home.get("security_mode") in E.SECURITY_MODES:
        mode, mode_source = home["security_mode"], "home configuration"
    mfp, tdi = sec.get("MFPConfig"), _bool(sec.get("TransitionDisableIndication"))
    own = view.own_bssids() | {_mac(a["bssid"]) for a in home.get("aps") or [] if a.get("bssid")}
    known = {_mac(b) for b in home.get("known_neighbours") or []}
    wid = _gateway_witness(home)
    h = dict(home, ssid=ssid, security_mode=mode)
    summary.update({"ssid": ssid, "mode_enabled": mode_enabled, "security_mode": mode, "mode_source": mode_source,
                    "mfp_config": mfp, "transition_disable": tdi, "home_bssids": sorted(own)})
    events: list = []

    # ---- Ready: each station's association request body through the frame path's parser
    col = ReadinessCollector(h)
    skipped = []
    n_sta = 0
    for sta in view.stations():
        if sta["ssid"] is not None and sta["ssid"] != ssid:
            continue        # another network of the gateway (IoT, guest): not part of this migration
        mac = sta["MACAddress"]
        if not mac or sta["ClientCapabilities"] in (None, ""):
            skipped.append({"mac": mac, "reason": "no MACAddress or no ClientCapabilities"})
            continue
        try:
            kind, cap, blob = decode_client_capabilities(sta["ClientCapabilities"], ssid)
        except ValueError as e:
            skipped.append({"mac": mac, "reason": str(e)})
            continue
        f = Frame()
        f.witness_id, f.t, f.kind, f.cap = wid, t, kind, cap
        f.addr1 = f.addr3 = sta["bssid"] or None
        f.addr2 = mac
        f.ie_blob = blob
        col.observe(f)
        n_sta += 1
    summary["stations"] = n_sta
    summary["sta_skipped"] = skipped
    if mode is None:
        summary["readiness"] = (f"skipped: ModeEnabled {mode_enabled!r} has no contract security mode and the home "
                                "configuration gives none")
    else:
        rep = col.report()
        rep["plan"] = _plan_done(rep["plan"], mfp, tdi)
        events.append(E.readiness_event(h, t, **rep))
        summary["readiness"] = f"{len(rep['devices'])} devices, home score {rep['home_score']}"

    # ---- notices from the neighbour scan (never an alarm: see the module docstring)
    status = view.scan_status()
    rows = view.scan_rows()
    summary["notices"] = 0
    summary["weak_home_bssids"] = []
    if status is not None and status != "Complete":
        summary["scan"] = f"ignored: NeighboringWiFiDiagnostic Status {status!r} (results are indeterminate)"
        rows = []
    else:
        summary["scan"] = f"{len(rows)} results"
    for r in rows:
        bssid = r["BSSID"]
        if r.get("SSID") != ssid or not bssid or bssid in known:
            continue
        if learn:
            if bssid not in own:
                state.learned.add(bssid)
            continue
        if bssid in state.learned:
            continue
        sig = _int(r.get("SignalStrength"))
        label, desc, harmful = scan_security(r, mode)
        if bssid in own:
            if harmful:     # a home BSSID with weak security in a scan: logged only, no event from scan data alone
                summary["weak_home_bssids"].append({"bssid": bssid, "security": desc, "signal_dbm": sig})
            continue
        if bssid in state.noticed or sig is None or sig < P.notice_rssi_min:
            continue
        ev = [{"check": "new_same_ssid_bssid", "witness_id": wid,
               "observed": f"home SSID from a new BSSID at {sig} dBm in a neighbouring-network scan",
               "expected": "home SSID only from the home's access points and known neighbours",
               "weight": P.w_new}]
        if harmful and sig >= P.imp_rssi_min:
            # context for the operator, as on the frame path (whose gated evidence counts from `imp_rssi_min`)
            ev.append({"check": "rsn_downgrade", "witness_id": wid,
                       "observed": f"{desc} in a neighbouring-network scan at {sig} dBm",
                       "expected": F.expected_security(mode) if mode else "home security", "weight": P.w_rsn})
        events.append(E.incident_event(
            h, "twin_detected", t=t, ssid=ssid, subject_bssid=bssid, bssid_cloned=False, score=P.w_new,
            witnesses_total=1, witnesses_heard=[wid], evidence=ev,
            attacker_fp=attacker_fingerprint(None, label, bssid, False), time_to_detect_ms=0,
            advertised_security=label, client_id=None, severity="warning"))
        state.noticed.add(bssid)
        summary["notices"] += 1
    return Tr181Result(events, summary)
