"""Three failed logins suspend an account for one day (applies to every role)."""
from datetime import datetime, timedelta

from app.models import User
from app.rate_limit import limiter as rate_limiter
from app.routes.auth import _login_attempts


def _login(client, email, password):
    return client.post("/api/v1/login", json={"username": email, "password": password})


def _reset_ip_limiter():
    # The per-IP limiter is 5 attempts/minute; the lockout tests need more.
    _login_attempts.clear()
    rate_limiter.reset()


def _user_row(db_session, email):
    db_session.expire_all()
    return db_session.query(User).filter(User.email == email).first()


def test_three_failed_logins_suspend_the_account_for_one_day(
    client, make_user, db_session
):
    user, _ = make_user(role="inspector")
    email, password = user["email"], "Passw0rd!"

    for expected_left in (2, 1):
        _reset_ip_limiter()
        response = _login(client, email, "wrong-password")
        assert response.status_code == 401
        assert f"{expected_left} attempt(s) left" in response.json()["detail"]

    _reset_ip_limiter()
    response = _login(client, email, "wrong-password")
    assert response.status_code == 403
    assert "suspended" in response.json()["detail"].lower()

    row = _user_row(db_session, email)
    assert row.locked_until is not None
    assert row.locked_until > datetime.utcnow() + timedelta(hours=23)
    assert (row.failed_login_attempts or 0) == 0

    # The correct password still works while suspended: otherwise three wrong
    # guesses would let an attacker lock a known account out for a day.
    _reset_ip_limiter()
    response = _login(client, email, password)
    assert response.status_code == 200, response.text

    row = _user_row(db_session, email)
    assert row.locked_until is None
    assert (row.failed_login_attempts or 0) == 0


def test_suspension_blocks_an_existing_token(client, make_user, db_session):
    user, headers = make_user(role="inspector")
    email = user["email"]

    for _ in range(3):
        _reset_ip_limiter()
        assert _login(client, email, "wrong-password").status_code in (401, 403)

    _reset_ip_limiter()
    response = client.get("/api/v1/verify-token", headers=headers)
    assert response.status_code == 403
    assert "suspended" in response.json()["detail"].lower()


def test_successful_login_resets_the_failure_counter(client, make_user, db_session):
    user, _ = make_user(role="inspector")
    email, password = user["email"], "Passw0rd!"

    for _ in range(2):
        _reset_ip_limiter()
        assert _login(client, email, "wrong-password").status_code == 401

    _reset_ip_limiter()
    assert _login(client, email, password).status_code == 200

    row = _user_row(db_session, email)
    assert (row.failed_login_attempts or 0) == 0
    assert row.locked_until is None

    # Two more wrong attempts still leave the account usable.
    for _ in range(2):
        _reset_ip_limiter()
        assert _login(client, email, "wrong-password").status_code == 401
    _reset_ip_limiter()
    assert _login(client, email, password).status_code == 200


def test_after_the_suspension_expires_the_account_can_log_in_again(
    client, make_user, db_session
):
    user, _ = make_user(role="visitor")
    email, password = user["email"], "Passw0rd!"

    for _ in range(3):
        _reset_ip_limiter()
        _login(client, email, "wrong-password")

    row = _user_row(db_session, email)
    row.locked_until = datetime.utcnow() - timedelta(minutes=1)
    db_session.commit()

    _reset_ip_limiter()
    response = _login(client, email, password)
    assert response.status_code == 200, response.text

    row = _user_row(db_session, email)
    assert (row.failed_login_attempts or 0) == 0
    assert row.locked_until is None


def test_admin_accounts_are_suspended_too(client, admin_headers, make_user, db_session):
    user, _ = make_user(role="admin")
    email = user["email"]

    for _ in range(3):
        _reset_ip_limiter()
        _login(client, email, "wrong-password")

    row = _user_row(db_session, email)
    assert row.locked_until is not None


def _lock_account(client, email):
    for _ in range(3):
        _reset_ip_limiter()
        _login(client, email, "wrong-password")


def test_admin_can_unlock_a_suspended_user(client, admin_headers, make_user, db_session):
    user, _ = make_user(role="inspector")
    email, password = user["email"], "Passw0rd!"
    _lock_account(client, email)

    _reset_ip_limiter()
    response = client.post(
        f"/api/v1/users/{user['id']}/unlock", headers=admin_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["is_locked"] is False
    assert body["locked_until"] is None
    assert body["failed_login_attempts"] == 0

    _reset_ip_limiter()
    assert _login(client, email, password).status_code == 200


def test_unlock_requires_admin(client, admin_headers, make_user):
    target, _ = make_user(role="inspector")
    _, visitor_headers = make_user(role="visitor")
    _lock_account(client, target["email"])

    _reset_ip_limiter()
    response = client.post(
        f"/api/v1/users/{target['id']}/unlock", headers=visitor_headers
    )
    assert response.status_code == 403

    # A missing user is a 404, not a silent success.
    _reset_ip_limiter()
    response = client.post("/api/v1/users/999999/unlock", headers=admin_headers)
    assert response.status_code == 404


