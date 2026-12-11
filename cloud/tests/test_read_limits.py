"""Per-client limits on the public read endpoints (`read_limits.py`): search, buildings, the weekly report, the
evidence bundle reads and /metrics."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from conftest import load_sample
from twinspotter_cloud import read_limits
from twinspotter_cloud.api import create_app

INCIDENT = "7b0c2c4e-3a51-4c7e-9d50-0f3a5c1e8a01"
BUILDING = "bldg-07"

# (limit name, path); every path answers 200 on the sample events
ROUTES = [
    ("SEARCH", "/v1/search?q=home"),
    ("BUILDINGS", "/v1/buildings"),
    ("BUILDINGS", f"/v1/buildings/{BUILDING}"),
    ("WEEKLY_REPORT", "/v1/reports/weekly"),
    ("BUNDLE_READ", f"/v1/incidents/{INCIDENT}/bundle"),
    ("BUNDLE_READ", f"/v1/incidents/{INCIDENT}/bundle/manifest"),
    ("BUNDLE_READ", f"/v1/incidents/{INCIDENT}/bundle/contents"),
    ("METRICS", "/metrics"),
]


def app_with(store, monkeypatch, **limits: int) -> TestClient:
    for name, value in limits.items():
        monkeypatch.setenv(read_limits.env_name(name), str(value))
    c = TestClient(create_app(store))
    r = c.post("/v1/events", json=load_sample())
    assert r.status_code == 200, r.text
    return c


def as_client(addr: str) -> dict[str, str]:
    # Render appends the address it saw; anything before it came from the client
    return {"X-Forwarded-For": f"203.0.113.250, {addr}"}


@pytest.mark.parametrize("name,path", ROUTES, ids=[p for _, p in ROUTES])
def test_over_the_limit_is_429_with_retry_after(store, monkeypatch, name, path):
    c = app_with(store, monkeypatch, **{name: 3})
    me = as_client("198.51.100.7")
    assert [c.get(path, headers=me).status_code for _ in range(3)] == [200, 200, 200]
    r = c.get(path, headers=me)
    assert r.status_code == 429
    wait = int(r.headers["Retry-After"])
    assert 1 <= wait <= 61
    body = r.json()
    assert set(body) == {"detail"}
    assert body["detail"].startswith("at most 3 ") and body["detail"].endswith(f"retry in {wait} s")


@pytest.mark.parametrize("name,path", ROUTES, ids=[p for _, p in ROUTES])
def test_clients_are_counted_apart(store, monkeypatch, name, path):
    c = app_with(store, monkeypatch, **{name: 2})
    a, b = as_client("198.51.100.7"), as_client("198.51.100.8")
    assert [c.get(path, headers=a).status_code for _ in range(3)] == [200, 200, 429]
    assert [c.get(path, headers=b).status_code for _ in range(2)] == [200, 200]
    # a forged first entry does not make a new client: the proxy's last entry counts
    forged = {"X-Forwarded-For": "10.9.9.9, 198.51.100.7"}
    assert c.get(path, headers=forged).status_code == 429


def test_limits_are_separate_per_endpoint_group(store, monkeypatch):
    c = app_with(store, monkeypatch, SEARCH=1, BUILDINGS=2, METRICS=1)
    me = as_client("198.51.100.7")
    assert c.get("/v1/search?q=home", headers=me).status_code == 200
    assert c.get("/v1/search?q=home", headers=me).status_code == 429
    # search's window does not touch the others
    assert c.get("/metrics", headers=me).status_code == 200
    # the list and one building share one window
    assert c.get("/v1/buildings", headers=me).status_code == 200
    assert c.get(f"/v1/buildings/{BUILDING}", headers=me).status_code == 200
    assert c.get(f"/v1/buildings/{BUILDING}", headers=me).status_code == 429
    assert c.get("/v1/buildings", headers=me).status_code == 429
    # the bundle verify upload keeps its own limit
    assert c.get(f"/v1/incidents/{INCIDENT}/bundle/manifest", headers=me).status_code == 200


def test_env_override_and_defaults(store, monkeypatch):
    for name in read_limits.DEFAULTS:
        monkeypatch.delenv(read_limits.env_name(name), raising=False)
    assert {n: read_limits.per_minute(n) for n in read_limits.DEFAULTS} == {
        "SEARCH": 240, "BUILDINGS": 120, "WEEKLY_REPORT": 30, "BUNDLE_READ": 60, "METRICS": 60,
    }
    monkeypatch.setenv("TWINSPOTTER_SEARCH_PER_MINUTE", "5")
    assert read_limits.per_minute("SEARCH") == 5
    monkeypatch.setenv("TWINSPOTTER_SEARCH_PER_MINUTE", "0")
    assert read_limits.per_minute("SEARCH") == 1  # never switched off
    monkeypatch.setenv("TWINSPOTTER_SEARCH_PER_MINUTE", "lots")
    assert read_limits.per_minute("SEARCH") == 240  # unparseable: the default


def test_default_search_limit_allows_a_fast_typist(store, monkeypatch):
    """The command menu sends a debounced query while typing: at least 120 a minute must pass."""
    monkeypatch.delenv("TWINSPOTTER_SEARCH_PER_MINUTE", raising=False)
    c = app_with(store, monkeypatch)
    me = as_client("198.51.100.7")
    codes = {c.get(f"/v1/search?q=ho{i}", headers=me).status_code for i in range(120)}
    assert codes == {200}


def test_limit_counts_rejected_requests_too(store, monkeypatch):
    """A 404 or 422 still did work to find out; it counts, so probing ids does not get around the limit."""
    c = app_with(store, monkeypatch, BUNDLE_READ=2)
    me = as_client("198.51.100.7")
    assert c.get("/v1/incidents/nope/bundle/manifest", headers=me).status_code == 404
    assert c.get("/v1/incidents/nope/bundle/manifest", headers=me).status_code == 404
    assert c.get("/v1/incidents/nope/bundle/manifest", headers=me).status_code == 429
