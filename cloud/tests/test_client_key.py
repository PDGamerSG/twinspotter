"""Which address the rate limiters count a request against."""

from twinspotter_cloud.assistant import client_key


def test_last_forwarded_entry_without_a_trusted_header(monkeypatch):
    monkeypatch.delenv("TWINSPOTTER_CLIENT_IP_HEADER", raising=False)
    headers = {"x-forwarded-for": "6.6.6.6, 10.0.0.7", "cf-connecting-ip": "1.2.3.4"}
    assert client_key(headers, "127.0.0.1") == "10.0.0.7"


def test_peer_when_no_proxy_headers(monkeypatch):
    monkeypatch.delenv("TWINSPOTTER_CLIENT_IP_HEADER", raising=False)
    assert client_key({}, "192.0.2.9") == "192.0.2.9"
    assert client_key({}, None) == "unknown"


def test_trusted_edge_header_wins(monkeypatch):
    monkeypatch.setenv("TWINSPOTTER_CLIENT_IP_HEADER", "CF-Connecting-IP")
    headers = {"x-forwarded-for": "6.6.6.6, 172.70.1.1", "cf-connecting-ip": "203.0.113.5"}
    assert client_key(headers, "10.0.0.1") == "203.0.113.5"


def test_trusted_header_missing_falls_back(monkeypatch):
    monkeypatch.setenv("TWINSPOTTER_CLIENT_IP_HEADER", "cf-connecting-ip")
    assert client_key({"x-forwarded-for": "6.6.6.6, 172.70.1.1"}, None) == "172.70.1.1"
    assert client_key({"cf-connecting-ip": "  "}, "192.0.2.1") == "192.0.2.1"
