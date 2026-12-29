import math
import threading
import time
from collections import deque

from fastapi import Request, status

from app.core.config import get_settings
from app.core.errors import ApasError


class InMemorySlidingWindowLimiter:
    """Thread-safe in-memory sliding-window rate limiter.

    Suitable for single-worker deployments and local/dev instances. For
    horizontally scaled production deployments, replace the backing store
    with Redis (e.g., sorted set or fixed-window INCR/EXPIRE).
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self._last_prune = time.monotonic()

    def check(self, key: str, limit: int, window_seconds: int = 60) -> int | None:
        """Record an event and return retry-after seconds if limited, else None."""
        if limit <= 0:
            return None

        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            if now - self._last_prune > window_seconds:
                self._prune_expired(cutoff)
                self._last_prune = now

            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= limit:
                oldest = bucket[0]
                retry_after = max(1, math.ceil(window_seconds - (now - oldest)))
                return retry_after

            bucket.append(now)
            return None

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()
            self._last_prune = time.monotonic()

    def _prune_expired(self, cutoff: float) -> None:
        empty_keys: list[str] = []
        for k, dq in self._buckets.items():
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if not dq:
                empty_keys.append(k)
        for k in empty_keys:
            self._buckets.pop(k, None)


_auth_limiter = InMemorySlidingWindowLimiter()


def reset_auth_rate_limiter() -> None:
    """Clear all auth rate-limit buckets (intended for test isolation)."""
    _auth_limiter.reset()


def get_client_ip(request: Request) -> str:
    """Return the direct peer IP address (avoiding spoofable X-Forwarded-For)."""
    return request.client.host if request.client and request.client.host else "unknown"


def enforce_auth_rate_limit(scope: str, key_suffix: str) -> None:
    """Raise HTTP 429 with Retry-After when the auth rate limit is exceeded."""
    limit = get_settings().auth_rate_limit_per_minute
    retry_after = _auth_limiter.check(f"{scope}:{key_suffix}", limit=limit, window_seconds=60)
    if retry_after is not None:
        raise ApasError(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "RATE_LIMIT_EXCEEDED",
            "Too many authentication attempts. Please retry shortly.",
            headers={"Retry-After": str(retry_after)},
        )
