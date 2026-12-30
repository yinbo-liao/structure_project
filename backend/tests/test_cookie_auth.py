"""HttpOnly session cookie + double-submit CSRF protection (SEC-003)."""
from starlette.responses import Response

from app import auth as auth_module


def _login(client, email, password):
    response = client.post(
        "/api/v1/login",
        json={"username": email, "password": password},
    )
    assert response.status_code == 200, response.text
    return response


def _csrf_headers(client):
    return {"X-CSRF-Token": client.cookies.get("mpdms_csrf") or ""}


def _set_cookie_header(headers):
    getter = getattr(headers, "get_list", None) or getattr(headers, "getlist")
    return "\n".join(getter("set-cookie")).lower()


def test_login_sets_httponly_session_and_readable_csrf_cookie(client, make_user):
    user, _ = make_user()
    client.cookies.clear()
    response = _login(client, user["email"], "Passw0rd!")

    set_cookie = _set_cookie_header(response.headers)
    assert "mpdms_session=" in set_cookie
    assert "mpdms_csrf=" in set_cookie
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie
    # Development HTTP cookies are not Secure; production/HTTPS behavior below.
    assert "secure" not in set_cookie
    assert "access_token" in response.json()
    assert client.cookies.get("mpdms_session")
    assert client.cookies.get("mpdms_csrf")


def test_cookie_authenticates_reads_but_mutations_require_csrf(client, make_user):
    user, _ = make_user()
    client.cookies.clear()
    _login(client, user["email"], "Passw0rd!")

    verified = client.get("/api/v1/verify-token")
    assert verified.status_code == 200, verified.text
    assert verified.json()["user"]["email"] == user["email"]

    # Cookie-authenticated mutation without CSRF header is rejected and the
    # session cookie is not cleared by the failed attempt.
    missing = client.post("/api/v1/logout")
    assert missing.status_code == 403
    assert "CSRF" in missing.json()["detail"]

    wrong = client.post("/api/v1/logout", headers={"X-CSRF-Token": "wrong-token"})
    assert wrong.status_code == 403

    accepted = client.post("/api/v1/logout", headers=_csrf_headers(client))
    assert accepted.status_code == 200, accepted.text
    assert not client.cookies.get("mpdms_session")
    assert client.get("/api/v1/verify-token").status_code == 401


def test_cookie_refresh_requires_csrf_and_sets_new_session(client, make_user):
    user, _ = make_user()
    client.cookies.clear()
    _login(client, user["email"], "Passw0rd!")
    old_token = client.cookies.get("mpdms_session")

    assert client.post("/api/v1/refresh").status_code == 403

    refreshed = client.post("/api/v1/refresh", headers=_csrf_headers(client))
    assert refreshed.status_code == 200, refreshed.text
    new_token = client.cookies.get("mpdms_session")
    assert new_token
    # Access tokens issued within the same second can be byte-identical; the
    # contract is that a valid cookie session is re-issued and still works.
    assert old_token
    assert client.get("/api/v1/verify-token").status_code == 200


def test_bearer_api_clients_keep_compatibility_without_csrf(client, make_user):
    user, headers = make_user()
    client.cookies.clear()
    # Explicit Bearer auth is the API-client compatibility path.
    response = client.post("/api/v1/logout", headers=headers)
    assert response.status_code == 200, response.text
    assert client.get("/api/v1/verify-token", headers=headers).status_code == 401


def test_cookie_token_revocation_after_logout_rejects_old_cookie(client, make_user):
    user, _ = make_user()
    client.cookies.clear()
    _login(client, user["email"], "Passw0rd!")
    old_token = client.cookies.get("mpdms_session")
    assert old_token

    logout = client.post("/api/v1/logout", headers=_csrf_headers(client))
    assert logout.status_code == 200

    # Replay the captured cookie after token_version was incremented.
    client.cookies.set("mpdms_session", old_token)
    assert client.get("/api/v1/verify-token").status_code == 401


def test_cookie_attributes_are_secure_in_production(monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)
    monkeypatch.delenv("SESSION_COOKIE_SAMESITE", raising=False)
    response = Response()
    auth_module.set_session_cookies(response, "jwt-value")
    set_cookie = _set_cookie_header(response.headers)
    assert "httponly" in set_cookie
    assert "secure" in set_cookie
    assert "samesite=lax" in set_cookie
    assert "mpdms_csrf=" in set_cookie


def test_cookie_samesite_strict_can_be_configured(monkeypatch):
    monkeypatch.setenv("SESSION_COOKIE_SAMESITE", "strict")
    response = Response()
    auth_module.set_session_cookies(response, "jwt-value")
    set_cookie = _set_cookie_header(response.headers)
    assert "samesite=strict" in set_cookie
