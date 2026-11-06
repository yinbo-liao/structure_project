from jose import JWTError, jwt
from passlib.context import CryptContext
from datetime import datetime, timedelta, timezone
import os
import logging
from typing import List, Optional
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from app.database import get_db
from app.models import User, UserRole, user_projects
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).resolve().parent / ".env")

logger = logging.getLogger(__name__)

SECRET_KEY = os.getenv("SECRET_KEY")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = 30

_ENV = os.getenv("ENVIRONMENT", "development")
_is_dev = _ENV != "production"

if not SECRET_KEY:
    if _is_dev:
        SECRET_KEY = "dev-secret-key-change-in-production"
        logger.warning("SECRET_KEY not set, using insecure dev default")
    else:
        raise RuntimeError("SECRET_KEY environment variable is required in production")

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
                "admin@mpdms.com": ["admin", "admin123"],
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


async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db)
):
    if credentials is None:
        if _allow_test_bypass:
            return _get_or_create_bypass_user(db)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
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
    return user


async def get_optional_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
) -> Optional[User]:
    """Return the authenticated user, or ``None`` for missing/invalid credentials.

    Used by endpoints that accept either an operator token or a dedicated
    service token (for example ``/metrics``), where a 401 must be raised by the
    endpoint itself so the operator path can be skipped.
    """
    if credentials is None:
        return None
    try:
        return await get_current_user(credentials=credentials, db=db)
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
