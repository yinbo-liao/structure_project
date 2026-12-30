"""Sliding-window rate limiting with trusted-proxy client IP resolution.

Uses a Redis-backed atomic sliding window when ``REDIS_URL`` is reachable so
limits are shared across multiple workers; otherwise (or if Redis fails mid
request) it falls back to a thread-safe process-local limiter.
"""
from __future__ import annotations

import ipaddress
import logging
import os
import threading
import time
import uuid
from typing import Optional

from fastapi import HTTPException, status

logger = logging.getLogger(__name__)

_WINDOW_SECONDS = 60.0
_CLEANUP_INTERVAL_SECONDS = 300.0
_DEFAULT_TRUSTED_PROXIES = "127.0.0.1,::1"
_REDIS_PREFIX = "ratelimit:"
_REDIS_ALLOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
  return 0
end
redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, math.ceil(window * 1000))
return 1
"""


class SlidingWindowLimiter:
    """Thread-safe per-key process-local sliding-window counter."""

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


class SharedSlidingWindowLimiter:
    """Redis-backed sliding window with a local fallback.

    Multiple ``SharedSlidingWindowLimiter`` instances (e.g. in different
    Uvicorn workers) share state through Redis. If Redis is unavailable or
    raises, each instance degrades to its own in-memory limiter.
    """

    def __init__(self) -> None:
        self._memory = SlidingWindowLimiter()

    def _redis(self):
        try:
            from app.cache import get_redis_client

            return get_redis_client()
        except Exception:
            return None

    def allow(self, key: str, limit: int, window: float = _WINDOW_SECONDS) -> bool:
        if limit <= 0:
            return True
        client = self._redis()
        if client is not None:
            try:
                now = time.time()
                member = f"{now}:{uuid.uuid4().hex}"
                result = client.eval(
                    _REDIS_ALLOW_LUA,
                    1,
                    f"{_REDIS_PREFIX}{key}",
                    now,
                    float(window),
                    int(limit),
                    member,
                )
                return int(result) == 1
            except Exception as exc:
                logger.debug("Redis limiter failed; using in-memory fallback: %s", exc)
        return self._memory.allow(key, limit, window)

    def reset(self) -> None:
        self._memory.reset()
        client = self._redis()
        if client is not None:
            try:
                keys = client.keys(f"{_REDIS_PREFIX}*")
                if keys:
                    client.delete(*keys)
            except Exception:
                pass


limiter = SharedSlidingWindowLimiter()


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


def _trusted_proxy_networks():
    raw = os.getenv("TRUSTED_PROXIES", _DEFAULT_TRUSTED_PROXIES)
    networks = []
    for item in raw.split(","):
        value = item.strip()
        if not value:
            continue
        try:
            networks.append(ipaddress.ip_network(value, strict=False))
        except ValueError:
            # Allow bare hostnames only if explicitly configured via ip;
            # skip invalid entries rather than trusting everything.
            logger.warning("Ignoring invalid TRUSTED_PROXIES entry: %r", value)
    return networks


def _is_trusted_proxy(value: str, networks) -> bool:
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        return False
    return any(address in network for network in networks)


def resolve_client_ip(request) -> str:
    """Resolve the client IP, honoring X-Forwarded-For only from trusted proxies.

    Walks the X-Forwarded-For chain from the right (nearest proxy) and returns
    the first untrusted address, so a client-supplied leftmost value cannot
    spoof the limiter identity when the request arrives through a trusted proxy.
    """
    peer = request.client.host if getattr(request, "client", None) else "unknown"
    networks = _trusted_proxy_networks()
    if not _is_trusted_proxy(peer, networks):
        return peer
    forwarded = request.headers.get("X-Forwarded-For", "")
    candidates = [part.strip() for part in forwarded.split(",") if part.strip()]
    for candidate in reversed(candidates):
        try:
            ipaddress.ip_address(candidate)
        except ValueError:
            continue
        if not _is_trusted_proxy(candidate, networks):
            return candidate
    if candidates:
        # All addresses are trusted proxies (or unparseable); use the leftmost
        # parseable value, falling back to the socket peer.
        for candidate in candidates:
            try:
                ipaddress.ip_address(candidate)
                return candidate
            except ValueError:
                continue
    return peer


def client_key(prefix: str, request_or_ip) -> str:
    """Build a limiter key from a Request, an IP string, or any identity value."""
    if hasattr(request_or_ip, "headers"):
        return f"{prefix}:{resolve_client_ip(request_or_ip)}"
    return f"{prefix}:{request_or_ip}"
