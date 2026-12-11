"""The per-client one-minute limiter shared by the assistant, MCP over HTTP, triage, household and privacy routes."""

from __future__ import annotations

import threading
import time

from twinspotter_cloud.assistant import RateLimiter


def test_limits_each_client_within_a_minute():
    lim = RateLimiter(2)
    assert lim.check("a", 0.0) is None and lim.check("a", 1.0) is None
    assert lim.check("a", 2.0) == 59
    assert lim.check("b", 2.0) is None
    assert lim.check("a", 61.0) is None  # the first hit has left the window


def test_many_clients_in_one_minute_stay_cheap():
    """Above 10 000 clients the table is swept. While every client is still inside the minute the sweep frees
    nothing; it must not then run again on every request (that made each request copy the whole table)."""
    lim = RateLimiter(5)
    started = time.perf_counter()
    for i in range(30_000):
        lim.check(f"10.0.{i // 256}.{i % 256}", 1.0)
    assert time.perf_counter() - started < 2.0


def test_concurrent_checks_do_not_fail():
    lim = RateLimiter(3)
    errors: list[BaseException] = []

    def worker(t: int) -> None:
        try:
            for i in range(6_000):
                lim.check(f"{t}-{i}", float(i % 50))
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(t,)) for t in range(4)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert errors == []
