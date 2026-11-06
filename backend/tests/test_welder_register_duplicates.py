"""Welder register duplicate rules: welder no + process + position is the unique key."""
from app.models import WelderRegister

WELDER_URL = "/api/v1/welder-register"

BASE = {
    "welder_no": "W-100",
    "welder_name": "Test Welder",
    "qualification": "Structure",
    "qualified_material": "CS",
    "thickness_range": "3-25mm",
    "weld_process": "SMAW",
    "qualified_position": "3G",
    "status": "active",
}


def _create(client, headers, project, **overrides):
    payload = {**BASE, "project_id": project["id"], **overrides}
    return client.post(WELDER_URL, headers=headers, json=payload)


def _list(client, headers, project):
    response = client.get(WELDER_URL, headers=headers, params={"project_id": project["id"], "limit": 100})
    assert response.status_code == 200, response.text
    return response.json()


def test_duplicate_composite_key_is_rejected(client, admin_headers, make_project):
    project = make_project()
    assert _create(client, admin_headers, project).status_code == 200

    response = _create(client, admin_headers, project)

    assert response.status_code == 409, response.text
    assert "Duplicate welder record" in response.json()["detail"]
    assert len(_list(client, admin_headers, project)) == 1


def test_duplicate_check_ignores_case_and_spacing(client, admin_headers, make_project):
    project = make_project()
    assert _create(client, admin_headers, project).status_code == 200

    response = _create(
        client, admin_headers, project,
        welder_no=" w-100 ", weld_process=" smaw ", qualified_position="3g",
    )

    assert response.status_code == 409, response.text
    assert len(_list(client, admin_headers, project)) == 1


def test_same_welder_with_different_process_is_allowed(client, admin_headers, make_project):
    project = make_project()
    assert _create(client, admin_headers, project).status_code == 200

    response = _create(client, admin_headers, project, weld_process="FCAW")

    assert response.status_code == 200, response.text
    assert len(_list(client, admin_headers, project)) == 2


def test_same_welder_with_different_position_is_allowed(client, admin_headers, make_project):
    project = make_project()
    assert _create(client, admin_headers, project).status_code == 200

    response = _create(client, admin_headers, project, qualified_position="4G")

    assert response.status_code == 200, response.text
    assert len(_list(client, admin_headers, project)) == 2


def test_update_to_duplicate_composite_key_is_rejected(client, admin_headers, make_project, db_session):
    project = make_project()
    first = _create(client, admin_headers, project).json()
    second = _create(client, admin_headers, project, weld_process="FCAW").json()

    response = client.put(
        f"{WELDER_URL}/{second['id']}",
        headers=admin_headers,
        json={"weld_process": "SMAW", "qualified_position": "3G"},
    )

    assert response.status_code == 409, response.text
    db_session.expire_all()
    stored = db_session.query(WelderRegister).filter(WelderRegister.id == second["id"]).one()
    assert stored.weld_process == "FCAW"
    assert stored.qualified_position == "3G"
    assert stored.welder_no == first["welder_no"]
