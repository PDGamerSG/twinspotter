"""Write the hand-made TR-181 snapshots in `edge/tests/fixtures/tr181/`.

    python edge/scripts/make_tr181_fixtures.py

The `ClientCapabilities` values are association request bodies built with the simulator's own builders
(`twinspotter_sim.devices.assoc_elements`, `client_choice`, `twinspotter_sim.frames.assoc_template`), so each client
matches a known device profile and the readiness verdicts can be checked against it. Everything else (addresses,
neighbouring networks, signal levels) is made up to look like a gateway's USP data model for a flat in a block of
flats. These are not captures of a real controller or USP agent.

Files:

* `home.json`: the home configuration (same shape as the frame path's).
* `clients.json`: client address -> simulator device profile key (test oracle).
* `snapshot_home.json`: flat parameter map. WPA3-Personal-Transition home with a mesh node and an IoT network,
  mixed clients, and a neighbour scan with no unknown same-SSID network.
* `snapshot_neighbour.json`: nested object form. Same home; the scan now has a new same-SSID BSSID (WPA3 transition,
  like the home), which is a notice.
* `snapshot_open_copy.json`: flat parameters plus the `NeighboringWiFiDiagnostic()` output arguments as a USP
  Operate response returns them (relative `Result.{i}.` keys). The scan also has an open network with the home
  SSID: a notice that carries the downgrade evidence (TR-181 data alone never raises an alarm).
"""
from __future__ import annotations

import base64
import json
import os
import sys

from twinspotter_sim import devices as D
from twinspotter_sim.frames import assoc_template

OUT = os.path.join(os.path.dirname(__file__), "..", "tests", "fixtures", "tr181")

SSID, IOT_SSID = "Sharma_Home", "Sharma_IoT"
GW_MAIN, NODE_MAIN, GW_IOT = "a4:91:b1:22:33:44", "a4:91:b1:22:33:45", "a4:91:b1:22:33:46"
KNOWN_NEIGHBOUR = "f4:f2:6d:51:22:01"       # the family upstairs, same network name, confirmed earlier
NEW_NEIGHBOUR = "50:c7:bf:6e:01:9a"
OPEN_COPY = "00:c0:ca:5d:7e:21"

HOME = {"home_id": "home-0042", "building_id": "bldg-07", "ssid": SSID,
        "aps": [{"witness_id": "gw", "bssid": GW_MAIN, "role": "gateway"},
                {"witness_id": "node-1", "bssid": NODE_MAIN, "role": "mesh_node"}],
        "known_neighbours": [KNOWN_NEIGHBOUR]}

# (address, profile key, BSSID it is associated with, reassociation)
CLIENTS = [
    ("8c:79:f5:3a:10:01", "phone_w7", GW_MAIN, False),
    ("f0:9e:4a:3a:10:02", "laptop_ax201", GW_MAIN, False),
    ("da:4f:2e:3a:10:03", "phone_private_w6", NODE_MAIN, False),
    ("24:0a:c4:3a:10:04", "smart_plug", NODE_MAIN, False),
    ("68:57:2d:3a:10:05", "ip_camera", GW_MAIN, False),
    ("9c:b2:e8:3a:10:06", "smart_tv_w5", GW_MAIN, False),
    ("70:5a:0f:3a:10:07", "tablet_w6", NODE_MAIN, True),     # roamed from the gateway to the mesh node
    ("44:65:0d:3a:10:08", "speaker_w5", GW_MAIN, False),
]
IOT_CLIENTS = [("3c:52:82:3a:10:09", "printer", GW_IOT, False)]

# what the home's main network offers: WPA3 transition with SAE-EXT-KEY and GCMP-256 (sim's ap_rsn, sae_ext=True)
MAIN_OFFER = ((2, 8, 24), (4, 9))
IOT_OFFER = ((2,), (4,))

T = "2026-12-11T14:30:00Z"

# neighbouring-network scan rows common to all three snapshots
BASE_SCAN = [
    dict(SSID="Gupta_WiFi", BSSID="3c:84:6a:12:34:56", Channel=36, SignalStrength=-62,
         SecurityModeEnabled="WPA2-PSK-WPA3-SAE", EncryptionMode="AES", OperatingFrequencyBand="5GHz"),
    dict(SSID="JioFiber-7A2c", BSSID="d8:07:b6:0a:7a:2c", Channel=44, SignalStrength=-74,
         SecurityModeEnabled="WPA2", EncryptionMode="AES", OperatingFrequencyBand="5GHz"),
    dict(SSID=SSID, BSSID=NODE_MAIN, Channel=36, SignalStrength=-55,             # the home's own mesh node
         SecurityModeEnabled="WPA2-PSK-WPA3-SAE", EncryptionMode="AES", OperatingFrequencyBand="5GHz"),
    dict(SSID=SSID, BSSID=KNOWN_NEIGHBOUR, Channel=149, SignalStrength=-71,      # known neighbour, same name
         SecurityModeEnabled="WPA2", EncryptionMode="AES", OperatingFrequencyBand="5GHz"),
    dict(SSID=SSID, BSSID="b0:be:76:90:11:e4", Channel=157, SignalStrength=-86,  # same name, below the notice gate
         SecurityModeEnabled="WPA2", EncryptionMode="AES", OperatingFrequencyBand="5GHz"),
    dict(SSID="ACT_Fibernet", BSSID="c0:06:c3:44:21:08", Channel=6, SignalStrength=-80,
         SecurityModeEnabled="WPA2", EncryptionMode="TKIP,AES", OperatingFrequencyBand="2.4GHz"),
]
NEW_ROW = dict(SSID=SSID, BSSID=NEW_NEIGHBOUR, Channel=153, SignalStrength=-64,
               SecurityModeEnabled="WPA2-PSK-WPA3-SAE", EncryptionMode="AES", OperatingFrequencyBand="5GHz")
OPEN_ROW = dict(SSID=SSID, BSSID=OPEN_COPY, Channel=36, SignalStrength=-58,
                SecurityModeEnabled="None", EncryptionMode="", OperatingFrequencyBand="5GHz")


def assoc_body(mac: str, key: str, bssid: str, ssid: str, offer: tuple, reassoc: bool) -> bytes:
    """Frame body of the (re)association request this client sends: what TR-181 puts in ClientCapabilities."""
    prof = D.PROFILES_BY_KEY[key]
    akm, pairwise = D.client_choice(prof, *offer)
    tpl = assoc_template(mac, bssid, D.assoc_elements(prof, ssid, akm, pairwise), reassoc=reassoc)
    return tpl.tail      # everything after the 24-byte MAC header: fixed fields, then elements


def b64(b: bytes) -> str:
    return base64.b64encode(b).decode()


def device_params() -> dict:
    p: dict = {}
    w = "Device.WiFi."
    p[w + "SSID.1.Enable"] = True
    p[w + "SSID.1.SSID"] = SSID
    p[w + "SSID.1.BSSID"] = GW_MAIN.upper()
    p[w + "SSID.1.MACAddress"] = GW_MAIN.upper()
    p[w + "SSID.2.Enable"] = True
    p[w + "SSID.2.SSID"] = IOT_SSID
    p[w + "SSID.2.BSSID"] = GW_IOT.upper()
    p[w + "SSID.2.MACAddress"] = GW_IOT.upper()
    p[w + "AccessPoint.1.Enable"] = True
    p[w + "AccessPoint.1.SSIDReference"] = "Device.WiFi.SSID.1"
    p[w + "AccessPoint.1.Security.ModeEnabled"] = "WPA3-Personal-Transition"
    p[w + "AccessPoint.1.Security.MFPConfig"] = "Optional"
    p[w + "AccessPoint.1.Security.TransitionDisableIndication"] = False
    p[w + "AccessPoint.2.Enable"] = True
    p[w + "AccessPoint.2.SSIDReference"] = "Device.WiFi.SSID.2"
    p[w + "AccessPoint.2.Security.ModeEnabled"] = "WPA2-Personal"
    p[w + "AccessPoint.2.Security.MFPConfig"] = "Disabled"
    # Data Elements: device 1 is the gateway (main and IoT BSS), device 2 the mesh node
    bss = {(1, 1): (GW_MAIN, SSID, MAIN_OFFER), (1, 2): (GW_IOT, IOT_SSID, IOT_OFFER), (2, 1): (NODE_MAIN, SSID, MAIN_OFFER)}
    n_sta: dict = {}
    for (dev, b), (bssid, ssid, _) in bss.items():
        pre = f"{w}DataElements.Network.Device.{dev}.Radio.1.BSS.{b}."
        p[pre + "BSSID"] = bssid.upper()
        p[pre + "SSID"] = ssid
    for mac, key, bssid, reassoc in CLIENTS + IOT_CLIENTS:
        (dev, b), (_, ssid, offer) = next((k, v) for k, v in bss.items() if v[0] == bssid)
        i = n_sta[(dev, b)] = n_sta.get((dev, b), 0) + 1
        pre = f"{w}DataElements.Network.Device.{dev}.Radio.1.BSS.{b}.STA.{i}."
        p[pre + "MACAddress"] = mac.upper()
        p[pre + "ClientCapabilities"] = b64(assoc_body(mac, key, bssid, ssid, offer, reassoc))
    return p


def scan_params(rows: list, prefix: str = "Device.WiFi.NeighboringWiFiDiagnostic.") -> dict:
    p = {prefix + "Status": "Complete", prefix + "ResultNumberOfEntries": len(rows)}
    for i, r in enumerate(rows, 1):
        for k, v in r.items():
            p[f"{prefix}Result.{i}.{k}"] = v.upper() if k == "BSSID" else v
        p[f"{prefix}Result.{i}.Radio"] = "Device.WiFi.Radio.2" if r["OperatingFrequencyBand"] == "5GHz" else \
            "Device.WiFi.Radio.1"
        p[f"{prefix}Result.{i}.Mode"] = "Infrastructure"
    return p


def nest(flat: dict) -> dict:
    out: dict = {}
    for path, v in flat.items():
        parts = path.split(".")
        node = out
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = v
    return out


def write(name: str, obj) -> None:
    with open(os.path.join(OUT, name), "w") as f:
        json.dump(obj, f, indent=1, sort_keys=False)
        f.write("\n")


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    write("home.json", HOME)
    write("clients.json", {mac: key for mac, key, _, _ in CLIENTS + IOT_CLIENTS})
    dev = device_params()

    snap1 = {"collected_at": T}
    snap1.update(dev)
    snap1.update(scan_params(BASE_SCAN))
    write("snapshot_home.json", snap1)

    snap2 = nest({**dev, **scan_params(BASE_SCAN + [NEW_ROW])})
    snap2["collected_at"] = "2026-12-11T15:30:00Z"
    write("snapshot_neighbour.json", snap2)

    snap3 = {"collected_at": "2026-12-11T16:30:00Z"}
    snap3.update(dev)
    op = scan_params(BASE_SCAN + [NEW_ROW, OPEN_ROW], prefix="")
    snap3["Device.WiFi.NeighboringWiFiDiagnostic()"] = op
    write("snapshot_open_copy.json", snap3)
    print(f"wrote fixtures to {os.path.normpath(OUT)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
