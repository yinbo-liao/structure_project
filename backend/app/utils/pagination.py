"""Backward-compatible pagination metadata and sort handling (PERF-002)."""
from __future__ import annotations

from typing import Mapping, Optional

from fastapi import HTTPException, Response


def paginate_query(
    query,
    *,
    response: Response,
    skip: int,
    limit: int,
    sort: Optional[str],
    sortable: Mapping[str, object],
    default_sort: str = "id",
):
    """Apply stable ordering/offset/limit and expose additive pagination headers.

    The response body remains a plain list for existing clients; metadata is
    returned via ``X-Total-Count``, ``X-Page-Skip``, ``X-Page-Limit`` and
    ``X-Page-Sort``. ``sort`` accepts comma-separated field names, each
    optionally prefixed with ``-`` for descending order.
    """
    total = query.order_by(None).count()

    parts = [part.strip() for part in (sort or "").split(",") if part.strip()]
    if not parts:
        parts = [default_sort]
    clauses = []
    used_id = False
    for part in parts:
        descending = part.startswith("-")
        field = part[1:] if part[:1] in {"-", "+"} else part
        if field not in sortable:
            allowed = ", ".join(sorted(sortable))
            raise HTTPException(
                status_code=400,
                detail=f"Invalid sort field {field!r}. Allowed fields: {allowed}.",
            )
        column = sortable[field]
        clauses.append(column.desc() if descending else column.asc())
        if field == "id":
            used_id = True
    if not used_id and "id" in sortable:
        clauses.append(sortable["id"].asc())

    rows = query.order_by(*clauses).offset(skip).limit(limit).all()
    response.headers["X-Total-Count"] = str(total)
    response.headers["X-Page-Skip"] = str(skip)
    response.headers["X-Page-Limit"] = str(limit)
    response.headers["X-Page-Sort"] = ",".join(parts)
    return rows
