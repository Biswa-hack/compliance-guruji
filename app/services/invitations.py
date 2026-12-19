"""Helpers for employee nature/role mapping, invitation tokens, and email OTP verification."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import OtpCode, utcnow
from app.security import TENANT_ROLES

NATURE_ROLE_MAP: dict[str, str] = {
    "admin": "TENANT_ADMIN",
    "company admin": "TENANT_ADMIN",
    "tenant admin": "TENANT_ADMIN",
    "manager": "MANAGER",
    "department head": "MANAGER",
    "compliance manager": "MANAGER",
    "executive": "EMPLOYEE",
    "compliance executive": "EMPLOYEE",
    "guest executive": "EMPLOYEE",
    "employee": "EMPLOYEE",
    "staff": "EMPLOYEE",
    "guest": "AUDITOR",
    "auditor": "AUDITOR",
    "external auditor": "AUDITOR",
}


def as_utc(dt: datetime) -> datetime:
    """Normalize SQLite naive datetimes to UTC-aware datetimes."""
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt


def resolve_nature_and_role(employee_nature: str, explicit_role: str | None = None) -> tuple[str, str]:
    """Normalize an employee nature label and resolve its effective RBAC tenant role."""
    cleaned_nature = " ".join(employee_nature.strip().split()) or "Executive"
    if explicit_role is not None and explicit_role.strip():
        role = explicit_role.strip().upper()
        if role not in TENANT_ROLES:
            raise HTTPException(status_code=400, detail=f"Invalid tenant role '{role}'.")
        return cleaned_nature, role
    mapped_role = NATURE_ROLE_MAP.get(cleaned_nature.lower(), "EMPLOYEE")
    return cleaned_nature, mapped_role


def _hash_otp(email: str, purpose: str, otp_code: str) -> str:
    payload = f"{settings.secret_key}:{email.strip().lower()}:{purpose}:{otp_code.strip()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def generate_and_store_otp(
    db: Session,
    *,
    email: str,
    purpose: str,
    invitation_id: int | None = None,
    ttl_minutes: int = 10,
) -> str:
    """Invalidate prior unconsumed OTPs for the same email/purpose and issue a fresh 6-digit OTP."""
    norm_email = email.strip().lower()
    now = utcnow()
    existing = list(
        db.scalars(
            select(OtpCode).where(
                OtpCode.email == norm_email,
                OtpCode.purpose == purpose,
                OtpCode.consumed_at.is_(None),
            )
        ).all()
    )
    for row in existing:
        row.consumed_at = now

    otp_code = f"{secrets.randbelow(900000) + 100000}"
    db.add(
        OtpCode(
            email=norm_email,
            purpose=purpose,
            code_hash=_hash_otp(norm_email, purpose, otp_code),
            invitation_id=invitation_id,
            attempts=0,
            expires_at=now + timedelta(minutes=ttl_minutes),
        )
    )
    db.flush()
    return otp_code


def verify_and_consume_otp(
    db: Session,
    *,
    email: str,
    purpose: str,
    otp_code: str,
    invitation_id: int | None = None,
) -> OtpCode:
    """Validate a submitted OTP code, enforce expiry & attempt limits, and mark it consumed."""
    norm_email = email.strip().lower()
    stmt = (
        select(OtpCode)
        .where(
            OtpCode.email == norm_email,
            OtpCode.purpose == purpose,
            OtpCode.consumed_at.is_(None),
        )
        .order_by(OtpCode.id.desc())
    )
    if invitation_id is not None:
        stmt = stmt.where(OtpCode.invitation_id == invitation_id)

    otp_row = db.scalar(stmt)
    if not otp_row:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active OTP found. Please request a new OTP.",
        )

    now = utcnow()
    if as_utc(otp_row.expires_at) < now:
        otp_row.consumed_at = now
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="OTP has expired. Please request a new OTP.",
        )

    if otp_row.attempts >= 5:
        otp_row.consumed_at = now
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed OTP attempts. Please request a new OTP.",
        )

    expected_hash = _hash_otp(norm_email, purpose, otp_code)
    if not hmac.compare_digest(otp_row.code_hash, expected_hash):
        otp_row.attempts += 1
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid OTP code. Please check your email and try again.",
        )

    otp_row.consumed_at = now
    db.flush()
    return otp_row
