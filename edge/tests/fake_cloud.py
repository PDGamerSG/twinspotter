"""A stand-in for the fleet cloud's `POST /v1/events`, on a local port (standard library `http.server`).

It answers like the real service: a JSON array in, `{accepted, duplicates, conflicts, rejected}` out, idempotent on
`event_id`, per-event contract rejections in a 200 reply. A script of per-request behaviours simulates a WAN that
drops connections, a cloud that answers 5xx or 429, and a reply lost after the batch was stored.
"""
from __future__ import annotations

import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from twinspotter_edge.events import dumps, validate_event


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class FakeCloud:
    """Behaviours (`mode`, or one entry of `script` per request):

    "up"               store the batch and reply 200
    "drop"             read the request and close the connection without a reply (link down)
    "store_then_drop"  store the batch, then close without a reply (reply lost on the way back)
    "strict"           like "up", but a batch with any invalid event is refused whole with 422
    (status, headers)  reply with that HTTP status and no processing, e.g. (503, {}) or (429, {"Retry-After": "7"})
    "html"             reply 200 with an HTML page (a captive portal)
    """

    def __init__(self) -> None:
        self.mode = "up"
        self.script: list = []
        self.store: dict[str, str] = {}
        self.accept_order: list[str] = []
        self.accept_count: dict[str, int] = {}
        self.requests: list[dict] = []
        self.lock = threading.Lock()
        self.server: ThreadingHTTPServer | None = None
        self.thread: threading.Thread | None = None

    # ------------------------------------------------------------------ server

    def start(self, port: int = 0) -> str:
        cloud = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):  # quiet
                pass

            def do_POST(self):  # noqa: N802
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n)
                cloud._handle(self, raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        self.thread.start()
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def stop(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    # ------------------------------------------------------------------ behaviour

    def _next_behaviour(self):
        with self.lock:
            return self.script.pop(0) if self.script else self.mode

    def _handle(self, h: BaseHTTPRequestHandler, raw: bytes) -> None:
        behaviour = self._next_behaviour()
        try:
            batch = json.loads(raw)
        except ValueError:
            batch = None
        with self.lock:
            self.requests.append({"path": h.path, "behaviour": behaviour, "n": len(batch or []),
                                  "authorization": h.headers.get("Authorization"),
                                  "event_ids": [e.get("event_id") for e in batch or [] if isinstance(e, dict)]})
        if behaviour == "drop":
            h.close_connection = True
            return
        if isinstance(behaviour, tuple):
            status, headers = behaviour
            self._reply(h, status, {"detail": "scripted"}, headers)
            return
        if behaviour == "html":
            body = b"<html><body>Sign in to the hotel Wi-Fi</body></html>"
            h.send_response(200)
            h.send_header("Content-Type", "text/html")
            h.send_header("Content-Length", str(len(body)))
            h.end_headers()
            h.wfile.write(body)
            return
        if not isinstance(batch, list):
            self._reply(h, 422, {"detail": "body must be a JSON array of events"})
            return
        if behaviour == "strict" and any(validate_event(e) for e in batch):
            self._reply(h, 422, {"detail": "batch refused"})
            return
        result = self.ingest(batch)
        if behaviour == "store_then_drop":
            h.close_connection = True
            return
        self._reply(h, 200, result)

    def ingest(self, batch: list) -> dict:
        result = {"accepted": 0, "duplicates": 0, "conflicts": [], "rejected": []}
        with self.lock:
            for i, ev in enumerate(batch):
                problems = validate_event(ev)
                if problems:
                    eid = ev.get("event_id") if isinstance(ev, dict) else None
                    result["rejected"].append({"index": i, "event_id": eid, "errors": problems})
                    continue
                body = dumps(ev)
                eid = ev["event_id"]
                if eid in self.store:
                    if self.store[eid] == body:
                        result["duplicates"] += 1
                    else:
                        result["conflicts"].append(eid)
                    continue
                self.store[eid] = body
                self.accept_order.append(eid)
                self.accept_count[eid] = self.accept_count.get(eid, 0) + 1
                result["accepted"] += 1
        return result

    @staticmethod
    def _reply(h: BaseHTTPRequestHandler, status: int, obj: dict, headers: dict | None = None) -> None:
        body = json.dumps(obj).encode()
        h.send_response(status)
        h.send_header("Content-Type", "application/json")
        h.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            h.send_header(k, v)
        h.end_headers()
        h.wfile.write(body)

    # ------------------------------------------------------------------ helpers for tests

    def failed_requests(self) -> int:
        with self.lock:
            return sum(1 for r in self.requests if r["behaviour"] in ("drop",) or isinstance(r["behaviour"], tuple))

    def wait_for(self, pred, timeout: float = 5.0) -> bool:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if pred():
                return True
            time.sleep(0.01)
        return pred()
