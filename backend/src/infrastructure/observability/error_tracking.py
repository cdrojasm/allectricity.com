"""Error tracking to PostHog (self-hosted), configured once per process.

Unhandled exceptions of the API and of the Celery workers are sent with a few identifiers only: service, route or
job type, internal user id, project id and the current OpenTelemetry trace id (the Phoenix trace of the failure).
Never request bodies, headers, e-mails, names, document content or exception messages. Error tracking never breaks a request: without
POSTHOG_API_KEY, without the package (mail worker) or if PostHog is down, nothing is sent.

Variables: POSTHOG_API_KEY, POSTHOG_HOST (e.g. https://posthog.example.com), POSTHOG_ENABLED (default true;
"false" turns it off).
"""

import logging
import os
from threading import Lock

logger = logging.getLogger(__name__)
_lock = Lock()
_state = {"configured": False, "enabled": False, "client": None, "service": None}
SERVICE_DISTINCT_ID = "allectricity-backend"


def setup(service: str) -> bool:
    """Create the PostHog client; idempotent and failure-proof."""
    with _lock:
        if _state["configured"]:
            return _state["enabled"]
        _state["configured"] = True
        _state["service"] = service
        if os.getenv("POSTHOG_ENABLED", "true").strip().lower() in {"0", "false", "no", "off"}:
            return False
        api_key = (os.getenv("POSTHOG_API_KEY") or "").strip()
        if not api_key:
            return False
        from importlib.util import find_spec

        if find_spec("posthog") is None:
            return False  # lean workers (mail) do not install the package
        try:
            from posthog import Posthog

            options = {"enable_exception_autocapture": False}  # only what capture_exception() sends explicitly
            if host := (os.getenv("POSTHOG_HOST") or "").strip():
                options["host"] = host
            _state["client"] = Posthog(api_key, **options)
            _state["enabled"] = True
            logger.info("PostHog error tracking enabled for %s", service)
        except Exception:
            _state["client"] = None
            logger.warning("PostHog error tracking disabled for %s", service, exc_info=True)
        return _state["enabled"]


def flush_pending():
    """Send queued events without shutting down the client (safe between Lambda invocations)."""
    client = _state.get("client")
    if client is None:
        return
    try:
        client.flush()
    except Exception:
        logger.debug("Could not flush pending PostHog events", exc_info=True)


def flush():
    """Send queued events and close the client at process shutdown."""
    client = _state.get("client")
    if client is None:
        return
    flush_pending()
    try:
        client.shutdown()
    except Exception:
        logger.debug("Could not shut down PostHog", exc_info=True)


def current_trace_id() -> str | None:
    """Hex id of the active OpenTelemetry trace, so the error links to the Phoenix trace."""
    try:
        from opentelemetry import trace

        context = trace.get_current_span().get_span_context()
        return format(context.trace_id, "032x") if context.is_valid else None
    except Exception:
        return None


def _without_message(exc: BaseException) -> BaseException:
    """Same exception class and traceback, but no message: messages can carry client data (ids, file names, values)."""
    name = type(exc).__name__
    safe = type(name, (Exception,), {"__module__": type(exc).__module__})(f"{name} (message withheld)")
    return safe.with_traceback(exc.__traceback__)


def capture_exception(exc: BaseException, *, route: str | None = None, job_type: str | None = None,
                      user_id: str | None = None, project_id: str | None = None) -> bool:
    """Report an unhandled exception. Returns whether it was handed to the client; never raises."""
    client = _state.get("client")
    if client is None or not _state["enabled"]:
        return False
    try:
        properties = {"service": _state["service"], "route": route, "job_type": job_type,
                      "project_id": project_id, "phoenix_trace_id": current_trace_id()}
        properties = {key: str(value) for key, value in properties.items() if value}
        if not user_id:
            properties["$process_person_profile"] = False  # no person record for anonymous or system errors
        client.capture_exception(_without_message(exc), distinct_id=str(user_id) if user_id else SERVICE_DISTINCT_ID,
                                 properties=properties)
        return True
    except Exception:
        logger.debug("Could not capture exception", exc_info=True)
        return False


def capture_request_exception(request, exc: BaseException) -> bool:
    """Report an exception raised while serving an ASGI request: route template, internal ids, nothing else."""
    try:
        route = request.scope.get("route")
        principal = getattr(request.state, "principal", None)
        return capture_exception(
            exc, route=f"{request.method} {getattr(route, 'path', None) or 'unmatched'}",
            user_id=getattr(principal, "user_id", None), project_id=request.path_params.get("project_id"))
    except Exception:
        logger.debug("Could not describe the request", exc_info=True)
        return False
