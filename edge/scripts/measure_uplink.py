"""Laptop measurement of the uplink spool: append and drain throughput, bytes on disk per 1,000 events.

    python edge/scripts/measure_uplink.py [--events 20000]

Event bodies are taken from bench/results/demo_events.jsonl (engine output for 20 simulated homes), cycled with
fresh event IDs. The drain goes to a minimal local HTTP server that acknowledges every event, so it measures the
edge side (spool reads, JSON batching, HTTP, acknowledgements), not the cloud. Prints JSON.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import sqlite3
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from twinspotter_edge.uplink import Spool, Uplink

ROOT = Path(__file__).resolve().parents[2]


class Ack(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_POST(self):  # noqa: N802
        n = len(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        body = json.dumps({"accepted": n, "duplicates": 0, "conflicts": [], "rejected": []}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def events(n: int, kinds: set | None = None) -> list[dict]:
    src = [json.loads(x) for x in (ROOT / "bench/results/demo_events.jsonl").read_text().splitlines() if x.strip()]
    if kinds:
        src = [e for e in src if e["type"] in kinds]
    return [dict(src[i % len(src)], event_id=str(uuid.uuid4())) for i in range(n)]


def disk(sp: Spool) -> int:
    sp._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")   # count settled bytes, not a transient WAL
    return sp.stats()["file_bytes"]


def measure(evs: list[dict], d: Path, url: str) -> dict:
    n = len(evs)
    payload = sum(len(json.dumps(e, separators=(",", ":"), ensure_ascii=False).encode()) for e in evs)

    sp = Spool(d / "one.db", max_rows=10 * n, max_bytes=1 << 40)
    t = time.perf_counter()
    for e in evs:
        sp.append(e)                                     # one durable transaction per event (the engine path)
    one_s = time.perf_counter() - t
    on_disk = disk(sp)

    up = Uplink(sp, url, batch=200)
    t = time.perf_counter()
    assert up.flush(timeout=600) == 0
    drain_s = time.perf_counter() - t
    sp.close()

    sp = Spool(d / "batch.db", max_rows=10 * n, max_bytes=1 << 40)
    t = time.perf_counter()
    for i in range(0, n, 200):
        sp.extend(evs[i:i + 200])                        # 200 events per transaction
    batch_s = time.perf_counter() - t
    sp.close()

    return {"events": n, "json_bytes_per_1000": round(payload / n * 1000),
            "disk_bytes_per_1000": round(on_disk / n * 1000),
            "append_one_per_txn_events_per_s": round(n / one_s),
            "append_200_per_txn_events_per_s": round(n / batch_s),
            "drain_batch_200_events_per_s": round(n / drain_s)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", type=int, default=20000)
    a = ap.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Ack)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_address[1]}"
    out = {"label": "laptop measurement", "machine": f"{platform.machine()} {platform.processor() or ''}".strip(),
           "os": f"{platform.system()} {platform.release()}", "python": platform.python_version(),
           "sqlite": sqlite3.sqlite_version, "runs": {}}
    for name, kinds in (("demo_mix", None), ("heartbeats_only", {"heartbeat"}), ("alarms_only", {"twin_detected"})):
        with tempfile.TemporaryDirectory() as td:
            out["runs"][name] = measure(events(a.events, kinds), Path(td), url)
    srv.shutdown()
    json.dump(out, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
