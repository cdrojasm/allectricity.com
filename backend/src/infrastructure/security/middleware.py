from fastapi import Request, Depends
from fastapi.security import HTTPBearer
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from src.domain.identity import ServiceError
from fastapi.routing import APIRoute
from src.infrastructure.security.rate_limit import (
    RateLimited, category_for, client_ip, headers_for, policy_for,
)

PUBLIC = {
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/google"),
    ("GET", "/api/v1/auth/config"),
    ("GET", "/api/v1/billing/catalog"),
    ("POST", "/api/v1/auth/token"),
    ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/forgot-password"),
    ("POST", "/api/v1/auth/reset-password"),
}
PUBLIC_PREFIXES = ("/api/v1/public/studies/",)
# Each route authenticates its own sender: MinIO with a shared token, Mercado Pago with `x-signature`.
TRUSTED_WEBHOOKS = {
    ("POST", "/api/v1/files/events/minio"),
    ("POST", "/api/v1/billing/mercadopago/webhooks/test"),
    ("POST", "/api/v1/billing/mercadopago/webhooks/prod"),
}
bearer = HTTPBearer(auto_error=False)


class AuthenticationMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        path = request.url.path.rstrip("/")
        try:
            if request.method == "OPTIONS" and path.startswith("/api/"):
                # Browser CORS preflights carry no bearer token. API Gateway adds the
                # configured CORS headers to this response; actual requests still auth below.
                response = Response(status_code=204)
            else:
                if path.startswith("/api/"):
                    identity = request.app.state.services.identity
                    if (request.method, path) in TRUSTED_WEBHOOKS:
                        # The route validates the sender (MinIO token, Mercado Pago signature).
                        pass
                    elif (request.method, path) in PUBLIC or any(path.startswith(prefix) for prefix in PUBLIC_PREFIXES):
                        # Real client IP (trusted-proxy aware) when available; memory/Redis counter, no DB hit.
                        policy_for(request.app).apply(request, "auth", None, client_ip(request))
                    else:
                        scheme, _, token = request.headers.get(
                            "authorization", ""
                        ).partition(" ")
                        if scheme.lower() != "bearer" or not token or len(token) > 12000:
                            raise ServiceError(401, "Bearer token required")
                        request.state.principal = await run_in_threadpool(
                            identity.authenticate, token
                        )
                        category = category_for(request.method, path)
                        policy = policy_for(request.app)
                        # Concurrency checks may query the database, so run the policy off the event loop.
                        await run_in_threadpool(
                            policy.apply, request, category, request.state.principal, client_ip(request)
                        )
                response = await call_next(request)
        except ServiceError as exc:
            response = JSONResponse({"detail": exc.message}, status_code=exc.status)
            if exc.status == 401:
                response.headers["WWW-Authenticate"] = "Bearer"
            if isinstance(exc, RateLimited):
                response.headers.update(exc.headers)
            elif exc.status == 429:
                response.headers["Retry-After"] = "300"
        decision = getattr(request.state, "rate_limit_decision", None)
        if decision is not None and "X-RateLimit-Limit" not in response.headers:
            response.headers.update(headers_for(decision))
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response


def require(permission=None, *, privileged=False):
    def authorize(request: Request, credentials=Depends(bearer)):
        actor = getattr(request.state, "principal", None)
        if actor is None:
            raise ServiceError(401, "Authentication required")
        if privileged and not actor.privileged:
            raise ServiceError(
                403, "Requires super_admin or an authorized M2M principal"
            )
        if permission and permission not in actor.permissions:
            raise ServiceError(403, "Permission denied")
        return actor

    authorize.spat_authorization_policy = True
    return authorize


def validate_endpoint_policies(app):
    for route in app.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith("/api/"):
            continue
        if all((method, route.path) in PUBLIC or any(route.path.startswith(prefix) for prefix in PUBLIC_PREFIXES) for method in route.methods):
            continue
        if all((method, route.path) in TRUSTED_WEBHOOKS for method in route.methods):
            continue
        if not any(
            getattr(dep.call, "spat_authorization_policy", False)
            for dep in route.dependant.dependencies
        ):
            raise RuntimeError(f"Missing authorization policy on {route.path}")
