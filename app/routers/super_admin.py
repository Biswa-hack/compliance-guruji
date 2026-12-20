"""SaaS Super Admin routes: tenant management, global system library, and date extensions."""

from __future__ import annotations

from datetime import timedelta
import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    AuditLog,
    Compliance,
    ComplianceCategory,
    ComplianceTask,
    PlatformEmailConfig,
    PlatformService,
    Tenant,
    TenantService,
    User,
)
from app.routers.auth import issue_password_reset_email
from app.schemas import (
    ComplianceCreate,
    ComplianceUpdate,
    GlobalDateExtensionRequest,
    PlatformEmailSettingsUpdate,
    PlatformServiceCreate,
    TenantCreate,
    TenantServiceToggleRequest,
    TenantUpdate,
    TestEmailRequest,
)
from app.security import hash_password, require_roles, validate_password_strength
from app.services.audit import get_tenant_storage_usage_bytes, record_audit_log, verify_audit_log_chain
from app.services.due_dates import adjust_management_date, compute_master_three_dates
from app.services.govt_master import sync_system_compliances
from app.services.entitlements import (
    ensure_default_tenant_subscriptions,
    ensure_platform_services,
    get_tenant_service_codes,
    get_tenant_services_detail,
)
from app.services.reminders import get_effective_email_config, normalize_smtp_password, send_test_email

router = APIRouter(prefix="/api/super-admin", tags=["SaaS Super Admin"])


@router.get("/overview")
def platform_overview(
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Return platform-wide tenant, user, task, and system compliance metrics."""
    return {
        "total_tenants": db.scalar(select(func.count(Tenant.id))) or 0,
        "active_tenants": db.scalar(select(func.count(Tenant.id)).where(Tenant.status == "ACTIVE")) or 0,
        "total_users": db.scalar(select(func.count(User.id))) or 0,
        "system_compliances": db.scalar(select(func.count(Compliance.id)).where(Compliance.is_system.is_(True))) or 0,
        "total_tasks": db.scalar(select(func.count(ComplianceTask.id))) or 0,
    }


@router.get("/tenants")
def list_tenants(
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """List all onboarded SaaS tenants with user count and storage usage."""
    tenants = list(db.scalars(select(Tenant).order_by(Tenant.id)).all())
    result = []
    for t in tenants:
        user_count = db.scalar(select(func.count(User.id)).where(User.tenant_id == t.id)) or 0
        task_count = db.scalar(select(func.count(ComplianceTask.id)).where(ComplianceTask.tenant_id == t.id)) or 0
        storage_bytes = get_tenant_storage_usage_bytes(db, t.id)
        primary_admin = db.scalar(
            select(User)
            .where(User.tenant_id == t.id, User.role == "TENANT_ADMIN", User.is_active.is_(True))
            .order_by(User.id.asc())
            .limit(1)
        )
        result.append(
            {
                "id": t.id,
                "tenant_code": t.tenant_code,
                "organization_name": t.organization_name,
                "subdomain": t.subdomain,
                "plan_tier": t.plan_tier,
                "max_users": t.max_users,
                "max_storage_mb": t.max_storage_mb,
                "timezone": t.timezone,
                "status": t.status,
                "user_count": user_count,
                "task_count": task_count,
                "storage_used_mb": round(storage_bytes / (1024 * 1024), 3),
                "subscribed_services": get_tenant_service_codes(db, t.id),
                "admin_email": primary_admin.email if primary_admin else None,
                "admin_must_change_password": bool(primary_admin.must_change_password) if primary_admin else False,
                "created_at": t.created_at.isoformat(),
            }
        )
    return result


@router.post("/tenants", status_code=status.HTTP_201_CREATED)
def create_tenant(
    payload: TenantCreate,
    request: Request,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Onboard a new client organization (tenant) and let the tenant admin set their own first password."""
    code = payload.tenant_code.strip().upper()
    subdomain = payload.subdomain.strip().lower()
    email = payload.admin_email.strip().lower()

    if db.scalar(select(Tenant.id).where((Tenant.tenant_code == code) | (Tenant.subdomain == subdomain))):
        raise HTTPException(status_code=400, detail="Tenant code or subdomain already exists.")
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(status_code=400, detail="Admin email is already registered.")

    raw_temp_pw = (payload.admin_password or "").strip()
    if raw_temp_pw:
        validate_password_strength(raw_temp_pw)
        initial_pw = raw_temp_pw
        must_change = bool(payload.force_password_reset_on_first_login)
        send_setup_email = bool(payload.send_password_setup_email)
    else:
        # Passwordless onboarding: Super Admin never knows the tenant admin's password.
        initial_pw = secrets.token_urlsafe(32)
        must_change = True
        send_setup_email = True

    tenant = Tenant(
        tenant_code=code,
        organization_name=payload.organization_name.strip(),
        subdomain=subdomain,
        plan_tier=payload.plan_tier.upper(),
        max_users=payload.max_users,
        max_storage_mb=payload.max_storage_mb,
        timezone=payload.timezone,
        status=payload.status.upper(),
    )
    db.add(tenant)
    db.flush()

    tenant_admin = User(
        tenant_id=tenant.id,
        full_name=payload.admin_full_name.strip(),
        email=email,
        password_hash=hash_password(initial_pw),
        role="TENANT_ADMIN",
        is_active=True,
        must_change_password=must_change,
    )
    db.add(tenant_admin)
    db.flush()
    ensure_default_tenant_subscriptions(db, tenant.id)

    delivery_status: str | None = None
    client_ip = request.client.host if request.client else "unknown"
    if send_setup_email:
        delivery_status, _err_msg, _smtp_live = issue_password_reset_email(
            db,
            user=tenant_admin,
            requested_ip=client_ip,
            actor_user_id=admin.id,
            ttl_minutes=1440,
            is_onboarding=True,
        )

    record_audit_log(
        db,
        tenant_id=tenant.id,
        user_id=admin.id,
        entity_type="Tenant",
        entity_id=tenant.id,
        action="ONBOARD_TENANT",
        new_value={
            "tenant_code": tenant.tenant_code,
            "organization_name": tenant.organization_name,
            "admin_must_change_password": must_change,
            "password_setup_email_sent": send_setup_email,
        },
        ip_address=client_ip,
    )
    db.commit()
    db.refresh(tenant)
    return {
        "id": tenant.id,
        "tenant_code": tenant.tenant_code,
        "organization_name": tenant.organization_name,
        "subdomain": tenant.subdomain,
        "status": tenant.status,
        "admin_email": tenant_admin.email,
        "admin_must_change_password": must_change,
        "password_setup_email_sent": send_setup_email,
        "password_setup_delivery_status": delivery_status,
    }


@router.post("/tenants/{tenant_id}/send-admin-reset")
def send_tenant_admin_password_reset(
    tenant_id: int,
    request: Request,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Send a 24-hour password setup/reset link and code to a tenant's primary TENANT_ADMIN."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found.")
    primary_admin = db.scalar(
        select(User)
        .where(User.tenant_id == tenant.id, User.role == "TENANT_ADMIN", User.is_active.is_(True))
        .order_by(User.id.asc())
        .limit(1)
    )
    if not primary_admin:
        raise HTTPException(status_code=404, detail="No active TENANT_ADMIN found for this tenant.")

    client_ip = request.client.host if request.client else "unknown"
    delivery_status, _err_msg, _smtp_live = issue_password_reset_email(
        db,
        user=primary_admin,
        requested_ip=client_ip,
        actor_user_id=admin.id,
        ttl_minutes=1440,
    )
    db.commit()
    return {
        "status": "reset_email_sent",
        "tenant_id": tenant.id,
        "admin_email": primary_admin.email,
        "delivery_status": delivery_status,
        "message": "A 24-hour password setup/reset link and verification code were sent to the tenant admin's email.",
    }


@router.patch("/tenants/{tenant_id}")
def update_tenant(
    tenant_id: int,
    payload: TenantUpdate,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Update tenant status, plan tier, or user/storage quotas."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found.")

    old_val = {"status": tenant.status, "plan_tier": tenant.plan_tier, "max_users": tenant.max_users, "max_storage_mb": tenant.max_storage_mb}
    for field in ["organization_name", "plan_tier", "max_users", "max_storage_mb", "timezone", "status"]:
        val = getattr(payload, field)
        if val is not None:
            setattr(tenant, field, val.upper() if field in {"plan_tier", "status"} else val)

    record_audit_log(
        db,
        tenant_id=tenant.id,
        user_id=admin.id,
        entity_type="Tenant",
        entity_id=tenant.id,
        action="UPDATE_TENANT",
        old_value=old_val,
        new_value={"status": tenant.status, "plan_tier": tenant.plan_tier, "max_users": tenant.max_users, "max_storage_mb": tenant.max_storage_mb},
    )
    db.commit()
    return {"id": tenant.id, "status": tenant.status, "plan_tier": tenant.plan_tier, "max_users": tenant.max_users, "max_storage_mb": tenant.max_storage_mb}


@router.get("/system-compliances")
def list_system_compliances(
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """List all global system-managed compliance templates."""
    rows = list(
        db.execute(
            select(Compliance, ComplianceCategory.name)
            .join(ComplianceCategory, ComplianceCategory.id == Compliance.category_id)
            .where(Compliance.is_system.is_(True))
            .order_by(Compliance.compliance_code)
        ).all()
    )
    return [
        {
            "id": c.id,
            "compliance_code": c.compliance_code,
            "title": c.title,
            "category_id": c.category_id,
            "category_name": cat_name,
            "jurisdiction": c.jurisdiction,
            "frequency": c.frequency,
            "due_date_rule": c.due_date_rule,
            "default_buffer_days": c.default_buffer_days,
            **compute_master_three_dates(c),
            "governing_act": c.governing_act,
            "description": c.description,
            "checklist_template": c.checklist_template or [],
            "is_active": c.is_active,
        }
        for c, cat_name in rows
    ]


@router.post("/system-compliances/sync-govt")
def sync_govt_compliance_master(
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Sync all global system compliances with the latest official 2026-27 Indian Govt dates & extensions."""
    synced = sync_system_compliances(db)
    record_audit_log(
        db,
        tenant_id=None,
        user_id=admin.id,
        entity_type="SystemCompliance",
        entity_id=0,
        action="SYNC_GOVT_MASTER",
        new_value={"total_system_compliances": len(synced)},
    )
    db.commit()
    return {"status": "ok", "total_system_compliances": len(synced)}


@router.post("/system-compliances", status_code=status.HTTP_201_CREATED)
def create_system_compliance(
    payload: ComplianceCreate,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Add a new global system compliance event to the platform library."""
    code = payload.compliance_code.strip().upper()
    exists = db.scalar(select(Compliance.id).where(Compliance.is_system.is_(True), Compliance.compliance_code == code))
    if exists:
        raise HTTPException(status_code=400, detail="System compliance code already exists.")

    cat = db.get(ComplianceCategory, payload.category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="Compliance category not found.")

    comp = Compliance(
        tenant_id=None,
        is_system=True,
        compliance_code=code,
        title=payload.title.strip(),
        category_id=payload.category_id,
        jurisdiction=payload.jurisdiction,
        frequency=payload.frequency.upper(),
        due_date_rule=payload.due_date_rule,
        default_buffer_days=payload.default_buffer_days,
        extended_due_date=payload.extended_due_date,
        extension_circular_ref=payload.extension_circular_ref.strip() if payload.extension_circular_ref else None,
        governing_act=payload.governing_act,
        description=payload.description,
        checklist_template=[s.strip() for s in payload.checklist_template if s.strip()],
    )
    db.add(comp)
    db.flush()
    record_audit_log(
        db,
        tenant_id=None,
        user_id=admin.id,
        entity_type="SystemCompliance",
        entity_id=comp.id,
        action="CREATE",
        new_value={"compliance_code": comp.compliance_code, "title": comp.title},
    )
    db.commit()
    db.refresh(comp)
    return {"id": comp.id, "compliance_code": comp.compliance_code, "title": comp.title, "is_system": True}


@router.patch("/system-compliances/{compliance_id}")
def update_system_compliance(
    compliance_id: int,
    payload: ComplianceUpdate,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Update a global system compliance definition."""
    comp = db.get(Compliance, compliance_id)
    if not comp or not comp.is_system:
        raise HTTPException(status_code=404, detail="System compliance not found.")

    for field in ["title", "category_id", "jurisdiction", "frequency", "due_date_rule", "default_buffer_days", "extended_due_date", "extension_circular_ref", "governing_act", "description", "is_active"]:
        val = getattr(payload, field)
        if val is not None:
            setattr(comp, field, val.upper() if field == "frequency" else val)
    if payload.clear_extension:
        comp.extended_due_date = None
        comp.extension_circular_ref = None

    record_audit_log(
        db,
        tenant_id=None,
        user_id=admin.id,
        entity_type="SystemCompliance",
        entity_id=comp.id,
        action="UPDATE",
        new_value={"title": comp.title, "due_date_rule": comp.due_date_rule},
    )
    db.commit()
    return {"id": comp.id, "compliance_code": comp.compliance_code, "title": comp.title}


@router.post("/push-date-extension")
def push_global_date_extension(
    payload: GlobalDateExtensionRequest,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Push a government extended due date to all open non-overridden tasks while preserving statutory_due_date."""
    comp = db.get(Compliance, payload.compliance_id)
    if not comp or not comp.is_system:
        raise HTTPException(status_code=404, detail="System compliance not found.")
    target_ext_date = payload.extended_due_date or payload.new_statutory_due_date
    if target_ext_date is None and payload.extend_days is None:
        raise HTTPException(status_code=400, detail="Provide either extended_due_date (or new_statutory_due_date) or extend_days.")

    query = select(ComplianceTask).where(
        ComplianceTask.compliance_id == comp.id,
        ComplianceTask.status.notin_(["COMPLETED", "NOT_APPLICABLE"]),
        ComplianceTask.is_date_overridden.is_(False),
    )
    if payload.from_date is not None:
        query = query.where(ComplianceTask.statutory_due_date >= payload.from_date)

    tasks = list(db.scalars(query).all())
    updated_count = 0
    for t in tasks:
        base_stat = t.statutory_due_date
        prev_eff = t.extended_due_date or base_stat
        if target_ext_date is not None:
            new_ext = target_ext_date
        else:
            new_ext = prev_eff + timedelta(days=payload.extend_days or 0)

        t.extended_due_date = new_ext
        if payload.extension_circular_ref is not None:
            t.extension_circular_ref = payload.extension_circular_ref.strip() or None
        if payload.adjust_management_due:
            buffer_days = max((prev_eff - t.management_due_date).days, 0)
            t.management_due_date = adjust_management_date(new_ext, buffer_days)
        updated_count += 1

    # Also update master record's extended_due_date when an explicit date is provided
    if target_ext_date is not None:
        comp.extended_due_date = target_ext_date
    if payload.extension_circular_ref is not None:
        comp.extension_circular_ref = payload.extension_circular_ref.strip() or None

    record_audit_log(
        db,
        tenant_id=None,
        user_id=admin.id,
        entity_type="SystemCompliance",
        entity_id=comp.id,
        action="PUSH_GLOBAL_DATE_EXTENSION",
        new_value={
            "compliance_code": comp.compliance_code,
            "tasks_updated": updated_count,
            "extended_due_date": target_ext_date.isoformat() if target_ext_date else None,
            "extension_circular_ref": payload.extension_circular_ref,
            "extend_days": payload.extend_days,
        },
    )
    db.commit()
    return {
        "compliance_code": comp.compliance_code,
        "tasks_updated": updated_count,
        "extended_due_date": target_ext_date.isoformat() if target_ext_date else None,
    }


def _masked_email_config(db: Session) -> dict:
    cfg = get_effective_email_config(db)
    cfg.pop("smtp_password", None)
    return cfg


@router.get("/email-settings")
def get_email_settings(
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Return platform automated email & SMTP configuration (with password masked)."""
    return _masked_email_config(db)


@router.put("/email-settings")
def update_email_settings(
    payload: PlatformEmailSettingsUpdate,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Save platform-wide sender email and SMTP configuration for automated email floating."""
    row = db.scalar(select(PlatformEmailConfig).order_by(PlatformEmailConfig.id.asc()))
    if row is None:
        row = PlatformEmailConfig()
        db.add(row)

    row.from_email = payload.from_email.strip()
    row.from_name = payload.from_name.strip()
    row.reply_to_email = payload.reply_to_email.strip() if payload.reply_to_email else None
    row.smtp_host = payload.smtp_host.strip()
    row.smtp_port = payload.smtp_port
    row.smtp_user = payload.smtp_user.strip()
    if payload.clear_password:
        row.smtp_password = ""
    elif payload.smtp_password is not None and payload.smtp_password.strip():
        row.smtp_password = normalize_smtp_password(row.smtp_host, payload.smtp_password.strip())
    row.smtp_use_tls = payload.smtp_use_tls
    row.smtp_use_ssl = payload.smtp_use_ssl
    row.app_base_url = payload.app_base_url.strip().rstrip("/")
    row.is_enabled = payload.is_enabled
    row.updated_by = admin.id

    db.flush()
    record_audit_log(
        db,
        tenant_id=None,
        user_id=admin.id,
        entity_type="PlatformEmailConfig",
        entity_id=row.id,
        action="UPDATE_EMAIL_SETTINGS",
        new_value={
            "from_email": row.from_email,
            "smtp_host": row.smtp_host,
            "smtp_port": row.smtp_port,
            "is_enabled": row.is_enabled,
        },
    )
    db.commit()
    return _masked_email_config(db)


@router.post("/email-settings/test")
def test_email_settings(
    payload: TestEmailRequest,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Dispatch a test email using the active platform email configuration."""
    return send_test_email(db, to_email=payload.to_email, requested_by=admin)


# =============================================================================
# Portal Service Catalog & Tenant Subscription Control
# =============================================================================


@router.get("/services")
def list_platform_services(
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """List all portal services/modules with count of subscribed tenants."""
    ensure_platform_services(db)
    db.commit()
    services = list(db.scalars(select(PlatformService).order_by(PlatformService.sort_order)).all())
    result = []
    for svc in services:
        sub_count = db.scalar(
            select(func.count(TenantService.id)).where(
                TenantService.service_code == svc.service_code,
                TenantService.is_enabled.is_(True),
            )
        ) or 0
        result.append(
            {
                "id": svc.id,
                "service_code": svc.service_code,
                "name": svc.name,
                "short_name": svc.short_name,
                "description": svc.description,
                "category": svc.category,
                "status": svc.status,
                "is_default_enabled": svc.is_default_enabled,
                "sort_order": svc.sort_order,
                "subscribed_tenant_count": int(sub_count),
            }
        )
    return result


@router.post("/services", status_code=status.HTTP_201_CREATED)
def create_platform_service(
    payload: PlatformServiceCreate,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Register a new portal service/module (e.g., GST Return Automation, TDS Return Automation)."""
    code = payload.service_code.strip().upper().replace(" ", "_")
    if db.scalar(select(PlatformService.id).where(PlatformService.service_code == code)):
        raise HTTPException(status_code=400, detail="Service code already exists.")

    valid_statuses = {"ACTIVE", "BETA", "COMING_SOON"}
    st = payload.status.upper()
    if st not in valid_statuses:
        raise HTTPException(status_code=400, detail=f"Status must be one of {sorted(valid_statuses)}.")

    svc = PlatformService(
        service_code=code,
        name=payload.name.strip(),
        short_name=payload.short_name.strip(),
        description=payload.description,
        category=payload.category.strip(),
        status=st,
        is_default_enabled=payload.is_default_enabled,
        sort_order=payload.sort_order,
    )
    db.add(svc)
    db.flush()
    record_audit_log(
        db,
        tenant_id=None,
        user_id=admin.id,
        entity_type="PlatformService",
        entity_id=svc.id,
        action="CREATE",
        new_value={"service_code": svc.service_code, "name": svc.name, "status": svc.status},
    )
    db.commit()
    return {"id": svc.id, "service_code": svc.service_code, "name": svc.name, "status": svc.status}


@router.get("/tenants/{tenant_id}/services")
def get_tenant_services(
    tenant_id: int,
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Return full service catalog annotated with the specified tenant's subscription status."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found.")
    return get_tenant_services_detail(db, tenant.id)


@router.put("/tenants/{tenant_id}/services/{service_code}")
def update_tenant_service_subscription(
    tenant_id: int,
    service_code: str,
    payload: TenantServiceToggleRequest,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Enable, disable, or update validity/plan tier for a tenant's portal service subscription."""
    tenant = db.get(Tenant, tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found.")

    ensure_platform_services(db)
    code = service_code.strip().upper()
    svc = db.scalar(select(PlatformService).where(PlatformService.service_code == code))
    if not svc:
        raise HTTPException(status_code=404, detail=f"Platform service '{code}' not found.")

    if payload.is_enabled and svc.status == "COMING_SOON":
        raise HTTPException(
            status_code=400,
            detail=f"Service '{svc.name}' is marked COMING_SOON and cannot be activated yet.",
        )

    sub = db.scalar(
        select(TenantService).where(
            TenantService.tenant_id == tenant.id,
            TenantService.service_code == code,
        )
    )
    old_val = {"is_enabled": sub.is_enabled, "plan_tier": sub.plan_tier} if sub else None
    if not sub:
        sub = TenantService(
            tenant_id=tenant.id,
            service_code=code,
            is_enabled=payload.is_enabled,
            plan_tier=payload.plan_tier.upper(),
            valid_from=payload.valid_from,
            valid_until=payload.valid_until,
            subscribed_by=admin.id,
            notes=payload.notes,
        )
        db.add(sub)
    else:
        sub.is_enabled = payload.is_enabled
        sub.plan_tier = payload.plan_tier.upper()
        sub.valid_from = payload.valid_from
        sub.valid_until = payload.valid_until
        sub.subscribed_by = admin.id
        sub.notes = payload.notes

    db.flush()
    record_audit_log(
        db,
        tenant_id=tenant.id,
        user_id=admin.id,
        entity_type="TenantService",
        entity_id=sub.id,
        action="UPDATE_SUBSCRIPTION",
        old_value=old_val,
        new_value={"service_code": code, "is_enabled": sub.is_enabled, "plan_tier": sub.plan_tier},
    )
    db.commit()
    return {
        "tenant_id": tenant.id,
        "service_code": code,
        "is_enabled": sub.is_enabled,
        "plan_tier": sub.plan_tier,
        "valid_from": sub.valid_from.isoformat() if sub.valid_from else None,
        "valid_until": sub.valid_until.isoformat() if sub.valid_until else None,
    }


@router.get("/audit-logs")
def list_platform_audit_logs(
    tenant_id: int | None = Query(None),
    limit: int = Query(150, ge=1, le=500),
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """List immutable hash-chained audit logs for platform scope or a selected tenant."""
    stmt = select(AuditLog).order_by(AuditLog.id.desc()).limit(limit)
    if tenant_id is not None:
        stmt = stmt.where(AuditLog.tenant_id == tenant_id)
    logs = list(db.scalars(stmt).all())
    user_map = {u.id: u.full_name for u in db.scalars(select(User)).all()}
    return [
        {
            "id": l.id,
            "tenant_id": l.tenant_id,
            "entity_type": l.entity_type,
            "entity_id": l.entity_id,
            "action": l.action,
            "actor_name": user_map.get(l.user_id, "System"),
            "ip_address": l.ip_address,
            "old_value": l.old_value,
            "new_value": l.new_value,
            "prev_hash": l.prev_hash,
            "entry_hash": l.entry_hash,
            "created_at": l.created_at.isoformat(),
        }
        for l in logs
    ]


@router.get("/audit-logs/verify")
def verify_platform_audit_logs(
    tenant_id: int | None = Query(None),
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Cryptographically verify the hash chain for the platform scope or a specific tenant."""
    return verify_audit_log_chain(db, tenant_id=tenant_id)


@router.post("/users/{target_user_id}/send-password-reset")
def super_admin_send_password_reset(
    target_user_id: int,
    request: Request,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Send an email-only password reset link/code to any user (no direct password override)."""
    target = db.get(User, target_user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found.")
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
