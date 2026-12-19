"""Authentication, strong password policy, bcrypt hashing, JWT tokens with revocation, and RBAC."""

from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
import re
import threading
from typing import Callable

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db, set_postgres_tenant_context
from app.models import Tenant, User
from app.services.audit import set_audit_context

ALGORITHM = "HS256"
BCRYPT_ROUNDS = 12
bearer_scheme = HTTPBearer(auto_error=False)

VALID_ROLES = {"SUPER_ADMIN", "TENANT_ADMIN", "MANAGER", "EMPLOYEE", "AUDITOR"}
TENANT_ROLES = {"TENANT_ADMIN", "MANAGER", "EMPLOYEE", "AUDITOR"}

_COMMON_WEAK_PASSWORDS = {
    "password",
    "password1",
    "password123",
    "password@1",
    "12345678",
    "123456789",
    "1234567890",
    "qwerty123",
    "qwerty@123",
    "admin123",
    "admin@123",
    "welcome123",
    "welcome@1",
    "letmein123",
    "changeme",
    "changeme1!",
    "test@1234",
}

_RATE_BUCKETS: dict[str, deque[float]] = defaultdict(deque)
_RATE_LOCK = threading.Lock()


def check_rate_limit(key: str, *, max_attempts: int, window_sec: int, detail: str) -> None:
    """Raise HTTP 429 if recorded events for key exceed limit inside window_sec."""
    now_ts = datetime.now(timezone.utc).timestamp()
    cutoff = now_ts - window_sec
    with _RATE_LOCK:
        bucket = _RATE_BUCKETS[key]
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        if len(bucket) >= max_attempts:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=detail,
            )


def record_rate_event(key: str) -> None:
    """Record a rate-limited event timestamp."""
    now_ts = datetime.now(timezone.utc).timestamp()
    with _RATE_LOCK:
        _RATE_BUCKETS[key].append(now_ts)


def check_login_rate_limit(key: str) -> None:
    """Raise HTTP 429 if failed logins for key exceed configured window limit."""
    check_rate_limit(
        f"login:{key}",
        max_attempts=settings.login_rate_limit_max,
        window_sec=settings.login_rate_limit_window_sec,
        detail="Too many failed login attempts. Please wait a few minutes and try again.",
    )


def record_login_failure(key: str) -> None:
    """Record a failed login timestamp for rate-limiting."""
    record_rate_event(f"login:{key}")


def clear_login_failures(key: str | None = None) -> None:
    """Clear tracked login failures for a key (or all rate buckets when None)."""
    with _RATE_LOCK:
        if key is None:
            _RATE_BUCKETS.clear()
        else:
            _RATE_BUCKETS.pop(f"login:{key}", None)


def validate_password_strength(password: str) -> None:
    """Enforce strong password complexity rules and bcrypt-safe byte limits."""
    if not password or len(password) < 8:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must be at least 8 characters long.",
        )
    if len(password.encode("utf-8")) > 72:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must not exceed 72 UTF-8 bytes.",
        )
    if password.strip().lower() in _COMMON_WEAK_PASSWORDS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This password is too common. Please choose a stronger password.",
        )
    if not re.search(r"[A-Z]", password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must include at least one uppercase letter (A-Z).",
        )
    if not re.search(r"[a-z]", password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must include at least one lowercase letter (a-z).",
        )
    if not re.search(r"\d", password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must include at least one digit (0-9).",
        )
    if not re.search(r"[^A-Za-z0-9\s]", password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password must include at least one special character (e.g. @, #, !, $, %).",
        )


def hash_password(password: str) -> str:
    """Hash a plaintext password using bcrypt with strong cost factor."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=BCRYPT_ROUNDS)).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(user: User, expires_minutes: int | None = None) -> str:
    """Generate a signed JWT token carrying authoritative user_id, tenant_id, role, and token_version."""
    expire = datetime.now(timezone.utc) + timedelta(
        minutes=expires_minutes or settings.access_token_expire_minutes
    )
    payload = {
        "sub": str(user.id),
        "tenant_id": user.tenant_id,
        "role": user.role,
        "email": user.email,
        "tv": int(getattr(user, "token_version", 1) or 1),
        "exp": expire,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=ALGORITHM)


def decode_token(token: str) -> dict:
    """Decode and validate a JWT access token."""
    try:
        return jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
        ) from exc


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Authenticate caller from Bearer JWT, enforce token revocation, and bind audit/RLS context."""
    if not credentials or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    payload = decode_token(credentials.credentials)
    user_id_raw = payload.get("sub")
    if not user_id_raw:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Malformed token.")

    user = db.get(User, int(user_id_raw))
    if not user or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account disabled or missing.")

    token_version = payload.get("tv")
    current_version = int(getattr(user, "token_version", 1) or 1)
    if token_version is None or int(token_version) != current_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired due to a password change or security update. Please sign in again.",
        )

    if user.tenant_id is not None:
        tenant = db.get(Tenant, user.tenant_id)
        if not tenant or tenant.status == "SUSPENDED":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Tenant workspace is suspended or unavailable.",
            )

    set_postgres_tenant_context(db, user.tenant_id, is_super_admin=(user.role == "SUPER_ADMIN"))
    set_audit_context(user_id=user.id, tenant_id=user.tenant_id)
    return user


def get_current_tenant_user(user: User = Depends(get_current_user)) -> User:
    """Ensure the authenticated user belongs to a specific tenant (not a tenantless Super Admin)."""
    if user.tenant_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tenant-scoped workspace access required.",
        )
    return user


def require_roles(*allowed_roles: str) -> Callable[[User], User]:
    """Return a dependency that verifies the caller holds one of the allowed RBAC roles."""
    allowed = set(allowed_roles)

    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied for role '{user.role}'.",
            )
        return user

    return _checker


def require_tenant_roles(*allowed_roles: str) -> Callable[[User], User]:
    """Return a dependency requiring both tenant scope and one of the allowed roles."""
    allowed = set(allowed_roles)

    def _checker(user: User = Depends(get_current_tenant_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission denied for role '{user.role}'.",
            )
        return user

    return _checker
