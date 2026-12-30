"""Optional Redis cache with graceful fallback to an in-memory cache.

``REDIS_URL`` is read lazily so tests/dev can start without Redis and so a
temporarily unavailable Redis never breaks request handling. Cache and sliding
window rate-limit operations fall back to process-local storage with a short
reconnect backoff.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from functools import wraps
from typing import Optional

logger = logging.getLogger(__name__)

_REDIS_RETRY_SECONDS = 30.0
_redis_client = None
_redis_last_attempt = 0.0
_redis_lock = threading.Lock()
_redis_url_seen: Optional[str] = None

# Fallback in-memory cache
_memory_cache: dict = {}


def get_redis_client():
    """Return a connected Redis client, or ``None`` with graceful fallback.

    Reconnects lazily at most once every 30 seconds (or immediately when
    ``REDIS_URL`` changes, which is useful in tests).
    """
    global _redis_client, _redis_last_attempt, _redis_url_seen
    url = (os.getenv("REDIS_URL") or "").strip()
    if not url:
        return None
    with _redis_lock:
        if _redis_client is not None and _redis_url_seen == url:
            return _redis_client
        if _redis_client is not None and _redis_url_seen != url:
            try:
                _redis_client.close()
            except Exception:
                pass
            _redis_client = None
        now = time.monotonic()
        if _redis_url_seen == url and now - _redis_last_attempt < _REDIS_RETRY_SECONDS:
            return None
        _redis_url_seen = url
        _redis_last_attempt = now
        try:
            import redis

            client = redis.from_url(
                url,
                socket_connect_timeout=1,
                socket_timeout=1,
                decode_responses=True,
            )
            client.ping()
            _redis_client = client
            logger.info("Redis connected for caching/rate limiting")
            return _redis_client
        except Exception as exc:
            logger.debug("Redis unavailable; using in-memory fallback: %s", exc)
            _redis_client = None
            return None


def redis_available() -> bool:
    return get_redis_client() is not None


def cache_get(key: str) -> Optional[str]:
    client = get_redis_client()
    if client is not None:
        try:
            return client.get(key)
        except Exception:
            pass
    entry = _memory_cache.get(key)
    if entry and entry["expires"] > time.time():
        return entry["value"]
    return None


def cache_set(key: str, value: str, ttl: int = 300):
    client = get_redis_client()
    if client is not None:
        try:
            client.setex(key, ttl, value)
            return
        except Exception:
            pass
    _memory_cache[key] = {"value": value, "expires": time.time() + ttl}


def cache_delete(key: str):
    client = get_redis_client()
    if client is not None:
        try:
            client.delete(key)
            return
        except Exception:
            pass
    _memory_cache.pop(key, None)


def cache_delete_pattern(pattern: str):
    client = get_redis_client()
    if client is not None:
        try:
            keys = client.keys(pattern)
            if keys:
                client.delete(*keys)
            return
        except Exception:
            pass
    prefix = pattern.rstrip("*")
    for k in list(_memory_cache.keys()):
        if k.startswith(prefix):
            del _memory_cache[k]


def cached(ttl: int = 300):
    """Decorator for caching function results."""
    def decorator(func):
        @wraps(func)
        def wrapper(*args, **kwargs):
            cache_key = f"cache:{func.__name__}:{args}:{kwargs}"
            result = cache_get(cache_key)
            if result is not None:
                return json.loads(result)
            result = func(*args, **kwargs)
            cache_set(cache_key, json.dumps(result, default=str), ttl)
            return result
        return wrapper
    return decorator
