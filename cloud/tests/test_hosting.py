"""Hosted demo behaviour: read-only ingest and serving the built dashboard from the API."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from twinspotter_cloud.api import create_app


@pytest.fixture
def site(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><title>dashboard</title>")
    (tmp_path / "assets" / "app.js").write_text("console.log('app')")
    return tmp_path


def test_ingest_is_open_by_default(client, sample_events):
    r = client.post("/v1/events", json=sample_events)
    assert r.status_code == 200
    assert r.json()["accepted"] == len(sample_events)


def test_read_only_rejects_ingest_and_keeps_reads(store, sample_events):
    store.ingest(sample_events)
    client = TestClient(create_app(store, read_only=True))

    r = client.post("/v1/events", json=sample_events)
    assert r.status_code == 403
    assert "read-only" in r.json()["detail"]

    assert client.get("/v1/homes").status_code == 200
    assert client.get("/v1/health").json()["events"] == len(sample_events)


def test_read_only_comes_from_environment(store, sample_events, monkeypatch):
    monkeypatch.setenv("TWINSPOTTER_READ_ONLY", "1")
    client = TestClient(create_app(store))
    assert client.post("/v1/events", json=sample_events).status_code == 403


def test_static_dir_serves_dashboard_files(store, site):
    client = TestClient(create_app(store, static_dir=site))

    r = client.get("/")
    assert r.status_code == 200
    assert "dashboard" in r.text

    r = client.get("/assets/app.js")
    assert r.status_code == 200
    assert "console.log" in r.text


def test_static_dir_falls_back_to_index_for_client_routes(store, site):
    client = TestClient(create_app(store, static_dir=site))
    r = client.get("/homes/home-0042")
    assert r.status_code == 200
    assert "dashboard" in r.text


def test_static_dir_does_not_shadow_the_api(store, site):
    client = TestClient(create_app(store, static_dir=site))
    assert client.get("/v1/health").json()["status"] == "ok"
    r = client.get("/v1/no-such-endpoint")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/json")


def test_static_dir_cannot_escape_its_root(store, site):
    (site.parent / "secret.txt").write_text("secret")
    client = TestClient(create_app(store, static_dir=site))
    for path in ("/..%2Fsecret.txt", "/%2E%2E/secret.txt", "/assets/..%2F..%2Fsecret.txt"):
        assert "secret" not in client.get(path).text


def test_no_static_dir_means_no_site(client):
    assert client.get("/").status_code == 404
