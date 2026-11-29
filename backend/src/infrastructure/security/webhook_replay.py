"""Replay protection helpers for inbound webhooks.

- `timestamp_fresh` bounds the signed `ts` of a Mercado Pago notification (old and future events are refused).
- `constant_time_equals` compares shared secrets without leaking their prefix and without raising on non-ASCII.
- Deduplication needs no new store: billing keeps one row per notification in `billing_webhook_events`
  (unique `dedup_key`), and the route answers 200 `{"duplicate": true}` for a repeat. The window below
  limits how long a captured, validly signed request stays usable at all.

`MP_WEBHOOK_TOLERANCE_S` (default 600) sets the window; `0` disables the timestamp check.
"""

import hmac
import os
from time import time

DEFAULT_TOLERANCE_S = 600
FUTURE_SKEW_S = 120


def tolerance_s() -> int:
    try:
        return max(0, int(os.getenv("MP_WEBHOOK_TOLERANCE_S", DEFAULT_TOLERANCE_S)))
    except ValueError:
        return DEFAULT_TOLERANCE_S


def parse_ts_seconds(ts) -> float | None:
    """Mercado Pago sends seconds or milliseconds; None when it is not a positive number."""
    try:
        value = float(str(ts).strip())
    except ValueError:
        return None
    if value <= 0 or value != value or value == float("inf"):
        return None
    return value / 1000 if value > 1e11 else value


def timestamp_fresh(ts, *, now: float | None = None, tolerance: int | None = None) -> bool:
    window = tolerance_s() if tolerance is None else tolerance
    if window == 0:
        return True
    seconds = parse_ts_seconds(ts)
    if seconds is None:
        return False
    age = (time() if now is None else now) - seconds
    return -FUTURE_SKEW_S <= age <= window


def constant_time_equals(left: str, right: str) -> bool:
    return hmac.compare_digest((left or "").encode(), (right or "").encode())
