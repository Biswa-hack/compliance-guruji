"""Enterprise customization, holidays, analytics, copilot, and time-boxed auditor passes."""

from __future__ import annotations

import secrets
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditorPass, Company, Holiday, TaskDocument, Tenant, User, utcnow
from app.routers.tasks import query_enriched_tasks
from app.schemas import AuditorPassCreate, CopilotQueryRequest, HolidayCreate, TenantSettingsUpdate
from app.security import get_current_tenant_user, require_tenant_roles
from app.services.audit import record_audit_log
from app.services.intelligence import build_executive_analytics, run_copilot_query
from app.services.invitations import as_utc
from app.services.reminders import dispatch_webhook_event, get_effective_email_config
from app.services.storage import resolve_document_path, verify_file_checksum

router = APIRouter(prefix="/api", tags=["Enterprise Settings, Analytics & Auditor Portal"])


@router.get("/settings")
def get_tenant_settings(
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Return tenant branding, escalation thresholds, timezone, and webhook settings."""
    tenant = db.get(Tenant, user.tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found.")
    return {
        "tenant_code": tenant.tenant_code,
        "organization_name": tenant.organization_name,
        "timezone": tenant.timezone,
        "brand_color": tenant.brand_color,
        "logo_data_url": tenant.logo_data_url,
        "email_footer_text": tenant.email_footer_text,
        "due_soon_days": tenant.due_soon_days,
        "stat_critical_days": tenant.stat_critical_days,
        "skip_saturdays": tenant.skip_saturdays,
        "webhook_url": tenant.webhook_url,
    }


@router.patch("/settings")
def update_tenant_settings(
    payload: TenantSettingsUpdate,
    admin: User = Depends(require_tenant_roles("TENANT_ADMIN")),
    db: Session = Depends(get_db),
):
    """Update tenant white-label branding, escalation thresholds, timezone, and webhook URL."""
    tenant = db.get(Tenant, admin.tenant_id)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found.")

    for field in [
        "organization_name",
        "timezone",
        "brand_color",
        "logo_data_url",
        "email_footer_text",
        "due_soon_days",
        "stat_critical_days",
        "skip_saturdays",
        "webhook_url",
    ]:
        val = getattr(payload, field)
        if val is not None:
            setattr(tenant, field, val.strip() if isinstance(val, str) else val)

    record_audit_log(
        db,
        tenant_id=tenant.id,
        user_id=admin.id,
        entity_type="TenantSettings",
        entity_id=tenant.id,
        action="UPDATE_SETTINGS",
        new_value={"brand_color": tenant.brand_color, "due_soon_days": tenant.due_soon_days, "timezone": tenant.timezone},
    )
    db.commit()
    return get_tenant_settings(user=admin, db=db)


@router.post("/settings/webhook-test")
def test_tenant_webhook(
    admin: User = Depends(require_tenant_roles("TENANT_ADMIN")),
    db: Session = Depends(get_db),
):
    """Send a test notification to the tenant's configured Slack/Teams/Webhook URL."""
    tenant = db.get(Tenant, admin.tenant_id)
    if not tenant or not tenant.webhook_url:
        raise HTTPException(status_code=400, detail="Configure and save a webhook URL first.")
    delivered = dispatch_webhook_event(
        tenant,
        "WEBHOOK_TEST",
        {"summary": f"Test alert triggered by {admin.email}"},
    )
    return {"delivered": delivered, "webhook_url": tenant.webhook_url}


@router.get("/settings/holidays")
def list_holidays(
    include_hidden: bool = Query(False),
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """List global national holidays plus tenant-configured holidays."""
    stmt = select(Holiday).where((Holiday.tenant_id.is_(None)) | (Holiday.tenant_id == user.tenant_id))
    if not include_hidden:
        stmt = stmt.where(Holiday.is_hidden.is_(False))
    rows = list(db.scalars(stmt.order_by(Holiday.holiday_date.asc())).all())
    return [
        {
            "id": h.id,
            "is_global": h.tenant_id is None,
            "country": h.country,
            "state": h.state,
            "holiday_date": h.holiday_date.isoformat(),
            "name": h.name,
            "is_hidden": bool(h.is_hidden),
            "hidden_reason": h.hidden_reason,
        }
        for h in rows
    ]


@router.post("/settings/holidays", status_code=status.HTTP_201_CREATED)
def create_tenant_holiday(
    payload: HolidayCreate,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Add a tenant-specific regional or corporate holiday."""
    h = Holiday(
        tenant_id=user.tenant_id,
        country=payload.country.strip(),
        state=payload.state.strip() if payload.state else None,
        holiday_date=payload.holiday_date,
        name=payload.name.strip(),
    )
    db.add(h)
    db.commit()
    db.refresh(h)
    return {
        "id": h.id,
        "is_global": False,
        "country": h.country,
        "state": h.state,
        "holiday_date": h.holiday_date.isoformat(),
        "name": h.name,
    }


@router.delete("/settings/holidays/{holiday_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tenant_holiday(
    holiday_id: int,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Hide a tenant-created holiday instead of deleting it (preserved permanently for audit trail)."""
    h = db.scalar(select(Holiday).where(Holiday.id == holiday_id, Holiday.tenant_id == user.tenant_id))
    if not h:
        raise HTTPException(status_code=404, detail="Tenant holiday not found.")
    if not h.is_hidden:
        h.is_hidden = True
        h.hidden_at = utcnow()
        h.hidden_by = user.id
        record_audit_log(
            db,
            tenant_id=user.tenant_id,
            user_id=user.id,
            entity_type="Holiday",
            entity_id=h.id,
            action="HIDE",
            old_value={"is_hidden": False, "name": h.name, "holiday_date": h.holiday_date.isoformat()},
            new_value={"is_hidden": True},
        )
        db.commit()


@router.post("/settings/holidays/{holiday_id}/restore")
def restore_tenant_holiday(
    holiday_id: int,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Restore a previously hidden tenant holiday."""
    h = db.scalar(select(Holiday).where(Holiday.id == holiday_id, Holiday.tenant_id == user.tenant_id))
    if not h:
        raise HTTPException(status_code=404, detail="Tenant holiday not found.")
    if h.is_hidden:
        h.is_hidden = False
        h.hidden_at = None
        h.hidden_by = None
        h.hidden_reason = None
        record_audit_log(
            db,
            tenant_id=user.tenant_id,
            user_id=user.id,
            entity_type="Holiday",
            entity_id=h.id,
            action="RESTORE",
            old_value={"is_hidden": True},
            new_value={"is_hidden": False, "name": h.name, "holiday_date": h.holiday_date.isoformat()},
        )
        db.commit()
    return {"id": h.id, "is_hidden": False, "name": h.name}


@router.get("/analytics/executive")
def get_executive_analytics(
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Return branch scorecards, category breakdown, slippage risk counts, and Maker workload balance."""
    return build_executive_analytics(db, user.tenant_id)


@router.post("/analytics/copilot")
def compliance_copilot(
    payload: CopilotQueryRequest,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Translate natural-language compliance questions into workspace filters or recommendations."""
    return run_copilot_query(db, user.tenant_id, payload.query)


@router.get("/audit-passes")
def list_auditor_passes(
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """List time-boxed external auditor passes created for the caller's tenant."""
    cfg = get_effective_email_config(db)
    passes = list(
        db.scalars(
            select(AuditorPass)
            .where(AuditorPass.tenant_id == user.tenant_id)
            .order_by(AuditorPass.id.desc())
        ).all()
    )
    return [
        {
            "id": p.id,
            "label": p.label,
            "token": p.token,
            "portal_url": f"{cfg['app_base_url']}/?audit={p.token}",
            "company_id": p.company_id,
            "financial_year": p.financial_year,
            "expires_at": p.expires_at.isoformat(),
            "is_revoked": p.is_revoked,
            "is_expired": as_utc(p.expires_at) < utcnow(),
        }
        for p in passes
    ]


@router.post("/audit-passes", status_code=status.HTTP_201_CREATED)
def create_auditor_pass(
    payload: AuditorPassCreate,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Generate a time-boxed read-only external auditor portal pass."""
    tid = user.tenant_id
    assert tid is not None
    if payload.company_id is not None:
        comp = db.scalar(select(Company).where(Company.id == payload.company_id, Company.tenant_id == tid))
        if not comp:
            raise HTTPException(status_code=404, detail="Company not found in your workspace.")

    cfg = get_effective_email_config(db)
    p = AuditorPass(
        tenant_id=tid,
        token=secrets.token_urlsafe(24),
        label=payload.label.strip(),
        company_id=payload.company_id,
        financial_year=payload.financial_year.strip() if payload.financial_year else None,
        expires_at=utcnow() + timedelta(days=payload.valid_days),
        created_by=user.id,
    )
    db.add(p)
    db.flush()
    record_audit_log(
        db,
        tenant_id=tid,
        user_id=user.id,
        entity_type="AuditorPass",
        entity_id=p.id,
        action="CREATE_AUDITOR_PASS",
        new_value={"label": p.label, "valid_days": payload.valid_days},
    )
    db.commit()
    db.refresh(p)
    return {
        "id": p.id,
        "label": p.label,
        "token": p.token,
        "portal_url": f"{cfg['app_base_url']}/?audit={p.token}",
        "expires_at": p.expires_at.isoformat(),
    }


@router.delete("/audit-passes/{pass_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_auditor_pass(
    pass_id: int,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Revoke an active external auditor pass."""
    p = db.scalar(select(AuditorPass).where(AuditorPass.id == pass_id, AuditorPass.tenant_id == user.tenant_id))
    if not p:
        raise HTTPException(status_code=404, detail="Auditor pass not found.")
    p.is_revoked = True
    record_audit_log(
        db,
        tenant_id=user.tenant_id,
        user_id=user.id,
        entity_type="AuditorPass",
        entity_id=p.id,
        action="REVOKE_AUDITOR_PASS",
        old_value={"is_revoked": False},
        new_value={"is_revoked": True, "label": p.label},
    )
    db.commit()


def _resolve_active_pass(db: Session, token: str) -> tuple[AuditorPass, Tenant]:
    p = db.scalar(select(AuditorPass).where(AuditorPass.token == token.strip()))
    if not p or p.is_revoked or as_utc(p.expires_at) < utcnow():
        raise HTTPException(status_code=403, detail="Auditor pass is invalid, revoked, or expired.")
    tenant = db.get(Tenant, p.tenant_id)
    if not tenant or tenant.status == "SUSPENDED":
        raise HTTPException(status_code=403, detail="Workspace is unavailable.")
    return p, tenant


@router.get("/audit-portal/{token}")
def view_audit_portal(token: str, db: Session = Depends(get_db)):
    """Read-only guest endpoint for external auditors holding a valid time-boxed pass."""
    p, tenant = _resolve_active_pass(db, token)
    tasks = query_enriched_tasks(
        db,
        tenant_id=tenant.id,
        company_id=p.company_id,
        financial_year=p.financial_year,
        auditor_only_completed=True,
    )
    return {
        "organization_name": tenant.organization_name,
        "label": p.label,
        "financial_year": p.financial_year,
        "expires_at": p.expires_at.isoformat(),
        "tasks": tasks,
    }


@router.get("/audit-portal/{token}/documents/{doc_id}/download")
def download_audit_portal_document(
    token: str,
    doc_id: int,
    inline: bool = Query(False),
    db: Session = Depends(get_db),
):
    """Download completed compliance evidence via a valid time-boxed auditor pass."""
    p, tenant = _resolve_active_pass(db, token)
    tasks = query_enriched_tasks(
        db,
        tenant_id=tenant.id,
        company_id=p.company_id,
        financial_year=p.financial_year,
        auditor_only_completed=True,
    )
    allowed_doc_ids = {d["id"] for t in tasks for d in t["documents"]}
    if doc_id not in allowed_doc_ids:
        raise HTTPException(status_code=404, detail="Document not accessible under this audit pass.")

    doc = db.scalar(select(TaskDocument).where(TaskDocument.id == doc_id, TaskDocument.tenant_id == tenant.id))
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    file_path = resolve_document_path(doc.storage_path)
    if not verify_file_checksum(file_path, doc.checksum):
        raise HTTPException(status_code=500, detail="Document checksum verification failed.")
    disposition = "inline" if inline else "attachment"
    return FileResponse(
        path=str(file_path),
        media_type=doc.mime_type,
        filename=doc.original_filename,
        headers={"Content-Disposition": f'{disposition}; filename="{doc.original_filename}"'},
    )
