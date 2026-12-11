"""Command line.

    python -m twinspotter_edge run --home home.json --pcap gw=gw.pcap --pcap node-1=node-1.pcap --out events.jsonl
    python -m twinspotter_edge run ... --uplink https://fleet.example --spool /var/lib/twinspotter/spool.db
    python -m twinspotter_edge uplink --spool /var/lib/twinspotter/spool.db --url https://fleet.example [--follow]
    python -m twinspotter_edge tr181 --home home.json --snapshot snap.json --state state.json --out events.jsonl
    python -m twinspotter_edge id-key init --file /etc/twinspotter/id_key.json   (then rotate, or lookup --home --mac)

Reads capture files only; nothing is transmitted on the radio. `--uplink` sends events over the WAN to the fleet
cloud through a durable spool (see `uplink.py`); the bearer token, if any, comes from TWINSPOTTER_UPLINK_TOKEN.
"""
from __future__ import annotations

import argparse
import json
import logging
import signal
import sys
import threading
from collections import Counter

from . import events as E
from . import pseudonym as PS
from . import tr181 as TR
from . import uplink as U
from .capture import PcapSource
from .engine import run_home
from .params import Params

DEFAULT_SPOOL = "twinspotter-spool.db"


def _pcap_arg(s: str) -> tuple[str, str]:
    if "=" not in s:
        raise argparse.ArgumentTypeError("expected <witness_id>=<file>")
    wid, path = s.split("=", 1)
    return wid, path


def _spool_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--max-events", type=int, default=U.DEFAULT_MAX_ROWS, help="spool cap in events")
    p.add_argument("--max-mb", type=float, default=U.DEFAULT_MAX_BYTES / 2**20, help="spool cap in MB of event JSON")


def _sender_args(p: argparse.ArgumentParser) -> None:
    p.add_argument("--batch", type=int, default=U.DEFAULT_BATCH, help="events per request")
    p.add_argument("--backoff-max", type=float, default=300.0, help="longest wait between retries, seconds")
    p.add_argument("--http-timeout", type=float, default=15.0, help="per-request timeout, seconds")


def _open_spool(a) -> U.Spool:
    return U.Spool(a.spool, max_rows=a.max_events, max_bytes=int(a.max_mb * 2**20))


def _make_uplink(spool: U.Spool, url: str, a) -> U.Uplink:
    return U.Uplink(spool, url, batch=a.batch, backoff_max=a.backoff_max, timeout=a.http_timeout,
                    token=U.token_from_env())


def _logging() -> None:
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                            format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="twinspotter_edge", description="TwinSpotter edge engine (passive)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the engine on capture files")
    r.add_argument("--home", required=True, help="home configuration JSON")
    r.add_argument("--pcap", action="append", type=_pcap_arg, required=True, metavar="WITNESS=FILE")
    r.add_argument("--out", help="output events, JSON lines")
    r.add_argument("--uplink", metavar="URL", help="fleet cloud base URL; events go through the spool to "
                                                    "URL/v1/events")
    r.add_argument("--spool", help=f"spool file or directory (default with --uplink: ./{DEFAULT_SPOOL}); without "
                                   "--uplink, events are only spooled for a separate `uplink` process")
    r.add_argument("--flush-timeout", type=float, default=30.0,
                   help="seconds to keep trying at the end of the run; what is left stays in the spool")
    r.add_argument("--params", help="parameter JSON (defaults: the frozen values)")
    r.add_argument("--parser", choices=("fast", "scapy"), default="fast")
    r.add_argument("--learning-s", type=float, help="override the home's learning window")
    _spool_args(r)
    _sender_args(r)

    u = sub.add_parser("uplink", help="send a spool's events to the fleet cloud (WAN side only)")
    u.add_argument("--spool", required=True, help="spool file or directory")
    u.add_argument("--url", help="fleet cloud base URL")
    u.add_argument("--follow", action="store_true", help="keep running and send new events as they are spooled; "
                                                         "SIGINT or SIGTERM stops after a final flush")
    u.add_argument("--timeout", type=float, default=300.0,
                   help="without --follow: give up after this many seconds (exit 3 if events remain)")
    u.add_argument("--status", action="store_true", help="print the spool's state as JSON and exit")
    _spool_args(u)
    _sender_args(u)
    t = sub.add_parser("tr181", help="Ready and notices from a TR-181 data model snapshot (no capture)")
    t.add_argument("--home", required=True, help="home configuration JSON")
    t.add_argument("--snapshot", required=True, help="TR-181 parameters as JSON (flat, nested or USP GetResp)")
    t.add_argument("--state", help="JSON file of BSSIDs that already raised a notice; without it, every "
                                   "run starts afresh")
    t.add_argument("--learn", action="store_true", help="record same-SSID networks in this scan as already present "
                                                        "and raise nothing for them (needs --state to persist)")
    t.add_argument("--out", help="output events, JSON lines")
    t.add_argument("--uplink", metavar="URL", help="fleet cloud base URL (through the spool)")
    t.add_argument("--spool", help=f"spool file or directory (default with --uplink: ./{DEFAULT_SPOOL})")
    t.add_argument("--flush-timeout", type=float, default=30.0,
                   help="seconds to keep trying to send; what is left stays in the spool")
    t.add_argument("--params", help="parameter JSON (defaults: the frozen values)")
    _spool_args(t)
    _sender_args(t)
    k = sub.add_parser("id-key", help="the home's pseudonym key: init, rotate, or look up a device's pseudonym")
    k.add_argument("action", choices=("init", "rotate", "lookup"))
    k.add_argument("--file", help="key file (init, rotate)")
    k.add_argument("--keep", type=int, default=1, help="rotate: previous keys to keep (0 unlinks old pseudonyms)")
    k.add_argument("--home", help="lookup: home configuration JSON with id_key_file or id_key")
    k.add_argument("--mac", help="lookup: device address")
    a = ap.parse_args(argv)

    if a.cmd == "id-key":
        return _cmd_id_key(a, ap)
    if a.cmd == "uplink":
        return _cmd_uplink(a, ap)
    if a.cmd == "tr181":
        if not (a.out or a.uplink or a.spool):
            ap.error("tr181 needs --out, --uplink or --spool")
        return _cmd_tr181(a)
    if not (a.out or a.uplink or a.spool):
        ap.error("run needs --out, --uplink or --spool")
    return _cmd_run(a)


def _cmd_id_key(a, ap) -> int:
    """The key never goes to stdout; only its id and dates do."""
    if a.action == "lookup":
        if not (a.home and a.mac):
            ap.error("id-key lookup needs --home and --mac")
        with open(a.home) as f:
            home = json.load(f)
        print(json.dumps(PS.lookup(home, a.mac), indent=2))
        return 0
    if not a.file:
        ap.error(f"id-key {a.action} needs --file")
    ring = PS.init_keyring(a.file) if a.action == "init" else PS.rotate_keyring(a.file, keep=a.keep)
    public = {"file": a.file, "kid": ring["current"]["kid"], "created": ring["current"]["created"],
              "previous": [k["kid"] for k in ring["previous"]]}
    print(json.dumps(public, indent=2))
    return 0


def _cmd_run(a) -> int:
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

    spool = sender = None
    bad = 0
    if a.uplink or a.spool:
        _logging()
        if a.uplink and not a.spool:
            a.spool = DEFAULT_SPOOL
        spool = _open_spool(a)
        if a.uplink:
            sender = _make_uplink(spool, a.uplink, a)
            sender.start()

    def on_event(ev: dict) -> None:
        nonlocal bad
        problems = E.validate_event(ev)
        if problems:
            bad += 1
            print(f"contract problem in {ev['type']}: {problems}", file=sys.stderr)
            return
        if spool is not None:
            spool.append(ev)
            if sender is not None:
                sender.notify()

    try:
        res = run_home(home, sources, P, on_event=on_event)
    finally:
        remaining = sender.stop(flush_timeout=a.flush_timeout) if sender is not None else None
    if a.out:
        with open(a.out, "w") as f:
            for ev in res.events:
                f.write(E.dumps(ev) + "\n")
    counts = Counter(ev["type"] for ev in res.events)
    rate = res.frames / res.cpu_s if res.cpu_s > 0 else float("inf")
    print(f"{res.frames} frames, {res.capture_s:.0f} s of capture, {res.cpu_s:.2f} s CPU ({rate:,.0f} frames/s); "
          f"events: {dict(counts)}" + (f" -> {a.out}" if a.out else ""), file=sys.stderr)
    if spool is not None:
        st = spool.stats()
        if sender is not None:
            print(f"uplink: {sender.stats['delivered']} delivered ({sender.stats['accepted']} new, "
                  f"{sender.stats['duplicates']} already held, {sender.stats['conflicts']} conflicts), "
                  f"{sender.stats['rejected']} rejected, "
                  f"{remaining} waiting in {st['path']}", file=sys.stderr)
        else:
            print(f"spool: {st['rows']} events waiting in {st['path']}", file=sys.stderr)
        spool.close()
    return 1 if bad else 0


def _cmd_tr181(a) -> int:
    with open(a.home) as f:
        home = json.load(f)
    P = Params.load(a.params) if a.params else Params()
    state = TR.NoticeState.load(a.state, home["home_id"])
    res = TR.from_snapshot(home, TR.load_snapshot(a.snapshot), state=state, P=P, learn=a.learn)
    good = []
    for ev in res.events:
        problems = E.validate_event(ev)
        if problems:
            print(f"contract problem in {ev['type']}: {problems}", file=sys.stderr)
        else:
            good.append(ev)
    if a.out:
        with open(a.out, "w") as f:
            for ev in good:
                f.write(E.dumps(ev) + "\n")
    if a.uplink or a.spool:
        _logging()
        if a.uplink and not a.spool:
            a.spool = DEFAULT_SPOOL
        spool = _open_spool(a)
        try:
            for ev in good:
                spool.append(ev)
            if a.uplink:
                sender = _make_uplink(spool, a.uplink, a)
                remaining = sender.flush(timeout=a.flush_timeout)
                s = sender.stats
                print(f"uplink: {s['delivered']} delivered ({s['accepted']} new, {s['duplicates']} already held), "
                      f"{s['rejected']} rejected, {remaining} waiting in {spool.path}", file=sys.stderr)
            else:
                print(f"spool: {spool.stats()['rows']} events waiting in {spool.path}", file=sys.stderr)
        finally:
            spool.close()
    state.save()      # after the events are written or spooled, so a crash before this repeats rather than loses
    sm = res.summary
    print(f"TR-181 {sm['data_model']} snapshot at {sm['ts']}: SSID {sm['ssid']!r}, ModeEnabled {sm['mode_enabled']!r}"
          f" -> {sm['security_mode']} ({sm['mode_source']}); Ready: {sm['readiness']}; {sm['stations']} stations read, "
          f"{len(sm['sta_skipped'])} skipped; scan: {sm['scan']}; {sm['notices']} notices "
          "(scan data alone never raises an alarm)"
          + (f" -> {a.out}" if a.out else ""), file=sys.stderr)
    for w in sm["weak_home_bssids"]:
        print(f"  home BSSID {w['bssid']} seen in the scan with {w['security']}: check the access point",
              file=sys.stderr)
    for s in sm["sta_skipped"]:
        print(f"  skipped station {s['mac'] or '?'}: {s['reason']}", file=sys.stderr)
    return 1 if len(good) != len(res.events) else 0


def _cmd_uplink(a, ap) -> int:
    _logging()
    spool = _open_spool(a)
    try:
        if a.status:
            print(json.dumps(spool.stats(), indent=2))
            return 0
        if not a.url:
            ap.error("uplink needs --url (or --status)")
        sender = _make_uplink(spool, a.url, a)
        if a.follow:
            stop = threading.Event()
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: stop.set())
            sender.run(stop)
            remaining = sender.flush(timeout=10.0)
        else:
            remaining = sender.flush(timeout=a.timeout)
        s = sender.stats
        print(f"uplink: {s['delivered']} delivered ({s['accepted']} new, {s['duplicates']} already held, "
              f"{s['conflicts']} conflicts), {s['rejected']} rejected, {remaining} waiting in {spool.path}",
              file=sys.stderr)
        return 0 if remaining == 0 else 3
    finally:
        spool.close()


if __name__ == "__main__":
    sys.exit(main())
