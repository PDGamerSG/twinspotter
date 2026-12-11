"""python -m twinspotter_sim --scenario A4 --seed 7 --out DIR

Writes one radiotap pcap per witness, home.json and truth.json. It only writes files.
"""
import argparse
import json
import sys

from .simulate import CONSTRUCTION, SCENARIOS, simulate


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="twinspotter_sim", description="TwinSpotter simulator (writes files only)")
    ap.add_argument("--scenario", required=True, choices=SCENARIOS)
    ap.add_argument("--seed", type=int, required=True)
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--home-id")
    ap.add_argument("--building-id")
    ap.add_argument("--duration", type=float, help="seconds (default 300 for attacks, 600 for benign)")
    ap.add_argument("--construction", choices=sorted(CONSTRUCTION), default="brick")
    a = ap.parse_args(argv)
    r = simulate(a.scenario, a.seed, a.out, home_id=a.home_id, building_id=a.building_id, duration=a.duration,
                 construction=a.construction)
    truth = json.load(open(r["truth"]))
    stats = {w: s.get("frames") for w, s in truth["witness_stats"].items()}
    print(json.dumps({"pcaps": r["pcaps"], "home": r["home"], "truth": r["truth"], "frames": stats,
                      "attack": truth["attack"]}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
