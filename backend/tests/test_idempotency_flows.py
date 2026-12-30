"""Durable Idempotency-Key coverage for upload and NDT-sync write flows."""
import io
import uuid

import pytest

from app.models import IdempotencyRecord, StructureMasterJointList, user_projects
from app.routes import ndt_sync as ndt_sync_routes

MASTER_UPLOAD = "/api/v1/structure/master-joint-list/upload"
MASTER_LIST = "/api/v1/structure/master-joint-list"
MATERIAL_UPLOAD = "/api/v1/structure/material-register/upload"
MATERIAL_LIST = "/api/v1/structure/material-register"

MASTER_HEADERS = [
    "Block no", "Drawing No", "Drawing Rev", "Page No", "Joint No", "Weld Type",
    "Thickness", "Structure Category", "Part 1 Piece Mark", "Part 2 Piece Mark",
    "Inspection Category", "Weld Length", "Fit Up Report No", "Final Report No",
]
MASTER_ROW = [
    "B1", "DWG-100", "A", "1", "J-001", "BW", "12", "Structure", "P-1", "P-2",
    "type-I", "120.5", "", "",
]
MATERIAL_HEADERS = [
    "Piece Mark No", "Material Type", "Grade", "Thickness", "Heat No",
    "Structure Category", "Structure Spec", "Drawing No", "Drawing Rev",
    "Block No", "Material Report No", "Inspection Status",
]


def _key(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _csv_bytes(headers, row) -> bytes:
    lines = [",".join(f'"{h}"' for h in headers)]
    lines += [",".join(f'"{str(v).replace(chr(34), chr(34) * 2)}"' for v in row)]
    return ("\r\n".join(lines) + "\r\n").encode("utf-8")


def _master_csv(joint_no="J-001") -> bytes:
    row = list(MASTER_ROW)
    row[4] = joint_no
    return _csv_bytes(MASTER_HEADERS, row)


def _material_csv(piece_mark="PM-1") -> bytes:
    row = [
        piece_mark, "Plate", "S355", "12", "H-1", "Type-I", "Beam",
        "DWG-1", "A", "B1", "MR-1", "pending",
    ]
    return _csv_bytes(MATERIAL_HEADERS, row)


def _upload(client, path, headers, project_id, content, *, key=None, filename="upload.csv"):
    request_headers = dict(headers)
    if key is not None:
        request_headers["Idempotency-Key"] = key
    return client.post(
        path,
        headers=request_headers,
        params={"project_id": project_id},
        files={"file": (filename, io.BytesIO(content), "text/csv")},
    )


def _count(client, list_url, headers, project_id):
    response = client.get(list_url, headers=headers, params={"project_id": project_id, "limit": 100})
    assert response.status_code == 200, response.text
    return len(response.json())


def test_master_joint_upload_replays_without_duplicate_rows(client, admin_headers, make_project, db_session):
    project = make_project()
    key = _key("master-upload")
    content = _master_csv()

    first = _upload(client, MASTER_UPLOAD, admin_headers, project["id"], content, key=key)
    assert first.status_code == 200, first.text
    assert first.json()["created_count"] == 1
    assert "Idempotent-Replayed" not in first.headers

    second = _upload(client, MASTER_UPLOAD, admin_headers, project["id"], content, key=key)
    assert second.status_code == 200, second.text
    assert second.headers.get("Idempotent-Replayed") == "true"
    assert second.json() == first.json()
    assert _count(client, MASTER_LIST, admin_headers, project["id"]) == 1

    db_session.expire_all()
    assert db_session.query(IdempotencyRecord).filter_by(
        idempotency_key=key, path=MASTER_UPLOAD
    ).count() == 1


def test_master_joint_upload_rejects_same_key_different_file(
    client, admin_headers, make_project
):
    project = make_project()
    key = _key("master-upload")
    first = _upload(client, MASTER_UPLOAD, admin_headers, project["id"], _master_csv("J-001"), key=key)
    assert first.status_code == 200, first.text

    conflict = _upload(client, MASTER_UPLOAD, admin_headers, project["id"], _master_csv("J-002"), key=key)
    assert conflict.status_code == 409
    assert "different request payload" in conflict.json()["detail"]
    assert _count(client, MASTER_LIST, admin_headers, project["id"]) == 1


def test_material_upload_replays_and_validates_key(client, admin_headers, make_project):
    project = make_project()
    content = _material_csv()
    key = _key("material-upload")

    invalid_key = _upload(client, MATERIAL_UPLOAD, admin_headers, project["id"], content, key="short")
    assert invalid_key.status_code == 422
    assert "Idempotency-Key" in invalid_key.json()["detail"]

    first = _upload(client, MATERIAL_UPLOAD, admin_headers, project["id"], content, key=key)
    assert first.status_code == 200, first.text
    assert first.json()["created"] == 1

    second = _upload(client, MATERIAL_UPLOAD, admin_headers, project["id"], content, key=key)
    assert second.status_code == 200, second.text
    assert second.headers.get("Idempotent-Replayed") == "true"
    assert second.json() == first.json()
    assert _count(client, MATERIAL_LIST, admin_headers, project["id"]) == 1


def test_failed_upload_releases_reservation_for_same_key(client, admin_headers, make_project):
    project = make_project()
    key = _key("upload-retry")

    bad = _upload(
        client, MASTER_UPLOAD, admin_headers, project["id"],
        b'"Block no"\r\n"B1"\r\n', key=key,
    )
    assert bad.status_code == 400

    good = _upload(
        client, MASTER_UPLOAD, admin_headers, project["id"], _master_csv(), key=key
    )
    assert good.status_code == 200, good.text
    assert "Idempotent-Replayed" not in good.headers
    assert _count(client, MASTER_LIST, admin_headers, project["id"]) == 1


def test_ndt_sync_project_replays_and_scopes_by_payload(
    client, admin_headers, make_project, monkeypatch
):
    project_a = make_project()
    project_b = make_project()
    calls = {"count": 0}

    def fake_sync(self, project_id):
        calls["count"] += 1
        return {"success": True, "project_id": project_id, "synced_joints": 0}

    monkeypatch.setattr(ndt_sync_routes.NDTSyncService, "sync_project_ndt_data", fake_sync)
    key = _key("ndt-project")

    first = client.post(
        f"/api/v1/ndt-sync/sync/project/{project_a['id']}",
        headers={**admin_headers, "Idempotency-Key": key},
    )
    assert first.status_code == 200, first.text
    assert first.json()["project_id"] == project_a["id"]

    second = client.post(
        f"/api/v1/ndt-sync/sync/project/{project_a['id']}",
        headers={**admin_headers, "Idempotency-Key": key},
    )
    assert second.status_code == 200, second.text
    assert second.headers.get("Idempotent-Replayed") == "true"
    assert second.json() == first.json()
    assert calls["count"] == 1

    conflict = client.post(
        f"/api/v1/ndt-sync/sync/project/{project_b['id']}",
        headers={**admin_headers, "Idempotency-Key": key},
    )
    assert conflict.status_code == 409
    assert calls["count"] == 1

    other_key = client.post(
        f"/api/v1/ndt-sync/sync/project/{project_a['id']}",
        headers={**admin_headers, "Idempotency-Key": _key("ndt-project")},
    )
    assert other_key.status_code == 200
    assert calls["count"] == 2


def test_ndt_sync_joint_replay_and_permission_order(
    client, admin_headers, make_user, make_project, db_session, monkeypatch
):
    project = make_project()
    joint = StructureMasterJointList(
        project_id=project["id"],
        joint_no="J-SYNC",
        draw_no="D-1",
        structure_category="COL",
        page_no="1",
        drawing_rev="A",
        block_no="B-1",
    )
    db_session.add(joint)
    visitor, visitor_headers = make_user(role="visitor")
    db_session.execute(
        user_projects.insert().values(user_id=visitor["id"], project_id=project["id"])
    )
    db_session.commit()
    db_session.refresh(joint)

    calls = {"count": 0}

    def fake_joint_sync(self, joint_id):
        calls["count"] += 1
        return {"success": True, "joint_id": joint_id, "updates_made": False}

    monkeypatch.setattr(ndt_sync_routes.NDTSyncService, "sync_joint_ndt_data", fake_joint_sync)
    url = f"/api/v1/ndt-sync/sync/joint/{joint.id}"
    key = _key("ndt-joint")

    forbidden = client.post(url, headers={**visitor_headers, "Idempotency-Key": key})
    assert forbidden.status_code == 403

    first = client.post(url, headers={**admin_headers, "Idempotency-Key": key})
    assert first.status_code == 200, first.text
    replay = client.post(url, headers={**admin_headers, "Idempotency-Key": key})
    assert replay.status_code == 200
    assert replay.headers.get("Idempotent-Replayed") == "true"
    assert calls["count"] == 1


def test_ndt_sync_all_replays(client, admin_headers, monkeypatch):
    calls = {"count": 0}

    def fake_all(self):
        calls["count"] += 1
        return {"total_projects": 0, "synced_projects": 0}

    monkeypatch.setattr(ndt_sync_routes.NDTSyncService, "sync_all_projects", fake_all)
    key = _key("ndt-all")
    headers = {**admin_headers, "Idempotency-Key": key}
    first = client.post("/api/v1/ndt-sync/sync/all", headers=headers)
    assert first.status_code == 200, first.text
    replay = client.post("/api/v1/ndt-sync/sync/all", headers=headers)
    assert replay.status_code == 200
    assert replay.headers.get("Idempotent-Replayed") == "true"
    assert calls["count"] == 1
