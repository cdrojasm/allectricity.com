"""Rate limiting: a limiter with pluggable backends plus a declarative per-route / per-plan policy.

Backends
- memory: sliding window log per key, thread safe, purged periodically. Fast (no I/O) but PER PROCESS: with N API
  workers/instances the effective limit is up to N times higher. Fine as a fast first layer and for single-instance
  deployments; set SPAT_REDIS_URL (or use `shared=True` calls) when the limit must be exact across instances.
- redis (optional, lazy import, only when SPAT_REDIS_URL is set): fixed window with INCR+EXPIRE, shared by all
  instances. Any Redis error falls back to memory (fail open on the shared layer, never a 500).
- db: the `rate_limits` table, the historic behaviour of `IdentityService.throttle`. Used for `shared=True` calls
  (login per account, password reset...) when Redis is not configured, so those stay correct across instances.

Use as a dependency in a route (not wired in optimizer/job routes yet):
    from src.infrastructure.security.rate_limit import rate_limit
    @router.post("", dependencies=[Depends(rate_limit("compute"))])
The middleware already applies the policy by route pattern; a route-level dependency for the same category is a
no-op (each category is counted once per request).
"""

import hashlib
import logging
import math
import os
import re
import threading
import time
from collections import deque
from dataclasses import dataclass

from fastapi import Request

from src.domain.identity import ServiceError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Decision:
    allowed: bool
    remaining: int
    reset_seconds: int  # seconds until the window frees a slot (Retry-After when denied)
    limit: int


class RateLimited(ServiceError):
    def __init__(self, decision: Decision, message="Too many requests; try again later"):
        super().__init__(429, message)
        self.decision = decision
        self.headers = headers_for(decision, denied=True)


def headers_for(decision: Decision, denied=False) -> dict:
    headers = {
        "X-RateLimit-Limit": str(decision.limit),
        "X-RateLimit-Remaining": str(max(decision.remaining, 0)),
        "X-RateLimit-Reset": str(decision.reset_seconds),
    }
    if denied:
        headers["Retry-After"] = str(max(decision.reset_seconds, 1))
    return headers


class MemoryBackend:
    PURGE_EVERY = 512

    def __init__(self, clock=time.monotonic):
        self.clock, self.lock, self.hits, self.calls = clock, threading.Lock(), {}, 0

    def hit(self, key, limit, window):
        now = self.clock()
        with self.lock:
            self.calls += 1
            if self.calls % self.PURGE_EVERY == 0:
                self._purge(now)
            q, _ = self.hits.get(key, (None, 0))
            if q is None:
                q = deque()
            while q and q[0] <= now - window:
                q.popleft()
            allowed = len(q) < limit
            if allowed:
                q.append(now)
            self.hits[key] = (q, window)
            reset = math.ceil(q[0] + window - now) if q else window
            return Decision(allowed, limit - len(q), max(reset, 1), limit)

    def _purge(self, now):
        for key in [k for k, (q, w) in self.hits.items() if not q or q[-1] <= now - w]:
            del self.hits[key]


class RedisBackend:
    def __init__(self, url, client=None):
        if client is None:
            import redis  # lazy: optional dependency

            client = redis.Redis.from_url(url, socket_timeout=0.2, socket_connect_timeout=0.2)
        self.client = client

    def hit(self, key, limit, window):
        name = "spat:rl:" + key
        pipe = self.client.pipeline()
        pipe.incr(name)
        pipe.ttl(name)
        count, ttl = pipe.execute()
        if count == 1 or ttl is None or ttl < 0:
            self.client.expire(name, window)
            ttl = window
        return Decision(count <= limit, limit - count, max(int(ttl), 1), limit)


class DbBackend:
    """Same semantics as the historic throttle: the (limit+1)-th hit in a window is denied."""

    def __init__(self, store):
        self.store = store

    def hit(self, key, limit, window):
        now = int(time.time())
        with self.store.transaction(write=True) as db:
            row = db.one("rate_limits", bucket=key)
            if row is None:
                db.add("rate_limits", id=_uid(), bucket=key, window_start=now, attempts=1)
                start, attempts = now, 0
            elif row["window_start"] + window <= now:
                db.change("rate_limits", row["id"], window_start=now, attempts=1)
                start, attempts = now, 0
            else:
                db.change("rate_limits", row["id"], attempts=row["attempts"] + 1)
                start, attempts = row["window_start"], row["attempts"]
        return Decision(attempts < limit, limit - attempts - 1, max(start + window - now, 1), limit)


def _uid():
    from uuid import uuid4

    return str(uuid4())


class RateLimiter:
    def __init__(self, *, redis_url=None, store=None, memory=None, redis_backend=None):
        self.memory = memory or MemoryBackend()
        self.db = DbBackend(store) if store is not None else None
        self.redis = redis_backend
        if self.redis is None and redis_url:
            try:
                self.redis = RedisBackend(redis_url)
            except Exception:
                logger.warning("Redis rate limiting unavailable; using memory", exc_info=True)

    def hit(self, bucket_key, limit, window_seconds, *, shared=False) -> Decision:
        """Count one request. `shared=True` demands a cross-instance counter (Redis, else the database)."""
        if self.redis is not None:
            try:
                return self.redis.hit(bucket_key, limit, window_seconds)
            except Exception:
                logger.warning("Redis rate limit failed; falling back", exc_info=True)
        if shared and self.db is not None:
            return self.db.hit(hashlib.sha256(bucket_key.encode()).hexdigest(), limit, window_seconds)
        return self.memory.hit(bucket_key, limit, window_seconds)


# ---- Declarative policy ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Category:
    limit: int
    window: int
    per: str = "user"  # "ip" or "user"
    daily: int = 0  # extra daily quota (0 = none)
    concurrent: int = 0  # max active async jobs per user (0 = none)


DEFAULTS = {
    "auth": Category(60, 60, per="ip"),
    "llm": Category(20, 60, daily=300),
    "compute": Category(10, 60, concurrent=2),
    "upload": Category(60, 60),
    "geocode": Category(30, 60),
    "default": Category(600, 60),
}


def categories(env=None) -> dict:
    """Defaults overridden by SPAT_RL_<CATEGORY>=limit/window[/daily], e.g. SPAT_RL_LLM=30/60/500 and
    SPAT_RL_COMPUTE_CONCURRENT=3."""
    env = os.environ if env is None else env
    out = {}
    for name, base in DEFAULTS.items():
        raw, limit, window, daily = env.get(f"SPAT_RL_{name.upper()}", ""), base.limit, base.window, base.daily
        if raw:
            try:
                parts = [int(p) for p in raw.split("/")]
                limit, window = parts[0], parts[1]
                daily = parts[2] if len(parts) > 2 else daily
            except (ValueError, IndexError):
                logger.warning("Invalid SPAT_RL_%s=%r ignored", name.upper(), raw)
        concurrent = base.concurrent
        try:
            concurrent = int(env.get(f"SPAT_RL_{name.upper()}_CONCURRENT", concurrent))
        except ValueError:
            pass
        out[name] = Category(max(limit, 1), max(window, 1), base.per, max(daily, 0), max(concurrent, 0))
    return out


ROUTES = (  # (method, regex, category); first match wins
    ("GET", r"^/api/v1/locations/search$", "geocode"),
    ("POST", r"^/api/v1/files/(presign|[^/]+/(complete|retry))$", "upload"),
    ("POST", r"^/api/v1/conversations/[^/]+/(messages|agent[^/]*)$", "llm"),
    ("POST", r"^/api/v1/projects/[^/]+/studies/[^/]+/sections/[^/]+/generate$", "llm"),
    ("POST", r"^/api/v1/projects/[^/]+/artefactos-diseno-tierras/[^/]+/versions/[^/]+/plan-(proposal|revision)$", "llm"),
    ("POST", r"^/api/v1/projects/[^/]+/optimizer-runs(/topology)?$", "compute"),
    ("POST", r"^/api/v1/projects/[^/]+/artefactos-diseno-tierras/[^/]+/versions/[^/]+/calculos-potencial$", "compute"),
    ("POST", r"^/api/v1/projects/[^/]+/artefactos-diseno-tierras/(mediciones-suelo/(archivo/)?ajustar|geometria/malla-en-areas)$", "compute"),
)
_COMPILED = tuple((m, re.compile(p), c) for m, p, c in ROUTES)


def category_for(method, path, public=False):
    if public:
        return "auth"
    for m, rx, cat in _COMPILED:
        if m == method and rx.match(path):
            return cat
    return "default"


def tier_multiplier(tier, env=None):
    """Free=1; paid tiers scale with their rank in MP_PLAN_NAMES (cheapest paid=2, next=3...).
    Override with SPAT_RL_PLAN_MULTIPLIERS=basic:2,pro:5."""
    env = os.environ if env is None else env
    if not tier:
        return 1
    for item in env.get("SPAT_RL_PLAN_MULTIPLIERS", "").split(","):
        name, _, value = item.partition(":")
        if name.strip() == tier:
            try:
                return max(float(value), 0.1)
            except ValueError:
                break
    try:
        from src.infrastructure.billing import plans

        names = [p.name for p in sorted(plans.configured(), key=lambda p: p.rank)]
        return 2 + names.index(tier) if tier in names else 2
    except Exception:
        return 2


class RateLimitPolicy:
    PLAN_TTL = 60

    def __init__(self, limiter, store=None, cats=None, enabled=None, clock=time.monotonic):
        self.limiter, self.store, self.cats, self.clock = limiter, store, cats or categories(), clock
        self.enabled = os.getenv("SPAT_RL_ENABLED", "1") != "0" if enabled is None else enabled
        self.plan_cache, self.lock = {}, threading.Lock()

    def tier_of(self, user_id):
        now = self.clock()
        with self.lock:
            hit = self.plan_cache.get(user_id)
            if hit and hit[1] > now:
                return hit[0]
        tier = None
        if self.store is not None:
            try:
                from src.infrastructure.billing import subscriptions

                with self.store.transaction() as db:
                    row = subscriptions.current(db, user_id)
                tier = row["tier"] if row else None
            except Exception:
                logger.debug("plan lookup failed", exc_info=True)
        with self.lock:
            if len(self.plan_cache) > 10000:
                self.plan_cache.clear()
            self.plan_cache[user_id] = (tier, now + self.PLAN_TTL)
        return tier

    def active_jobs(self, user_id):
        from src.domain.jobs import ACTIVE

        with self.store.transaction() as db:
            return sum(len(db.many("async_jobs", owner_id=user_id, status=str(s), limit=1000)) for s in ACTIVE)

    def check(self, category, *, principal=None, ip="unknown") -> Decision | None:
        """Count one request in `category`; raises RateLimited when denied. Returns the decision to expose."""
        if not self.enabled or (principal is not None and principal.privileged):
            return None
        cat = self.cats[category]
        if cat.per == "ip" or principal is None:
            subject, mult = "ip:" + (ip or "unknown"), 1
        else:
            subject, mult = "u:" + principal.user_id, tier_multiplier(self.tier_of(principal.user_id))
        limit = max(int(cat.limit * mult), 1)
        decision = self.limiter.hit(f"{category}:{subject}", limit, cat.window)
        if not decision.allowed:
            raise RateLimited(decision)
        if cat.daily:
            daily = self.limiter.hit(f"{category}:day:{subject}", max(int(cat.daily * mult), 1), 86400)
            if not daily.allowed:
                raise RateLimited(daily, "Daily quota reached; try again later")
        if cat.concurrent and principal is not None and self.store is not None:
            cap = max(int(cat.concurrent * mult), 1)
            try:
                active = self.active_jobs(principal.user_id)
            except Exception:
                logger.debug("concurrency lookup failed", exc_info=True)
                active = 0
            if active >= cap:
                raise RateLimited(Decision(False, 0, 10, cap), "Too many jobs running; wait for one to finish")
        return decision

    def apply(self, request, category, principal=None, ip=None):
        """Once per category per request; records the tightest decision in request.state for the headers."""
        done = request.state.__dict__.setdefault("rate_limited", set())
        if category in done:
            return None
        done.add(category)
        if ip is None:
            ip = client_ip(request)
        try:
            decision = self.check(category, principal=principal, ip=ip)
        except RateLimited as exc:
            request.state.rate_limit_decision = exc.decision
            raise
        current = getattr(request.state, "rate_limit_decision", None)
        if decision and (current is None or decision.remaining < current.remaining):
            request.state.rate_limit_decision = decision
        return decision


def client_ip(request) -> str:
    try:
        from src.infrastructure.security.client_ip import get_client_ip
    except ImportError:
        return request.client.host if request.client else "unknown"
    return get_client_ip(request)


def rate_limit(category):
    """Reusable FastAPI dependency: `Depends(rate_limit("compute"))`. Needs the authenticated principal
    (AuthenticationMiddleware sets it); on public routes it limits by IP."""

    def dependency(request: Request):
        policy_for(request.app).apply(request, category, getattr(request.state, "principal", None))

    return dependency


def policy_for(app):
    policy = getattr(app.state, "rate_policy", None)
    if policy is None:
        policy = app.state.rate_policy = build_policy(app.state.services.store)
    return policy


def build_policy(store):
    url = os.getenv("SPAT_REDIS_URL", "").strip() or None
    return RateLimitPolicy(RateLimiter(redis_url=url, store=store), store=store)
