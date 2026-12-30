"""AUTHZ-001 authorization matrix and REL-002 transaction/concurrency tests."""
import io
import uuid

import pytest
from fastapi import HTTPException

from app.database import SessionLocal
from app.idempotency import begin_idempotent, finish_idempotent
from app.models import IdempotencyRecord, StructureMaterialRegister, User


def _assign(client, admin_headers, user_id, project_ids):
    response = client.post(
        f"/api/v1/users/{user_id}/assign-projects",
        headers=admin_headers,
        json={"project_ids": project_ids},
    )
    assert response.status_code == 200, response.text


def _material_payload(project_id, piece_mark):
    return {
        "project_id": project_id,
        "piece_mark_no": piece_mark,
        "material_type": "plate",
        "grade": "A36",
        "thickness": "10",
    }


def test_authorization_matrix_roles_and_endpoints(
    client, admin_headers, make_user, make_project, monkeypatch
):
    # Creating five users performs 10 logins; raise the IP limit for this matrix.
    monkeypatch.setenv("LOGIN_RATE_LIMIT", "100")
    project_a = make_project("Matrix A")
    project_b = make_project("Matrix B")

    admin_user, admin_role_headers = make_user(role="admin")
    assigned_inspector, assigned_inspector_headers = make_user(role="inspector")
    unassigned_inspector, unassigned_inspector_headers = make_user(role="inspector")
    assigned_visitor, assigned_visitor_headers = make_user(role="visitor")
    unassigned_visitor, unassigned_visitor_headers = make_user(role="visitor")
    _assign(client, admin_headers, assigned_inspector["id"], [project_b["id"]])
    _assign(client, admin_headers, assigned_visitor["id"], [project_b["id"]])

    cases = [
        ("admin", admin_role_headers, True, True),
        ("assigned_inspector", assigned_inspector_headers, True, True),
        ("unassigned_inspector", unassigned_inspector_headers, False, False),
        ("assigned_visitor", assigned_visitor_headers, True, False),
        ("unassigned_visitor", unassigned_visitor_headers, False, False),
    ]

    for name, headers, can_access, can_write in cases:
        expected_read = 200 if can_access else 403
        expected_write = 200 if can_write else 403

        summary = client.get(f"/api/v1/projects/{project_b['id']}/summary", headers=headers)
        assert summary.status_code == expected_read, (name, summary.status_code, summary.text)

        listing = client.get(
            "/api/v1/structure/material-register",
            headers=headers,
            params={"project_id": project_b["id"]},
        )
        assert listing.status_code == expected_read, (name, listing.status_code, listing.text)

        created = client.post(
            "/api/v1/structure/material-register",
            headers=headers,
            json=_material_payload(project_b["id"], f"PM-{name}-{uuid.uuid4().hex[:6]}"),
        )
        assert created.status_code == expected_write, (name, created.status_code, created.text)

        ai_summary = client.get(
            f"/api/v1/ai/project-summary/{project_b['id']}", headers=headers
        )
        assert ai_summary.status_code == expected_read, (
            name, ai_summary.status_code, ai_summary.text,
        )

    # Omitting project_id must never leak another project's rows.
    assigned_list = client.get(
        "/api/v1/structure/material-register", headers=assigned_inspector_headers
    )
    assert assigned_list.status_code == 200, assigned_list.text
    assert all(
        item.get("project_id") == project_b["id"] for item in assigned_list.json()
    ), "list without project_id leaked another project's rows"
    unassigned_list = client.get(
        "/api/v1/structure/material-register", headers=unassigned_inspector_headers
    )
    assert unassigned_list.status_code == 200, unassigned_list.text
    assert unassigned_list.json() == []


def test_concurrent_idempotency_reservation_does_not_duplicate(client, admin_headers, make_project, db_session):
    project = make_project()
    admin = db_session.query(User).filter(User.email == "admin@mpdms.com").first()
    key = f"idem-concurrent-{uuid.uuid4().hex[:10]}"
    path = "/api/v1/structure/material-register/upload"
    payload = {"project_id": project["id"], "filename": "materials.csv"}

    worker_a = SessionLocal()
    worker_b = SessionLocal()
    try:
        assert begin_idempotent(worker_a, admin.id, key, "POST", path, payload) is None
        with pytest.raises(HTTPException) as in_progress:
            begin_idempotent(worker_b, admin.id, key, "POST", path, payload)
        assert in_progress.value.status_code == 409
        assert "still in progress" in in_progress.value.detail.lower()

        finish_idempotent(
            worker_a, admin.id, key, "POST", path, payload, {"created": 1, "updated": 0}
        )
        worker_b.close()
        worker_c = SessionLocal()
        try:
            replay = begin_idempotent(worker_c, admin.id, key, "POST", path, payload)
            assert replay is not None
            assert replay.status_code == 200
            assert replay.headers.get("Idempotent-Replayed") == "true"
        finally:
            worker_c.close()

        db_session.expire_all()
        records = db_session.query(IdempotencyRecord).filter_by(
            idempotency_key=key, path=path
        ).all()
        assert len(records) == 1
        assert records[0].status_code == 200
    finally:
        worker_a.close()
        worker_b.close()


MATERIAL_HEADERS = (
    '"Piece Mark No","Material Type","Grade","Thickness","Heat No",'
    '"Structure Category","Structure Spec","Drawing No","Drawing Rev",'
    '"Block No","Material Report No","Inspection Status"\r\n'
)


def test_bulk_upload_failure_rolls_back_all_rows(
    client, admin_headers, make_project, db_session, monkeypatch
):
    from sqlalchemy.orm import Session

    project = make_project()
    csv_body = (
        MATERIAL_HEADERS
        + '"PM-RB-1","Plate","S355","12","H-1","Type-I","Beam","DWG-1","A","B1","MR-1","pending"\r\n'
        + '"PM-RB-2","Plate","S355","12","H-2","Type-I","Beam","DWG-1","A","B1","MR-2","pending"\r\n'
    )
    original_commit = Session.commit

    def failing_commit(self):
        raise RuntimeError("simulated database failure during bulk upload")

    # The upload handler adds both rows then commits once; simulate a failure at
    # that commit and verify neither row survives the rollback.
    monkeypatch.setattr(Session, "commit", failing_commit)
    response = client.post(
        f"/api/v1/structure/material-register/upload?project_id={project['id']}",
        headers=admin_headers,
        files={"file": ("materials.csv", io.BytesIO(csv_body.encode("utf-8")), "text/csv")},
    )
    monkeypatch.setattr(Session, "commit", original_commit)
    assert response.status_code == 400, response.text
    assert "failed to save" in response.json()["detail"].lower()
    db_session.expire_all()
    rows = (
        db_session.query(StructureMaterialRegister)
        .filter(StructureMaterialRegister.project_id == project["id"])
        .all()
    )
    assert rows == []
