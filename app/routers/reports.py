"""Reminder runs, email logs, audit logs, and Excel/CSV/Evidence ZIP exports."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import AuditLog, EmailLog, User
from app.routers.tasks import query_enriched_tasks
from app.schemas import ReminderRunRequest
from app.security import get_current_tenant_user, get_current_user, require_roles
from app.services.audit import verify_audit_log_chain
from app.services.exports import build_evidence_zip, build_tasks_csv, build_tasks_excel
from app.services.reminders import run_reminder_engine

router = APIRouter(prefix="/api/reports", tags=["Reminders, Logs & Exports"])


@router.post("/reminders/run")
def trigger_reminders(
    payload: ReminderRunRequest | None = None,
    user: User = Depends(require_roles("SUPER_ADMIN", "TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Trigger the daily escalation digest engine (tenant-scoped for Tenant Admins/Managers)."""
    req = payload or ReminderRunRequest()
    tenant_filter = None if user.role == "SUPER_ADMIN" else user.tenant_id
    return run_reminder_engine(
        db,
        ref_date=req.run_date,
        period_slot=req.period_slot,
        tenant_id_filter=tenant_filter,
    )


@router.get("/email-logs")
def list_email_logs(
    limit: int = Query(100, ge=1, le=500),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List sent/failed reminder digests scoped to the caller's tenant (or all for Super Admin)."""
    stmt = select(EmailLog).order_by(EmailLog.id.desc()).limit(limit)
    if user.role != "SUPER_ADMIN":
        stmt = stmt.where(EmailLog.tenant_id == user.tenant_id)
    logs = list(db.scalars(stmt).all())
    return [
        {
            "id": l.id,
            "tenant_id": l.tenant_id,
            "recipient_email": l.recipient_email,
            "cc_emails": l.cc_emails,
            "task_ids": l.task_ids,
            "escalation_tier": l.escalation_tier,
            "subject": l.subject,
            "body_preview": l.body_preview,
            "delivery_status": l.delivery_status,
            "error_message": l.error_message,
            "sent_at": l.sent_at.isoformat(),
        }
        for l in logs
    ]


@router.get("/audit-logs")
def list_audit_logs(
    limit: int = Query(100, ge=1, le=500),
    entity_type: str | None = Query(None),
    action: str | None = Query(None),
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """List immutable hash-chained audit trail entries scoped strictly to the caller's tenant."""
    stmt = select(AuditLog).where(AuditLog.tenant_id == user.tenant_id)
    if entity_type:
        stmt = stmt.where(AuditLog.entity_type == entity_type.strip())
    if action:
        stmt = stmt.where(AuditLog.action == action.strip().upper())
    logs = list(db.scalars(stmt.order_by(AuditLog.id.desc()).limit(limit)).all())
    user_map = {
        u.id: u.full_name
        for u in db.scalars(select(User).where(User.tenant_id == user.tenant_id)).all()
    }
    return [
        {
            "id": l.id,
            "entity_type": l.entity_type,
            "entity_id": l.entity_id,
            "action": l.action,
            "actor_name": user_map.get(l.user_id, "System / Super Admin"),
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
def verify_tenant_audit_logs(
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Cryptographically verify that the tenant's audit log chain has not been tampered with."""
    return verify_audit_log_chain(db, tenant_id=user.tenant_id)


@router.get("/export/excel")
def export_excel(
    group_id: int | None = None,
    company_id: int | None = None,
    branch_id: int | None = None,
    category_id: int | None = None,
    status_filter: str | None = Query(None, alias="status"),
    financial_year: str | None = None,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Download filtered compliance tasks as an Excel (.xlsx) workbook."""
    tasks = query_enriched_tasks(
        db,
        tenant_id=user.tenant_id,
        group_id=group_id,
        company_id=company_id,
        branch_id=branch_id,
        category_id=category_id,
        status_filter=status_filter,
        financial_year=financial_year,
        auditor_only_completed=(user.role == "AUDITOR"),
    )
    data = build_tasks_excel(tasks)
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="compliance_report.xlsx"'},
    )


@router.get("/export/csv")
def export_csv(
    group_id: int | None = None,
    company_id: int | None = None,
    branch_id: int | None = None,
    category_id: int | None = None,
    status_filter: str | None = Query(None, alias="status"),
    financial_year: str | None = None,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Download filtered compliance tasks as CSV."""
    tasks = query_enriched_tasks(
        db,
        tenant_id=user.tenant_id,
        group_id=group_id,
        company_id=company_id,
        branch_id=branch_id,
        category_id=category_id,
        status_filter=status_filter,
        financial_year=financial_year,
        auditor_only_completed=(user.role == "AUDITOR"),
    )
    data = build_tasks_csv(tasks)
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="compliance_report.csv"'},
    )


@router.get("/export/evidence-zip")
def export_evidence_zip(
    company_id: int | None = None,
    branch_id: int | None = None,
    financial_year: str | None = None,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Download an audit-ready ZIP vault containing summary Excel and filed documents."""
    tasks = query_enriched_tasks(
        db,
        tenant_id=user.tenant_id,
        company_id=company_id,
        branch_id=branch_id,
        financial_year=financial_year,
        auditor_only_completed=(user.role == "AUDITOR"),
    )
    data = build_evidence_zip(tasks)
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="compliance_evidence_vault.zip"'},
    )
