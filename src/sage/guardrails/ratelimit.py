"""In-process token-bucket rate limiter, per logical scope.

For v1, scope state lives in-process — fine for one-shot CLI invocations
and single-process daily agent runs. If we later run a long-lived browser
backend, swap in a Redis-backed implementation behind the same interface.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass

DEFAULT_RATE_PER_MIN = 30
DEFAULT_BURST = 10


@dataclass
class _Bucket:
    capacity: float
    tokens: float
    refill_per_sec: float
    last_refill: float


_lock = threading.RLock()
_buckets: dict[str, _Bucket] = {}


def _now() -> float:
    return time.monotonic()


def configure(scope: str, rate_per_min: int = DEFAULT_RATE_PER_MIN, burst: int = DEFAULT_BURST) -> None:
    """Override defaults for a named scope. Must be called before first acquire."""
    with _lock:
        _buckets[scope] = _Bucket(
            capacity=float(burst),
            tokens=float(burst),
            refill_per_sec=rate_per_min / 60.0,
            last_refill=_now(),
        )


def _bucket(scope: str) -> _Bucket:
    if scope not in _buckets:
        configure(scope)
    return _buckets[scope]


def acquire(scope: str = "default", tokens: int = 1) -> tuple[bool, float]:
    """Try to take `tokens` from the named scope's bucket.

    Returns (allowed, retry_after_seconds). If allowed, retry_after is 0.
    """
    with _lock:
        b = _bucket(scope)
        now = _now()
        elapsed = now - b.last_refill
        b.tokens = min(b.capacity, b.tokens + elapsed * b.refill_per_sec)
        b.last_refill = now
        if b.tokens >= tokens:
            b.tokens -= tokens
            return True, 0.0
        deficit = tokens - b.tokens
        retry = deficit / b.refill_per_sec if b.refill_per_sec > 0 else float("inf")
        return False, retry


def reset(scope: str | None = None) -> None:
    """Reset one scope (default: all). Mostly for tests."""
    with _lock:
        if scope is None:
            _buckets.clear()
        else:
            _buckets.pop(scope, None)
