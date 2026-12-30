"""Optimistic-concurrency helpers for editable records (UX-002).

Clients may send the last-known record version as ``expected_updated_at`` or
``updated_at``. When it differs from the stored ``updated_at`` the update route
returns 409 with the current serialized record so the UI can refresh/rollback.
Requests without a version remain backward compatible.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional


def parse_timestamp(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def timestamps_equal(provided: Any, current: Any) -> bool:
    left = parse_timestamp(provided)
    right = parse_timestamp(current)
    if left is None or right is None:
        return provided is None and current is None
    return left == right


def extract_expected_version(payload: dict) -> Any:
    """Return the client's last-known version from a payload without mutating it."""
    if not isinstance(payload, dict):
        return None
    if payload.get("expected_updated_at") is not None:
        return payload.get("expected_updated_at")
    return payload.get("updated_at")


def conflict_detail(
    message: str,
    record: Any,
    schema_cls: Any,
) -> dict:
    """Build a FastAPI HTTPException detail carrying the current record."""
    current_record = schema_cls.model_validate(record).model_dump(mode="json")
    return {
        "message": message,
        "code": "version_conflict",
        "current_record": current_record,
    }
