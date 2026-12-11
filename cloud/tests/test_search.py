"""Fleet-wide search (`GET /v1/search`, `search.py`) and the `search_fleet` MCP tool."""

from __future__ import annotations

import json

import pytest
from mcp import Client

from factories import device, downgrade, heartbeat, readiness, twin
from twinspotter_cloud.mcp_server import build_server
from twinspotter_cloud.search import MAX_LIMIT, bssid_hex, like_escape, normalise_query, search

KINDS = {"home", "building", "campaign", "event", "bssid", "ssid", "check"}


def ids(results, kind=None):
    return [r["id"] for r in results if kind is None or r["kind"] == kind]


@pytest.fixture
def fleet(store):
    """Homes home-0001..home-0003 and home-1000 in two buildings, distinct BSSIDs, SSIDs and checks."""
    events = [
        twin("home-0001", "2026-12-11T08:00:00Z", building_id="bldg-01", ssid="Sharma_Home",
             subject_bssid="a4:91:b1:22:33:44"),
        twin("home-0002", "2026-12-11T09:00:00Z", building_id="bldg-01", ssid="Iyer 5G",
             subject_bssid="A4:91:B1:55:66:77"),
        downgrade("home-0003", "2026-12-11T10:00:00Z", building_id="bldg-02", ssid="home",
                  subject_bssid="12:34:56:aa:bb:cc", attacker_fp="fp-bbbb0002", client_id="dev-3fa2c1"),
        twin("home-1000", "2026-12-11T07:00:00Z", building_id="bldg-02", ssid="100% Fibre_Net",
             subject_bssid="de:ad:be:ef:00:01", attacker_fp="fp-cccc0003"),
        heartbeat("home-0001", "2026-12-11T08:30:00Z", building_id="bldg-01"),
        readiness("home-0002", "2026-12-11T06:00:00Z", building_id="bldg-01",
                  devices=[device("Espressif", "smart plug", "legacy", device_id="dev-81bc09")]),
    ]
    r = store.ingest(events)
    assert r.accepted == len(events), r.rejected
    return events


# ---- helpers --------------------------------------------------------------------------------------------------


def test_like_escape():
    assert like_escape("100%_x\\") == "100\\%\\_x\\\\"
    assert like_escape("plain") == "plain"


def test_normalise_query():
    assert normalise_query(None) == ""
    assert normalise_query("  a ") == ""
    assert normalise_query(" ab ") == "ab"
    assert normalise_query("x" * 200) == "x" * 64


@pytest.mark.parametrize(
    "q, want",
    [
        ("a4:91:b1:22:33:44", "a491b1223344"),
        ("A4-91-B1-22-33-44", "a491b1223344"),
        ("a491.b122.3344", "a491b1223344"),
        ("A491B1", "a491b1"),
        ("b1:2", "b12"),
        ("home-0001", None),
        ("a4:91:b1:22:33:44:55", None),
        ("a", None),
        ("zz", None),
    ],
)
def test_bssid_hex(q, want):
    assert bssid_hex(q) == want


# ---- matching and ranking -------------------------------------------------------------------------------------


def test_exact_then_prefix_then_substring_ties_by_recency(store, fleet):
    r = search(store, "home-000")
    homes = [x for x in r if x["kind"] == "home"]
    # all three are prefix matches: newest first (home-0003 10:00, home-0002 09:00, home-0001 08:30)
    assert ids(homes) == ["home-0003", "home-0002", "home-0001"]
    assert {x["match"] for x in homes} == {"prefix"}

    r = search(store, "home-0002")
    assert r[0] == {**r[0], "kind": "home", "id": "home-0002", "match": "exact", "href": "/homes/home-0002"}

    # "home": the SSID "home" is an exact match and ranks above every home id (prefix) and "Sharma_Home" (substring)
    r = search(store, "HOME")
    assert (r[0]["kind"], r[0]["id"], r[0]["match"]) == ("ssid", "home", "exact")
    ranks = [("exact", "prefix", "substring").index(x["match"]) for x in r]
    assert ranks == sorted(ranks)
    assert ids(r, "ssid")[-1] == "Sharma_Home"
    assert next(x for x in r if x["id"] == "Sharma_Home")["match"] == "substring"


def test_case_insensitive_and_typed_results(store, fleet):
    r = search(store, "SHARMA")
    assert ids(r) == ["Sharma_Home"]
    s = r[0]
    assert s["kind"] == "ssid" and s["match"] == "prefix"
    assert s["href"] == f"/homes/home-0001?event={fleet[0]['event_id']}"
    assert set(s) == {"kind", "id", "label", "href", "detail", "match", "last_seen"}
    assert s["last_seen"] == "2026-12-11T08:00:00Z"


def test_buildings_link_to_the_building_route(store, fleet):
    r = search(store, "bldg")
    assert ids(r, "building") == ["bldg-02", "bldg-01"]  # bldg-02 seen last (10:00)
    b = next(x for x in r if x["id"] == "bldg-01")
    assert b["href"] == "/buildings/bldg-01"
    assert "2 homes" in b["detail"]


def test_events_by_id(store, fleet):
    eid = fleet[2]["event_id"]
    r = search(store, eid.upper())
    assert r[0]["kind"] == "event" and r[0]["id"] == eid and r[0]["match"] == "exact"
    assert r[0]["href"] == f"/homes/home-0003?event={eid}"
    assert "Downgrade attempt" in r[0]["detail"]
    hb = fleet[4]["event_id"]
    assert search(store, hb[:12])[0]["id"] == hb


def test_checks(store, fleet):
    r = search(store, "rsn_down")
    assert ids(r) == ["rsn_downgrade"]
    assert r[0]["kind"] == "check" and r[0]["match"] == "prefix"
    assert r[0]["href"] == f"/homes/home-0003?event={fleet[2]['event_id']}"
    assert search(store, "rsn_downgrade")[0]["match"] == "exact"
    # rssi_geometry is in three incidents across three homes
    g = search(store, "geometry")
    assert ids(g) == ["rssi_geometry"] and "3 incidents across 3 homes" in g[0]["detail"]


def test_campaigns_by_id_and_fingerprint(store):
    store.ingest([
        twin("home-0001", "2026-12-11T08:00:00Z", attacker_fp="fp-dddd0004"),
        twin("home-0002", "2026-12-11T08:10:00Z", attacker_fp="fp-dddd0004"),
    ])
    r = search(store, "fp-dddd")
    assert [x["kind"] for x in r] == ["campaign"]
    cid = r[0]["id"]
    assert cid.startswith("cmp-") and r[0]["href"] == f"/campaigns#{cid}"
    assert "fp-dddd0004" in r[0]["detail"] and "2 homes" in r[0]["detail"]
    assert search(store, cid)[0] == {**r[0], "match": "exact"}


# ---- BSSIDs ---------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("q", ["a4:91:b1:22:33:44", "A4-91-B1-22-33-44", "a491b1223344", "A491.B122.3344"])
def test_full_bssid_in_any_form_is_an_exact_match(store, fleet, q):
    r = search(store, q)
    assert (r[0]["kind"], r[0]["id"], r[0]["match"]) == ("bssid", "a4:91:b1:22:33:44", "exact")
    assert r[0]["href"] == f"/homes/home-0001?event={fleet[0]['event_id']}"


def test_partial_bssid(store, fleet):
    r = search(store, "A4-91-b1")
    # both start with a4:91:b1; the newer (home-0002, stored in upper case) first, shown in lower case
    assert ids(r, "bssid") == ["a4:91:b1:55:66:77", "a4:91:b1:22:33:44"]
    assert {x["match"] for x in r if x["kind"] == "bssid"} == {"prefix"}
    r = search(store, "bb:cc")
    assert ids(r, "bssid") == ["12:34:56:aa:bb:cc"] and r[0]["match"] == "substring"


def test_hrefs_keep_odd_ids_inside_one_path_segment(store):
    store.ingest([twin("home/../x?y#z", "2026-12-11T08:00:00Z", building_id="b 1/2")])
    r = search(store, "home/")
    assert r[0]["href"] == "/homes/home%2F..%2Fx%3Fy%23z"
    assert search(store, "b 1/")[0]["href"] == "/buildings/b%201%2F2"


# ---- input handling -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("q", ["", " ", "h", " h ", None])
def test_short_or_empty_query_returns_nothing(store, fleet, q):
    assert search(store, q) == []


def test_like_wildcards_match_only_themselves(store, fleet):
    assert search(store, "%%") == []
    assert search(store, "__") == []
    assert search(store, "e_0") == []        # would match "e-0" in every home id if "_" were a wildcard
    assert search(store, "%home") == []
    assert search(store, "home%") == []
    r = search(store, "100%")
    assert ids(r) == ["100% Fibre_Net"]
    assert ids(search(store, "fibre_net")) == ["100% Fibre_Net"]
    assert search(store, "fibre\\") == []
    assert search(store, "'; DROP TABLE events; --") == []
    assert store.count() == len(fleet)


def test_limit(store):
    store.ingest([twin(f"home-{i:04d}", f"2026-12-11T{i % 24:02d}:00:00Z") for i in range(60)])
    assert len(search(store, "home-")) == 20
    assert len(search(store, "home-", limit=5)) == 5
    assert len(search(store, "home-", limit=500)) == MAX_LIMIT
    assert len(search(store, "home-", limit=0)) == 1


def test_long_query_is_cut_to_64(store, fleet):
    assert search(store, "home-0001" + "x" * 100) == []
    assert ids(search(store, "home-0001" + " " * 100)) == ["home-0001"]


# ---- privacy --------------------------------------------------------------------------------------------------


def test_client_and_device_identifiers_are_never_searched_or_returned(store, fleet):
    # A gateway that broke the rule and sent a client's address in clear, in client_id and in evidence text
    leaky = downgrade("home-0004", "2026-12-11T11:00:00Z", client_id="f0:9f:c2:11:22:33",
                      subject_bssid="66:77:88:99:aa:bb")
    leaky["evidence"][0]["observed"] = "client f0:9f:c2:11:22:33 associated with WPA2-PSK"
    assert store.ingest([leaky]).accepted == 1
    for q in ("f0:9f:c2:11:22:33", "f09fc2", "F0-9F-C2", "dev-3fa2c1", "3fa2c1", "dev-81bc09", "node-1"):
        assert search(store, q) == [], q
    blob = json.dumps([search(store, q, limit=50) for q in ("home", "a4", "dev", "bb", "rsn", "bldg", "f0")])
    for secret in ("f0:9f:c2", "f09fc2", "dev-3fa2c1", "dev-81bc09"):
        assert secret not in blob


# ---- HTTP and MCP ---------------------------------------------------------------------------------------------


def test_http_endpoint(client, store, fleet):
    r = client.get("/v1/search", params={"q": "  Home-0001 "})
    assert r.status_code == 200
    body = r.json()
    assert body["query"] == "Home-0001" and body["count"] == 1
    assert body["results"][0]["href"] == "/homes/home-0001"
    assert {x["kind"] for x in client.get("/v1/search", params={"q": "a", "limit": 50}).json()["results"]} == set()
    assert client.get("/v1/search").json() == {"query": "", "count": 0, "results": []}
    assert client.get("/v1/search", params={"q": "home", "limit": 3}).json()["count"] == 3
    assert client.get("/v1/search", params={"q": "home", "limit": 51}).status_code == 422
    assert client.get("/v1/search", params={"q": "home", "limit": 0}).status_code == 422
    kinds = {x["kind"] for q in ("home", "a4", "bldg", "rsn") for x in client.get(f"/v1/search?q={q}").json()["results"]}
    assert kinds <= KINDS


@pytest.mark.anyio
async def test_mcp_tool(store, fleet):
    async with Client(build_server(store), raise_exceptions=True) as c:
        r = await c.call_tool("search_fleet", {"query": "a4-91-b1-22-33-44"})
        assert not r.is_error
        s = r.structured_content
        assert s["count"] == 1 and s["results"][0]["id"] == "a4:91:b1:22:33:44"
        r = await c.call_tool("search_fleet", {"query": "x"})
        assert r.structured_content["count"] == 0
