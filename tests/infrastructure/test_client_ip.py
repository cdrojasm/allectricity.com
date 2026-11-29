from types import SimpleNamespace

import pytest

from src.infrastructure.security import client_ip
from src.infrastructure.security.client_ip import get_client_ip


def req(peer, **headers):
    return SimpleNamespace(client=SimpleNamespace(host=peer) if peer else None,
                           headers={k.lower().replace("_", "-"): v for k, v in headers.items()})


@pytest.fixture(autouse=True)
def default_env(monkeypatch):
    monkeypatch.delenv("SPAT_TRUSTED_PROXIES", raising=False)


def test_untrusted_peer_ignores_forwarded_headers():
    assert get_client_ip(req("203.0.113.9", X_Forwarded_For="1.2.3.4", X_Real_IP="5.6.7.8")) == "203.0.113.9"


def test_trusted_peer_uses_forwarded_for_and_real_ip():
    assert get_client_ip(req("10.0.0.5", X_Forwarded_For="198.51.100.7")) == "198.51.100.7"
    assert get_client_ip(req("172.18.0.2", X_Real_IP="198.51.100.8")) == "198.51.100.8"
    assert get_client_ip(req("100.64.3.4", X_Forwarded_For="2001:db8::1")) == "2001:db8::1"


def test_rightmost_untrusted_hop_wins_over_spoofed_left_entries():
    header = "6.6.6.6, 198.51.100.7, 100.64.0.2, 10.1.1.1"
    assert get_client_ip(req("10.0.0.5", X_Forwarded_For=header)) == "198.51.100.7"


def test_trusted_peer_without_headers_or_all_trusted_returns_peer():
    assert get_client_ip(req("10.0.0.5")) == "10.0.0.5"
    assert get_client_ip(req("10.0.0.5", X_Forwarded_For="10.0.0.9, 127.0.0.1")) == "10.0.0.5"


def test_malformed_hop_stops_trust():
    assert get_client_ip(req("10.0.0.5", X_Forwarded_For="1.2.3.4, garbage")) == "10.0.0.5"
    assert get_client_ip(req("10.0.0.5", X_Forwarded_For="1.2.3.4, 198.51.100.7:4433")) == "198.51.100.7"


def test_ipv4_mapped_ipv6_is_normalized():
    assert get_client_ip(req("::ffff:10.0.0.5", X_Forwarded_For="::ffff:198.51.100.7")) == "198.51.100.7"


def test_missing_client_and_non_ip_peer():
    assert get_client_ip(req(None)) == "unknown"
    assert get_client_ip(req("testclient", X_Forwarded_For="1.2.3.4")) == "testclient"


def test_env_override_and_empty_disables_trust(monkeypatch):
    monkeypatch.setenv("SPAT_TRUSTED_PROXIES", "203.0.113.0/24, nonsense")
    assert get_client_ip(req("203.0.113.5", X_Forwarded_For="198.51.100.7")) == "198.51.100.7"
    assert get_client_ip(req("10.0.0.5", X_Forwarded_For="198.51.100.7")) == "10.0.0.5"
    monkeypatch.setenv("SPAT_TRUSTED_PROXIES", "")
    assert get_client_ip(req("10.0.0.5", X_Forwarded_For="198.51.100.7")) == "10.0.0.5"
    assert client_ip.trusted_networks() == ()
