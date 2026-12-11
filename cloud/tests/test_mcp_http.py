"""The read-only MCP tools over streamable HTTP at /mcp, inside the Fleet API."""

from __future__ import annotations

import contextlib

import httpx2
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from twinspotter_cloud.api import create_app

TOOLS = {
    "home_security_status",
    "fleet_incidents",
    "fleet_campaigns",
    "home_migration_plan",
    "fleet_readiness",
    "fleet_summary",
    "fleet_health",
    "home_migration_whatif",
    "fleet_migration_whatif",
    "home_usp_plan",
    "household_answers",
    "search_fleet",
}
HEADERS = {"accept": "application/json, text/event-stream", "content-type": "application/json"}
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
}


@contextlib.asynccontextmanager
async def mcp_client(app):
    """An MCP client talking to the app over HTTP (in-process transport), with the app's lifespan running."""
    async with app.router.lifespan_context(app):
        http = httpx2.AsyncClient(transport=httpx2.ASGITransport(app=app), base_url="http://fleet.test")
        async with http, Client(streamable_http_client("http://fleet.test/mcp", http_client=http)) as c:
            yield c


@pytest.mark.anyio
async def test_initialize_list_and_call_over_http(store, sample_events):
    store.ingest(sample_events)
    app = create_app(store, read_only=True)
    async with mcp_client(app) as c:
        tools = (await c.list_tools()).tools
        assert {t.name for t in tools} == TOOLS
        r = await c.call_tool("fleet_summary", {})
        assert not r.is_error
        assert r.structured_content["homes_total"] >= 1
        r = await c.call_tool("home_security_status", {"home_id": "home-0042"})
        assert r.structured_content["status"] == "critical"


@pytest.mark.anyio
async def test_unknown_home_is_a_tool_error_over_http(store, sample_events):
    store.ingest(sample_events)
    async with mcp_client(create_app(store)) as c:
        r = await c.call_tool("home_security_status", {"home_id": "home-9999"})
        assert r.is_error


def test_raw_json_rpc_initialize_and_tools_list(store, sample_events):
    store.ingest(sample_events)
    with TestClient(create_app(store, read_only=True)) as client:
        r = client.post("/mcp", json=INIT, headers=HEADERS)
        assert r.status_code == 200, r.text
        assert r.json()["result"]["serverInfo"]["name"] == "twinspotter-fleet"
        r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                        headers={**HEADERS, "mcp-protocol-version": "2025-06-18"})
        assert r.status_code == 200, r.text
        assert {t["name"] for t in r.json()["result"]["tools"]} == TOOLS


def test_rate_limit_per_client(store):
    with TestClient(create_app(store, mcp_per_minute=3)) as client:
        for _ in range(3):
            assert client.post("/mcp", json=INIT, headers=HEADERS).status_code == 200
        r = client.post("/mcp", json=INIT, headers=HEADERS)
        assert r.status_code == 429
        assert int(r.headers["retry-after"]) >= 1
        assert r.json()["error"]["code"] == -32000
        # another client (the proxy's own X-Forwarded-For entry) has its own budget
        r = client.post("/mcp", json=INIT, headers={**HEADERS, "x-forwarded-for": "203.0.113.7"})
        assert r.status_code == 200
        # the rest of the API is not limited by it
        assert client.get("/v1/health").status_code == 200


def test_mcp_can_be_switched_off(store, monkeypatch):
    monkeypatch.setenv("TWINSPOTTER_MCP_HTTP", "0")
    with TestClient(create_app(store)) as client:
        assert client.post("/mcp", json=INIT, headers=HEADERS).status_code in (404, 405)


def test_mcp_route_comes_before_the_dashboard(store, tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>dashboard</title>")
    with TestClient(create_app(store, static_dir=tmp_path)) as client:
        assert client.post("/mcp", json=INIT, headers=HEADERS).status_code == 200
        assert "dashboard" in client.get("/").text
