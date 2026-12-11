"""Development seed: synthetic contract events for about 20 homes.

This exists so the dashboard has data before the benchmark's demo file is
available. It is not a simulation of radio behaviour: values are drawn at random
within plausible ranges. Every event follows the frozen contract.

Layout: two buildings (bldg-07 with 8 homes, bldg-12 with 6 homes) and 6
stand-alone homes. One active campaign hits 5 homes in bldg-07 with alarms; in
one of them a notice (new same-name network) escalates to an alarm on the same
BSSID, and a sixth home only sees a notice from the same transmitter. One older
campaign hit 2 homes in bldg-12. One transmitter shows the names of three other
bldg-12 homes with no sign of harm: a campaign of notices only, unconfirmed. One
fingerprint is seen in two homes days apart (not a campaign); one home has a
lone notice (a new neighbour with the same name); one home stopped reporting.

Twins with their own BSSID follow the two tiers of design section 14: a notice
(severity warning, check `new_same_ssid_bssid`) or an alarm (severity critical,
with `spoofed_deauth`, `client_capture`, `element_copy` or `rsn_downgrade`).
"""

from __future__ import annotations

import argparse
import json
import random
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .contract import format_utc

END = datetime(2026, 12, 11, 12, 0, 0, tzinfo=timezone.utc)

SURNAMES = [
    "Sharma", "Iyer", "Kapoor", "Reddy", "Nair", "Gupta", "Menon", "Das", "Rao", "Pillai",
    "Joshi", "Verma", "Kumar", "Bose", "Patel", "Singh", "Chatterjee", "Krishnan", "Mehta", "Ali",
]
SSID_STYLES = ["{n}_Home", "{n}_WiFi", "{n}_5G", "{n}-Fiber", "{n}_Family"]

ALL_CAPS = ["pmf_capable", "pmf_required", "sae", "sae_ext_key", "h2e", "gcmp256", "beacon_protection", "mlo"]


def _caps(*on: str) -> dict[str, bool]:
    return {c: c in on for c in ALL_CAPS}


# vendor, model_hint, wifi_gen, caps, verdict, weight by home profile (modern, mixed, old)
CATALOG: list[tuple[str, str, int, dict[str, bool], str, tuple[int, int, int]]] = [
    ("Samsung", "Galaxy S24", 7, _caps(*ALL_CAPS), "wpa3_ready", (5, 2, 0)),
    ("Apple", "iPhone 15", 6, _caps("pmf_capable", "pmf_required", "sae", "h2e", "beacon_protection"), "wpa3_ready", (5, 3, 1)),
    ("OnePlus", "OnePlus 12", 7, _caps(*ALL_CAPS), "wpa3_ready", (3, 1, 0)),
    ("Lenovo", "ThinkPad AX211", 6, _caps("pmf_capable", "pmf_required", "sae", "h2e", "gcmp256"), "wpa3_ready", (3, 2, 0)),
    ("Apple", "MacBook Air M2", 6, _caps("pmf_capable", "pmf_required", "sae", "h2e", "beacon_protection"), "wpa3_ready", (3, 2, 1)),
    ("Intel", "laptop AX201", 6, _caps("pmf_capable", "sae", "h2e"), "needs_transition", (1, 3, 2)),
    ("Xiaomi", "Redmi Note 8", 5, _caps("pmf_capable", "sae"), "needs_transition", (0, 3, 3)),
    ("Amazon", "Echo Dot 3rd gen", 5, _caps("pmf_capable"), "needs_transition", (1, 3, 2)),
    ("Xiaomi", "Mi TV Stick", 5, _caps("pmf_capable"), "needs_transition", (0, 2, 2)),
    ("Espressif", "smart plug", 4, _caps(), "legacy", (1, 4, 4)),
    ("Tuya", "smart bulb", 4, _caps(), "legacy", (0, 3, 3)),
    ("Hikvision", "IP camera DS-2CV", 4, _caps(), "legacy", (0, 2, 3)),
    ("Canon", "PIXMA printer", 4, _caps(), "legacy", (0, 1, 2)),
    ("Realtek", "USB adapter RTL8188", 4, _caps(), "legacy", (0, 1, 3)),
]


class _Gen:
    def __init__(self, seed: int):
        self.rng = random.Random(seed)
        self.events: list[dict[str, Any]] = []

    # ---- helpers -----------------------------------------------------------------------

    def uid(self) -> str:
        return str(uuid.UUID(int=self.rng.getrandbits(128), version=4))

    def hexid(self, n: int) -> str:
        return "".join(self.rng.choice("0123456789abcdef") for _ in range(n))

    def mac(self) -> str:
        return ":".join(self.hexid(2) for _ in range(6))

    def emit(self, home: dict[str, Any], ts: datetime, type_: str, severity: str, **fields: Any) -> None:
        self.events.append(
            {
                "schema": 1,
                "event_id": self.uid(),
                "home_id": home["home_id"],
                "building_id": home["building_id"],
                "ts": format_utc(ts),
                "type": type_,
                "severity": severity,
                **fields,
            }
        )

    # ---- homes -------------------------------------------------------------------------

    def homes(self) -> list[dict[str, Any]]:
        layout = (
            [("home-02%02d" % i, "bldg-07") for i in range(1, 9)]
            + [("home-03%02d" % i, "bldg-12") for i in range(1, 7)]
            + [("home-04%02d" % i, None) for i in range(1, 7)]
        )
        names = self.rng.sample(SURNAMES, len(layout))
        profiles = ["modern"] * 5 + ["mixed"] * 9 + ["old"] * 6
        self.rng.shuffle(profiles)
        homes = []
        for (hid, bldg), name, profile in zip(layout, names, profiles):
            nodes = self.rng.choice([0, 1, 1, 2, 2]) if bldg else self.rng.choice([0, 1, 2])
            homes.append(
                {
                    "home_id": hid,
                    "building_id": bldg,
                    "ssid": self.rng.choice(SSID_STYLES).format(n=name),
                    "bssid": self.mac(),
                    "witnesses": ["gw"] + [f"node-{i}" for i in range(1, nodes + 1)],
                    "profile": profile,
                }
            )
        return homes

    # ---- readiness ---------------------------------------------------------------------

    def devices(self, profile: str) -> list[dict[str, Any]]:
        idx = {"modern": 0, "mixed": 1, "old": 2}[profile]
        weights = [c[5][idx] for c in CATALOG]
        n = self.rng.randint(4, 9)
        out = []
        for _ in range(n):
            vendor, model, gen, caps, verdict, _w = self.rng.choices(CATALOG, weights=weights)[0]
            out.append(
                {
                    "device_id": "dev-" + self.hexid(6),
                    "vendor": vendor,
                    "model_hint": model,
                    "wifi_gen": gen,
                    "caps": dict(caps),
                    "verdict": verdict,
                }
            )
        return out

    @staticmethod
    def score(devices: list[dict[str, Any]]) -> int:
        pts = {"wpa3_ready": 1.0, "needs_transition": 0.5, "legacy": 0.0}
        return round(100 * sum(pts[d["verdict"]] for d in devices) / len(devices))

    @staticmethod
    def plan(devices: list[dict[str, Any]], mode: str) -> list[dict[str, Any]]:
        steps: list[dict[str, Any]] = []
        legacy = [d for d in devices if d["verdict"] == "legacy"]
        trans = [d for d in devices if d["verdict"] == "needs_transition"]
        if legacy:
            names = ", ".join(sorted({f"{d['vendor']} {d['model_hint']}" for d in legacy}))
            word = "device" if len(legacy) == 1 else "devices"
            steps.append(
                {"action": "move_to_iot_network", "detail": f"Move {len(legacy)} legacy {word} ({names}) to the IoT network"}
            )
        if mode != "WPA3":
            steps.append({"action": "require_pmf", "detail": "Require protected management frames on the main network"})
            if not trans:
                steps.append({"action": "set_wpa3_only", "detail": "Switch the main network to WPA3-only"})
        if not trans:
            # Last step, once every device on the main network supports WPA3 (design section 14).
            steps.append(
                {
                    "action": "enable_transition_disable",
                    "detail": "Turn on WPA3 Transition Disable so devices refuse a WPA2 copy of the network",
                }
            )
        return [{"step": i, **s} for i, s in enumerate(steps, start=1)]

    def readiness(self, home: dict[str, Any], latest_before: datetime = END) -> None:
        devices = self.devices(home["profile"])
        blockers = [d for d in devices if d["verdict"] != "wpa3_ready"]
        if not blockers:
            mode = self.rng.choice(["WPA3", "WPA3-transition"])
        elif home["profile"] == "old":
            mode = "WPA2"
        else:
            mode = "WPA3-transition"
        home["devices"] = devices
        home["mode"] = mode
        # an older report for some homes, before one device was replaced
        if blockers and self.rng.random() < 0.5:
            older = [dict(d) for d in devices] + [self.devices("old")[0]]
            t_old = END - timedelta(days=2, hours=self.rng.randint(0, 6))
            self.emit(
                home, t_old, "readiness_report", "info",
                home_score=self.score(older), security_mode=mode, devices=older, plan=self.plan(older, mode),
            )
        t = latest_before - timedelta(hours=self.rng.randint(8, 14), minutes=self.rng.randint(0, 59))
        self.emit(
            home, t, "readiness_report", "info",
            home_score=self.score(devices), security_mode=mode, devices=devices, plan=self.plan(devices, mode),
        )

    # ---- heartbeats --------------------------------------------------------------------

    def heartbeats(self, home: dict[str, Any], offline_since: datetime | None = None) -> None:
        frames = self.rng.randint(80_000, 200_000)
        t = END - timedelta(hours=48)
        while t <= END:
            if offline_since and t > offline_since:
                break
            online = len(home["witnesses"])
            if online > 1 and self.rng.random() < 0.08:
                online -= 1
            self.emit(
                home, t, "heartbeat", "info",
                witnesses_online=online,
                frames_processed=frames,
                cpu_pct=round(self.rng.uniform(1.0, 4.5), 1),
                mem_mb=round(self.rng.uniform(27.0, 41.0), 1),
            )
            frames = self.rng.randint(80_000, 200_000)
            t += timedelta(hours=6)

    # ---- incidents ---------------------------------------------------------------------

    def twin(
        self,
        home: dict[str, Any],
        ts: datetime,
        fp: str,
        cloned: bool,
        security: str = "WPA2-PSK",
        tier: str = "alarm",
        bssid: str | None = None,
        harms: tuple[str, ...] = ("element_copy", "spoofed_deauth"),
    ) -> str:
        """Emit one twin event and return its subject BSSID.

        `cloned` twins copy the home's own BSSID. Other twins use their own BSSID and follow the two
        tiers of design section 14: `tier="notice"` (severity warning, a new same-name network with no
        sign of harm) or `tier="alarm"` (severity critical, with the evidence of harm in `harms`)."""
        ws = home["witnesses"]
        if cloned and len(ws) > 1:
            heard = sorted(self.rng.sample(ws[1:], self.rng.randint(1, len(ws) - 1)))
            if self.rng.random() < 0.3:
                heard = ["gw"] + heard
        elif not cloned and len(ws) > 1 and self.rng.random() < 0.5:
            heard = ["gw", self.rng.choice(ws[1:])]
        else:
            heard = ["gw"]
        subject = home["bssid"] if cloned else (bssid or self.mac())
        evidence: list[dict[str, Any]] = []
        if cloned:
            for w in heard:
                base = self.rng.randint(-74, -58)
                evil = base + self.rng.randint(12, 26)
                gap = self.rng.randint(400, 3000)
                own_skew = round(self.rng.uniform(-15, 15), 1)
                evil_skew = round(own_skew + self.rng.choice([-1, 1]) * self.rng.uniform(6, 20), 1)
                evidence += [
                    {"check": "seq_interleave", "witness_id": w, "observed": f"two counters, gap {gap}",
                     "expected": "one counter, gap <= 4", "weight": 0.35},
                    {"check": "rssi_geometry", "witness_id": w, "observed": f"{evil} dBm and {base} dBm interleaved",
                     "expected": f"{base} dBm +/- 3", "weight": 0.4},
                    {"check": "skew_bimodal", "witness_id": w, "observed": f"{own_skew:+.1f} ppm and {evil_skew:+.1f} ppm",
                     "expected": f"{own_skew:+.1f} ppm +/- 0.5", "weight": 0.25},
                ]
                if w == "gw" and self.rng.random() < 0.5:
                    evidence.append({"check": "self_bssid", "witness_id": "gw", "observed": "beacon with own BSSID not sent by gw",
                                     "expected": "no foreign frames with own BSSID", "weight": 0.5})
        else:
            rssi = self.rng.randint(-62, -44)
            for w in heard:
                evidence.append(
                    {"check": "new_same_ssid_bssid", "witness_id": w,
                     "observed": f"home SSID from {subject} at {rssi + self.rng.randint(-6, 6)} dBm",
                     "expected": "home SSID only from home access points", "weight": 0.5}
                )
            if self.rng.random() < 0.6:
                evidence.append(
                    {"check": "stronger_than_neighbours", "witness_id": "gw",
                     "observed": f"{rssi} dBm, strongest of {self.rng.randint(4, 11)} nearby networks",
                     "expected": f"neighbour networks at {self.rng.randint(-80, -68)} dBm or weaker", "weight": 0.2}
                )
            if tier == "alarm":
                weak = security.upper() == "OPEN" or (security == "WPA2-PSK" and home.get("mode") == "WPA3")
                if weak:
                    evidence.append({"check": "rsn_downgrade", "witness_id": "gw", "observed": f"{security}, no PMF",
                                     "expected": f"{home.get('mode', 'WPA3-transition')}, PMF capable", "weight": 0.6})
                if "element_copy" in harms:
                    n = self.rng.randint(10, 12)
                    evidence.append({"check": "element_copy", "witness_id": "gw",
                                     "observed": f"{n} of 12 beacon elements identical to gw",
                                     "expected": "at most 6 of 12 for an unrelated access point", "weight": 0.5})
                if "spoofed_deauth" in harms:
                    w = self.rng.choice(ws)
                    evidence.append({"check": "spoofed_deauth", "witness_id": w,
                                     "observed": f"{self.rng.randint(6, 40)} deauth frames from {home['bssid']} not sent by gw",
                                     "expected": "no deauth frames from home BSSIDs that gw did not send", "weight": 0.8})
                if "client_capture" in harms:
                    dev = next((d["device_id"] for d in home.get("devices", [])), "dev-" + self.hexid(6))
                    evidence.append({"check": "client_capture", "witness_id": "gw",
                                     "observed": f"{dev} joined {subject} {self.rng.randint(2, 9)} s after deauth",
                                     "expected": "home clients join only home BSSIDs", "weight": 0.9})
        total_w = sum(e["weight"] for e in evidence)
        for e in evidence:
            e["weight"] = round(e["weight"] / total_w, 3)
        if cloned or tier == "alarm":
            score = round(self.rng.uniform(0.9, 0.99), 2)
            severity = "critical"
        else:
            score = round(self.rng.uniform(0.45, 0.7), 2)
            severity = "warning"
        self.emit(
            home, ts, "twin_detected", severity,
            ssid=home["ssid"],
            subject_bssid=subject,
            bssid_cloned=cloned,
            score=score,
            witnesses_total=len(ws),
            witnesses_heard=heard,
            evidence=evidence,
            attacker_fp=fp,
            time_to_detect_ms=self.rng.randint(900, 6500) if severity == "critical" else self.rng.randint(3000, 12000),
            advertised_security=security,
            client_id=None,
        )
        return subject

    def downgrade(self, home: dict[str, Any], ts: datetime, fp: str) -> None:
        ws = home["witnesses"]
        w = ws[-1]
        client = next((d["device_id"] for d in home.get("devices", []) if d["caps"]["sae"]), None)
        evidence = [
            {"check": "rsn_downgrade", "witness_id": w, "observed": "WPA2-PSK only, PMF off",
             "expected": f"{home['mode']}, PMF capable", "weight": 0.7 if client else 1.0},
        ]
        heard = [w]
        if client:
            evidence.append({"check": "client_downgrade", "witness_id": "gw", "observed": "client associated with WPA2-PSK",
                             "expected": "client used WPA3-SAE before", "weight": 0.3})
            heard = sorted({"gw", w})
        self.emit(
            home, ts, "downgrade_attempt", "critical",
            ssid=home["ssid"],
            subject_bssid=home["bssid"],
            bssid_cloned=True,
            score=round(self.rng.uniform(0.86, 0.97), 2),
            witnesses_total=len(ws),
            witnesses_heard=heard,
            evidence=evidence,
            attacker_fp=fp,
            time_to_detect_ms=self.rng.randint(700, 2500),
            advertised_security="WPA2-PSK",
            client_id=client,
        )

    # ---- scenario ----------------------------------------------------------------------

    def run(self) -> list[dict[str, Any]]:
        homes = self.homes()
        by_id = {h["home_id"]: h for h in homes}
        offline = "home-0406"
        for h in homes:
            cutoff = END - timedelta(hours=40) if h["home_id"] == offline else None
            self.readiness(h, latest_before=cutoff or END)
            self.heartbeats(h, offline_since=cutoff)

        # Active campaign in bldg-07: one transmitter walks the corridor over about two hours.
        # In the first home it is first a new same-name network (a notice), then pushes a device off
        # the home network and captures it (an alarm on the same BSSID): the notice escalated.
        fp_a = "fp-" + self.hexid(8)
        t = END - timedelta(hours=3, minutes=20)
        downgrades = 0
        for i, hid in enumerate(["home-0203", "home-0201", "home-0204", "home-0207", "home-0206"]):
            h = by_id[hid]
            if i == 0:
                b = self.twin(h, t, fp_a, cloned=False, tier="notice")
                self.twin(h, t + timedelta(minutes=self.rng.randint(4, 8)), fp_a, cloned=False, bssid=b,
                          harms=("spoofed_deauth", "client_capture"))
            else:
                cloned = len(h["witnesses"]) > 1
                self.twin(h, t, fp_a, cloned=cloned, security="WPA2-PSK" if cloned else "OPEN")
                if cloned and h["mode"] != "WPA2" and (downgrades < 2 or self.rng.random() < 0.5):
                    self.downgrade(h, t + timedelta(minutes=self.rng.randint(3, 9)), fp_a)
                    downgrades += 1
            t += timedelta(minutes=self.rng.randint(14, 32))
        # The same transmitter only shows its copy of the name at the end of the corridor: a notice in a
        # confirmed campaign.
        self.twin(by_id["home-0208"], t, fp_a, cloned=False, tier="notice")

        # Older campaign in bldg-12, two days ago.
        fp_b = "fp-" + self.hexid(8)
        t = END - timedelta(days=2, hours=5)
        for hid in ["home-0302", "home-0305"]:
            self.twin(by_id[hid], t, fp_b, cloned=len(by_id[hid]["witnesses"]) > 1)
            t += timedelta(minutes=47)

        # One transmitter shows the names of three other bldg-12 homes, with no sign of harm: a
        # campaign made only of notices (unconfirmed).
        fp_n = "fp-" + self.hexid(8)
        t = END - timedelta(hours=6, minutes=10)
        for hid in ["home-0303", "home-0304", "home-0306"]:
            self.twin(by_id[hid], t, fp_n, cloned=False, tier="notice")
            t += timedelta(minutes=self.rng.randint(20, 50))

        # Same fingerprint in two stand-alone homes, three days apart: not a campaign at 24 h.
        fp_c = "fp-" + self.hexid(8)
        self.twin(by_id["home-0402"], END - timedelta(days=3, hours=2), fp_c, cloned=False, tier="notice")
        self.twin(by_id["home-0405"], END - timedelta(hours=5), fp_c, cloned=False, security="OPEN")

        # A lone notice: a new neighbour whose network has the same name.
        self.twin(by_id["home-0403"], END - timedelta(hours=9), "fp-" + self.hexid(8), cloned=False, tier="notice")

        self.events.sort(key=lambda e: (e["ts"], e["event_id"]))
        return self.events


def generate(seed: int = 42) -> list[dict[str, Any]]:
    return _Gen(seed).run()


def write(path: str | Path, seed: int = 42) -> int:
    events = generate(seed)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        for ev in events:
            fh.write(json.dumps(ev, separators=(",", ":"), ensure_ascii=False) + "\n")
    return len(events)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Write a development seed of contract events.")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=42)
    a = ap.parse_args(argv)
    n = write(a.out, a.seed)
    print(f"wrote {n} events to {a.out}")


if __name__ == "__main__":
    main()
