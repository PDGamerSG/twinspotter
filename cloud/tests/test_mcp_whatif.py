"""Read-only MCP tools for the migration what-if and the dry-run USP plan."""

from __future__ import annotations

import pytest
from mcp import Client

from conftest import load_sample
from twinspotter_cloud.mcp_server import build_server
from twinspotter_cloud.store import Store
from twinspotter_cloud.whatif import TARGETS


@pytest.fixture
def mcp_store():
    s = Store(":memory:")
    s.ingest(load_sample())
    yield s
    s.close()


@pytest.fixture
async def client(mcp_store):
    async with Client(build_server(mcp_store), raise_exceptions=True) as c:
        yield c


@pytest.mark.anyio
async def test_home_migration_whatif(client):
    r = await client.call_tool("home_migration_whatif", {"home_id": "home-0042"})
    assert not r.is_error
    w = r.structured_content
    assert [t["target"] for t in w["targets"]] == list(TARGETS)
    only = next(t for t in w["targets"] if t["target"] == "wpa3_only")
    # sample home: Galaxy S24 (fine), smart plug (blocked: no SAE), AX201 (SAE + PMF capable: fine)
    assert only["summary"]["blocked"] == 1
    assert only["summary"]["fine"] == 2


@pytest.mark.anyio
async def test_home_migration_whatif_one_target(client):
    r = await client.call_tool("home_migration_whatif", {"home_id": "home-0042", "target": "wifi7_mlo"})
    assert [t["target"] for t in r.structured_content["targets"]] == ["wifi7_mlo"]


@pytest.mark.anyio
async def test_fleet_migration_whatif(client):
    r = await client.call_tool("fleet_migration_whatif", {"limit": 5})
    f = r.structured_content
    assert f["homes_evaluated"] == 1
    assert {t["target"] for t in f["targets"]} == set(TARGETS)


@pytest.mark.anyio
async def test_home_usp_plan(client):
    r = await client.call_tool("home_usp_plan", {"home_id": "home-0042"})
    p = r.structured_content
    assert p["dry_run"] is True
    assert [o["param"] for o in p["operations"]] == ["MFPConfig", "ModeEnabled"]
    assert p["manual_actions"][0]["action"] == "move_to_iot_network"


@pytest.mark.anyio
async def test_unknown_home_is_a_tool_error(mcp_store):
    async with Client(build_server(mcp_store)) as c:
        for tool in ("home_migration_whatif", "home_usp_plan"):
            r = await c.call_tool(tool, {"home_id": "nope"})
            assert r.is_error
