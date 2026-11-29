import time

import jwt
import pytest
from fastapi.testclient import TestClient

from src.domain.identity import ServiceError
from src.infrastructure.entrypoint.api.fastapi_app import create_app
from src.infrastructure.security.audit import purge, scrub, new_request_id
from src.infrastructure.security.container import build_services
from src.infrastructure.security.providers import HS256Tokens
from src.infrastructure.security.settings import Settings
from tests.infrastructure.test_identity import env, PASSWORD, human, headers  # noqa: F401

SECRET = "test-only-secret-" * 4
NEW = "rotated-secret-0123456789abcdef-xyz"


def events(svc, event_type=None):
    with svc.store.transaction() as db:
        rows = db.many("security_audit_events")
    return [r for r in rows if event_type is None or r["event_type"] == event_type]


def settings_with(**kw):
    return Settings(database_url="unused", jwt_secret=SECRET, mail_key="unused", environment="test", **kw)


def test_jwt_rotation_and_legacy_tokens():
    legacy = HS256Tokens(settings_with())
    old_token = legacy.issue("u", "s", "human")
    assert jwt.get_unverified_header(old_token)["kid"].startswith("k")
    # token issued before kid existed
    now = int(time.time())
    kidless = jwt.encode(
        dict(sub="u", sid="s", kind="human", token_use="access", jti="j", iat=now, nbf=now, exp=now + 60,
             iss="spat-api", aud="spat-workspace"), SECRET, algorithm="HS256")
    rotated = HS256Tokens(settings_with(jwt_secrets=("v2:" + NEW,)))
    assert jwt.get_unverified_header(rotated.issue("u", "s", "human"))["kid"] == "v2"
    assert rotated.verify(old_token)["sub"] == "u"  # old secret still verifies
    assert rotated.verify(kidless)["sub"] == "u"
    # the legacy-only service no longer knows the new key
    with pytest.raises(ServiceError):
        legacy.verify(rotated.issue("u", "s", "human"))


def test_jwt_rejects_bad_tokens():
    t = HS256Tokens(settings_with())
    now = int(time.time())
    base = dict(sub="u", sid="s", kind="human", token_use="access", jti="j", iat=now, nbf=now, exp=now + 60,
                iss="spat-api", aud="spat-workspace")
    for claims in ({k: v for k, v in base.items() if k != "iat"}, {**base, "exp": now - 5}, {**base, "iss": "x"}):
        with pytest.raises(ServiceError):
            t.verify(jwt.encode(claims, SECRET, algorithm="HS256"))
    with pytest.raises(ServiceError):
        t.verify(jwt.encode(base, SECRET, algorithm="HS256", headers={"kid": "unknown"}))
    with pytest.raises(ServiceError):
        t.verify(jwt.encode(base, "another-secret-another-secret-123456", algorithm="HS256"))
    with pytest.raises(ValueError):
        settings_with(jwt_secrets=("nocolonshortsecret",))


def test_progressive_lockout_and_reset_on_success(env):
    settings, svc, client, actor, tokens, admin = env
    login = svc.identity
    for _ in range(settings.lockout_threshold):
        with pytest.raises(ServiceError) as e:
            login.login("admin@example.com", "wrong")
        assert e.value.status == 401
    with pytest.raises(ServiceError) as e:
        login.login("admin@example.com", PASSWORD)  # correct password, but locked
    assert e.value.status == 429
    assert events(svc, "auth.lockout")
    # lockout of a non-existent account looks the same
    for _ in range(settings.lockout_threshold):
        with pytest.raises(ServiceError):
            login.login("ghost@example.com", "wrong")
    with pytest.raises(ServiceError) as e:
        login.login("ghost@example.com", "wrong")
    assert e.value.status == 429
    # expire the lock: success clears the counter, level and failures
    with svc.store.transaction(write=True) as db:
        for row in db.many("auth_lockouts"):
            db.change("auth_lockouts", row["id"], locked_until=1)
    login.login("admin@example.com", PASSWORD)
    with svc.store.transaction() as db:
        assert db.many("auth_lockouts", scope="account", level=1, limit=10)  # ghost remains, admin cleared
        assert all(r["failures"] == 0 for r in db.many("auth_lockouts"))
    ok_events = events(svc, "auth.login")
    assert ok_events and "password" not in str(events(svc))


def test_second_lockout_backs_off_longer(env):
    settings, svc, *_ = env
    for round_ in (1, 2):
        for _ in range(settings.lockout_threshold):
            with pytest.raises(ServiceError) as e:
                svc.identity.login("ghost2@example.com", "wrong")
            assert e.value.status == 401, (round_, e.value.status)
        with svc.store.transaction(write=True) as db:
            row = db.one("auth_lockouts", scope="account")
            assert row["level"] == round_
            assert row["locked_until"] - int(time.time()) in range(settings.lockout_schedule_seconds[round_ - 1] - 3,
                                                                  settings.lockout_schedule_seconds[round_ - 1] + 1)
            db.change("auth_lockouts", row["id"], locked_until=1)


def test_credential_stuffing_blocks_ip(env):
    settings, svc, *_ = env
    from src.infrastructure.security.audit import request_context

    token = request_context.set({"ip": "203.0.113.7", "request_id": "r" * 12})
    try:
        for i in range(settings.stuffing_distinct_emails):
            with pytest.raises(ServiceError):
                svc.identity.login(f"victim{i}@example.com", "wrong")
        assert events(svc, "auth.credential_stuffing")
        with pytest.raises(ServiceError) as e:
            svc.identity.login("admin@example.com", PASSWORD)  # blocked IP, even with valid credentials
        assert e.value.status == 429
    finally:
        request_context.reset(token)
    svc.identity.login("admin@example.com", PASSWORD)  # other IP is unaffected


def test_anti_enumeration_messages(env):
    settings, svc, client, *_ = env
    known = client.post("/api/v1/auth/forgot-password", json={"email": "admin@example.com"})
    unknown = client.post("/api/v1/auth/forgot-password", json={"email": "nobody@example.com"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    bad = client.post("/api/v1/auth/reset-password", json={"token": "x" * 40, "password": PASSWORD})
    assert bad.status_code == 400 and bad.json() == {"detail": "Invalid or expired reset token"}
    assert events(svc, "auth.password_reset_failed")


def test_request_id_audit_403_and_no_secrets(env):
    settings, svc, client, actor, tokens, admin = env
    r = client.get("/health", headers={"X-Request-ID": "abc-12345678"})
    assert r.headers["x-request-id"] == "abc-12345678"
    assert len(client.get("/health", headers={"X-Request-ID": "bad id!"}).headers["x-request-id"]) == 32
    assert len(client.get("/health").headers["x-request-id"]) == 32
    user, utokens, _ = human(svc, actor, "plain@example.com")
    denied = client.get("/api/v1/users", headers=headers(utokens))
    assert denied.status_code == 403
    rows = events(svc, "http.forbidden")
    assert rows and rows[0]["actor_id"] == user["id"] and rows[0]["detail"]["path"] == "/api/v1/users"
    assert rows[0]["request_id"] == denied.headers["x-request-id"]
    client.post("/api/v1/auth/revoke", json={"all_sessions": False}, headers=headers(utokens))
    assert events(svc, "auth.revoke")
    dump = str(events(svc))
    assert PASSWORD not in dump and utokens["access_token"] not in dump


def test_scrub_and_purge(env):
    settings, svc, *_ = env
    assert scrub({"password": "x", "a": {"refresh_token": "y", "ok": 1}}) == {"password": "<redacted>", "a": {"refresh_token": "<redacted>", "ok": 1}}
    assert new_request_id(None) != new_request_id(None)
    svc.identity.sec_audit.record("test.old")
    with svc.store.transaction(write=True) as db:
        row = db.one("security_audit_events", event_type="test.old")
        db.change("security_audit_events", row["id"], ts=1)
    assert purge(svc.store, 180)["audit"] >= 1
    assert not events(svc, "test.old")
