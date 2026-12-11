"""MCP tools for operator agents: in-memory and over stdio."""

from __future__ import annotations

import os
import sys

import pytest
from mcp import Client, StdioServerParameters

from conftest import SAMPLE_FILE, load_sample
from twinspotter_cloud.mcp_server import build_server
from twinspotter_cloud.seed import seed_file
from twinspotter_cloud.store import Store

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
async def test_lists_every_tool_with_descriptions(client):
    tools = (await client.list_tools()).tools
    assert {t.name for t in tools} == TOOLS
    for t in tools:
        assert t.description and len(t.description) > 20


def test_docs_state_the_tool_count():
    """The tool count is written out in the root README and the module docstring; keep them in step."""
    import pathlib

    from twinspotter_cloud import mcp_server

    words = {9: "nine", 10: "ten", 11: "eleven", 12: "twelve", 13: "thirteen"}
    word = words[len(TOOLS)]
    readme = (pathlib.Path(__file__).resolve().parents[2] / "README.md").read_text(encoding="utf-8")
    assert f"{word} read-only MCP tools" in readme
    assert f"as {word} read-only tools" in mcp_server.__doc__


def test_dashboard_states_the_tool_count():
    """The dashboard writes the count as a numeral ("12 read-only tools"; the narrow architecture diagram splits it
    over two lines as "12 read-only" and "tools"). Every place must give the number of tools the server has."""
    import pathlib
    import re

    src = pathlib.Path(__file__).resolve().parents[2] / "dashboard" / "src"
    found = {
        (str(f.relative_to(src)), int(n))
        for f in sorted(src.rglob("*.ts*"))
        for n in re.findall(r"\b(\d+) read-only(?: MCP)?(?: tools\b|\"|\s*$)", f.read_text(encoding="utf-8"), re.M)
    }
    assert found, "no tool count found in the dashboard"
    assert {n for _, n in found} == {len(TOOLS)}, sorted(found)


@pytest.mark.anyio
async def test_home_security_status(client):
    r = await client.call_tool("home_security_status", {"home_id": "home-0042"})
    assert not r.is_error
    s = r.structured_content
    assert s["home_id"] == "home-0042"
    assert s["status"] == "critical"
    assert s["open_incidents"] == 2
    assert s["readiness_score"] == 62
    assert s["witnesses_online"] == 2
    assert s["latest_incident"]["type"] == "downgrade_attempt"
    assert s["latest_incident"]["explanation"]["title"]
    assert s["campaign_ids"]


@pytest.mark.anyio
async def test_home_security_status_in_tamil(client):
    r = await client.call_tool("home_security_status", {"home_id": "home-0042", "lang": "ta"})
    assert r.structured_content["latest_incident"]["explanation"]["lang"] == "ta"


@pytest.mark.anyio
async def test_unknown_home_is_a_tool_error():
    s = Store(":memory:")
    async with Client(build_server(s)) as c:
        r = await c.call_tool("home_security_status", {"home_id": "home-9999"})
        assert r.is_error
        assert "home-9999" in r.content[0].text


@pytest.mark.anyio
async def test_fleet_incidents_with_filters(client):
    r = await client.call_tool("fleet_incidents", {"severity": "critical"})
    incidents = r.structured_content["incidents"]
    assert [i["home_id"] for i in incidents] == ["home-0042", "home-0042"]
    assert "evidence" in incidents[0]
    r = await client.call_tool("fleet_incidents", {"home_id": "home-0043"})
    assert r.structured_content["count"] == 1


@pytest.mark.anyio
async def test_fleet_campaigns(client):
    r = await client.call_tool("fleet_campaigns", {})
    cs = r.structured_content["campaigns"]
    assert len(cs) == 1
    assert cs[0]["attacker_fp"] == "fp-9c41d2a7"
    assert [h["home_id"] for h in cs[0]["homes"]] == ["home-0042", "home-0043"]


@pytest.mark.anyio
async def test_home_migration_plan(client):
    r = await client.call_tool("home_migration_plan", {"home_id": "home-0042"})
    p = r.structured_content
    assert p["home_score"] == 62
    assert p["security_mode"] == "WPA3-transition"
    assert [s["action"] for s in p["steps"]] == ["move_to_iot_network", "require_pmf", "set_wpa3_only"]
    assert {b["device_id"] for b in p["blocking_devices"]} == {"dev-81bc09", "dev-55d0e7"}
    assert p["ready_devices"] == 1
    assert p["can_switch_to_wpa3_only_now"] is False


@pytest.mark.anyio
async def test_home_migration_plan_text_in_hindi(client):
    r = await client.call_tool("home_migration_plan", {"home_id": "home-0042", "lang": "hi"})
    steps = r.structured_content["steps_text"]
    assert len(steps) == 3
    assert "WPA3" in steps[2] and "सिर्फ़" in steps[2]


@pytest.mark.anyio
async def test_unknown_home_migration_plan_is_a_tool_error(mcp_store):
    async with Client(build_server(mcp_store)) as c:
        r = await c.call_tool("home_migration_plan", {"home_id": "nope"})
        assert r.is_error


@pytest.mark.anyio
async def test_migration_plan_without_report_says_unavailable(client):
    r = await client.call_tool("home_migration_plan", {"home_id": "home-0043"})
    assert r.structured_content["available"] is False


@pytest.mark.anyio
async def test_stdio_server_lists_and_answers(tmp_path):
    db = tmp_path / "fleet.db"
    seed_file(SAMPLE_FILE, db)
    cloud_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "twinspotter_cloud.mcp_server"],
        env={"TWINSPOTTER_DB": str(db), "PYTHONPATH": cloud_dir},
        cwd=cloud_dir,
    )
    async with Client(params) as c:
        names = {t.name for t in (await c.list_tools()).tools}
        assert names == TOOLS
        r = await c.call_tool("fleet_campaigns", {})
        assert r.structured_content["campaigns"][0]["attacker_fp"] == "fp-9c41d2a7"


@pytest.mark.anyio
async def test_fleet_readiness_and_summary(client):
    r = await client.call_tool("fleet_readiness", {"limit": 1})
    assert r.structured_content["median_score"] == 62
    assert len(r.structured_content["blocking_models"]) == 1
    r = await client.call_tool("fleet_summary", {})
    assert r.structured_content["active_campaigns"] == 1
    assert r.structured_content["homes_total"] == 2


@pytest.mark.anyio
async def test_home_with_only_a_notice_is_not_under_attack(client):
    r = await client.call_tool("home_security_status", {"home_id": "home-0043"})
    s = r.structured_content
    assert s["status"] == "notice"
    assert s["open_incidents"] == 0
    assert s["open_notices"] == 1
    assert "not" in s["status_meaning"] and "confirm" in s["status_meaning"]
    assert s["latest_incident"]["kind"] == "notice"
    assert s["latest_incident"]["explanation"]["kind"] == "notice"


@pytest.mark.anyio
async def test_incident_and_campaign_tools_carry_the_distinction(client):
    r = await client.call_tool("fleet_incidents", {"kind": "notice"})
    assert [i["home_id"] for i in r.structured_content["incidents"]] == ["home-0043"]
    r = await client.call_tool("fleet_campaigns", {})
    c = r.structured_content["campaigns"][0]
    assert c["confirmed"] is True
    assert {h["home_id"]: h["notice_only"] for h in c["homes"]} == {"home-0042": False, "home-0043": True}
    r = await client.call_tool("fleet_summary", {})
    assert r.structured_content["open_notices"] == 1
