import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from src.infrastructure.observability import error_tracking


class FakeClient:
    def __init__(self):
        self.captured = []
        self.flushed = False

    def capture_exception(self, exc, distinct_id=None, properties=None):
        self.captured.append({"exc": exc, "distinct_id": distinct_id, "properties": properties})

    def flush(self):
        self.flushed = True

    def shutdown(self):
        pass


@pytest.fixture(autouse=True)
def fresh_state(monkeypatch):
    saved = dict(error_tracking._state)
    error_tracking._state.update(configured=False, enabled=False, client=None, service=None)
    for name in ("POSTHOG_API_KEY", "POSTHOG_HOST", "POSTHOG_ENABLED"):
        monkeypatch.delenv(name, raising=False)
    yield
    error_tracking._state.clear()
    error_tracking._state.update(saved)


def enabled_with(client, service="api"):
    error_tracking._state.update(configured=True, enabled=True, client=client, service=service)


def test_noop_without_key():
    assert error_tracking.setup("api") is False
    assert error_tracking.capture_exception(ValueError("x")) is False
    error_tracking.flush()


def test_disabled_flag_wins_over_key(monkeypatch):
    monkeypatch.setenv("POSTHOG_API_KEY", "phc_fake")
    monkeypatch.setenv("POSTHOG_ENABLED", "false")
    assert error_tracking.setup("api") is False
    assert error_tracking._state["client"] is None


def test_setup_failure_does_not_raise(monkeypatch):
    import sys
    import types

    fake = types.ModuleType("posthog")
    monkeypatch.setitem(sys.modules, "posthog", fake)
    monkeypatch.setattr("importlib.util.find_spec", lambda name: object())

    def boom(*args, **kwargs):
        raise RuntimeError("no network")

    monkeypatch.setenv("POSTHOG_API_KEY", "phc_fake")
    fake.Posthog = boom
    assert error_tracking.setup("api") is False
    assert error_tracking.setup("api") is False  # idempotent


def test_capture_failure_does_not_raise():
    class Broken(FakeClient):
        def capture_exception(self, *args, **kwargs):
            raise RuntimeError("down")

    enabled_with(Broken())
    assert error_tracking.capture_exception(ValueError("x"), user_id="u1") is False


def test_properties_are_identifiers_only(monkeypatch):
    client = FakeClient()
    enabled_with(client, "worker")
    monkeypatch.setattr(error_tracking, "current_trace_id", lambda: "a" * 32)
    assert error_tracking.capture_exception(ValueError("x"), job_type="spat.run_async_job",
                                            user_id="user-1", project_id="proj-1")
    event = client.captured[0]
    assert event["distinct_id"] == "user-1"
    assert event["properties"] == {"service": "worker", "job_type": "spat.run_async_job",
                                   "project_id": "proj-1", "phoenix_trace_id": "a" * 32}


def test_anonymous_error_has_no_person_profile():
    client = FakeClient()
    enabled_with(client)
    error_tracking.capture_exception(ValueError("x"))
    event = client.captured[0]
    assert event["distinct_id"] == error_tracking.SERVICE_DISTINCT_ID
    assert event["properties"]["$process_person_profile"] is False


def test_flush_calls_client():
    client = FakeClient()
    enabled_with(client)
    error_tracking.flush()
    assert client.flushed


def test_api_handler_captures_without_pii():
    from src.domain.identity import Principal

    client = FakeClient()
    enabled_with(client)
    app = FastAPI()

    @app.middleware("http")
    async def principal(request, call_next):
        request.state.principal = Principal("user-9", "s1", "user", frozenset(), frozenset())
        return await call_next(request)

    @app.exception_handler(Exception)
    async def unhandled(request, exc):
        from fastapi.responses import JSONResponse

        error_tracking.capture_request_exception(request, exc)
        return JSONResponse({"detail": "Internal Server Error"}, status_code=500)

    @app.post("/projects/{project_id}/boom")
    def boom(project_id: str):
        raise RuntimeError("boom")

    response = TestClient(app, raise_server_exceptions=False).post(
        "/projects/p-42/boom", json={"email": "a@b.co", "text": "secret doc"},
        headers={"Authorization": "Bearer tok", "X-Email": "a@b.co"})
    assert response.status_code == 500
    event = client.captured[0]
    assert event["distinct_id"] == "user-9"
    assert event["properties"]["route"] == "POST /projects/{project_id}/boom"
    assert event["properties"]["project_id"] == "p-42"
    assert set(event["properties"]) <= {"service", "route", "project_id", "job_type", "phoenix_trace_id"}
    dump = repr(event["properties"])
    for leaked in ("a@b.co", "secret doc", "tok"):
        assert leaked not in dump
