"""Input limits, SSRF guard and webhook replay helpers."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError

from src.infrastructure.entrypoint.api.fastapi_app import create_app
from src.infrastructure.entrypoint.api.schemas import GroundingArtifactRequest  # noqa: F401  (import check)
from src.infrastructure.security import ssrf, webhook_replay
from src.infrastructure.security.body_limit import BodySizeLimitMiddleware
from src.infrastructure.security.container import build_services
from src.infrastructure.security.input_limits import BoundedDict, check_json
from src.infrastructure.security.settings import Settings


# ---- bounded JSON -------------------------------------------------------------------------------------------

class Holder(BaseModel):
    data: BoundedDict


def test_bounded_json_rejects_deep_wide_and_long_values():
    Holder(data={"a": {"b": [1, 2, 3]}})
    deep = leaf = {}
    for _ in range(40):
        leaf["x"] = {}
        leaf = leaf["x"]
    with pytest.raises(ValidationError):
        Holder(data=deep)
    with pytest.raises(ValidationError):
        Holder(data={"a": list(range(30_000))})
    with pytest.raises(ValidationError):
        Holder(data={"a": "x" * 30_000})
    with pytest.raises(ValidationError):
        Holder(data={"k" * 500: 1})
    with pytest.raises(ValueError):
        check_json([[[[1]]]], max_depth=3)


# ---- body size ----------------------------------------------------------------------------------------------

def small_app(default_limit=1000):
    app = FastAPI()
    app.add_middleware(BodySizeLimitMiddleware, default_limit=default_limit,
                       route_limits=(("/tiny", 10),))

    @app.post("/echo")
    async def echo(request: Request):
        return {"size": len(await request.body())}

    @app.post("/tiny")
    async def tiny(request: Request):
        return {"size": len(await request.body())}

    return TestClient(app)


def test_body_over_limit_is_413_by_content_length_and_when_chunked():
    client = small_app()
    assert client.post("/echo", content=b"x" * 900).json() == {"size": 900}
    assert client.post("/echo", content=b"x" * 1001).status_code == 413
    chunked = client.post("/echo", content=(b"x" * 400 for _ in range(5)))  # no Content-Length
    assert chunked.status_code == 413
    assert client.post("/tiny", content=b"x" * 11).status_code == 413
    assert client.post("/tiny", content=b"x" * 10).status_code == 200
    assert client.get("/echo").status_code == 405  # GET is never counted


@pytest.fixture
def api(tmp_path, monkeypatch):
    db_url = f"sqlite:///{tmp_path / 'sec.db'}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("MINIO_WEBHOOK_AUTH_TOKEN", "s3cret")
    config = Path("backend/alembic.ini") if Path("backend/alembic.ini").exists() else Path("alembic.ini")
    command.upgrade(Config(str(config)), "head")
    settings = Settings(database_url=db_url, jwt_secret="test-only-secret-" * 4,
                        mail_key=Fernet.generate_key().decode(), environment="test")
    services = build_services(settings)
    with TestClient(create_app(settings, services)) as client:
        yield client
    services.store.engine.dispose()


def test_real_api_refuses_oversized_optimizer_and_auth_bodies_before_parsing(api):
    big = b'{"x":"' + b"a" * 2_000_000 + b'"}'
    response = api.post("/api/v1/projects/p/optimizer/topology-runs", content=big,
                        headers={"content-type": "application/json"})
    assert response.status_code == 413
    assert api.post("/api/v1/auth/login", content=b"x" * 70_000).status_code == 413


def test_minio_token_compare_is_constant_time_and_safe_with_non_ascii(api):
    url = "/api/v1/files/events/minio"
    assert api.post(url, json={"Records": []}, headers={"authorization": "Bearer wrong"}).status_code == 401
    assert api.post(url, json={"Records": []}).status_code == 401
    assert api.post(url, json={"Records": []},
                    headers={"authorization": "Bearer ñandú".encode("utf-8")}).status_code == 401
    assert api.post(url, json={"Records": []}, headers={"authorization": "Bearer s3cret"}).json() == {"queued": 0}


# ---- SSRF ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("url", [
    "https://127.0.0.1/x", "https://169.254.169.254/latest/meta-data/", "https://10.0.0.5/",
    "https://192.168.1.1/", "https://[::1]/", "https://[::ffff:127.0.0.1]/", "https://localhost/",
    "https://metadata.google.internal/", "https://100.64.0.1/",
    "http://example.com/", "file:///etc/passwd", "ftp://example.com/", "https://user:pw@example.com/",
    "", "https://", "https://example.com/\r\nHost: x",
])
def test_ssrf_rejects_private_internal_and_unsupported_urls(url):
    with pytest.raises(ssrf.UnsafeURL):
        ssrf.validate_outbound_url(url, resolver=lambda host, port: [host.strip("[]")])


def test_ssrf_rejects_hostnames_that_resolve_to_private_addresses():
    with pytest.raises(ssrf.UnsafeURL):
        ssrf.validate_outbound_url("https://evil.example/", resolver=lambda *_: ["93.184.216.34", "169.254.169.254"])
    ok = ssrf.validate_outbound_url("https://nominatim.example/search", resolver=lambda *_: ["93.184.216.34"])
    assert ok.addresses == ("93.184.216.34",) and ok.port == 443


def test_ssrf_allowlist_and_schemes(monkeypatch):
    public = lambda *_: ["93.184.216.34"]  # noqa: E731
    monkeypatch.setenv("SPAT_OUTBOUND_ALLOWED_HOSTS", "nominatim.openstreetmap.org,*.example.org")
    ssrf.validate_outbound_url("https://nominatim.openstreetmap.org/search", resolver=public)
    ssrf.validate_outbound_url("https://a.example.org/", resolver=public)
    with pytest.raises(ssrf.UnsafeURL):
        ssrf.validate_outbound_url("https://other.com/", resolver=public)
    monkeypatch.delenv("SPAT_OUTBOUND_ALLOWED_HOSTS")
    with pytest.raises(ssrf.UnsafeURL):
        ssrf.validate_outbound_url("http://example.com/", resolver=public)
    monkeypatch.setenv("SPAT_OUTBOUND_ALLOWED_SCHEMES", "https,http")
    ssrf.validate_outbound_url("http://example.com/", resolver=public)


class FakeResponse:
    def __init__(self, status, headers=None, body=b""):
        self.status, self._headers, self._body = status, headers or {}, body

    def getheader(self, name):
        return self._headers.get(name)

    def getheaders(self):
        return list(self._headers.items())

    def read(self, amount=None):
        return self._body if amount is None else self._body[:amount]


def fake_connection(responses, seen):
    class Connection:
        def __init__(self, host, port, timeout=None):
            seen.append((host, port, timeout))

        def request(self, *_a, **_k):
            pass

        def getresponse(self):
            return responses.pop(0)

        def close(self):
            pass
    return Connection


def public_validate(url):
    return ssrf.validate_outbound_url(url, resolver=lambda host, port: ["10.0.0.1"] if host == "internal.example"
                                      else [host] if host[0].isdigit() else ["93.184.216.34"])


def test_safe_fetch_revalidates_redirects_and_caps_size():
    seen = []
    redirect = FakeResponse(302, {"Location": "https://internal.example/admin"})
    with pytest.raises(ssrf.UnsafeURL):
        ssrf.safe_fetch("https://ok.example/", validate=public_validate,
                        connection_factory=fake_connection([redirect], seen))
    assert len(seen) == 1  # the private hop was never connected to
    loopback = FakeResponse(301, {"Location": "https://127.0.0.1/"})
    with pytest.raises(ssrf.UnsafeURL):
        ssrf.safe_fetch("https://ok.example/", validate=public_validate,
                        connection_factory=fake_connection([loopback], []))
    with pytest.raises(ssrf.ResponseTooLarge):
        ssrf.safe_fetch("https://ok.example/", max_bytes=10, validate=public_validate,
                        connection_factory=fake_connection([FakeResponse(200, {}, b"x" * 50)], []))
    status, _h, body = ssrf.safe_fetch("https://ok.example/", max_bytes=10, truncate=True, validate=public_validate,
                                       connection_factory=fake_connection([FakeResponse(200, {}, b"x" * 50)], []))
    assert status == 200 and body == b"x" * 10
    loop = [FakeResponse(302, {"Location": "https://ok.example/again"}) for _ in range(10)]
    with pytest.raises(OSError):
        ssrf.safe_fetch("https://ok.example/", validate=public_validate, connection_factory=fake_connection(loop, []))


def test_geocoder_never_reaches_loopback_or_metadata():
    for target in ("https://127.0.0.1/search?q=x", "https://169.254.169.254/search?q=x"):
        with pytest.raises(ssrf.UnsafeURL):
            ssrf.safe_fetch(target)


# ---- webhook replay -----------------------------------------------------------------------------------------

def test_timestamp_window():
    now = 1_800_000_000
    assert webhook_replay.timestamp_fresh(str(now - 10), now=now)
    assert webhook_replay.timestamp_fresh(str((now - 10) * 1000), now=now)  # milliseconds
    assert not webhook_replay.timestamp_fresh(str(now - 3600), now=now)  # old
    assert not webhook_replay.timestamp_fresh(str(now + 3600), now=now)  # future
    assert not webhook_replay.timestamp_fresh("abc", now=now)
    assert not webhook_replay.timestamp_fresh("", now=now)
    assert webhook_replay.timestamp_fresh(str(now - 3600), now=now, tolerance=0)  # disabled


def test_constant_time_equals_handles_non_ascii_and_empty():
    assert webhook_replay.constant_time_equals("abc", "abc")
    assert not webhook_replay.constant_time_equals("abc", "abd")
    assert not webhook_replay.constant_time_equals("ñ", "n")
    assert not webhook_replay.constant_time_equals("", "x")
