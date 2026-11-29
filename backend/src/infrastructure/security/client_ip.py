"""Real client IP behind nginx / Railway.

Single source of truth for "who is calling": uvicorn runs with --no-proxy-headers, so ``request.client.host`` is
always the immediate TCP peer (nginx or Railway's edge). X-Forwarded-For / X-Real-IP are honoured here, and only when
that peer belongs to SPAT_TRUSTED_PROXIES. The chain is walked from the right (the hop closest to us) skipping
trusted proxies; the first untrusted address is the client. Entries to its left are client-controlled and ignored.

SPAT_TRUSTED_PROXIES: comma/space separated IPs or CIDRs. Unset = loopback + private ranges + Railway (100.64/10).
Set to an empty string to trust no proxy (X-Forwarded-* is then never read).
"""

from __future__ import annotations

import ipaddress
import logging
import os
from functools import lru_cache

logger = logging.getLogger(__name__)

DEFAULT_TRUSTED_PROXIES = (
    "127.0.0.0/8", "::1/128", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7",
)
ENV_NAME = "SPAT_TRUSTED_PROXIES"
UNKNOWN = "unknown"


@lru_cache(maxsize=8)
def _parse_networks(raw: str):
    networks = []
    for token in raw.replace(",", " ").split():
        try:
            networks.append(ipaddress.ip_network(token, strict=False))
        except ValueError:
            logger.warning("%s: entrada inválida ignorada: %r", ENV_NAME, token)
    return tuple(networks)


def trusted_networks():
    raw = os.environ.get(ENV_NAME)
    return _parse_networks(",".join(DEFAULT_TRUSTED_PROXIES) if raw is None else raw)


def _parse_ip(value):
    """Valid ipaddress object from 'a.b.c.d', 'a.b.c.d:port', '[v6]:port' or '::ffff:a.b.c.d'; None if not an IP."""
    text = (value or "").strip().strip('"')
    if text.startswith("[") and "]" in text:
        text = text[1:text.index("]")]
    elif text.count(":") == 1:
        text = text.split(":", 1)[0]
    try:
        ip = ipaddress.ip_address(text.split("%", 1)[0])
    except ValueError:
        return None
    return ip.ipv4_mapped or ip if isinstance(ip, ipaddress.IPv6Address) else ip


def _is_trusted(ip, networks):
    return any(ip.version == net.version and ip in net for net in networks)


def get_client_ip(request) -> str:
    client = getattr(request, "client", None)
    peer_raw = getattr(client, "host", None)
    if not peer_raw:
        return UNKNOWN
    peer = _parse_ip(peer_raw)
    networks = trusted_networks()
    if peer is None or not _is_trusted(peer, networks):
        return str(peer) if peer else peer_raw  # direct client (or non-IP peer such as the test client): headers are untrusted
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        for entry in reversed(forwarded.split(",")):
            ip = _parse_ip(entry)
            if ip is None:
                break  # malformed hop: stop trusting the header
            if not _is_trusted(ip, networks):
                return str(ip)
    real_ip = _parse_ip(request.headers.get("x-real-ip"))
    if real_ip is not None and not _is_trusted(real_ip, networks):
        return str(real_ip)
    return str(peer)
