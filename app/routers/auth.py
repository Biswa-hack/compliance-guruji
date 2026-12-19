"""Authentication, strong password management, email OTP, and email-only password reset."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.models import PasswordResetToken, Tenant, User, UserInvitation, utcnow
from app.schemas import (
    ChangePasswordRequest,
    InviteAcceptRequest,
    InviteSendOtpRequest,
    LoginRequest,
    OtpLoginRequest,
    OtpLoginVerify,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    TokenResponse,
)
from app.security import (
    check_login_rate_limit,
    check_rate_limit,
    clear_login_failures,
    create_access_token,
    get_current_user,
    hash_password,
    record_login_failure,
    record_rate_event,
    validate_password_strength,
    verify_password,
)
from app.services.audit import record_audit_log
from app.services.entitlements import get_tenant_service_codes, get_tenant_services_detail
from app.services.invitations import as_utc, generate_and_store_otp, verify_and_consume_otp
from app.services.reminders import (
    send_otp_email,
    send_password_changed_email,
    send_password_reset_email,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])

RESET_TOKEN_TTL_MINUTES = 15
RESET_MAX_ATTEMPTS = 5


def _hash_reset_secret(kind: str, email: str, secret_value: str) -> str:
    payload = f"{settings.secret_key}:reset:{kind}:{email.strip().lower()}:{secret_value.strip()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def issue_password_reset_email(
    db: Session,
    *,
    user: User,
    requested_ip: str | None = None,
    actor_user_id: int | None = None,
    ttl_minutes: int = RESET_TOKEN_TTL_MINUTES,
    is_onboarding: bool = False,
) -> tuple[str, str | None, bool]:
    """Invalidate prior unused reset tokens, store hashed token+OTP, and dispatch reset email."""
    now = utcnow()
    existing = list(
        db.scalars(
            select(PasswordResetToken).where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None),
            )
        ).all()
    )
    for row in existing:
        row.used_at = now

    reset_token = secrets.token_urlsafe(32)
    otp_code = f"{secrets.randbelow(900000) + 100000}"

    db.add(
        PasswordResetToken(
            user_id=user.id,
            email=user.email,
            token_hash=_hash_reset_secret("token", user.email, reset_token),
            otp_hash=_hash_reset_secret("otp", user.email, otp_code),
            attempts=0,
            requested_ip=requested_ip,
            expires_at=now + timedelta(minutes=max(5, int(ttl_minutes))),
        )
    )
    db.flush()

    tenant = db.get(Tenant, user.tenant_id) if user.tenant_id is not None else None
    delivery_status, err_msg, smtp_live = send_password_reset_email(
        db,
        user=user,
        tenant=tenant,
        reset_token=reset_token,
        otp_code=otp_code,
        ttl_minutes=max(5, int(ttl_minutes)),
        is_onboarding=is_onboarding,
    )
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        user_id=actor_user_id or user.id,
        entity_type="User",
        entity_id=user.id,
        action="PASSWORD_RESET_EMAIL_SENT",
        new_value={"email": user.email, "delivery_status": delivery_status},
        ip_address=requested_ip,
    )
    return delivery_status, err_msg, smtp_live


def _serialize_user(user: User, tenant: Tenant | None, db: Session | None = None) -> dict:
    subscribed_services: list[str] = []
    services_detail: list[dict] = []
    if db is not None and tenant is not None:
        subscribed_services = get_tenant_service_codes(db, tenant.id)
        services_detail = get_tenant_services_detail(db, tenant.id)
    return {
        "id": user.id,
        "tenant_id": user.tenant_id,
        "organization_name": tenant.organization_name if tenant else "SaaS Platform Control",
        "tenant_code": tenant.tenant_code if tenant else "PLATFORM",
        "brand_color": tenant.brand_color if tenant else "#4f46e5",
        "logo_data_url": tenant.logo_data_url if tenant else None,
        "full_name": user.full_name,
        "email": user.email,
        "role": user.role,
        "employee_nature": user.employee_nature or user.role,
        "is_active": user.is_active,
        "must_change_password": bool(getattr(user, "must_change_password", False)),
        "password_changed_at": user.password_changed_at.isoformat() if user.password_changed_at else None,
        "subscribed_services": subscribed_services,
        "services": services_detail,
    }


def _validate_active_invitation(db: Session, invite_token: str) -> tuple[UserInvitation, Tenant]:
    inv = db.scalar(select(UserInvitation).where(UserInvitation.invite_token == invite_token.strip()))
    if not inv:
        raise HTTPException(status_code=404, detail="Invitation link is invalid or not found.")
    if inv.status == "ACCEPTED":
        raise HTTPException(status_code=400, detail="This invitation has already been accepted. Please sign in.")
    if inv.status == "REVOKED":
        raise HTTPException(status_code=400, detail="This invitation has been revoked by the workspace admin.")
    if as_utc(inv.expires_at) < utcnow():
        inv.status = "EXPIRED"
        db.commit()
        raise HTTPException(status_code=400, detail="This invitation link has expired. Ask your admin to resend it.")
    tenant = db.get(Tenant, inv.tenant_id)
    if not tenant or tenant.status == "SUSPENDED":
        raise HTTPException(status_code=403, detail="Organization workspace is currently suspended.")
    return inv, tenant


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    """Authenticate by email & password and issue a tenant-scoped JWT."""
    email = payload.email.strip().lower()
    client_ip = request.client.host if request.client else "unknown"
    rate_key = f"{client_ip}:{email}"
    check_login_rate_limit(rate_key)

    user = db.scalar(select(User).where(User.email == email))
    if not user or not verify_password(payload.password, user.password_hash):
        record_login_failure(rate_key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is disabled.",
        )

    tenant = db.get(Tenant, user.tenant_id) if user.tenant_id is not None else None
    if user.tenant_id is not None and (not tenant or tenant.status == "SUSPENDED"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Organization workspace is currently suspended.",
        )

    clear_login_failures(rate_key)
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        user_id=user.id,
        entity_type="User",
        entity_id=user.id,
        action="LOGIN",
        new_value={"method": "PASSWORD"},
        ip_address=client_ip,
    )
    db.commit()
    token = create_access_token(user)
    return TokenResponse(access_token=token, user=_serialize_user(user, tenant, db))


@router.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Allow an authenticated user to rotate their password with strength enforcement and session revocation."""
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    validate_password_strength(payload.new_password)
    if verify_password(payload.new_password, user.password_hash):
        raise HTTPException(status_code=400, detail="New password must be different from your current password.")

    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    user.password_changed_at = utcnow()
    user.token_version = int(getattr(user, "token_version", 1) or 1) + 1

    tenant = db.get(Tenant, user.tenant_id) if user.tenant_id is not None else None
    client_ip = request.client.host if request.client else "unknown"
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        user_id=user.id,
        entity_type="User",
        entity_id=user.id,
        action="CHANGE_PASSWORD",
        new_value={"sessions_revoked": True},
        ip_address=client_ip,
    )
    send_password_changed_email(db, user=user, tenant=tenant)
    db.commit()
    db.refresh(user)
    return {
        "status": "password_updated",
        "sessions_revoked": True,
        "access_token": create_access_token(user),
    }


@router.post("/password-reset/request")
def request_password_reset(
    payload: PasswordResetRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Request an email-only password reset link and OTP code.

    Never reveals whether an email exists and never returns reset secrets in the HTTP response.
    """
    email = payload.email.strip().lower()
    client_ip = request.client.host if request.client else "unknown"

    check_rate_limit(
        f"pwreset_req_ip:{client_ip}",
        max_attempts=10,
        window_sec=900,
        detail="Too many password reset requests. Please wait 15 minutes and try again.",
    )
    check_rate_limit(
        f"pwreset_req_email:{email}",
        max_attempts=5,
        window_sec=900,
        detail="Too many password reset requests for this email. Please wait 15 minutes and try again.",
    )
    record_rate_event(f"pwreset_req_ip:{client_ip}")
    record_rate_event(f"pwreset_req_email:{email}")

    user = db.scalar(select(User).where(User.email == email))
    if user and user.is_active:
        tenant = db.get(Tenant, user.tenant_id) if user.tenant_id is not None else None
        if user.tenant_id is None or (tenant and tenant.status != "SUSPENDED"):
            issue_password_reset_email(db, user=user, requested_ip=client_ip)
            db.commit()

    return {
        "status": "ok",
        "message": "If an active account exists for this email address, a password reset link and 6-digit code have been sent to it.",
    }


@router.post("/password-reset/confirm")
def confirm_password_reset(
    payload: PasswordResetConfirmRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """Confirm an email-only password reset via emailed reset link token OR emailed 6-digit OTP code."""
    client_ip = request.client.host if request.client else "unknown"
    check_rate_limit(
        f"pwreset_confirm:{client_ip}",
        max_attempts=15,
        window_sec=900,
        detail="Too many password reset attempts. Please try again later.",
    )
    record_rate_event(f"pwreset_confirm:{client_ip}")

    raw_token = (payload.reset_token or "").strip()
    raw_otp = (payload.otp_code or "").strip()
    raw_email = (payload.email or "").strip().lower()

    if not raw_token and not (raw_email and raw_otp):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either the reset link token from your email or your email address with the 6-digit emailed code.",
        )

    validate_password_strength(payload.new_password)
    now = utcnow()
    reset_row: PasswordResetToken | None = None
    user: User | None = None

    if raw_token:
        # Lookup by token hash (requires matching email hash domain; try email if provided, else scan active rows safely)
        candidates = list(
            db.scalars(
                select(PasswordResetToken)
                .where(PasswordResetToken.used_at.is_(None))
                .order_by(PasswordResetToken.id.desc())
            ).all()
        )
        for row in candidates:
            if raw_email and row.email != raw_email:
                continue
            expected_hash = _hash_reset_secret("token", row.email, raw_token)
            if hmac.compare_digest(row.token_hash, expected_hash):
                reset_row = row
                break
        if not reset_row:
            raise HTTPException(status_code=400, detail="Invalid or already-used password reset link.")
    else:
        reset_row = db.scalar(
            select(PasswordResetToken)
            .where(
                PasswordResetToken.email == raw_email,
                PasswordResetToken.used_at.is_(None),
            )
            .order_by(PasswordResetToken.id.desc())
        )
        if not reset_row:
            raise HTTPException(status_code=400, detail="No active password reset code found. Request a new reset email.")

    if as_utc(reset_row.expires_at) < now:
        reset_row.used_at = now
        db.commit()
        raise HTTPException(status_code=400, detail="Password reset link/code has expired. Please request a new reset email.")

    if reset_row.attempts >= RESET_MAX_ATTEMPTS:
        reset_row.used_at = now
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed reset attempts. Please request a new password reset email.",
        )

    if not raw_token:
        expected_otp = _hash_reset_secret("otp", reset_row.email, raw_otp)
        if not hmac.compare_digest(reset_row.otp_hash, expected_otp):
            reset_row.attempts += 1
            db.commit()
            raise HTTPException(status_code=400, detail="Invalid verification code. Please check your email and try again.")

    user = db.get(User, reset_row.user_id)
    if not user or not user.is_active:
        reset_row.used_at = now
        db.commit()
        raise HTTPException(status_code=403, detail="Account is disabled or unavailable.")

    if verify_password(payload.new_password, user.password_hash):
        raise HTTPException(status_code=400, detail="New password must be different from your current password.")

    reset_row.used_at = now
    user.password_hash = hash_password(payload.new_password)
    user.must_change_password = False
    user.password_changed_at = now
    user.token_version = int(getattr(user, "token_version", 1) or 1) + 1
    clear_login_failures(f"{client_ip}:{user.email}")

    tenant = db.get(Tenant, user.tenant_id) if user.tenant_id is not None else None
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        user_id=user.id,
        entity_type="User",
        entity_id=user.id,
        action="PASSWORD_RESET",
        new_value={"method": "EMAIL_LINK" if raw_token else "EMAIL_OTP", "sessions_revoked": True},
        ip_address=client_ip,
    )
    send_password_changed_email(db, user=user, tenant=tenant)
    db.commit()
    return {
        "status": "password_reset_complete",
        "message": "Your password has been reset. Please sign in with your new password.",
    }


@router.get("/me")
def me(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Return the authenticated user profile and tenant metadata."""
    tenant = db.get(Tenant, user.tenant_id) if user.tenant_id is not None else None
    return _serialize_user(user, tenant, db)


@router.get("/demo-accounts")
def demo_accounts():
    """Return seeded demo credentials for quick evaluation when SEED_DEMO_DATA=true."""
    if not settings.seed_demo_data:
        return {"enabled": False, "accounts": []}
    return {
        "enabled": True,
        "password": "Password@123",
        "accounts": [
            {"label": "SaaS Super Admin", "email": "superadmin@complianceflow.io", "role": "SUPER_ADMIN"},
            {"label": "Apex Group Admin", "email": "admin@apexgroup.in", "role": "TENANT_ADMIN"},
            {"label": "Apex Manager", "email": "manager@apexgroup.in", "role": "MANAGER"},
            {"label": "Apex Employee (Maker)", "email": "maker@apexgroup.in", "role": "EMPLOYEE"},
            {"label": "Apex External Auditor", "email": "auditor@apexgroup.in", "role": "AUDITOR"},
            {"label": "Zenith Tech Admin", "email": "admin@zenithtech.io", "role": "TENANT_ADMIN"},
        ],
    }


@router.get("/invitations/{invite_token}")
def get_invitation_details(invite_token: str, db: Session = Depends(get_db)):
    """Inspect a workspace invitation token before requesting an OTP."""
    inv, tenant = _validate_active_invitation(db, invite_token)
    return {
        "email": inv.email,
        "full_name": inv.full_name,
        "employee_nature": inv.employee_nature,
        "role": inv.role,
        "organization_name": tenant.organization_name,
        "tenant_code": tenant.tenant_code,
        "status": inv.status,
        "expires_at": inv.expires_at.isoformat(),
    }


@router.post("/invitations/send-otp")
def send_invitation_otp(payload: InviteSendOtpRequest, db: Session = Depends(get_db)):
    """Send a 6-digit email OTP to verify ownership of the invited email address."""
    inv, tenant = _validate_active_invitation(db, payload.invite_token)
    if db.scalar(select(User.id).where(User.email == inv.email)):
        raise HTTPException(status_code=400, detail="An account with this email already exists. Please sign in.")

    otp = generate_and_store_otp(
        db,
        email=inv.email,
        purpose="INVITE_SIGNUP",
        invitation_id=inv.id,
    )
    delivery_status, err_msg, smtp_live = send_otp_email(
        db,
        tenant_id=tenant.id,
        org_name=tenant.organization_name,
        to_email=inv.email,
        otp_code=otp,
        purpose="INVITE_SIGNUP",
    )
    db.commit()
    return {
        "email": inv.email,
        "delivery_status": delivery_status,
        "error_message": err_msg,
        "smtp_live": smtp_live,
        "dev_otp": None if smtp_live else otp,
    }


@router.post("/invitations/accept", response_model=TokenResponse)
def accept_invitation_with_otp(payload: InviteAcceptRequest, db: Session = Depends(get_db)):
    """Verify email OTP, provision the invited user inside the tenant, and issue a JWT."""
    inv, tenant = _validate_active_invitation(db, payload.invite_token)
    if db.scalar(select(User.id).where(User.email == inv.email)):
        raise HTTPException(status_code=400, detail="An account with this email already exists. Please sign in.")

    current_count = db.scalar(select(func.count(User.id)).where(User.tenant_id == tenant.id)) or 0
    if current_count >= tenant.max_users:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"User quota ({tenant.max_users}) reached for {tenant.organization_name}.",
        )

    verify_and_consume_otp(
        db,
        email=inv.email,
        purpose="INVITE_SIGNUP",
        otp_code=payload.otp_code,
        invitation_id=inv.id,
    )

    if payload.password and payload.password.strip():
        raw_password = payload.password.strip()
        validate_password_strength(raw_password)
    else:
        raw_password = secrets.token_urlsafe(24)

    new_user = User(
        tenant_id=tenant.id,
        full_name=payload.full_name.strip(),
        email=inv.email,
        password_hash=hash_password(raw_password),
        role=inv.role,
        employee_nature=inv.employee_nature,
        is_active=True,
        token_version=1,
    )
    db.add(new_user)
    db.flush()

    inv.status = "ACCEPTED"
    inv.accepted_at = utcnow()
    inv.full_name = new_user.full_name

    record_audit_log(
        db,
        tenant_id=tenant.id,
        user_id=new_user.id,
        entity_type="User",
        entity_id=new_user.id,
        action="INVITE_ACCEPT",
        new_value={
            "email": new_user.email,
            "role": new_user.role,
            "employee_nature": new_user.employee_nature,
        },
    )
    db.commit()
    db.refresh(new_user)

    token = create_access_token(new_user)
    return TokenResponse(access_token=token, user=_serialize_user(new_user, tenant, db))


@router.post("/otp/request")
def request_login_otp(payload: OtpLoginRequest, request: Request, db: Session = Depends(get_db)):
    """Send a 6-digit login OTP to an active user's email address."""
    email = payload.email.strip().lower()
    client_ip = request.client.host if request.client else "unknown"
    check_rate_limit(
        f"otp_req:{client_ip}:{email}",
        max_attempts=10,
        window_sec=600,
        detail="Too many OTP requests. Please wait a few minutes.",
    )
    record_rate_event(f"otp_req:{client_ip}:{email}")

    user = db.scalar(select(User).where(User.email == email))
    if not user:
        raise HTTPException(status_code=404, detail="No account found for this email address.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Your account is disabled.")

    tenant = db.get(Tenant, user.tenant_id) if user.tenant_id is not None else None
    if user.tenant_id is not None and (not tenant or tenant.status == "SUSPENDED"):
        raise HTTPException(status_code=403, detail="Organization workspace is currently suspended.")

    otp = generate_and_store_otp(db, email=email, purpose="LOGIN")
    org_name = tenant.organization_name if tenant else "ComplianceFlow SaaS"
    delivery_status, err_msg, smtp_live = send_otp_email(
        db,
        tenant_id=user.tenant_id,
        org_name=org_name,
        to_email=email,
        otp_code=otp,
        purpose="LOGIN",
    )
    db.commit()
    return {
        "email": email,
        "delivery_status": delivery_status,
        "error_message": err_msg,
        "smtp_live": smtp_live,
        "dev_otp": None if smtp_live else otp,
    }


@router.post("/otp/verify", response_model=TokenResponse)
def verify_login_otp(payload: OtpLoginVerify, request: Request, db: Session = Depends(get_db)):
    """Authenticate an active user via email OTP and issue a tenant-scoped JWT."""
    email = payload.email.strip().lower()
    client_ip = request.client.host if request.client else "unknown"
    check_rate_limit(
        f"otp_ver:{client_ip}:{email}",
        max_attempts=15,
        window_sec=600,
        detail="Too many OTP verification attempts. Please wait a few minutes.",
    )
    record_rate_event(f"otp_ver:{client_ip}:{email}")

    user = db.scalar(select(User).where(User.email == email))
    if not user:
        raise HTTPException(status_code=404, detail="No account found for this email address.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Your account is disabled.")

    tenant = db.get(Tenant, user.tenant_id) if user.tenant_id is not None else None
    if user.tenant_id is not None and (not tenant or tenant.status == "SUSPENDED"):
        raise HTTPException(status_code=403, detail="Organization workspace is currently suspended.")

    verify_and_consume_otp(db, email=email, purpose="LOGIN", otp_code=payload.otp_code)
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        user_id=user.id,
        entity_type="User",
        entity_id=user.id,
        action="LOGIN",
        new_value={"method": "EMAIL_OTP"},
        ip_address=client_ip,
    )
    db.commit()

    token = create_access_token(user)
    return TokenResponse(access_token=token, user=_serialize_user(user, tenant, db))
