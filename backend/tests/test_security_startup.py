"""Production configuration fail-fast and default-admin password-change tests."""
import asyncio
import uuid

import pytest

from app.auth import production_config_violations, validate_production_config


STRONG_SECRET = "s" * 64
STRONG_ADMIN_PASSWORD = "Strong-Admin-Pass-2026!"
STRONG_ENV = {
    "ENVIRONMENT": "production",
    "DEBUG": "false",
    "SECRET_KEY": STRONG_SECRET,
    "DEFAULT_ADMIN_PASSWORD": STRONG_ADMIN_PASSWORD,
    "DB_TYPE": "postgres",
    "DATABASE_URL": "postgresql://app:Very-Strong-Db-Pass-987@db:5432/mpdms",
    "AI_ALLOW_MOCK": "false",
}


def _env(**overrides):
    env = dict(STRONG_ENV)
    env.update(overrides)
    return env


def test_strong_production_config_passes():
    assert production_config_violations(_env()) == []
    validate_production_config(_env())


@pytest.mark.parametrize("secret", [None, "", "short", "your-super-secret-key-change-in-production", "dev-secret-key-change-in-production"])
def test_production_rejects_missing_or_weak_secret_key(secret):
    env = _env()
    if secret is None:
        env.pop("SECRET_KEY")
    else:
        env["SECRET_KEY"] = secret
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        validate_production_config(env)


def test_production_rejects_debug_true():
    with pytest.raises(RuntimeError, match="DEBUG"):
        validate_production_config(_env(DEBUG="true"))


def test_production_requires_explicit_ai_mock_disabled():
    # Unset defaults to true in the legacy /ai/* routes; production must set false.
    env = _env()
    env.pop("AI_ALLOW_MOCK")
    with pytest.raises(RuntimeError, match="AI_ALLOW_MOCK"):
        validate_production_config(env)
    with pytest.raises(RuntimeError, match="AI_ALLOW_MOCK"):
        validate_production_config(_env(AI_ALLOW_MOCK="true"))
    assert production_config_violations(_env(AI_ALLOW_MOCK="false")) == []


@pytest.mark.parametrize("password", [None, "", "short", "admin123", "password123", "changeme"])
def test_production_rejects_missing_or_weak_admin_password(password):
    env = _env()
    if password is None:
        env.pop("DEFAULT_ADMIN_PASSWORD")
    else:
        env["DEFAULT_ADMIN_PASSWORD"] = password
    with pytest.raises(RuntimeError, match="DEFAULT_ADMIN_PASSWORD"):
        validate_production_config(env)


def test_production_rejects_insecure_database_password():
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        validate_production_config(
            _env(DATABASE_URL="postgresql://postgres:password123@db:5432/mpdms")
        )
    # Unset URL falls back to postgres:postgres in database.py.
    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        validate_production_config(_env(DATABASE_URL=""))


def test_development_allows_weak_values():
    validate_production_config(
        {
            "ENVIRONMENT": "development",
            "DEBUG": "true",
            "SECRET_KEY": "dev-secret-key-change-in-production",
            "DEFAULT_ADMIN_PASSWORD": "admin123",
            "DB_TYPE": "sqlite",
        }
    )


def test_startup_event_fails_fast_on_insecure_production_config(monkeypatch):
    from app import main as app_main

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DEBUG", "true")
    monkeypatch.setenv("SECRET_KEY", "your-super-secret-key-change-in-production")
    monkeypatch.setenv("DEFAULT_ADMIN_PASSWORD", "admin123")
    with pytest.raises(RuntimeError, match="Insecure production configuration"):
        asyncio.run(app_main.startup_event())


def test_ensure_default_users_flags_seed_password(admin_token, db_session, monkeypatch):
    # Depend on the session admin fixture explicitly: it starts the app (tables
    # + seeded admin) and rotates the seed password to TEST_ADMIN_PASSWORD so
    # this test is independent of collection/execution order.
    from app import main as app_main
    from app.models import User
    from tests.conftest import TEST_ADMIN_PASSWORD

    admin = db_session.query(User).filter(User.email == "admin@mpdms.com").first()
    assert admin is not None
    original_flag = admin.password_change_required
    try:
        admin.password_change_required = False
        db_session.commit()
        # The current admin password matches DEFAULT_ADMIN_PASSWORD: still seeded.
        monkeypatch.setenv("DEFAULT_ADMIN_PASSWORD", TEST_ADMIN_PASSWORD)
        app_main._ensure_default_users()
        db_session.expire_all()
        refreshed = db_session.query(User).filter(User.email == "admin@mpdms.com").first()
        assert refreshed.password_change_required is True
    finally:
        refreshed = db_session.query(User).filter(User.email == "admin@mpdms.com").first()
        refreshed.password_change_required = original_flag
        db_session.commit()


def test_password_change_required_blocks_business_endpoints_until_changed(client, admin_headers):
    email = f"first-login-{uuid.uuid4().hex[:8]}@example.test"
    password = "First-Login-Pass-123!"
    created = client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={
            "email": email,
            "password": password,
            "full_name": "First Login",
            "role": "inspector",
        },
    )
    assert created.status_code == 200, created.text
    user_id = created.json()["id"]

    login = client.post("/api/v1/login", json={"username": email, "password": password})
    assert login.status_code == 200, login.text
    body = login.json()
    assert body["user"]["password_change_required"] is True
    token = body["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    blocked = client.get("/api/v1/projects", headers=headers)
    assert blocked.status_code == 403
    assert "Password change required" in blocked.json()["detail"]
    assert blocked.headers.get("X-Password-Change-Required") == "true"

    # Profile and password-change endpoints stay reachable.
    assert client.get("/api/v1/users/me", headers=headers).status_code == 200
    changed = client.post(
        f"/api/v1/users/{user_id}/change-password",
        headers=headers,
        json={"current_password": password, "new_password": "First-Login-Pass-456!"},
    )
    assert changed.status_code == 200, changed.text

    # Token was revoked by the password change.
    assert client.get("/api/v1/users/me", headers=headers).status_code == 401

    relogin = client.post(
        "/api/v1/login",
        json={"username": email, "password": "First-Login-Pass-456!"},
    )
    assert relogin.status_code == 200, relogin.text
    new_headers = {"Authorization": f"Bearer {relogin.json()['access_token']}"}
    assert relogin.json()["user"]["password_change_required"] is False
    assert client.get("/api/v1/projects", headers=new_headers).status_code == 200
