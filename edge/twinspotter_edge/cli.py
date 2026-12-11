"""Command line.

    python -m twinspotter_edge run --home home.json --pcap gw=gw.pcap --pcap node-1=node-1.pcap --out events.jsonl

Reads capture files only. Nothing is transmitted.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter

from . import events as E
from .capture import PcapSource
from .engine import run_home
from .params import Params


def _pcap_arg(s: str) -> tuple[str, str]:
    if "=" not in s:
        raise argparse.ArgumentTypeError("expected <witness_id>=<file>")
    wid, path = s.split("=", 1)
    return wid, path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="twinspotter_edge", description="TwinSpotter edge engine (passive)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the engine on capture files")
    r.add_argument("--home", required=True, help="home configuration JSON")
    r.add_argument("--pcap", action="append", type=_pcap_arg, required=True, metavar="WITNESS=FILE")
    r.add_argument("--out", required=True, help="output events, JSON lines")
    r.add_argument("--params", help="parameter JSON (defaults: the frozen values)")
    r.add_argument("--parser", choices=("fast", "scapy"), default="fast")
    r.add_argument("--learning-s", type=float, help="override the home's learning window")
    a = ap.parse_args(argv)

    with open(a.home) as f:
        home = json.load(f)
    if a.learning_s is not None:
        home["learning_s"] = a.learning_s
    P = Params.load(a.params) if a.params else Params()
    known = {ap_["witness_id"] for ap_ in home["aps"]}
    for wid, _ in a.pcap:
        if wid not in known:
            print(f"warning: witness {wid} is not in the home configuration", file=sys.stderr)
    sources = {wid: PcapSource(path, wid, parser=a.parser) for wid, path in a.pcap}
    res = run_home(home, sources, P)
    bad = 0
    with open(a.out, "w") as f:
        for ev in res.events:
            problems = E.validate_event(ev)
            if problems:
                bad += 1
                print(f"contract problem in {ev['type']}: {problems}", file=sys.stderr)
            f.write(E.dumps(ev) + "\n")
    counts = Counter(ev["type"] for ev in res.events)
    rate = res.frames / res.cpu_s if res.cpu_s > 0 else float("inf")
    print(f"{res.frames} frames, {res.capture_s:.0f} s of capture, {res.cpu_s:.2f} s CPU ({rate:,.0f} frames/s); "
          f"events: {dict(counts)} -> {a.out}", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
