"""Builder / client / class profile fields on projects."""
import uuid

PNG_DATA_URL = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="


def _create_project(client, headers, **extra):
    suffix = uuid.uuid4().hex[:8]
    payload = {"name": f"Profile {suffix}", "code": f"PROF-{suffix}"}
    payload.update(extra)
    response = client.post("/api/v1/projects", headers=headers, json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def test_create_project_with_builder_client_and_class(client, admin_headers):
    project = _create_project(
        client,
        admin_headers,
        builder_name="Apex Builders",
        builder_logo=PNG_DATA_URL,
        client_name="Northwind Energy",
        client_logo=PNG_DATA_URL,
        project_class="Class 1",
    )

    assert project["builder_name"] == "Apex Builders"
    assert project["builder_logo"] == PNG_DATA_URL
    assert project["client_name"] == "Northwind Energy"
    assert project["client_logo"] == PNG_DATA_URL
    assert project["project_class"] == "Class 1"


def test_update_project_profile_fields_and_read_back(client, admin_headers):
    project = _create_project(client, admin_headers)

    response = client.put(
        f"/api/v1/projects/{project['id']}",
        headers=admin_headers,
        json={
            "builder_name": "Apex Builders",
            "builder_logo": PNG_DATA_URL,
            "client_name": "Northwind Energy",
            "client_logo": PNG_DATA_URL,
            "project_class": "Class 2",
        },
    )
    assert response.status_code == 200, response.text

    fetched = client.get(f"/api/v1/projects/{project['id']}", headers=admin_headers)
    assert fetched.status_code == 200, fetched.text
    body = fetched.json()
    assert body["builder_name"] == "Apex Builders"
    assert body["builder_logo"] == PNG_DATA_URL
    assert body["client_name"] == "Northwind Energy"
    assert body["client_logo"] == PNG_DATA_URL
    assert body["project_class"] == "Class 2"


def test_logo_must_be_an_image_data_url(client, admin_headers):
    suffix = uuid.uuid4().hex[:8]
    response = client.post(
        "/api/v1/projects",
        headers=admin_headers,
        json={
            "name": f"Bad logo {suffix}",
            "code": f"BAD-{suffix}",
            "builder_logo": "https://example.com/logo.png",
        },
    )
    assert response.status_code == 422
    assert "image data URL" in response.text


def test_non_admin_cannot_change_project_profile(client, make_project, make_user):
    project = make_project()
    _, inspector_headers = make_user("inspector")

    response = client.put(
        f"/api/v1/projects/{project['id']}",
        headers=inspector_headers,
        json={"builder_name": "Should Not Apply"},
    )
    assert response.status_code == 403
