"""UX-002 optimistic concurrency: stale updated_at returns 409 + current record."""
from app.models import StructureMaterialRegister, StructureMasterJointList


def _create_master_joint(client, admin_headers, project_id, joint_no="J-OL-1"):
    payload = {
        "project_id": project_id,
        "draw_no": "DWG-OL", "structure_category": "COL", "page_no": "1",
        "drawing_rev": "A", "joint_no": joint_no,
    }
    response = client.post("/api/v1/structure/master-joint-list", headers=admin_headers, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def _create_material(client, admin_headers, project_id, piece="PM-OL-1"):
    payload = {
        "project_id": project_id, "piece_mark_no": piece,
        "material_type": "Plate", "grade": "A36",
    }
    response = client.post("/api/v1/structure/material-register", headers=admin_headers, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def test_master_joint_version_conflict_returns_current_record(
    client, admin_headers, make_project, db_session
):
    project = make_project()
    record = _create_master_joint(client, admin_headers, project["id"])
    first = client.put(
        f"/api/v1/structure/master-joint-list/{record['id']}",
        headers=admin_headers,
        json={"draw_no": "DWG-OL-2", "updated_at": record["updated_at"]},
    )
    assert first.status_code == 200, first.text
    updated = first.json()
    assert updated["draw_no"] == "DWG-OL-2"
    assert updated["updated_at"] != record["updated_at"]

    stale = client.put(
        f"/api/v1/structure/master-joint-list/{record['id']}",
        headers=admin_headers,
        json={"draw_no": "DWG-STALE", "updated_at": record["updated_at"]},
    )
    assert stale.status_code == 409, stale.text
    detail = stale.json()["detail"]
    assert detail["code"] == "version_conflict"
    assert detail["current_record"]["id"] == record["id"]
    assert detail["current_record"]["draw_no"] == "DWG-OL-2"
    assert "modified by someone else" in detail["message"]

    db_session.expire_all()
    stored = db_session.query(StructureMasterJointList).filter_by(id=record["id"]).one()
    assert stored.draw_no == "DWG-OL-2"


def test_material_version_conflict_and_legacy_update(
    client, admin_headers, make_project, db_session
):
    project = make_project()
    record = _create_material(client, admin_headers, project["id"])
    stale = client.put(
        f"/api/v1/structure/material-register/{record['id']}",
        headers=admin_headers,
        json={"grade": "STALE-GRADE", "expected_updated_at": "2000-01-01T00:00:00Z"},
    )
    assert stale.status_code == 409, stale.text
    detail = stale.json()["detail"]
    assert detail["current_record"]["grade"] == "A36"
    db_session.expire_all()
    assert db_session.query(StructureMaterialRegister).filter_by(
        id=record["id"]
    ).one().grade == "A36"

    matching = client.put(
        f"/api/v1/structure/material-register/{record['id']}",
        headers=admin_headers,
        json={"grade": "A572", "expected_updated_at": record["updated_at"]},
    )
    assert matching.status_code == 200, matching.text
    assert matching.json()["grade"] == "A572"

    # Requests without a version keep the pre-UX-002 contract.
    legacy = client.put(
        f"/api/v1/structure/material-register/{record['id']}",
        headers=admin_headers,
        json={"grade": "A992"},
    )
    assert legacy.status_code == 200, legacy.text
    assert legacy.json()["grade"] == "A992"
