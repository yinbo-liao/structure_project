"""Tests for endpoints the React client calls that were previously missing.

Covers: NDT status orphan cleanup / backfill, NDT requirement delete,
material lookup by piece mark, and the /ndt-sync/sync/all route not being
shadowed by /ndt-sync/sync/{project_id}.
"""
import uuid

import pytest


def _project(make_project):
    return make_project()


def _seed_final(db_session, project_id, joint_no="J-1"):
    from app.models import StructureFinalInspection

    final = StructureFinalInspection(
        project_id=project_id,
        joint_no=joint_no,
        draw_no="D-1",
        structure_category="FRAME",
        page_no="1",
        ndt_type="RT",
        final_result="accepted",
        weld_length=100.0,
    )
    db_session.add(final)
    db_session.commit()
    db_session.refresh(final)
    return final


def _seed_status(db_session, project_id, final_id, joint_no="J-1"):
    from app.models import StructureNDTStatusRecord

    rec = StructureNDTStatusRecord(
        project_id=project_id,
        final_id=final_id,
        joint_no=joint_no,
        ndt_type="RT",
        ndt_result="pending",
        rejected_length=0.0,
    )
    db_session.add(rec)
    db_session.commit()
    db_session.refresh(rec)
    return rec


def test_cleanup_orphaned_dry_run_then_execute(client, admin_headers, db_session, make_project):
    from app.models import StructureNDTStatusRecord

    project = _project(make_project)
    final = _seed_final(db_session, project["id"])
    valid = _seed_status(db_session, project["id"], final.id, "J-VALID")
    orphan = _seed_status(db_session, project["id"], 987654, "J-ORPHAN")
    valid_id, orphan_id = valid.id, orphan.id

    dry = client.post(
        f"/api/v1/structure/ndt-status-records/cleanup-orphaned?project_id={project['id']}&dry_run=true",
        headers=admin_headers,
    )
    assert dry.status_code == 200, dry.text
    body = dry.json()
    assert body["dry_run"] is True
    assert body["total_records"] == 2
    assert body["orphaned_count"] == 1
    assert [r["id"] for r in body["records"]] == [orphan_id]
    assert db_session.get(StructureNDTStatusRecord, orphan_id) is not None

    run = client.post(
        f"/api/v1/structure/ndt-status-records/cleanup-orphaned?project_id={project['id']}&dry_run=false",
        headers=admin_headers,
    )
    assert run.status_code == 200, run.text
    assert run.json()["orphaned_count"] == 1
    db_session.expire_all()
    remaining = {
        r.id
        for r in db_session.query(StructureNDTStatusRecord)
        .filter(StructureNDTStatusRecord.project_id == project["id"])
        .all()
    }
    assert orphan_id not in remaining
    assert remaining == {valid_id}


def test_cleanup_orphaned_requires_project_access(client, make_user, make_project, db_session):
    _user, headers = make_user("inspector")
    project = _project(make_project)
    response = client.post(
        f"/api/v1/structure/ndt-status-records/cleanup-orphaned?project_id={project['id']}&dry_run=true",
        headers=headers,
    )
    assert response.status_code == 403


def test_cleanup_orphaned_visitor_forbidden(client, make_user, make_project):
    _user, headers = make_user("visitor")
    project = _project(make_project)
    response = client.post(
        f"/api/v1/structure/ndt-status-records/cleanup-orphaned?project_id={project['id']}&dry_run=true",
        headers=headers,
    )
    assert response.status_code == 403


def test_backfill_creates_missing_status_records_once(client, admin_headers, db_session, make_project):
    from app.models import StructureNDTStatusRecord

    project = _project(make_project)
    _seed_final(db_session, project["id"], "J-BACKFILL-1")
    _seed_final(db_session, project["id"], "J-BACKFILL-2")
    # one existing record must be left untouched
    seeded = _seed_final(db_session, project["id"], "J-BACKFILL-3")
    _seed_status(db_session, project["id"], seeded.id, "J-BACKFILL-3")

    first = client.post(
        f"/api/v1/structure/ndt-status-records/backfill?project_id={project['id']}",
        headers=admin_headers,
    )
    assert first.status_code == 200, first.text
    assert first.json() == {"created": 2}

    second = client.post(
        f"/api/v1/structure/ndt-status-records/backfill?project_id={project['id']}",
        headers=admin_headers,
    )
    assert second.status_code == 200, second.text
    assert second.json() == {"created": 0}

    records = db_session.query(StructureNDTStatusRecord).filter_by(project_id=project["id"]).all()
    assert len(records) == 3
    assert {r.joint_no for r in records} == {"J-BACKFILL-1", "J-BACKFILL-2", "J-BACKFILL-3"}


def test_ndt_requirement_delete_round_trip(client, admin_headers, make_project):
    project = _project(make_project)
    created = client.post(
        "/api/v1/structure/ndt-requirements",
        headers=admin_headers,
        json={"project_id": project["id"], "method": "RT", "required": True},
    )
    assert created.status_code == 200, created.text
    req_id = created.json()["id"]

    listed = client.get(
        f"/api/v1/structure/ndt-requirements?project_id={project['id']}", headers=admin_headers
    )
    assert listed.status_code == 200, listed.text
    assert any(item["id"] == req_id for item in listed.json())

    wrong_project = client.delete(
        f"/api/v1/structure/ndt-requirements/{req_id}?project_id={project['id'] + 999}",
        headers=admin_headers,
    )
    assert wrong_project.status_code == 404

    deleted = client.delete(
        f"/api/v1/structure/ndt-requirements/{req_id}?project_id={project['id']}",
        headers=admin_headers,
    )
    assert deleted.status_code == 200, deleted.text

    again = client.delete(
        f"/api/v1/structure/ndt-requirements/{req_id}?project_id={project['id']}",
        headers=admin_headers,
    )
    assert again.status_code == 404


def test_material_lookup_by_piece_mark(client, admin_headers, make_project):
    project = _project(make_project)
    created = client.post(
        "/api/v1/structure/material-register",
        headers=admin_headers,
        json={"project_id": project["id"], "piece_mark_no": f"PM-{uuid.uuid4().hex[:6]}", "grade": "S355"},
    )
    assert created.status_code == 200, created.text
    piece = created.json()["piece_mark_no"]

    found = client.get(
        f"/api/v1/structure/material-register/{piece}/lookup?project_id={project['id']}",
        headers=admin_headers,
    )
    assert found.status_code == 200, found.text
    assert found.json()["id"] == created.json()["id"]

    missing = client.get(
        f"/api/v1/structure/material-register/NOPE-404/lookup?project_id={project['id']}",
        headers=admin_headers,
    )
    assert missing.status_code == 404


def test_material_lookup_enforces_project_access(client, make_user, make_project):
    _user, headers = make_user("inspector")
    project = _project(make_project)
    response = client.get(
        f"/api/v1/structure/material-register/ANY/lookup?project_id={project['id']}",
        headers=headers,
    )
    assert response.status_code == 403


def test_ndt_sync_sync_all_is_not_shadowed_by_project_route(client, admin_headers):
    """POST /ndt-sync/sync/all must reach the admin route, not /sync/{project_id}."""
    response = client.post("/api/v1/ndt-sync/sync/all", headers=admin_headers)
    assert response.status_code != 422, response.text
    assert response.status_code == 200, response.text


def test_ndt_sync_sync_all_is_admin_only(client, make_user):
    _user, headers = make_user("inspector")
    response = client.post("/api/v1/ndt-sync/sync/all", headers=headers)
    assert response.status_code == 403
