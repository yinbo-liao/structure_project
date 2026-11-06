"""Access-token revocation: logout, password change/reset, and refresh."""


def _auth(token):
    return {"Authorization": f"Bearer {token}"}


def _login(client, email, password):
    return client.post(
        "/api/v1/login", json={"username": email, "password": password}
    )


def test_logout_revokes_the_access_token(client, make_user):
    _, headers = make_user(role="inspector")
    assert client.get("/api/v1/verify-token", headers=headers).status_code == 200

    assert client.post("/api/v1/logout", headers=headers).status_code == 200

    revoked = client.get("/api/v1/verify-token", headers=headers)
    assert revoked.status_code == 401
    assert "revoked" in revoked.json()["detail"].lower()


def test_refresh_returns_a_working_token(client, make_user):
    _, headers = make_user(role="inspector")

    response = client.post("/api/v1/refresh", headers=headers)
    assert response.status_code == 200, response.text
    refreshed = _auth(response.json()["access_token"])

    assert client.get("/api/v1/verify-token", headers=refreshed).status_code == 200


def test_a_revoked_token_cannot_be_refreshed(client, make_user):
    _, headers = make_user(role="inspector")
    client.post("/api/v1/logout", headers=headers)

    assert client.post("/api/v1/refresh", headers=headers).status_code == 401


def test_refresh_requires_a_token(client):
    assert client.post("/api/v1/refresh").status_code == 401


def test_logout_requires_a_token(client):
    assert client.post("/api/v1/logout").status_code == 401


def test_password_change_revokes_existing_tokens(client, make_user):
    user, headers = make_user(role="inspector")

    response = client.post(
        f"/api/v1/users/{user['id']}/change-password",
        headers=headers,
        json={"current_password": "Passw0rd!", "new_password": "NewPassw0rd!"},
    )
    assert response.status_code == 200, response.text

    assert client.get("/api/v1/verify-token", headers=headers).status_code == 401
    assert _login(client, user["email"], "NewPassw0rd!").status_code == 200


def test_admin_password_reset_revokes_tokens(client, make_user, admin_headers):
    target, target_headers = make_user(role="inspector")

    response = client.post(
        f"/api/v1/users/{target['id']}/reset-password",
        headers=admin_headers,
        json={"new_password": "ResetPassw0rd!"},
    )
    assert response.status_code == 200, response.text

    assert client.get("/api/v1/verify-token", headers=target_headers).status_code == 401
    assert _login(client, target["email"], "ResetPassw0rd!").status_code == 200
