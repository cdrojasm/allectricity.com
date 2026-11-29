"""Outbound HTTP that cannot be aimed at internal addresses (SSRF).

`validate_outbound_url` checks a URL (scheme, host allowlist, DNS answers) and returns the addresses it
resolved; `safe_fetch` connects to exactly those addresses (no second DNS lookup, so DNS rebinding cannot
swap in a private one), follows redirects by hand re-validating every hop, and caps time and size.

Environment:
- SPAT_OUTBOUND_ALLOWED_SCHEMES  comma list, default "https" (add "http" only for a trusted local service).
- SPAT_OUTBOUND_ALLOWED_HOSTS    comma list of hosts or "*.suffix"; when set, no other host is reachable.
- SPAT_OUTBOUND_ALLOW_PRIVATE    "1" lets private addresses through (local development against a stub only).
"""

import http.client
import ipaddress
import os
import socket
import ssl
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

DEFAULT_TIMEOUT_S = 10.0
DEFAULT_MAX_BYTES = 512_000
MAX_REDIRECTS = 3
BLOCKED_HOSTS = {"metadata.google.internal", "metadata", "instance-data"}


class UnsafeURL(ValueError):
    """The URL is not allowed as an outbound target."""


class ResponseTooLarge(OSError):
    pass


@dataclass(frozen=True)
class ValidatedURL:
    url: str
    scheme: str
    host: str
    port: int
    addresses: tuple[str, ...]


def _csv(name: str, default: str = "") -> list[str]:
    return [item.strip().lower() for item in os.getenv(name, default).split(",") if item.strip()]


def is_public_address(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address.is_global and not address.is_multicast


def _host_allowed(host: str, allowed: list[str]) -> bool:
    return any(host == item or (item.startswith("*.") and host.endswith(item[1:])) for item in allowed)


def validate_outbound_url(url, *, allowed_hosts=None, allowed_schemes=None, resolver=None) -> ValidatedURL:
    """Return the validated URL with its resolved addresses, or raise `UnsafeURL`."""
    if not isinstance(url, str) or not url or len(url) > 2048 or any(c in url for c in "\r\n\t "):
        raise UnsafeURL("invalid URL")
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as exc:
        raise UnsafeURL("invalid URL") from exc
    schemes = allowed_schemes if allowed_schemes is not None else _csv("SPAT_OUTBOUND_ALLOWED_SCHEMES", "https")
    if parts.scheme not in schemes:
        raise UnsafeURL(f"scheme {parts.scheme!r} is not allowed")
    host = (parts.hostname or "").rstrip(".").lower()
    if not host or parts.username is not None or parts.password is not None:
        raise UnsafeURL("URL must have a host and no credentials")
    if host in BLOCKED_HOSTS or host.endswith((".internal", ".local", ".localhost")) or host == "localhost":
        raise UnsafeURL("host is not allowed")
    allowlist = allowed_hosts if allowed_hosts is not None else _csv("SPAT_OUTBOUND_ALLOWED_HOSTS")
    if allowlist and not _host_allowed(host, [item.lower() for item in allowlist]):
        raise UnsafeURL("host is not in the outbound allowlist")
    port = port or (443 if parts.scheme == "https" else 80)
    resolve = resolver or (lambda name, number: [item[4][0] for item in socket.getaddrinfo(
        name, number, type=socket.SOCK_STREAM)])
    try:
        addresses = tuple(dict.fromkeys(resolve(host, port)))
    except OSError as exc:
        raise UnsafeURL("host does not resolve") from exc
    if not addresses:
        raise UnsafeURL("host does not resolve")
    if os.getenv("SPAT_OUTBOUND_ALLOW_PRIVATE") != "1" and not all(is_public_address(a) for a in addresses):
        raise UnsafeURL("host resolves to a non-public address")
    return ValidatedURL(url, parts.scheme, host, port, addresses)


class _PinnedMixin:
    pinned_address: str

    def _open_socket(self):
        return socket.create_connection((self.pinned_address, self.port), self.timeout)


class _PinnedHTTP(_PinnedMixin, http.client.HTTPConnection):
    def connect(self):
        self.sock = self._open_socket()


class _PinnedHTTPS(_PinnedMixin, http.client.HTTPSConnection):
    def connect(self):
        sock = self._open_socket()
        self.sock = ssl.create_default_context().wrap_socket(sock, server_hostname=self.host)


def safe_fetch(url, *, headers=None, timeout=DEFAULT_TIMEOUT_S, max_bytes=DEFAULT_MAX_BYTES,
               max_redirects=MAX_REDIRECTS, truncate=False, validate=validate_outbound_url, connection_factory=None):
    """GET `url` and return (status, headers, body bytes). Raises UnsafeURL, ResponseTooLarge or OSError."""
    current = url
    for _hop in range(max_redirects + 1):
        target = validate(current)
        factory = connection_factory or (_PinnedHTTPS if target.scheme == "https" else _PinnedHTTP)
        connection = factory(target.host, target.port, timeout=timeout)
        connection.pinned_address = target.addresses[0]
        try:
            parts = urlsplit(target.url)
            connection.request("GET", (parts.path or "/") + (f"?{parts.query}" if parts.query else ""),
                               headers={"Host": parts.netloc, "Accept-Encoding": "identity", **(headers or {})})
            response = connection.getresponse()
            if response.status in {301, 302, 303, 307, 308}:
                location = response.getheader("Location")
                if not location:
                    raise OSError("redirect without Location")
                current = urljoin(target.url, location)  # validated again on the next loop
                continue
            declared = response.getheader("Content-Length")
            if not truncate and declared and declared.isdigit() and int(declared) > max_bytes:
                raise ResponseTooLarge("response too large")
            body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                if not truncate:
                    raise ResponseTooLarge("response too large")
                body = body[:max_bytes]
            return response.status, dict(response.getheaders()), body
        finally:
            connection.close()
    raise OSError("too many redirects")
