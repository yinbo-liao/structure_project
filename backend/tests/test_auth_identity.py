"""Login/verify-token user payloads must include project membership for hydration."""
from app.models import user_projects


def test_login_and_verify_token_include_assigned_projects(
    client, make_user, make_project, db_session
):
    user, headers = make_user()
    project = make_project()
    db_session.execute(
        user_projects.insert().values(user_id=user["id"], project_id=project["id"])
    )
    db_session.commit()

    verified = client.get("/api/v1/verify-token", headers=headers)
    assert verified.status_code == 200, verified.text
    assigned = verified.json()["user"]["assigned_projects"]
    assert any(item["id"] == project["id"] for item in assigned)

    login = client.post(
        "/api/v1/login",
        json={"username": user["email"], "password": "Passw0rd!"},
    )
    assert login.status_code == 200, login.text
    assigned = login.json()["user"]["assigned_projects"]
    assert any(item["id"] == project["id"] for item in assigned)
