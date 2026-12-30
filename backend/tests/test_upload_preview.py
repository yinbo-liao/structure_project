"""UX-004 upload preview dry-run and commit flow."""
from app.models import StructureMaterialRegister, StructureMasterJointList


def _csv(text: str) -> bytes:
    return text.encode("utf-8")


def test_material_upload_preview_is_read_only_and_downloads_errors(
    client, admin_headers, make_project, db_session
):
    project = make_project()
    # Existing record: row 2 should be an update, row 3 an error (category), row 4 create.
    existing = client.post(
        "/api/v1/structure/material-register",
        headers=admin_headers,
        json={"project_id": project["id"], "piece_mark_no": "PM-EXIST", "grade": "A36"},
    )
    assert existing.status_code == 200, existing.text
    csv_text = (
        "piece_mark_no,material_type,grade,structure_category,inspection_status\n"
        "PM-EXIST,Plate,A572,Type-I,inspected\n"
        "PM-BAD,Plate,A36,Not-A-Category,pending\n"
        "PM-NEW,Bar,A615,,pending\n"
    )
    preview = client.post(
        "/api/v1/structure/material-register/upload/preview",
        headers=admin_headers,
        params={"project_id": project["id"]},
        files={"file": ("materials.csv", _csv(csv_text), "text/csv")},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["dry_run"] is True
    assert body["total_rows"] == 3
    assert body["valid_rows"] == 2
    assert body["invalid_rows"] == 1
    assert body["summary"] == {"create": 1, "update": 1, "invalid": 1}
    assert body["errors"][0]["row"] == 3
    assert body["errors"][0]["field"] == "structure_category"
    assert "row,field,message" in body["error_csv"]
    assert "Not-A-Category" not in body["error_csv"]
    assert "structure_category must be one of" in body["error_csv"]
    assert body["rows_preview"][0]["action"] == "update"
    assert body["rows_preview"][1]["action"] == "invalid"

    # Preview must not write anything, including valid-looking rows.
    db_session.expire_all()
    rows = db_session.query(StructureMaterialRegister).filter_by(
        project_id=project["id"]
    ).all()
    assert {row.piece_mark_no for row in rows} == {"PM-EXIST"}

    # Commit the file: valid rows are applied and the invalid row is reported.
    commit = client.post(
        "/api/v1/structure/material-register/upload",
        headers=admin_headers,
        params={"project_id": project["id"]},
        files={"file": ("materials.csv", _csv(csv_text), "text/csv")},
    )
    assert commit.status_code == 200, commit.text
    result = commit.json()
    assert result["created"] == 1
    assert result["updated"] == 1
    assert result["errors"] and "Row 3" in result["errors"][0]
    db_session.expire_all()
    rows = db_session.query(StructureMaterialRegister).filter_by(
        project_id=project["id"]
    ).all()
    assert {row.piece_mark_no for row in rows} == {"PM-EXIST", "PM-NEW"}


def test_master_joint_preview_reports_missing_fields_without_writes(
    client, admin_headers, make_project, db_session
):
    project = make_project()
    csv_text = (
        "draw_no,structure_category,page_no,drawing_rev,joint_no,block_no\n"
        "DWG-1,COL,1,A,J-100,B1\n"
        "DWG-1,COL,1,A,,B2\n"
    )
    preview = client.post(
        "/api/v1/structure/master-joint-list/upload/preview",
        headers=admin_headers,
        params={"project_id": project["id"]},
        files={"file": ("joints.csv", _csv(csv_text), "text/csv")},
    )
    assert preview.status_code == 200, preview.text
    body = preview.json()
    assert body["upload_type"] == "master_joint_list"
    assert body["total_rows"] == 2
    assert body["valid_rows"] == 1
    assert body["invalid_rows"] == 1
    assert body["errors"][0]["row"] == 3
    assert body["errors"][0]["field"] == "joint_no"
    assert "joint_no" in body["error_csv"]
    db_session.expire_all()
    assert db_session.query(StructureMasterJointList).filter_by(
        project_id=project["id"]
    ).count() == 0


def test_preview_requires_project_access_and_valid_file(
    client, admin_headers, make_project
):
    project = make_project()
    missing = client.post(
        "/api/v1/structure/material-register/upload/preview",
        headers=admin_headers,
        params={"project_id": project["id"]},
        files={"file": ("bad.txt", b"hello", "text/plain")},
    )
    assert missing.status_code == 400
    missing_project = client.post(
        "/api/v1/structure/material-register/upload/preview",
        headers=admin_headers,
        params={"project_id": 999999},
        files={"file": ("materials.csv", _csv("piece_mark_no\nPM-1\n"), "text/csv")},
    )
    assert missing_project.status_code == 404
