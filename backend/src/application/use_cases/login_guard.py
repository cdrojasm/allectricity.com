"""Progressive per-account lockout and per-IP credential-stuffing detection.

Account: after `lockout_threshold` consecutive failures the account key is locked for
`lockout_schedule_seconds[level]` (60s, 5min, 15min, 1h, then 1h again); the level resets after
`lockout_level_reset_seconds` without failures and a successful login clears everything. The key is the
submitted email whether or not the user exists, so lockout never reveals which accounts are real.

IP: every failed login stores (ip, hash(email)); when an IP tried `stuffing_distinct_emails` different emails
inside `stuffing_window_seconds` it is blocked for `stuffing_block_seconds` and a security event is raised.
"""

import hashlib
import time
from uuid import uuid4

from src.domain.identity import ServiceError

LOCKED_MESSAGE = "Too many attempts; try again later"


def _h(value):
    return hashlib.sha256(value.encode()).hexdigest()


class LoginGuard:
    def __init__(self, store, settings):
        self.store, self.settings = store, settings

    def check(self, email, ip):
        """Raise 429 when the account or the IP is currently locked."""
        now = int(time.time())
        with self.store.transaction() as db:
            for bucket in (_h("acct:" + email), _h("ip:" + ip)):
                row = db.one("auth_lockouts", bucket=bucket)
                if row and row["locked_until"] > now:
                    raise ServiceError(429, LOCKED_MESSAGE)

    def failure(self, email, ip):
        """Record a failed login. Returns the list of (event_type, detail) the caller should audit."""
        s, now, events = self.settings, int(time.time()), []
        email_hash = _h(email)
        with self.store.transaction(write=True) as db:
            bucket = _h("acct:" + email)
            row = db.one("auth_lockouts", bucket=bucket)
            if row is None:
                row = db.add(
                    "auth_lockouts", id=str(uuid4()), bucket=bucket, scope="account",
                    failures=0, level=0, locked_until=0, last_failure_at=now,
                )
            level = row["level"]
            if now - row["last_failure_at"] > s.lockout_level_reset_seconds:
                level = 0
            failures = row["failures"] + 1
            locked_until = row["locked_until"]
            if failures >= s.lockout_threshold:
                schedule = s.lockout_schedule_seconds
                seconds = schedule[min(level, len(schedule) - 1)]
                locked_until, level, failures = now + seconds, level + 1, 0
                events.append(("auth.lockout", {"scope": "account", "level": level, "seconds": seconds}))
            db.change("auth_lockouts", row["id"], failures=failures, level=level,
                      locked_until=locked_until, last_failure_at=now)

            if ip and ip != "unknown":
                ip_bucket = _h("ip:" + ip)
                db.add("auth_ip_attempts", id=str(uuid4()), ip_bucket=ip_bucket, email_hash=email_hash, ts=now)
                since = now - s.stuffing_window_seconds
                recent = db.ordered("auth_ip_attempts", "ts", after=since - 1, ip_bucket=ip_bucket, limit=500)
                for old in db.many("auth_ip_attempts", ip_bucket=ip_bucket, limit=200):
                    if old["ts"] < since:
                        db.remove("auth_ip_attempts", old["id"])
                distinct = {r["email_hash"] for r in recent}
                if len(distinct) >= s.stuffing_distinct_emails:
                    block = db.one("auth_lockouts", bucket=ip_bucket)
                    until = now + s.stuffing_block_seconds
                    if block is None:
                        db.add("auth_lockouts", id=str(uuid4()), bucket=ip_bucket, scope="ip", failures=0,
                               level=1, locked_until=until, last_failure_at=now)
                    elif block["locked_until"] <= now:
                        db.change("auth_lockouts", block["id"], locked_until=until, last_failure_at=now,
                                  level=block["level"] + 1)
                    else:
                        until = None
                    if until:
                        events.append(("auth.credential_stuffing", {
                            "distinct_emails": len(distinct), "window_seconds": s.stuffing_window_seconds,
                            "blocked_seconds": s.stuffing_block_seconds}))
        return events

    def success(self, email):
        with self.store.transaction(write=True) as db:
            row = db.one("auth_lockouts", bucket=_h("acct:" + email))
            if row:
                db.remove("auth_lockouts", row["id"])
