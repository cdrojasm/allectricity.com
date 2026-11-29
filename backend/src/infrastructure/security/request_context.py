"""Pure-ASGI middleware: X-Request-ID, request context, JSON access log, 403/429 audit."""

import json
import logging
import time

from starlette.concurrency import run_in_threadpool

from src.infrastructure.security.audit import SecurityAudit, new_request_id, request_context

access_log = logging.getLogger("spat.access")
_seen_429 = {}


def peer_ip(scope, headers):
    try:
        from src.infrastructure.security.client_ip import get_client_ip  # owned by another change

        from starlette.requests import Request

        return get_client_ip(Request(scope))
    except Exception:
        client = scope.get("client")
        return client[0] if client else "unknown"


class RequestContextMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        request_id = new_request_id(headers.get("x-request-id"))
        ctx = {
            "request_id": request_id,
            "ip": peer_ip(scope, headers),
            "user_agent": headers.get("user-agent", "")[:256],
        }
        token = request_context.set(ctx)
        started = time.monotonic()
        status = {"code": 500}

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                message.setdefault("headers", [])
                message["headers"] = [
                    (k, v) for k, v in message["headers"] if k.lower() != b"x-request-id"
                ] + [(b"x-request-id", request_id.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            request_context.reset(token)
            code = status["code"]
            path = scope.get("path", "")
            access_log.info(
                json.dumps(
                    {
                        "log": "access",
                        "request_id": request_id,
                        "method": scope.get("method"),
                        "path": path,
                        "status": code,
                        "ms": int((time.monotonic() - started) * 1000),
                        "ip": ctx["ip"],
                    }
                )
            )
            if code in (403, 429) and path.startswith("/api/"):
                await self._audit_denied(scope, ctx, code, path)

    async def _audit_denied(self, scope, ctx, code, path):
        if code == 429:
            # A flood of 429s must not become a flood of DB writes: one event per ip+path per minute.
            now = time.time()
            key = (ctx["ip"], path)
            if now - _seen_429.get(key, 0) < 60:
                return
            if len(_seen_429) > 5000:
                _seen_429.clear()
            _seen_429[key] = now
        app = scope.get("app")
        services = getattr(getattr(app, "state", None), "services", None)
        if services is None:
            return
        principal = (scope.get("state") or {}).get("principal")
        try:
            await run_in_threadpool(
                SecurityAudit(services.store).record,
                "http.forbidden" if code == 403 else "http.rate_limited",
                actor_id=getattr(principal, "user_id", None),
                outcome="denied",
                detail={"method": scope.get("method"), "path": path, "status": code},
                context=ctx,
            )
        except Exception:
            pass
