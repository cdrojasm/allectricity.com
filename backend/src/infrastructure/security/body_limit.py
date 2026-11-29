"""Maximum request body per route, enforced by the API itself (nginx is not the only guard).

Pure ASGI so it never buffers a body: a declared Content-Length over the limit is answered 413 at once,
and a chunked body is cut off when its running total passes the limit. Uploads do not go through the API
(presigned URLs to object storage), so a small JSON default is safe; set `SPAT_MAX_BODY_BYTES` to change it.
"""

import json
import os

DEFAULT_LIMIT = 1_048_576  # 1 MiB of JSON
# Longest prefix wins. Credentials and webhook notifications are tiny by nature.
ROUTE_LIMITS = (
    ("/api/v1/auth/", 65_536),
    ("/api/v1/billing/mercadopago/webhooks/", 65_536),
    ("/api/v1/files/events/minio", 262_144),
    ("/api/v1/files/presign", 65_536),
)


class _BodyTooLarge(Exception):
    pass


def _flatten(exc):
    for inner in getattr(exc, "exceptions", ()):
        yield from _flatten(inner)
    yield exc


class BodySizeLimitMiddleware:
    def __init__(self, app, default_limit: int | None = None, route_limits=ROUTE_LIMITS):
        self.app = app
        self.default_limit = default_limit or int(os.getenv("SPAT_MAX_BODY_BYTES", DEFAULT_LIMIT))
        self.route_limits = tuple(sorted(route_limits, key=lambda item: -len(item[0])))

    def limit_for(self, path: str) -> int:
        for prefix, limit in self.route_limits:
            if path.startswith(prefix):
                return limit
        return self.default_limit

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] in {"GET", "HEAD", "OPTIONS"}:
            return await self.app(scope, receive, send)
        limit = self.limit_for(scope["path"])
        declared = dict(scope["headers"]).get(b"content-length")
        if declared is not None:
            try:
                too_big = int(declared) > limit
            except ValueError:
                too_big = True
            if too_big:
                return await self._reject(send, limit)
        received = 0
        started = False

        async def counting_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise _BodyTooLarge()
            return message

        async def tracking_send(message):
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, tracking_send)
        except BaseException as exc:
            if not any(isinstance(item, _BodyTooLarge) for item in _flatten(exc)):
                raise
            if not started:
                await self._reject(send, limit)

    @staticmethod
    async def _reject(send, limit):
        body = json.dumps({"detail": f"Request body too large (maximum {limit} bytes)"}).encode()
        await send({"type": "http.response.start", "status": 413, "headers": [
            (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
            (b"connection", b"close")]})
        await send({"type": "http.response.body", "body": body})
