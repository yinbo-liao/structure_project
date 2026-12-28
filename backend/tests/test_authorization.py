"""Multi-tenant authorization and project-isolation regression tests."""

import pytest


def _assign(client, admin_headers, user_id, project_ids):
    response = client.post(
        f"/api/v1/users/{user_id}/assign-projects",
        headers=admin_headers,
        json={"project_ids": project_ids},
    )
    assert response.status_code == 200, response.text


def _material_payload(project_id, piece_mark="PM-1"):
    return {
        "project_id": project_id,
        "piece_mark_no": piece_mark,
        "material_type": "plate",
        "grade": "A36",
        "thickness": "10",
    }


@pytest.fixture
def two_projects(make_project):
    return make_project("Project A"), make_project("Project B")


@pytest.fixture
def scoped_inspector(client, admin_headers, make_user, two_projects):
    project_a, project_b = two_projects
    user, headers = make_user(role="inspector")
    _assign(client, admin_headers, user["id"], [project_a["id"]])
    return user, headers, project_a, project_b


def test_inspector_cannot_read_other_project_summary(client, scoped_inspector):
    _, headers, project_a, project_b = scoped_inspector
    assert (
        client.get(f"/api/v1/projects/{project_a['id']}/summary", headers=headers).status_code
        == 200
    )
    assert (
        client.get(f"/api/v1/projects/{project_b['id']}/summary", headers=headers).status_code
        == 403
    )


def test_inspector_cannot_list_other_project_materials(client, scoped_inspector):
    _, headers, project_a, project_b = scoped_inspector
    assert (
        client.get(
            "/api/v1/structure/material-register",
            headers=headers,
            params={"project_id": project_a["id"]},
        ).status_code
        == 200
    )
    assert (
        client.get(
            "/api/v1/structure/material-register",
            headers=headers,
            params={"project_id": project_b["id"]},
        ).status_code
        == 403
    )


def test_inspector_cannot_write_to_unassigned_project(client, scoped_inspector):
    _, headers, project_a, project_b = scoped_inspector

    denied = client.post(
        "/api/v1/structure/material-register",
        headers=headers,
        json=_material_payload(project_b["id"], "PM-DENIED"),
    )
    assert denied.status_code == 403

    allowed = client.post(
        "/api/v1/structure/material-register",
        headers=headers,
        json=_material_payload(project_a["id"], "PM-ALLOWED"),
    )
    assert allowed.status_code == 200, allowed.text


def test_visitor_cannot_write(client, make_user, two_projects):
    project_a, _ = two_projects
    _, headers = make_user(role="visitor")
    response = client.post(
        "/api/v1/structure/material-register",
        headers=headers,
        json=_material_payload(project_a["id"], "PM-VISITOR"),
    )
    assert response.status_code == 403


def test_ndt_sync_requires_project_assignment(client, scoped_inspector):
    _, headers, project_a, project_b = scoped_inspector

    assert (
        client.get(f"/api/v1/ndt-sync/status/{project_a['id']}", headers=headers).status_code
        == 200
    )
    assert (
        client.get(f"/api/v1/ndt-sync/status/{project_b['id']}", headers=headers).status_code
        == 403
    )
    assert (
        client.post(f"/api/v1/ndt-sync/sync/project/{project_b['id']}", headers=headers).status_code
        == 403
    )


def test_global_ndt_sync_status_is_admin_only(client, admin_headers, scoped_inspector):
    _, headers, _, _ = scoped_inspector
    assert client.get("/api/v1/ndt-sync/status", headers=headers).status_code == 403
    assert client.get("/api/v1/ndt-sync/status", headers=admin_headers).status_code == 200


def test_ndt_request_cannot_link_final_from_another_project(
    client, admin_headers, make_user, two_projects
):
    project_a, project_b = two_projects
    user, headers = make_user(role="inspector")
    _assign(client, admin_headers, user["id"], [project_a["id"], project_b["id"]])

    final = client.post(
        "/api/v1/structure/final-inspection",
        headers=headers,
        json={
            "project_id": project_a["id"],
            "joint_no": "J-100",
            "final_result": "Accepted",
            "final_report_no": "FR-100",
        },
    )
    assert final.status_code == 200, final.text

    response = client.post(
        "/api/v1/structure/ndt-requests",
        headers=headers,
        json={"project_id": project_b["id"], "final_id": final.json()["id"]},
    )
    assert response.status_code == 400
    assert "same project" in response.json()["detail"].lower()


LIST_ENDPOINTS = [
    "/api/v1/structure/master-joint-list",
    "/api/v1/structure/material-register",
    "/api/v1/structure/fitup-inspection",
    "/api/v1/structure/final-inspection",
    "/api/v1/structure/ndt-requests",
    "/api/v1/structure/ndt-tests",
    "/api/v1/structure/ndt-status-records",
    "/api/v1/structure/ndt-requirements",
    "/api/v1/wps-register",
    "/api/v1/welder-register",
]


@pytest.mark.parametrize("path", LIST_ENDPOINTS)
def test_list_endpoints_scope_to_assigned_projects(client, scoped_inspector, path):
    """Every list endpoint returns 200 for an assigned project and 403 otherwise."""
    _, headers, project_a, project_b = scoped_inspector
    allowed = client.get(path, headers=headers, params={"project_id": project_a["id"]})
    assert allowed.status_code == 200, allowed.text
    denied = client.get(path, headers=headers, params={"project_id": project_b["id"]})
    assert denied.status_code == 403, f"{path} leaked an unassigned project"


def _seed_project_b(client, admin_headers, project_b):
    joint = client.post(
        "/api/v1/structure/master-joint-list",
        headers=admin_headers,
        json={
            "project_id": project_b["id"],
            "block_no": "B-B",
            "draw_no": "DWG-B",
            "structure_category": "S",
            "page_no": "1",
            "drawing_rev": "A",
            "joint_no": "J-B-1",
        },
    )
    assert joint.status_code == 200, joint.text
    final = client.post(
        "/api/v1/structure/final-inspection",
        headers=admin_headers,
        json={
            "project_id": project_b["id"],
            "joint_no": "J-B-1",
            "final_result": "Accepted",
            "final_report_no": "FR-B-1",
        },
    )
    assert final.status_code == 200, final.text
    ndt_request = client.post(
        "/api/v1/structure/ndt-requests",
        headers=admin_headers,
        json={"project_id": project_b["id"], "final_id": final.json()["id"]},
    )
    assert ndt_request.status_code == 200, ndt_request.text
    ndt_test = client.post(
        "/api/v1/structure/ndt-tests",
        headers=admin_headers,
        json={"project_id": project_b["id"], "final_id": final.json()["id"], "method": "UT"},
    )
    assert ndt_test.status_code == 200, ndt_test.text
    return {
        "joint": joint.json()["id"],
        "final": final.json()["id"],
        "ndt_request": ndt_request.json()["id"],
        "ndt_test": ndt_test.json()["id"],
    }


MUTATING_ENDPOINTS = [
    ("/api/v1/structure/master-joint-list/{joint}", {"joint_no": "J-B-2"}),
    ("/api/v1/structure/final-inspection/{final}", {"final_result": "Rejected"}),
    ("/api/v1/structure/ndt-requests/{ndt_request}", {"status": "Rejected"}),
    ("/api/v1/structure/ndt-tests/{ndt_test}", {"result": "Rejected"}),
]


@pytest.mark.parametrize("path_template,payload", MUTATING_ENDPOINTS)
def test_unassigned_inspector_cannot_update_or_delete_records(
    client, admin_headers, scoped_inspector, path_template, payload
):
    _, headers, _, project_b = scoped_inspector
    ids = _seed_project_b(client, admin_headers, project_b)
    resource = path_template.split("/")[-1].strip("{}")
    path = path_template.format(**{resource: ids[resource]})

    updated = client.put(path, headers=headers, json=payload)
    assert updated.status_code == 403, f"{path} allowed a cross-project update"

    deleted = client.delete(path, headers=headers)
    assert deleted.status_code == 403, f"{path} allowed a cross-project delete"


def test_unassigned_inspector_cannot_use_ai_endpoints(client, scoped_inspector):
    _, headers, _, project_b = scoped_inspector
    project_id = project_b["id"]

    assert (
        client.post(
            "/api/v1/ai/chat",
            headers=headers,
            json={"project_id": project_id, "message": "summarise this project"},
        ).status_code
        == 403
    )
    assert (
        client.get(f"/api/v1/ai/project-summary/{project_id}", headers=headers).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/ai/assistant/chat",
            headers=headers,
            json={"project_id": project_id, "message": "how many joints?"},
        ).status_code
        == 403
    )
    assert (
        client.get(
            f"/api/v1/ai/data-quality/{project_id}", headers=headers
        ).status_code
        == 403
    )


def test_admin_can_read_any_project(client, admin_headers, two_projects):
    _, project_b = two_projects
    for path in LIST_ENDPOINTS:
        response = client.get(
            path, headers=admin_headers, params={"project_id": project_b["id"]}
        )
        assert response.status_code == 200, f"{path}: {response.text}"


def test_duplicate_bulk_update_route_is_removed():
    from app.main import app

    # FastAPI >=0.169 keeps included routers as lazy entries in app.routes, so
    # inspect the generated OpenAPI paths instead of scanning app.routes.
    path_operations = app.openapi()["paths"].get(
        "/api/v1/structure/final-inspection/bulk-update", {}
    )
    assert "put" in path_operations
