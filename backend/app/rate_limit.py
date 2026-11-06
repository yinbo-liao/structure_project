"""In-memory sliding-window rate limiting.

This is a single-process limiter, which matches the default deployment and the
test suite. Multi-worker deployments should back it with Redis (``REDIS_URL`` is
already plumbed through ``app.cache``) before relying on it for abuse control.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Optional

from fastapi import HTTPException, status

_WINDOW_SECONDS = 60.0
_CLEANUP_INTERVAL_SECONDS = 300.0


class SlidingWindowLimiter:
    """Thread-safe per-key sliding-window counter."""

    def __init__(self) -> None:
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()
        self._last_cleanup = 0.0

    def allow(self, key: str, limit: int, window: float = _WINDOW_SECONDS) -> bool:
        if limit <= 0:
            return True
        now = time.monotonic()
        with self._lock:
            self._cleanup(now, window)
            hits = [t for t in self._hits.get(key, []) if t > now - window]
            if len(hits) >= limit:
                self._hits[key] = hits
                return False
            hits.append(now)
            self._hits[key] = hits
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
            self._last_cleanup = 0.0

    def _cleanup(self, now: float, window: float) -> None:
        if now - self._last_cleanup < _CLEANUP_INTERVAL_SECONDS:
            return
        self._last_cleanup = now
        horizon = now - window
        for key in list(self._hits):
            if not any(t > horizon for t in self._hits[key]):
                del self._hits[key]


limiter = SlidingWindowLimiter()


def limit_from_env(name: str, default: int) -> int:
    """Read a positive integer limit; invalid or unset values use ``default``."""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def enforce_rate_limit(
    key: str,
    limit: int,
    *,
    window: float = _WINDOW_SECONDS,
    detail: str = "Too many requests. Please try again later.",
    retry_after: Optional[int] = None,
) -> None:
    """Raise 429 when ``key`` has exceeded ``limit`` requests in ``window``."""
    if limiter.allow(key, limit, window):
        return
    raise HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail=detail,
        headers={"Retry-After": str(retry_after or int(window))},
    )


def client_key(prefix: str, request_or_ip) -> str:
    """Build a limiter key from a Request, an IP string, or any identity value."""
    if hasattr(request_or_ip, "headers"):
        forwarded = request_or_ip.headers.get("X-Forwarded-For")
        ip = (
            forwarded.split(",")[0].strip()
            if forwarded
            else (request_or_ip.client.host if request_or_ip.client else "unknown")
        )
        return f"{prefix}:{ip}"
    return f"{prefix}:{request_or_ip}"
