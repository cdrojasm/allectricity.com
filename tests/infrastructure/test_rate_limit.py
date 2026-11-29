from types import SimpleNamespace

import pytest

from src.domain.identity import Principal
from src.infrastructure.security import rate_limit as rl
from src.infrastructure.security.rate_limit import (
    MemoryBackend, RateLimited, RateLimiter, RateLimitPolicy, category_for, categories, tier_multiplier,
)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def user(uid, roles=()):
    return Principal(uid, "s", "user", frozenset(roles), frozenset())


def policy(clock=None, **env):
    clock = clock or Clock()
    cats = categories(env)
    return RateLimitPolicy(RateLimiter(memory=MemoryBackend(clock)), None, cats, True, clock), clock


def test_sliding_window_expires_and_reports_reset():
    clock = Clock()
    mem = MemoryBackend(clock)
    assert [mem.hit("k", 2, 60).allowed for _ in range(3)] == [True, True, False]
    denied = mem.hit("k", 2, 60)
    assert denied.reset_seconds == 60 and denied.remaining == 0 and denied.limit == 2
    clock.t += 45
    assert mem.hit("k", 2, 60).reset_seconds == 15
    clock.t += 16
    assert mem.hit("k", 2, 60).allowed


def test_memory_purges_old_keys():
    clock = Clock()
    mem = MemoryBackend(clock)
    for i in range(100):
        mem.hit(f"k{i}", 1, 1)
    clock.t += 5
    mem.calls = mem.PURGE_EVERY - 1
    mem.hit("x", 1, 1)
    assert set(mem.hits) == {"x"}


def test_users_are_isolated_and_429_carries_headers():
    p, _ = policy(SPAT_RL_COMPUTE="2/60")
    for _ in range(2):
        p.check("compute", principal=user("a"))
    with pytest.raises(RateLimited) as exc:
        p.check("compute", principal=user("a"))
    assert exc.value.status == 429
    assert exc.value.headers["Retry-After"] == "60"
    assert exc.value.headers["X-RateLimit-Limit"] == "2"
    assert exc.value.headers["X-RateLimit-Remaining"] == "0"
    assert p.check("compute", principal=user("b")).remaining == 1


def test_admin_exempt_and_anonymous_by_ip():
    p, _ = policy(SPAT_RL_AUTH="1/60")
    for _ in range(5):
        assert p.check("auth", principal=user("root", {"super_admin"})) is None
    p.check("auth", ip="1.1.1.1")
    with pytest.raises(RateLimited):
        p.check("auth", ip="1.1.1.1")
    p.check("auth", ip="2.2.2.2")


def test_daily_quota():
    p, clock = policy(SPAT_RL_LLM="100/60/2")
    p.check("llm", principal=user("a"))
    clock.t += 61
    p.check("llm", principal=user("a"))
    clock.t += 61
    with pytest.raises(RateLimited) as exc:
        p.check("llm", principal=user("a"))
    assert "Daily" in exc.value.message


def test_route_categories_and_plan_multiplier(monkeypatch):
    assert category_for("POST", "/api/v1/projects/p/optimizer-runs") == "compute"
    assert category_for("POST", "/api/v1/projects/p/optimizer-runs/r/cancel") == "default"
    assert category_for("POST", "/api/v1/conversations/c/messages") == "llm"
    assert category_for("POST", "/api/v1/files/presign") == "upload"
    assert category_for("GET", "/api/v1/locations/search") == "geocode"
    assert category_for("GET", "/api/v1/projects") == "default"
    assert tier_multiplier(None) == 1
    assert tier_multiplier("pro", {"SPAT_RL_PLAN_MULTIPLIERS": "pro:5"}) == 5


def test_apply_counts_once_per_category_and_keeps_tightest_decision():
    p, _ = policy(SPAT_RL_COMPUTE="5/60")
    request = SimpleNamespace(state=SimpleNamespace(), client=None)
    p.apply(request, "compute", user("a"), "ip")
    p.apply(request, "compute", user("a"), "ip")
    assert request.state.rate_limit_decision.remaining == 4


def test_shared_hit_uses_db_when_no_redis():
    class Store:
        pass

    limiter = RateLimiter(store=Store())
    calls = []
    limiter.db = SimpleNamespace(hit=lambda *a: calls.append(a) or rl.Decision(True, 1, 1, 1))
    limiter.hit("login:x", 5, 60, shared=True)
    limiter.hit("login:x", 5, 60)
    assert len(calls) == 1


def test_redis_failure_falls_back_to_memory():
    class Broken:
        def hit(self, *a):
            raise RuntimeError("down")

    limiter = RateLimiter(redis_backend=Broken())
    assert limiter.hit("k", 1, 60).allowed
    assert not limiter.hit("k", 1, 60).allowed
