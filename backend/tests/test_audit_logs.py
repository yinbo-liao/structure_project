"""Durable hash-chained audit log tests (SEC-006)."""
import json
from datetime import datetime, timedelta

from app.models import AuditLog
from app.routes.structure_inspections import (
    _audit,
    _audit_write_db,
    compute_audit_hash,
)


class _Actor:
    def __init__(self, email="auditor@example.test"):
        self.email = email


def _write(db_session, action="delete", when=None, before=None, after=None, project_id=None):
    return _audit_write_db(
        db_session,
        entity="structure_fitup",
        action=action,
        actor="auditor@example.test",
        details={
            "before": before if before is not None else {"id": 1},
            "after": after,
        },
        record_id=7,
        project_id=project_id,
        timestamp=when or datetime.utcnow(),
    )


def test_audit_write_persists_and_builds_hash_chain(db_session):
    first = _write(db_session, action="delete", when=datetime(2026, 1, 2, 10, 0, 0))
    second = _write(db_session, action="update", when=datetime(2026, 1, 2, 10, 0, 1))

    rows = (
        db_session.query(AuditLog)
        .filter(AuditLog.actor == "auditor@example.test", AuditLog.record_id == 7)
        .order_by(AuditLog.id)
        .all()
    )
    assert len(rows) == 2
    predecessor = (
        db_session.query(AuditLog)
        .filter(AuditLog.id < rows[0].id)
        .order_by(AuditLog.id.desc())
        .first()
    )
    expected_prev = predecessor.entry_hash if predecessor is not None else "0" * 64
    assert rows[0].prev_hash == expected_prev
    assert rows[1].prev_hash == rows[0].entry_hash
    assert rows[1].entry_hash == compute_audit_hash(
        rows[1].prev_hash,
        rows[1].timestamp,
        rows[1].actor,
        rows[1].action,
        rows[1].entity,
        rows[1].record_id,
        rows[1].project_id,
        rows[1].details,
    )
    # Tampering with details invalidates the recomputed hash.
    tampered = dict(rows[0].details)
    tampered["before"] = {"id": 999}
    assert compute_audit_hash(
        rows[0].prev_hash,
        rows[0].timestamp,
        rows[0].actor,
        rows[0].action,
        rows[0].entity,
        rows[0].record_id,
        rows[0].project_id,
        tampered,
    ) != rows[0].entry_hash
    assert first.entry_hash == rows[0].entry_hash
    assert second.prev_hash == first.entry_hash


def test_audit_redacts_secrets_and_caps_details(db_session):
    _audit(
        "structure_fitup",
        "delete",
        _Actor(),
        before={
            "id": 1,
            "password": "supersecret",
            "access_token": "tok-123",
            "nested": {"api_key": "key-123", "note": "ok"},
            "long": "x" * 700,
        },
        after={"secret": "another", "safe": "value"},
        record_id=1,
        project_id=None,
        db=db_session,
    )
    row = db_session.query(AuditLog).order_by(AuditLog.id.desc()).first()
    details = row.details
    text = json.dumps(details)
    assert "supersecret" not in text
    assert "tok-123" not in text
    assert "key-123" not in text
    assert "another" not in text
    assert details["before"]["password"] == "[redacted]"
    assert details["before"]["nested"]["note"] == "ok"
    assert details["before"]["long"].endswith("[truncated]")
    assert details["after"]["safe"] == "value"
    assert row.actor == "auditor@example.test"


def test_audit_endpoints_admin_only_and_paginated(client, admin_headers, make_user, db_session):
    _write(db_session, action="create", when=datetime(2026, 2, 3, 9, 0, 0), before={"id": 1}, after={"id": 1})
    _write(db_session, action="update", when=datetime(2026, 2, 3, 9, 0, 1), before={"id": 1}, after={"id": 1})
    _write(db_session, action="delete", when=datetime(2026, 2, 3, 9, 0, 2), before={"id": 1}, after=None)

    dates = client.get("/api/v1/audit-logs/dates", headers=admin_headers)
    assert dates.status_code == 200, dates.text
    assert "2026-02-03" in dates.json()

    page = client.get("/api/v1/audit-logs?date=2026-02-03&skip=1&limit=1", headers=admin_headers)
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["total"] == 3
    assert body["skip"] == 1 and body["limit"] == 1
    assert len(body["items"]) == 1
    assert body["items"][0]["action"] == "update"
    assert "entry_hash" in body["items"][0]

    text_page = client.get(
        "/api/v1/audit-logs/2026-02-03?skip=0&limit=2", headers=admin_headers
    )
    assert text_page.status_code == 200, text_page.text
    assert text_page.headers["X-Total-Count"] == "3"
    assert len([line for line in text_page.text.splitlines() if line.strip()]) == 2

    assert client.get("/api/v1/audit-logs/2026-02-03").status_code == 401
    bad = client.get("/api/v1/audit-logs/not-a-date", headers=admin_headers)
    assert bad.status_code == 400

    user, headers = make_user(role="inspector")
    assert client.get("/api/v1/audit-logs/dates", headers=headers).status_code == 403
    assert client.get("/api/v1/audit-logs/2026-02-03", headers=headers).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=headers).status_code == 403
