"""Platform service catalog and per-tenant subscription entitlement helpers."""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import PlatformService, Tenant, TenantService, User
from app.security import get_current_tenant_user

# Authoritative catalog of portal modules/services.
# Adding a new future service (e.g., GST Return Automation, TDS Return Automation)
# only requires registering it here and building its router/UI.
DEFAULT_PLATFORM_SERVICES: list[dict[str, Any]] = [
    {
        "service_code": "COMPLIANCE_TRACKER",
        "name": "Compliance Tracker",
        "short_name": "Compliance",
        "description": "Multi-entity statutory & internal compliance calendar, dual due dates, maker-checker workflow, evidence vault, and automated escalation emails.",
        "category": "Core Compliance",
        "status": "ACTIVE",
        "is_default_enabled": True,
        "sort_order": 1,
    },
    {
        "service_code": "LISTED_RPT",
        "name": "Listed Company RPT Tracker",
        "short_name": "RPT Tracker",
        "description": "SEBI LODR Reg 23 / Companies Act Sec 188 Related Party Transaction approval hierarchy, omnibus limit tracking, actual transaction register, non-compliance tracker, and Reg 23(9) disclosures.",
        "category": "Listed Governance",
        "status": "ACTIVE",
        "is_default_enabled": False,
        "sort_order": 2,
    },
    {
        "service_code": "GST_AUTOMATION",
        "name": "GST Return Automation",
        "short_name": "GST Returns",
        "description": "Automated GSTR-1 / GSTR-2B reconciliation, ITC validation, GSTR-3B preparation, and return filing automation. (Upcoming service)",
        "category": "Tax Automation",
        "status": "COMING_SOON",
        "is_default_enabled": False,
        "sort_order": 3,
    },
    {
        "service_code": "TDS_AUTOMATION",
        "name": "TDS Return Automation",
        "short_name": "TDS Returns",
        "description": "Automated TDS computation, Challan 281 reconciliation, Form 24Q/26Q/27Q preparation, and Form 16/16A distribution. (Upcoming service)",
        "category": "Tax Automation",
        "status": "COMING_SOON",
        "is_default_enabled": False,
        "sort_order": 4,
    },
]


def ensure_platform_services(db: Session) -> dict[str, PlatformService]:
    """Idempotently seed/sync the global platform service catalog."""
    existing = {
        s.service_code: s
        for s in db.scalars(select(PlatformService)).all()
    }
    changed = False
    for spec in DEFAULT_PLATFORM_SERVICES:
        code = spec["service_code"]
        if code not in existing:
            svc = PlatformService(**spec)
            db.add(svc)
            existing[code] = svc
            changed = True
    if changed:
        db.flush()
    return existing


def ensure_default_tenant_subscriptions(db: Session, tenant_id: int, default_codes: list[str] | None = None) -> None:
    """Ensure a tenant has subscription records for default services (existing DB upgrade-safe)."""
    catalog = ensure_platform_services(db)
    existing_codes = {
        ts.service_code
        for ts in db.scalars(select(TenantService).where(TenantService.tenant_id == tenant_id)).all()
    }
    if existing_codes:
        return
    target_codes = default_codes or [
        code for code, svc in catalog.items() if svc.is_default_enabled and svc.status == "ACTIVE"
    ]
    for code in target_codes:
        if code in catalog:
            db.add(
                TenantService(
                    tenant_id=tenant_id,
                    service_code=code,
                    is_enabled=True,
                    plan_tier="STANDARD",
                    valid_from=date.today(),
                )
            )
    db.flush()


def is_tenant_service_active(db: Session, tenant_id: int, service_code: str) -> bool:
    """Return True if tenant has an active, non-expired subscription to service_code."""
    svc = db.scalar(select(PlatformService).where(PlatformService.service_code == service_code))
    if not svc or svc.status == "COMING_SOON":
        return False

    sub = db.scalar(
        select(TenantService).where(
            TenantService.tenant_id == tenant_id,
            TenantService.service_code == service_code,
        )
    )
    if not sub or not sub.is_enabled:
        return False

    today = date.today()
    if sub.valid_from and sub.valid_from > today:
        return False
    if sub.valid_until and sub.valid_until < today:
        return False
    return True


def get_tenant_service_codes(db: Session, tenant_id: int | None) -> list[str]:
    """Return list of currently active subscribed service codes for a tenant."""
    if tenant_id is None:
        return []
    ensure_platform_services(db)
    # Backward compatibility: if an existing tenant has no rows at all, auto-enable default core service.
    any_row = db.scalar(select(TenantService.id).where(TenantService.tenant_id == tenant_id).limit(1))
    if any_row is None:
        ensure_default_tenant_subscriptions(db, tenant_id)
        db.commit()

    rows = list(
        db.execute(
            select(TenantService, PlatformService)
            .join(PlatformService, PlatformService.service_code == TenantService.service_code)
            .where(TenantService.tenant_id == tenant_id)
            .order_by(PlatformService.sort_order)
        ).all()
    )
    today = date.today()
    active: list[str] = []
    for sub, svc in rows:
        if svc.status == "COMING_SOON" or not sub.is_enabled:
            continue
        if sub.valid_from and sub.valid_from > today:
            continue
        if sub.valid_until and sub.valid_until < today:
            continue
        active.append(sub.service_code)
    return active


def get_tenant_services_detail(db: Session, tenant_id: int) -> list[dict[str, Any]]:
    """Return full platform service catalog annotated with the tenant's subscription state."""
    catalog_rows = list(db.scalars(select(PlatformService).order_by(PlatformService.sort_order)).all())
    if not catalog_rows:
        ensure_platform_services(db)
        db.commit()
        catalog_rows = list(db.scalars(select(PlatformService).order_by(PlatformService.sort_order)).all())

    subs = {
        s.service_code: s
        for s in db.scalars(select(TenantService).where(TenantService.tenant_id == tenant_id)).all()
    }
    today = date.today()
    result: list[dict[str, Any]] = []
    for svc in catalog_rows:
        sub = subs.get(svc.service_code)
        effective_enabled = False
        if sub and sub.is_enabled and svc.status != "COMING_SOON":
            if (not sub.valid_from or sub.valid_from <= today) and (not sub.valid_until or sub.valid_until >= today):
                effective_enabled = True
        result.append(
            {
                "service_code": svc.service_code,
                "name": svc.name,
                "short_name": svc.short_name,
                "description": svc.description,
                "category": svc.category,
                "catalog_status": svc.status,
                "is_default_enabled": svc.is_default_enabled,
                "is_subscribed": bool(sub and sub.is_enabled),
                "is_active": effective_enabled,
                "plan_tier": sub.plan_tier if sub else None,
                "valid_from": sub.valid_from.isoformat() if sub and sub.valid_from else None,
                "valid_until": sub.valid_until.isoformat() if sub and sub.valid_until else None,
                "notes": sub.notes if sub else None,
            }
        )
    return result


def require_tenant_service(service_code: str):
    """FastAPI dependency enforcing that the caller's tenant subscribes to service_code."""

    def _checker(
        user: User = Depends(get_current_tenant_user),
        db: Session = Depends(get_db),
    ) -> User:
        assert user.tenant_id is not None
        ensure_platform_services(db)
        if not is_tenant_service_active(db, user.tenant_id, service_code):
            svc = db.scalar(select(PlatformService).where(PlatformService.service_code == service_code))
            label = svc.name if svc else service_code
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Service '{label}' is not enabled for your organization. Contact your SaaS administrator to subscribe.",
            )
        return user

    return _checker
