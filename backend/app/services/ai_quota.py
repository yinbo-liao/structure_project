"""AI quota enforcement and privacy-preserving AI request audit (SEC-007)."""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone

from app.rate_limit import enforce_rate_limit

logger = logging.getLogger(__name__)

_DEFAULT_USER_DAILY_QUOTA = 200
_DEFAULT_PROJECT_DAILY_QUOTA = 1000
_SECONDS_PER_DAY = 86_400


def _quota_from_env(names, default: int) -> int:
    for name in names:
        raw = os.getenv(name)
        if raw is None or not str(raw).strip():
            continue
        try:
            value = int(str(raw).strip())
        except ValueError:
            return default
        return max(0, value)
    return default


def user_daily_quota() -> int:
    return _quota_from_env(
        ("AI_USER_DAILY_QUOTA", "AI_USER_QUOTA"), _DEFAULT_USER_DAILY_QUOTA
    )


def project_daily_quota() -> int:
    return _quota_from_env(
        ("AI_PROJECT_DAILY_QUOTA", "AI_PROJECT_QUOTA"), _DEFAULT_PROJECT_DAILY_QUOTA
    )


def _seconds_until_utc_day_reset() -> int:
    now = datetime.now(timezone.utc)
    elapsed = now.hour * 3600 + now.minute * 60 + now.second
    return max(1, _SECONDS_PER_DAY - elapsed)


def enforce_ai_quotas(user_id: int, project_id: int | None = None) -> None:
    """Enforce configurable daily per-user and per-project AI request quotas.

    Uses the shared Redis-backed sliding-window limiter when Redis is available,
    falling back to the process-local limiter otherwise. A limit of 0 disables
    that quota. Raises HTTP 429 with ``Retry-After`` when exceeded.
    """
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    retry_after = _seconds_until_utc_day_reset()
    user_limit = user_daily_quota()
    if user_limit > 0:
        enforce_rate_limit(
            f"ai-quota:user:{user_id}:{day}",
            user_limit,
            window=_SECONDS_PER_DAY,
            detail="Daily AI quota exceeded for this user. Please try again tomorrow.",
            retry_after=retry_after,
        )
    if project_id is not None:
        project_limit = project_daily_quota()
        if project_limit > 0:
            enforce_rate_limit(
                f"ai-quota:project:{project_id}:{day}",
                project_limit,
                window=_SECONDS_PER_DAY,
                detail="Daily AI quota exceeded for this project. Please try again tomorrow.",
                retry_after=retry_after,
            )


def record_ai_request_audit(
    db,
    *,
    user,
    project_id: int | None,
    endpoint: str,
    model: str,
    tokens: int,
    duration_ms: float,
    fallback: bool,
    status: str = "ok",
) -> None:
    """Write one metadata-only audit row per AI request (no prompt/response content)."""
    try:
        from app.database import SessionLocal
        from app.routes.structure_inspections import _audit_write_db

        session = db if db is not None else SessionLocal()
        owns = db is None
        try:
            _audit_write_db(
                session,
                entity="ai_request",
                action=(endpoint or "ai")[:64],
                actor=getattr(user, "email", None) or "system",
                details={
                    "user_id": getattr(user, "id", None),
                    "project_id": project_id,
                    "endpoint": endpoint,
                    "model": model or "",
                    "tokens": int(tokens or 0),
                    "duration_ms": round(float(duration_ms or 0), 2),
                    "fallback": bool(fallback),
                    "status": status,
                },
                project_id=project_id,
            )
        finally:
            if owns:
                session.close()
    except Exception:
        logger.warning("AI request audit write failed for %s", endpoint, exc_info=True)
