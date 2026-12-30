from fastapi import APIRouter, Depends, HTTPException, status, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy.orm import Session
from datetime import timedelta
from typing import List
import os
import time
import logging
from app.database import get_db
from app.auth import (
    ACCESS_TOKEN_EXPIRE_MINUTES,
    MAX_FAILED_LOGIN_ATTEMPTS,
    account_suspension_detail,
    authenticate_user,
    clear_login_failures,
    clear_session_cookies,
    create_user_token,
    ensure_csrf_cookie,
    get_current_user,
    set_session_cookies,
    is_account_suspended,
    mark_login_success,
    register_failed_login,
    revoke_user_tokens,
)
from app.models import User as UserModel
from app.rate_limit import (
    client_key,
    enforce_rate_limit,
    limit_from_env,
    limiter as shared_rate_limiter,
    resolve_client_ip,
)
from app.schemas import Token, LoginRequest, LoginResponse, User

logger = logging.getLogger(__name__)

router = APIRouter()

# Simple in-memory rate limiter for login endpoints.
_login_attempts: dict[str, list[float]] = {}
_DEFAULT_LOGIN_RATE_LIMIT = 5
_DEFAULT_LOGIN_WINDOW = 60  # seconds


def _login_rate_limit() -> int:
    try:
        return max(1, int(os.getenv("LOGIN_RATE_LIMIT", str(_DEFAULT_LOGIN_RATE_LIMIT))))
    except (TypeError, ValueError):
        return _DEFAULT_LOGIN_RATE_LIMIT


def _login_window() -> int:
    try:
        return max(1, int(os.getenv("LOGIN_RATE_WINDOW_SECONDS", str(_DEFAULT_LOGIN_WINDOW))))
    except (TypeError, ValueError):
        return _DEFAULT_LOGIN_WINDOW


def _check_rate_limit(client_ip: str) -> bool:
    # Shared (Redis when available) sliding window; each login attempt counts.
    return shared_rate_limiter.allow(
        f"login:{client_ip}", _login_rate_limit(), _login_window()
    )


def _record_login_attempt(client_ip: str):
    # Backwards-compatible mirror for diagnostics/tests; the limiter above is
    # the authoritative (and Redis-shared) window.
    _login_attempts.setdefault(client_ip, []).append(time.time())


def _get_client_ip(request: Request) -> str:
    return resolve_client_ip(request)


def _login_or_raise(db: Session, username: str, password: str):
    """Authenticate, enforcing the three-strikes / one-day suspension policy.

    The password is verified before the suspension state is consulted: a
    suspended account with the *correct* password is allowed in and its lock is
    cleared. Otherwise an attacker could lock a known admin out for a day with
    three wrong guesses (a denial-of-service against the account).
    """
    user = db.query(UserModel).filter(UserModel.email == username).first()

    authenticated = authenticate_user(db, username, password)
    if not authenticated:
        if user is not None:
            if is_account_suspended(user):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=account_suspension_detail(user),
                )
            if user.locked_until is not None:
                # A previous suspension has expired: start a fresh set of attempts.
                clear_login_failures(db, user)
            if register_failed_login(db, user):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=account_suspension_detail(user),
                )
            remaining = MAX_FAILED_LOGIN_ATTEMPTS - (user.failed_login_attempts or 0)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=(
                    f"Incorrect email or password. {remaining} attempt(s) left "
                    "before the account is suspended for 1 day."
                ),
            )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )

    if not authenticated.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Inactive user",
        )

    mark_login_success(db, authenticated)
    return authenticated


@router.post("/token", response_model=Token)
def login_for_access_token(
    request: Request,
    response: Response,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db)
):
    client_ip = _get_client_ip(request)
    if not _check_rate_limit(client_ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
            headers={"Retry-After": str(_login_window())},
        )

    user = _login_or_raise(db, form_data.username, form_data.password)

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_user_token(user, expires_delta=access_token_expires)
    set_session_cookies(response, access_token, request)
    return {"access_token": access_token, "token_type": "bearer"}


def _assigned_projects_for(user: UserModel) -> List[dict]:
    """Compact project membership list for login/verify-token hydration."""
    try:
        projects = user.assigned_projects.all()
    except Exception:
        projects = []
    return [
        {"id": project.id, "name": project.name, "code": project.code}
        for project in projects
    ]


@router.post("/login", response_model=LoginResponse)
def login(request: Request, response: Response, login_data: LoginRequest, db: Session = Depends(get_db)):
    client_ip = _get_client_ip(request)
    if not _check_rate_limit(client_ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
            headers={"Retry-After": str(_login_window())},
        )

    user = _login_or_raise(db, login_data.username, login_data.password)

    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_user_token(user, expires_delta=access_token_expires)
    set_session_cookies(response, access_token, request)
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "password_change_required": user.password_change_required,
            "assigned_projects": _assigned_projects_for(user),
        }
    }


@router.post("/logout")
async def logout(
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Revoke every access token issued for the account and clear the session cookie."""
    revoke_user_tokens(db, current_user)
    clear_session_cookies(response, request)
    return {"message": "Successfully logged out"}


@router.post("/refresh", response_model=Token)
async def refresh_token(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
):
    """Exchange a still-valid access token/cookie for a fresh 30-minute session.

    The token version is re-read from the database, so a token revoked between
    requests cannot be refreshed. Cookie-authenticated refreshes require the
    CSRF header (checked by ``get_current_user``).
    """
    access_token = create_user_token(current_user)
    set_session_cookies(response, access_token, request)
    return {
        "access_token": access_token,
        "token_type": "bearer",
    }


def verify_token_rate_limit(request: Request) -> None:
    enforce_rate_limit(
        client_key("verify-token", request),
        limit_from_env("AUTH_VERIFY_RATE_LIMIT", 60),
        detail="Too many token verification requests. Please try again later.",
    )


@router.get("/verify-token")
async def verify_token(
    request: Request,
    response: Response,
    _: None = Depends(verify_token_rate_limit),
    current_user: User = Depends(get_current_user),
):
    # Sessions created before the CSRF cookie existed can recover on reload.
    ensure_csrf_cookie(response, request)
    return {
        "valid": True,
        "user": {
            "id": current_user.id,
            "email": current_user.email,
            "full_name": current_user.full_name,
            "role": current_user.role,
            "assigned_projects": _assigned_projects_for(current_user),
        }
    }
