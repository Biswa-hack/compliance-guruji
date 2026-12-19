"""Tenant user management with RBAC and max_users quota enforcement."""

from __future__ import annotations

import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Tenant, User, UserInvitation, utcnow
from app.routers.auth import issue_password_reset_email
from app.schemas import UserCreate, UserInvitationCreate, UserUpdate
from app.security import TENANT_ROLES, get_current_tenant_user, hash_password, require_tenant_roles, validate_password_strength
from app.services.audit import record_audit_log
from app.services.invitations import as_utc, resolve_nature_and_role
from app.services.reminders import get_effective_email_config, send_invitation_email

router = APIRouter(prefix="/api/users", tags=["Team & RBAC"])


def _serialize_invitation(inv: UserInvitation, base_url: str) -> dict:
    effective_status = inv.status
    if effective_status == "PENDING" and as_utc(inv.expires_at) < utcnow():
        effective_status = "EXPIRED"
    return {
        "id": inv.id,
        "email": inv.email,
        "full_name": inv.full_name,
        "role": inv.role,
        "employee_nature": inv.employee_nature,
        "status": effective_status,
        "invite_token": inv.invite_token,
        "invite_link": f"{base_url}/?invite={inv.invite_token}",
        "expires_at": inv.expires_at.isoformat(),
        "accepted_at": inv.accepted_at.isoformat() if inv.accepted_at else None,
        "created_at": inv.created_at.isoformat(),
    }


@router.get("")
def list_tenant_users(
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """List users belonging strictly to the caller's tenant."""
    users = list(db.scalars(select(User).where(User.tenant_id == user.tenant_id).order_by(User.full_name)).all())
    return [
        {
            "id": u.id,
            "full_name": u.full_name,
            "email": u.email,
            "role": u.role,
            "employee_nature": u.employee_nature or u.role,
            "is_active": u.is_active,
            "created_at": u.created_at.isoformat(),
        }
        for u in users
    ]


@router.get("/invitations")
def list_invitations(
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """List workspace employee invitations for the caller's tenant."""
    cfg = get_effective_email_config(db)
    invs = list(
        db.scalars(
            select(UserInvitation)
            .where(UserInvitation.tenant_id == user.tenant_id)
            .order_by(UserInvitation.id.desc())
        ).all()
    )
    return [_serialize_invitation(inv, cfg["app_base_url"]) for inv in invs]


@router.post("/invitations", status_code=status.HTTP_201_CREATED)
def create_employee_invitation(
    payload: UserInvitationCreate,
    admin: User = Depends(require_tenant_roles("TENANT_ADMIN")),
    db: Session = Depends(get_db),
):
    """Invite an employee by email ID and employee nature; sends an OTP-verified onboarding link."""
    tid = admin.tenant_id
    assert tid is not None

    tenant = db.get(Tenant, tid)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found.")

    current_count = db.scalar(select(func.count(User.id)).where(User.tenant_id == tid)) or 0
    if current_count >= tenant.max_users:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"User quota ({tenant.max_users}) reached for your plan.",
        )

    email = payload.email.strip().lower()
    if "@" not in email or "." not in email.split("@")[-1]:
        raise HTTPException(status_code=400, detail="Please enter a valid employee email address.")

    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=400, detail="A user with this email is already registered.")

    nature, role = resolve_nature_and_role(payload.employee_nature, payload.role)
    now = utcnow()
    inv = db.scalar(
        select(UserInvitation).where(
            UserInvitation.tenant_id == tid,
            UserInvitation.email == email,
            UserInvitation.status == "PENDING",
        )
    )
    if inv is None:
        inv = UserInvitation(
            tenant_id=tid,
            email=email,
            full_name=payload.full_name.strip() if payload.full_name else None,
            role=role,
            employee_nature=nature,
            invite_token=secrets.token_urlsafe(24),
            status="PENDING",
            invited_by=admin.id,
            expires_at=now + timedelta(days=7),
        )
        db.add(inv)
        db.flush()
    else:
        inv.full_name = payload.full_name.strip() if payload.full_name else inv.full_name
        inv.role = role
        inv.employee_nature = nature
        inv.invite_token = secrets.token_urlsafe(24)
        inv.invited_by = admin.id
        inv.expires_at = now + timedelta(days=7)
        db.flush()

    delivery_status, err_msg, invite_link = send_invitation_email(
        db, tenant=tenant, invitation=inv, inviter=admin
    )
    record_audit_log(
        db,
        tenant_id=tid,
        user_id=admin.id,
        entity_type="UserInvitation",
        entity_id=inv.id,
        action="INVITE_SEND",
        new_value={"email": inv.email, "employee_nature": inv.employee_nature, "role": inv.role},
    )
    db.commit()
    db.refresh(inv)
    cfg = get_effective_email_config(db)
    data = _serialize_invitation(inv, cfg["app_base_url"])
    data["delivery_status"] = delivery_status
    data["error_message"] = err_msg
    data["invite_link"] = invite_link
    return data


@router.post("/invitations/{invitation_id}/resend")
def resend_employee_invitation(
    invitation_id: int,
    admin: User = Depends(require_tenant_roles("TENANT_ADMIN")),
    db: Session = Depends(get_db),
):
    """Refresh expiry and resend an existing pending workspace invitation."""
    inv = db.scalar(
        select(UserInvitation).where(
            UserInvitation.id == invitation_id,
            UserInvitation.tenant_id == admin.tenant_id,
        )
    )
    if not inv:
        raise HTTPException(status_code=404, detail="Invitation not found.")
    if inv.status == "ACCEPTED":
        raise HTTPException(status_code=400, detail="Invitation has already been accepted.")

    tenant = db.get(Tenant, admin.tenant_id)
    assert tenant is not None
    inv.status = "PENDING"
    inv.invite_token = secrets.token_urlsafe(24)
    inv.expires_at = utcnow() + timedelta(days=7)
    delivery_status, err_msg, invite_link = send_invitation_email(
        db, tenant=tenant, invitation=inv, inviter=admin
    )
    db.commit()
    cfg = get_effective_email_config(db)
    data = _serialize_invitation(inv, cfg["app_base_url"])
    data["delivery_status"] = delivery_status
    data["error_message"] = err_msg
    data["invite_link"] = invite_link
    return data


@router.delete("/invitations/{invitation_id}")
def revoke_employee_invitation(
    invitation_id: int,
    admin: User = Depends(require_tenant_roles("TENANT_ADMIN")),
    db: Session = Depends(get_db),
):
    """Revoke a pending workspace invitation."""
    inv = db.scalar(
        select(UserInvitation).where(
            UserInvitation.id == invitation_id,
            UserInvitation.tenant_id == admin.tenant_id,
        )
    )
    if not inv:
        raise HTTPException(status_code=404, detail="Invitation not found.")
    if inv.status == "ACCEPTED":
        raise HTTPException(status_code=400, detail="Cannot revoke an already-accepted invitation.")
    old_status = inv.status
    inv.status = "REVOKED"
    record_audit_log(
        db,
        tenant_id=admin.tenant_id,
        user_id=admin.id,
        entity_type="UserInvitation",
        entity_id=inv.id,
        action="REVOKE_INVITATION",
        old_value={"status": old_status},
        new_value={"status": "REVOKED", "email": inv.email},
    )
    db.commit()
    return {"id": inv.id, "status": inv.status}


@router.post("", status_code=status.HTTP_201_CREATED)
def invite_tenant_user(
    payload: UserCreate,
    admin: User = Depends(require_tenant_roles("TENANT_ADMIN")),
    db: Session = Depends(get_db),
):
    """Invite/create a new user inside the tenant workspace within plan max_users limit."""
    tid = admin.tenant_id
    assert tid is not None
    role = payload.role.upper()
    if role not in TENANT_ROLES:
        raise HTTPException(status_code=400, detail=f"Invalid tenant role '{role}'.")

    tenant = db.get(Tenant, tid)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found.")
    current_count = db.scalar(select(func.count(User.id)).where(User.tenant_id == tid)) or 0
    if current_count >= tenant.max_users:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"User quota ({tenant.max_users}) reached for your plan.",
        )

    email = payload.email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=400, detail="Email is already registered.")
    validate_password_strength(payload.password)

    nature, role = resolve_nature_and_role(payload.employee_nature or payload.role, payload.role)
    new_user = User(
        tenant_id=tid,
        full_name=payload.full_name.strip(),
        email=email,
        password_hash=hash_password(payload.password),
        role=role,
        employee_nature=nature,
        is_active=True,
    )
    db.add(new_user)
    db.flush()
    record_audit_log(
        db,
        tenant_id=tid,
        user_id=admin.id,
        entity_type="User",
        entity_id=new_user.id,
        action="CREATE",
        new_value={"email": new_user.email, "role": new_user.role, "employee_nature": new_user.employee_nature},
    )
    db.commit()
    db.refresh(new_user)
    return {
        "id": new_user.id,
        "full_name": new_user.full_name,
        "email": new_user.email,
        "role": new_user.role,
        "employee_nature": new_user.employee_nature or new_user.role,
        "is_active": new_user.is_active,
    }


@router.patch("/{target_user_id}")
def update_tenant_user(
    target_user_id: int,
    payload: UserUpdate,
    admin: User = Depends(require_tenant_roles("TENANT_ADMIN")),
    db: Session = Depends(get_db),
):
    """Update a user's role, employee nature, or active status within the caller's tenant."""
    target = db.scalar(select(User).where(User.id == target_user_id, User.tenant_id == admin.tenant_id))
    if not target:
        raise HTTPException(status_code=404, detail="User not found in your workspace.")

    if payload.role is not None:
        role = payload.role.upper()
        if role not in TENANT_ROLES:
            raise HTTPException(status_code=400, detail=f"Invalid tenant role '{role}'.")
        target.role = role
    if payload.employee_nature is not None:
        target.employee_nature = " ".join(payload.employee_nature.strip().split()) or target.employee_nature
    if payload.full_name is not None:
        target.full_name = payload.full_name.strip()
    if payload.is_active is not None:
        target.is_active = payload.is_active

    db.commit()
    return {
        "id": target.id,
        "full_name": target.full_name,
        "email": target.email,
        "role": target.role,
        "employee_nature": target.employee_nature or target.role,
        "is_active": target.is_active,
    }


@router.post("/{target_user_id}/send-password-reset")
def send_user_password_reset_email(
    target_user_id: int,
    request: Request,
    admin: User = Depends(require_tenant_roles("TENANT_ADMIN")),
    db: Session = Depends(get_db),
):
    """Trigger an email-only password reset link/code for a user (admins cannot set passwords directly)."""
    target = db.scalar(select(User).where(User.id == target_user_id, User.tenant_id == admin.tenant_id))
    if not target:
        raise HTTPException(status_code=404, detail="User not found in your workspace.")
    if not target.is_active:
        raise HTTPException(status_code=400, detail="Cannot send a password reset email to a disabled account.")
    client_ip = request.client.host if request.client else "unknown"
    delivery_status, _err_msg, _smtp_live = issue_password_reset_email(
        db, user=target, requested_ip=client_ip, actor_user_id=admin.id
    )
    db.commit()
    return {
        "status": "reset_email_sent",
        "email": target.email,
        "delivery_status": delivery_status,
        "message": "A password reset link and verification code were sent to the user's registered email.",
    }
