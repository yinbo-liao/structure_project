from jose import JWTError, jwt
from passlib.context import CryptContext
from datetime import datetime, timedelta, timezone
import hmac
import os
import logging
import secrets
from typing import List, Mapping, Optional
from urllib.parse import unquote, urlsplit
import re
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import User, UserRole, user_projects
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).resolve().parent / ".env")

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Production configuration validation
# ---------------------------------------------------------------------------
WEAK_SECRET_KEYS = {
    "secret",
    "changeme",
    "default",
    "dev-secret-key-change-in-production",
    "your-super-secret-key-change-in-production",
    "your_very_secure_secret_key_here",
    "your-secret-key-here-change-in-production",
}
WEAK_ADMIN_PASSWORDS = {
    "admin123",
    "admin",
    "admin@123",
    "password",
    "password123",
    "changeme",
    "123456",
    "12345678",
}
INSECURE_DB_PASSWORDS = {
    "password123",
    "password",
    "postgres",
    "admin",
    "changeme",
}
MIN_SECRET_KEY_LENGTH = 32
MIN_ADMIN_PASSWORD_LENGTH = 12

_TRUTHY = {"1", "true", "yes", "on"}


def _env_flag(environ: Mapping[str, str], name: str, default: str = "false") -> bool:
    return str(environ.get(name, default)).strip().lower() in _TRUTHY


def is_weak_secret_key(value: Optional[str]) -> bool:
    if not value or len(value) < MIN_SECRET_KEY_LENGTH:
        return True
    return value.strip().lower() in WEAK_SECRET_KEYS


def is_weak_admin_password(value: Optional[str]) -> bool:
    if not value or len(value) < MIN_ADMIN_PASSWORD_LENGTH:
        return True
    return value.strip().lower() in WEAK_ADMIN_PASSWORDS


def _url_password(database_url: str) -> Optional[str]:
    try:
        parts = urlsplit(database_url)
        return unquote(parts.password) if parts.password is not None else None
    except Exception:
        return None


def is_insecure_database_url(database_url: Optional[str]) -> bool:
    if not database_url:
        return False
    password = _url_password(database_url)
    return bool(password and password.strip().lower() in INSECURE_DB_PASSWORDS)


def production_config_violations(environ: Optional[Mapping[str, str]] = None) -> List[str]:
    """Return human-readable violations when production config is insecure."""
    env = os.environ if environ is None else environ
    if str(env.get("ENVIRONMENT", "development")).strip().lower() != "production":
        return []

    violations: List[str] = []
    if _env_flag(env, "DEBUG", "false"):
        violations.append("DEBUG must be false in production")
    if is_weak_secret_key(env.get("SECRET_KEY")):
        violations.append(
            "SECRET_KEY is missing, shorter than "
            f"{MIN_SECRET_KEY_LENGTH} characters, or uses a known default in production"
        )
    if is_weak_admin_password(env.get("DEFAULT_ADMIN_PASSWORD")):
        violations.append(
            "DEFAULT_ADMIN_PASSWORD is missing, shorter than "
            f"{MIN_ADMIN_PASSWORD_LENGTH} characters, or a known weak default in production"
        )
    # Legacy /ai/* routes default AI_ALLOW_MOCK to true; in production they must be
    # forced off explicitly or they can silently fabricate live-looking output.
    if _env_flag(env, "AI_ALLOW_MOCK", "true"):
        violations.append(
            "AI_ALLOW_MOCK must be explicitly false in production "
            "(legacy /ai/* mock routes disabled)"
        )
    db_type = str(env.get("DB_TYPE", "sqlite")).strip().lower()
    if db_type != "sqlite":
        # database.py falls back to postgres:postgres when DATABASE_URL is unset.
        db_url = env.get("DATABASE_URL") or (
            "postgresql://postgres:postgres@localhost:5432/project_management"
        )
        if is_insecure_database_url(db_url):
            violations.append("DATABASE_URL uses an insecure default database password")
    return violations


def validate_production_config(environ: Optional[Mapping[str, str]] = None) -> None:
    """Raise RuntimeError listing every insecure production setting."""
    violations = production_config_violations(environ)
    if violations:
        raise RuntimeError(
            "Insecure production configuration: " + "; ".join(violations)
        )


SECRET_KEY = os.getenv("SECRET_KEY")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30

_ENV = os.getenv("ENVIRONMENT", "development")
_is_dev = _ENV.strip().lower() != "production"

if not SECRET_KEY:
    if _is_dev:
        SECRET_KEY = "dev-secret-key-change-in-production"
        logger.warning("SECRET_KEY not set, using insecure dev default")
    else:
        raise RuntimeError("SECRET_KEY environment variable is required in production")
elif not _is_dev and is_weak_secret_key(SECRET_KEY):
    raise RuntimeError(
        "SECRET_KEY is shorter than 32 characters or uses a known default in production"
    )

_allow_test_bypass = (
    os.getenv("TEST_LOGIN_BYPASS", "false").lower() == "true"
    and _is_dev
)

pwd_context = CryptContext(schemes=["pbkdf2_sha256", "bcrypt"], deprecated="auto")
security = HTTPBearer(auto_error=False)

# Account lockout policy: three wrong passwords suspend the account for a day.
MAX_FAILED_LOGIN_ATTEMPTS = 3
ACCOUNT_SUSPENSION = timedelta(days=1)


def _as_utc(value: Optional[datetime]) -> Optional[datetime]:
    """SQLite returns naive datetimes; treat stored values as UTC."""
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def is_account_suspended(user: User) -> bool:
    locked_until = _as_utc(user.locked_until)
    return locked_until is not None and locked_until > datetime.now(timezone.utc)


def account_suspension_detail(user: User) -> str:
    locked_until = _as_utc(user.locked_until)
    until = locked_until.strftime("%Y-%m-%d %H:%M UTC") if locked_until else "later"
    return (
        f"Account suspended after {MAX_FAILED_LOGIN_ATTEMPTS} failed login attempts. "
        f"Try again after {until}."
    )


def register_failed_login(db: Session, user: User) -> bool:
    """Count a wrong password; suspend the account once the limit is reached.

    Returns True when this attempt triggered (or re-triggered) a suspension.
    """
    user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
    if user.failed_login_attempts >= MAX_FAILED_LOGIN_ATTEMPTS:
        user.locked_until = datetime.now(timezone.utc) + ACCOUNT_SUSPENSION
        # The counter restarts once the suspension expires.
        user.failed_login_attempts = 0
    db.commit()
    db.refresh(user)
    return is_account_suspended(user)


def clear_login_failures(db: Session, user: User) -> None:
    user.failed_login_attempts = 0
    if user.locked_until is not None:
        user.locked_until = None
    db.commit()


def mark_login_success(db: Session, user: User) -> None:
    user.failed_login_attempts = 0
    user.locked_until = None
    user.last_login = datetime.now(timezone.utc)
    db.commit()


def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)


def get_password_hash(password):
    return pwd_context.hash(password)


def _get_or_create_bypass_user(db: Session) -> User:
    """Return existing bypass admin user or create one."""
    user = db.query(User).filter(User.email == "admin@mpdms.com").first()
    if user is None:
        user = User(
            email="admin@mpdms.com",
            full_name="Admin",
            role=UserRole.ADMIN,
            hashed_password=get_password_hash("admin"),
            is_active=True,
            password_change_required=False,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    return user


def authenticate_user(db: Session, email: str, password: str):
    user = db.query(User).filter(User.email == email).first()
    if not user:
        if _allow_test_bypass:
            allowed = {
                "admin@mpdms.com": ["admin"],
                "inspector@mpdms.com": ["inspect"],
                "visitor@mpdms.com": ["visit"],
            }
            if email in allowed and password in allowed[email]:
                role_enum = {
                    "admin@mpdms.com": UserRole.ADMIN,
                    "inspector@mpdms.com": UserRole.INSPECTOR,
                    "visitor@mpdms.com": UserRole.VISITOR,
                }
                user = User(
                    email=email,
                    full_name=email.split("@")[0].title(),
                    role=role_enum[email],
                    hashed_password=get_password_hash(password),
                    is_active=True,
                    password_change_required=False,
                )
                db.add(user)
                db.commit()
                db.refresh(user)
                return user
        return False
    try:
        if not verify_password(password, user.hashed_password):
            return False
    except Exception:
        return False
    return user


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def create_user_token(user: User, expires_delta: Optional[timedelta] = None) -> str:
    """Issue a token bound to the user's current ``token_version``.

    Bumping ``user.token_version`` invalidates every token issued before the
    bump, which is how logout and password changes revoke access.
    """
    return create_access_token(
        {"sub": user.email, "ver": user.token_version or 0},
        expires_delta=expires_delta,
    )


def revoke_user_tokens(db: Session, user: User) -> None:
    """Invalidate every outstanding access token for ``user``."""
    user.token_version = (user.token_version or 0) + 1
    db.commit()


def user_role_value(user: User) -> str:
    """Return the role as a plain string for enum/string tolerant comparisons."""
    return getattr(user.role, "value", user.role)


def user_can_access_project(db: Session, user: User, project_id: Optional[int]) -> bool:
    """True when the user is an admin or is explicitly assigned to the project.

    Uses a direct query on the association table instead of the dynamic
    ``assigned_projects`` relationship so authorization is a single, cheap query.
    """
    if user_role_value(user) == "admin":
        return True
    if project_id is None:
        return False
    return db.query(user_projects.c.user_id).filter(
        user_projects.c.user_id == user.id,
        user_projects.c.project_id == project_id,
    ).first() is not None


def ensure_project_access(
    db: Session,
    user: User,
    project_id: Optional[int],
    detail: str = "Not authorized to access this project",
) -> None:
    """Raise 403 unless the user may read/write data for ``project_id``."""
    if not user_can_access_project(db, user, project_id):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)


def get_user_project_ids(db: Session, user: User) -> List[int]:
    """Project IDs assigned to the user.

    Intended for scoping list queries for non-admins; callers keep the
    ``role == "admin"`` branch because admins see every project.
    """
    rows = db.query(user_projects.c.project_id).filter(
        user_projects.c.user_id == user.id
    ).all()
    return [row[0] for row in rows]


_PASSWORD_CHANGE_ALLOWED_PATHS = {
    "/api/v1/users/me",
    "/api/v1/verify-token",
    "/api/v1/logout",
    "/api/v1/refresh",
}
_PASSWORD_CHANGE_PATH_RE = re.compile(r"^/api/v1/users/\d+/change-password$")


def _password_change_allowed(request: Request) -> bool:
    """Only profile/password-change/session endpoints stay usable before a reset."""
    path = request.url.path
    return path in _PASSWORD_CHANGE_ALLOWED_PATHS or bool(
        _PASSWORD_CHANGE_PATH_RE.match(path)
    )


# ---------------------------------------------------------------------------
# Browser session cookie + CSRF (double-submit) helpers
# ---------------------------------------------------------------------------
CSRF_HEADER_NAME = "X-CSRF-Token"
_CSRF_EXEMPT_PATHS = {"/api/v1/login", "/api/v1/token"}
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


def session_cookie_name() -> str:
    return os.getenv("SESSION_COOKIE_NAME", "mpdms_session")


def csrf_cookie_name() -> str:
    return os.getenv("CSRF_COOKIE_NAME", "mpdms_csrf")


def _cookie_samesite() -> str:
    value = os.getenv("SESSION_COOKIE_SAMESITE", "lax").strip().lower()
    return value if value in {"lax", "strict"} else "lax"


def _session_cookie_secure(request: Optional[Request] = None) -> bool:
    raw = os.getenv("SESSION_COOKIE_SECURE")
    if raw is not None and str(raw).strip() != "":
        return str(raw).strip().lower() in _TRUTHY
    if os.getenv("ENVIRONMENT", "development").strip().lower() == "production":
        return True
    return bool(request is not None and request.url.scheme == "https")


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def set_session_cookies(
    response: Response,
    token: str,
    request: Optional[Request] = None,
    csrf_token: Optional[str] = None,
) -> None:
    """Set the HttpOnly session cookie and readable double-submit CSRF cookie."""
    max_age = max(1, ACCESS_TOKEN_EXPIRE_MINUTES) * 60
    secure = _session_cookie_secure(request)
    samesite = _cookie_samesite()
    response.set_cookie(
        key=session_cookie_name(),
        value=token,
        max_age=max_age,
        path="/",
        httponly=True,
        secure=secure,
        samesite=samesite,
    )
    response.set_cookie(
        key=csrf_cookie_name(),
        value=csrf_token or generate_csrf_token(),
        max_age=max_age,
        path="/",
        httponly=False,
        secure=secure,
        samesite=samesite,
    )


def ensure_csrf_cookie(response: Response, request: Request) -> None:
    """Preserve an existing CSRF cookie or create one for a legacy cookie session."""
    if request.cookies.get(csrf_cookie_name()):
        return
    response.set_cookie(
        key=csrf_cookie_name(),
        value=generate_csrf_token(),
        max_age=max(1, ACCESS_TOKEN_EXPIRE_MINUTES) * 60,
        path="/",
        httponly=False,
        secure=_session_cookie_secure(request),
        samesite=_cookie_samesite(),
    )


def clear_session_cookies(response: Response, request: Optional[Request] = None) -> None:
    secure = _session_cookie_secure(request)
    samesite = _cookie_samesite()
    response.delete_cookie(
        key=session_cookie_name(),
        path="/",
        secure=secure,
        httponly=True,
        samesite=samesite,
    )
    response.delete_cookie(
        key=csrf_cookie_name(),
        path="/",
        secure=secure,
        httponly=False,
        samesite=samesite,
    )


def _resolve_auth_token(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials],
) -> tuple[Optional[str], Optional[str]]:
    """Prefer an explicit Bearer token (API clients/tests), then the session cookie."""
    if credentials is not None and credentials.credentials:
        return credentials.credentials, "bearer"
    cookie = request.cookies.get(session_cookie_name())
    if cookie:
        return cookie, "cookie"
    return None, None


def _validate_cookie_csrf(request: Request) -> None:
    """Enforce double-submit CSRF for cookie-authenticated unsafe requests."""
    if request.method.upper() in _SAFE_METHODS:
        return
    if request.url.path in _CSRF_EXEMPT_PATHS:
        return
    cookie_token = request.cookies.get(csrf_cookie_name()) or ""
    header_token = request.headers.get(CSRF_HEADER_NAME) or request.headers.get("x-xsrf-token") or ""
    if not cookie_token or not header_token or not hmac.compare_digest(cookie_token, header_token):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF validation failed. Refresh the page and try again.",
        )


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db)
):
    token, auth_source = _resolve_auth_token(request, credentials)
    if not token:
        if _allow_test_bypass:
            return _get_or_create_bypass_user(db)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        email: str = payload.get("sub")
        if email is None:
            if _allow_test_bypass:
                return _get_or_create_bypass_user(db)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Could not validate credentials",
                headers={"WWW-Authenticate": "Bearer"},
            )
    except JWTError:
        if _allow_test_bypass:
            return _get_or_create_bypass_user(db)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = db.query(User).filter(User.email == email).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Inactive user",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if payload.get("ver", 0) != (user.token_version or 0):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has been revoked. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if is_account_suspended(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=account_suspension_detail(user),
        )
    if user.password_change_required and not _password_change_allowed(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Password change required. Update your password to continue.",
            headers={"X-Password-Change-Required": "true"},
        )
    if auth_source == "cookie":
        _validate_cookie_csrf(request)
    request.state.user_id = user.id
    return user


async def get_optional_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
) -> Optional[User]:
    """Return the authenticated user, or ``None`` for missing/invalid credentials.

    Used by endpoints that accept either an operator token or a dedicated
    service token (for example ``/metrics``), where a 401 must be raised by the
    endpoint itself so the operator path can be skipped.
    """
    token, _ = _resolve_auth_token(request, credentials)
    if not token:
        return None
    try:
        return await get_current_user(
            request=request, credentials=credentials, db=db
        )
    except HTTPException:
        return None


def require_role(required_role: str):
    def role_checker(current_user: User = Depends(get_current_user)):
        if current_user.role != required_role and current_user.role != 'admin':
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires {required_role} role"
            )
        return current_user
    return role_checker


def require_admin(current_user: User = Depends(get_current_user)):
    if current_user.role != 'admin':
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires admin role"
        )
    return current_user


def require_editor(current_user: User = Depends(get_current_user)):
    if current_user.role not in ['admin', 'inspector']:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Requires editor role (admin or inspector)"
        )
    return current_user
