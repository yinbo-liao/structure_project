"""Durable Idempotency-Key support for retryable write endpoints.

A request reserves a row keyed by (user, method, path, key) before running the
handler. Completed JSON responses are replayed from the database for the TTL
window; a different payload with the same key returns 409 instead of silently
mixing requests, and failed handlers release their reservation for a retry.

Two integration styles are provided:
  * ``execute_idempotent(...)`` wraps an inline handler returning JSON data.
  * ``@idempotent_route(route_path)`` decorates JSON/multipart route functions
    (uploads) and hashes file content plus project/filename in the request key.
"""
from __future__ import annotations

import functools
import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from fastapi import HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import IdempotencyRecord

_KEY_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
DEFAULT_TTL_HOURS = 24.0
MAX_IDEMPOTENT_UPLOAD_BYTES = 20 * 1024 * 1024


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _ttl_hours() -> float:
    try:
        return max(0.01, float(os.getenv("IDEMPOTENCY_TTL_HOURS", str(DEFAULT_TTL_HOURS))))
    except (TypeError, ValueError):
        return DEFAULT_TTL_HOURS


def _request_hash(method: str, path: str, payload: Any) -> str:
    canonical = json.dumps(
        {"method": method, "path": path, "payload": payload},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _validate_key(key: Optional[str]) -> None:
    if not key or not _KEY_RE.match(key):
        raise HTTPException(
            status_code=422,
            detail=(
                "Idempotency-Key must be 8-128 characters using letters, digits, "
                "dot, underscore, colon, or hyphen."
            ),
        )


def _lookup(
    db: Session, user_id: int, method: str, path: str, key: str
) -> Optional[IdempotencyRecord]:
    return (
        db.query(IdempotencyRecord)
        .filter(
            IdempotencyRecord.user_id == user_id,
            IdempotencyRecord.method == method,
            IdempotencyRecord.path == path,
            IdempotencyRecord.idempotency_key == key,
        )
        .first()
    )


def _replay_or_error(record: IdempotencyRecord, request_hash: str) -> JSONResponse:
    if record.request_hash != request_hash:
        raise HTTPException(
            status_code=409,
            detail=(
                "Idempotency-Key was already used with a different request payload. "
                "Use a new key for a different request."
            ),
        )
    if record.status_code == 0 or not record.response_body:
        raise HTTPException(
            status_code=409,
            detail="A request with this Idempotency-Key is still in progress; retry shortly.",
        )
    return JSONResponse(
        status_code=record.status_code,
        content=json.loads(record.response_body),
        headers={"Idempotent-Replayed": "true"},
    )


def begin_idempotent(
    db: Session,
    user_id: int,
    key: Optional[str],
    method: str,
    path: str,
    payload: Any,
) -> Optional[JSONResponse]:
    """Return a replay response for a completed record, or reserve a new row."""
    _validate_key(key)
    now = _now()
    expires_at = now + timedelta(hours=_ttl_hours())
    request_hash = _request_hash(method, path, payload)

    # Opportunistic cleanup of expired records (indexed on expires_at).
    db.query(IdempotencyRecord).filter(
        IdempotencyRecord.expires_at < now
    ).delete(synchronize_session=False)
    db.commit()

    existing = _lookup(db, user_id, method, path, key)
    if existing is not None:
        if _as_utc(existing.expires_at) <= now:
            db.delete(existing)
            db.commit()
        else:
            return _replay_or_error(existing, request_hash)

    reservation = IdempotencyRecord(
        user_id=user_id,
        method=method,
        path=path,
        idempotency_key=key,
        request_hash=request_hash,
        status_code=0,
        response_body="",
        expires_at=expires_at,
    )
    db.add(reservation)
    try:
        db.commit()
    except IntegrityError:
        # Another worker reserved the same key between lookup and insert.
        db.rollback()
        existing = _lookup(db, user_id, method, path, key)
        if existing is None:
            raise HTTPException(
                status_code=409,
                detail="Idempotency-Key conflict; retry the request.",
            )
        return _replay_or_error(existing, request_hash)
    return None


def finish_idempotent(
    db: Session,
    user_id: int,
    key: Optional[str],
    method: str,
    path: str,
    payload: Any,
    result: Any,
) -> Any:
    """Persist the completed response for future replay and return it unchanged."""
    body = jsonable_encoder(result)
    saved = _lookup(db, user_id, method, path, key)
    if saved is None:
        # Defensive: a handler rollback may have removed the reservation.
        request_hash = _request_hash(method, path, payload)
        saved = IdempotencyRecord(
            user_id=user_id,
            method=method,
            path=path,
            idempotency_key=key,
            request_hash=request_hash,
            expires_at=_now() + timedelta(hours=_ttl_hours()),
        )
        db.add(saved)
    saved.status_code = 200
    saved.response_body = json.dumps(body, default=str)
    db.commit()
    return result


def abort_idempotent(
    db: Session,
    user_id: int,
    key: Optional[str],
    method: str,
    path: str,
) -> None:
    """Release an in-flight reservation after a handler failure."""
    if not key:
        return
    try:
        db.rollback()
        pending = _lookup(db, user_id, method, path, key)
        if pending is not None and pending.status_code == 0:
            db.delete(pending)
            db.commit()
    except Exception:
        db.rollback()


def execute_idempotent(
    db: Session,
    user_id: int,
    key: Optional[str],
    method: str,
    path: str,
    payload: Any,
    handler: Callable[[], Any],
) -> JSONResponse:
    """Run ``handler`` once per (user, method, path, key) and replay the response."""
    replay = begin_idempotent(db, user_id, key, method, path, payload)
    if replay is not None:
        return replay
    try:
        result = handler()
    except Exception:
        abort_idempotent(db, user_id, key, method, path)
        raise
    body = jsonable_encoder(result)
    finish_idempotent(db, user_id, key, method, path, payload, body)
    return JSONResponse(status_code=200, content=body)


def idempotent_route(route_path: str, *, file_field: str = "file"):
    """Decorate a route with durable Idempotency-Key replay.

    The wrapped route must accept ``idempotency_key`` (Header alias
    ``Idempotency-Key``), ``db`` and ``current_user``. When a file field is
    present, the file bytes are hashed (and rewound for the route) so retries of
    the same upload replay while a different file/name/project conflicts.
    """

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            key = kwargs.get("idempotency_key")
            if not key:
                return fn(*args, **kwargs)
            db = kwargs.get("db")
            user = kwargs.get("current_user")
            if db is None or user is None:
                return fn(*args, **kwargs)

            payload: dict[str, Any] = {}
            if kwargs.get("project_id") is not None:
                payload["project_id"] = kwargs.get("project_id")
            if kwargs.get("joint_id") is not None:
                payload["joint_id"] = kwargs.get("joint_id")

            upload = kwargs.get(file_field) if file_field else None
            if upload is not None and hasattr(upload, "file"):
                raw = upload.file.read(MAX_IDEMPOTENT_UPLOAD_BYTES + 1)
                try:
                    upload.file.seek(0)
                except Exception:
                    pass
                if len(raw) > MAX_IDEMPOTENT_UPLOAD_BYTES:
                    # Let the route return its own size-validation error without
                    # reserving the key for a payload that was never processed.
                    return fn(*args, **kwargs)
                payload.update({
                    "filename": getattr(upload, "filename", None),
                    "content_type": getattr(upload, "content_type", None),
                    "sha256": hashlib.sha256(raw).hexdigest(),
                })

            replay = begin_idempotent(db, user.id, key, "POST", route_path, payload)
            if replay is not None:
                return replay
            try:
                result = fn(*args, **kwargs)
            except Exception:
                abort_idempotent(db, user.id, key, "POST", route_path)
                raise
            return finish_idempotent(db, user.id, key, "POST", route_path, payload, result)

        return wrapper

    return decorator
