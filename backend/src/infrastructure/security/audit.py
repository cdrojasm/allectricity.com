"""Security audit trail (`security_audit_events`) and request correlation.

Rules: never store passwords, tokens, reset links or secrets. `detail` is scrubbed of sensitive keys and
truncated. Recording never breaks the request: a failure is logged and swallowed.

Retention: events older than `Settings.audit_retention_days` (env SPAT_AUDIT_RETENTION_DAYS, default 180)
are removed by `purge(store, retention_days)`; run it from the scheduler/cron
(`python -c "from src.infrastructure.security.audit import purge_cli; purge_cli()"`).
Expired lockout rows and stale per-IP attempts are purged in the same call.
"""

import contextvars
import json
import logging
import os
import re
import time
from uuid import uuid4

from sqlalchemy import delete

from src.infrastructure.persistence.identity_schema import TABLES

logger = logging.getLogger("spat.security.audit")
request_context = contextvars.ContextVar("spat_request_context", default=None)

_SENSITIVE = re.compile(r"pass|secret|token|authorization|cookie|key|hash|credential", re.I)
_REQUEST_ID = re.compile(r"^[A-Za-z0-9._\-]{8,64}$")


def new_request_id(candidate=None):
    """Honour a sane client-supplied X-Request-ID, otherwise generate one."""
    return candidate if candidate and _REQUEST_ID.match(candidate) else uuid4().hex


def current_context():
    return request_context.get() or {}


def scrub(value, depth=0):
    if depth > 4:
        return "<truncated>"
    if isinstance(value, dict):
        return {
            str(k)[:60]: ("<redacted>" if _SENSITIVE.search(str(k)) else scrub(v, depth + 1))
            for k, v in list(value.items())[:40]
        }
    if isinstance(value, (list, tuple)):
        return [scrub(v, depth + 1) for v in list(value)[:40]]
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    return str(value)[:300]


def event_values(event_type, *, actor_id=None, outcome="ok", detail=None, context=None):
    ctx = context if context is not None else current_context()
    return dict(
        id=str(uuid4()),
        ts=int(time.time()),
        event_type=event_type[:80],
        actor_id=actor_id,
        ip=(ctx.get("ip") or None) and str(ctx["ip"])[:64],
        user_agent=(ctx.get("user_agent") or None) and str(ctx["user_agent"])[:256],
        request_id=ctx.get("request_id"),
        outcome=outcome,
        detail=scrub(detail or {}),
    )


def log_event(values):
    logger.info(
        json.dumps({"log": "security_audit", **{k: v for k, v in values.items() if k != "id"}}, default=str)
    )


class SecurityAudit:
    """`record(...)` opens its own transaction (so it survives a rolled-back request transaction)."""

    def __init__(self, store):
        self.store = store

    def record(self, event_type, *, actor_id=None, outcome="ok", detail=None, context=None):
        values = event_values(event_type, actor_id=actor_id, outcome=outcome, detail=detail, context=context)
        log_event(values)
        try:
            with self.store.transaction() as db:
                db.add("security_audit_events", **values)
        except Exception:  # auditing must never take the API down
            logger.exception("security audit write failed")
        return values

    def record_in(self, db, event_type, *, actor_id=None, outcome="ok", detail=None):
        """Same, inside the caller's transaction (atomic with the change being audited)."""
        values = event_values(event_type, actor_id=actor_id, outcome=outcome, detail=detail)
        log_event(values)
        db.add("security_audit_events", **values)
        return values


def purge(store, retention_days=180, now=None):
    now = int(now if now is not None else time.time())
    cutoff = now - int(retention_days) * 86400
    t = TABLES
    with store.engine.begin() as conn:
        a = conn.execute(delete(t["security_audit_events"]).where(t["security_audit_events"].c.ts < cutoff))
        b = conn.execute(
            delete(t["auth_lockouts"]).where(
                t["auth_lockouts"].c.locked_until < now - 86400,
                t["auth_lockouts"].c.last_failure_at < now - 86400,
            )
        )
        c = conn.execute(delete(t["auth_ip_attempts"]).where(t["auth_ip_attempts"].c.ts < now - 86400))
    return {"audit": a.rowcount, "lockouts": b.rowcount, "ip_attempts": c.rowcount}


def purge_cli():
    from src.infrastructure.persistence.identity_store import SQLIdentityStore

    store = SQLIdentityStore(os.environ["DATABASE_URL"])
    print(json.dumps(purge(store, int(os.getenv("SPAT_AUDIT_RETENTION_DAYS", "180")))))
