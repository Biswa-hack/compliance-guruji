"""Compliance task CRUD, KPI aggregations, multi-employee assignment, and completion gate."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.models import (
    Branch,
    Company,
    Compliance,
    ComplianceCategory,
    ComplianceTask,
    Group,
    TaskAssignment,
    TaskDocument,
    Tenant,
    User,
)
from app.schemas import AssignmentInput, BulkTaskActionRequest, TaskCreate, TaskRejectRequest, TaskUpdate
from app.security import get_current_tenant_user, require_tenant_roles
from app.services.audit import record_audit_log
from app.services.due_dates import next_task_code
from app.services.intelligence import compute_branch_lead_stats, compute_task_slippage_risk
from app.services.reminders import (
    determine_escalation_tier,
    dispatch_webhook_event,
    send_completion_confirmation,
    send_rejection_notification,
    tenant_today,
)

router = APIRouter(prefix="/api/tasks", tags=["Compliance Tasks"])

VALID_STATUSES = {"PENDING", "IN_PROGRESS", "PENDING_REVIEW", "COMPLETED", "NOT_APPLICABLE"}
VALID_ASSIGNMENT_ROLES = {"MAKER", "CHECKER", "ESCALATION_CC"}
COMPLETION_EVIDENCE_TYPES = {"FILED_RETURN", "CHALLAN", "RECEIPT"}


def _validate_and_replace_assignments(
    db: Session,
    *,
    tenant_id: int,
    task: ComplianceTask,
    assignments: list[AssignmentInput],
) -> None:
    user_ids = {a.user_id for a in assignments}
    if user_ids:
        valid_ids = set(db.scalars(select(User.id).where(User.tenant_id == tenant_id, User.id.in_(user_ids))).all())
        if valid_ids != user_ids:
            raise HTTPException(status_code=400, detail="All assigned users must belong to your tenant workspace.")

    existing_rows = list(db.scalars(select(TaskAssignment).where(TaskAssignment.task_id == task.id)).all())
    existing_by_key = {(row.user_id, row.assignment_role): row for row in existing_rows}
    now = datetime.now(timezone.utc)
    seen: set[tuple[int, str]] = set()
    for a in assignments:
        role = a.assignment_role.upper()
        if role not in VALID_ASSIGNMENT_ROLES:
            raise HTTPException(status_code=400, detail=f"Invalid assignment role '{role}'.")
        key = (a.user_id, role)
        if key in seen:
            continue
        seen.add(key)
        existing = existing_by_key.get(key)
        if existing is not None:
            if existing.is_hidden:
                existing.is_hidden = False
                existing.hidden_at = None
                existing.hidden_by = None
                existing.hidden_reason = None
        else:
            db.add(
                TaskAssignment(
                    tenant_id=tenant_id,
                    task_id=task.id,
                    user_id=a.user_id,
                    assignment_role=role,
                )
            )
    for key, row in existing_by_key.items():
        if key not in seen and not row.is_hidden:
            row.is_hidden = True
            row.hidden_at = now
            row.hidden_reason = "Replaced by task assignment update"


def query_enriched_tasks(
    db: Session,
    *,
    tenant_id: int,
    group_id: int | None = None,
    company_id: int | None = None,
    branch_id: int | None = None,
    category_id: int | None = None,
    frequency: str | None = None,
    status_filter: str | None = None,
    assigned_user_id: int | None = None,
    due_from: date | None = None,
    due_to: date | None = None,
    financial_year: str | None = None,
    search: str | None = None,
    auditor_only_completed: bool = False,
    include_hidden_docs: bool = False,
) -> list[dict[str, Any]]:
    """Query tenant tasks with full entity hierarchy, assignments, documents, and escalation tier."""
    stmt = (
        select(
            ComplianceTask,
            Compliance,
            ComplianceCategory.name,
            Branch,
            Company,
            Group,
        )
        .join(Compliance, Compliance.id == ComplianceTask.compliance_id)
        .join(ComplianceCategory, ComplianceCategory.id == Compliance.category_id)
        .join(Branch, Branch.id == ComplianceTask.branch_id)
        .join(Company, Company.id == Branch.company_id)
        .join(Group, Group.id == Company.group_id)
        .options(
            selectinload(ComplianceTask.assignments),
            selectinload(ComplianceTask.documents),
        )
        .where(ComplianceTask.tenant_id == tenant_id)
    )

    if auditor_only_completed:
        stmt = stmt.where(ComplianceTask.status == "COMPLETED")
    elif status_filter:
        stmt = stmt.where(ComplianceTask.status == status_filter.upper())

    if group_id is not None:
        stmt = stmt.where(Group.id == group_id)
    if company_id is not None:
        stmt = stmt.where(Company.id == company_id)
    if branch_id is not None:
        stmt = stmt.where(Branch.id == branch_id)
    if category_id is not None:
        stmt = stmt.where(Compliance.category_id == category_id)
    if frequency:
        stmt = stmt.where(Compliance.frequency == frequency.upper())
    if due_from is not None:
        stmt = stmt.where(ComplianceTask.statutory_due_date >= due_from)
    if due_to is not None:
        stmt = stmt.where(ComplianceTask.statutory_due_date <= due_to)
    if financial_year:
        # Expect format like FY26-27 -> Apr 2026 to Mar 2027
        cleaned = financial_year.upper().replace("FY", "").strip()
        if "-" in cleaned:
            start_yy = cleaned.split("-")[0]
            start_year = 2000 + int(start_yy) if len(start_yy) == 2 else int(start_yy)
            stmt = stmt.where(
                ComplianceTask.statutory_due_date >= date(start_year, 4, 1),
                ComplianceTask.statutory_due_date <= date(start_year + 1, 3, 31),
            )

    rows = list(db.execute(stmt.order_by(ComplianceTask.statutory_due_date.asc(), ComplianceTask.id.asc())).all())
    tenant_users = {
        u.id: {
            "id": u.id,
            "full_name": u.full_name,
            "email": u.email,
            "role": u.role,
            "employee_nature": u.employee_nature or u.role,
        }
        for u in db.scalars(select(User).where(User.tenant_id == tenant_id)).all()
    }

    tenant = db.get(Tenant, tenant_id)
    today = tenant_today(tenant)
    due_soon_days = tenant.due_soon_days if tenant else 5
    stat_critical_days = tenant.stat_critical_days if tenant else 2
    branch_lead_stats = compute_branch_lead_stats([t for t, *_ in rows])
    search_lower = search.strip().lower() if search else None
    results: list[dict[str, Any]] = []

    for task, comp, cat_name, branch, company, group in rows:
        active_assignments = [a for a in task.assignments if not getattr(a, "is_hidden", False)]
        if assigned_user_id is not None:
            if not any(a.user_id == assigned_user_id for a in active_assignments):
                continue

        if search_lower:
            haystack = f"{task.task_code} {comp.compliance_code} {comp.title} {branch.name} {company.name} {task.period_label}".lower()
            if search_lower not in haystack:
                continue

        tier_key = None
        tier_label = None
        tier_color = "#059669" if task.status == "COMPLETED" else "#64748b"
        if task.status not in {"COMPLETED", "NOT_APPLICABLE"}:
            eff_stat = task.extended_due_date or task.statutory_due_date
            days_to_mgmt = (task.management_due_date - today).days
            days_to_stat = (eff_stat - today).days
            tier_info = determine_escalation_tier(
                days_to_mgmt,
                days_to_stat,
                due_soon_days=due_soon_days,
                stat_critical_days=stat_critical_days,
            )
            if tier_info:
                tier_key, tier_label, tier_color, _ = tier_info

        slippage_risk, risk_reason = compute_task_slippage_risk(
            task, today=today, branch_avg_lead=branch_lead_stats
        )

        makers = [tenant_users[a.user_id] for a in active_assignments if a.assignment_role == "MAKER" and a.user_id in tenant_users]
        checkers = [tenant_users[a.user_id] for a in active_assignments if a.assignment_role == "CHECKER" and a.user_id in tenant_users]
        escalation_cc = [tenant_users[a.user_id] for a in active_assignments if a.assignment_role == "ESCALATION_CC" and a.user_id in tenant_users]

        docs = [
            {
                "id": d.id,
                "doc_type": d.doc_type,
                "original_filename": d.original_filename,
                "storage_path": d.storage_path,
                "mime_type": d.mime_type,
                "file_size_bytes": d.file_size_bytes,
                "version": d.version,
                "checksum": d.checksum,
                "is_hidden": bool(getattr(d, "is_hidden", False)),
                "hidden_reason": getattr(d, "hidden_reason", None),
                "uploaded_by": d.uploaded_by,
                "uploaded_at": d.uploaded_at.isoformat(),
            }
            for d in sorted(task.documents, key=lambda x: x.uploaded_at, reverse=True)
            if include_hidden_docs or not getattr(d, "is_hidden", False)
        ]

        results.append(
            {
                "id": task.id,
                "task_code": task.task_code,
                "compliance_id": comp.id,
                "compliance_code": comp.compliance_code,
                "compliance_title": comp.title,
                "is_system": comp.is_system,
                "category_id": comp.category_id,
                "category_name": cat_name,
                "frequency": comp.frequency,
                "group_id": group.id,
                "group_name": group.name,
                "company_id": company.id,
                "company_name": company.name,
                "branch_id": branch.id,
                "branch_name": branch.name,
                "period_label": task.period_label,
                "statutory_due_date": task.statutory_due_date.isoformat(),
                "extended_due_date": task.extended_due_date.isoformat() if task.extended_due_date else None,
                "extension_circular_ref": task.extension_circular_ref,
                "effective_due_date": (task.extended_due_date or task.statutory_due_date).isoformat(),
                "management_due_date": task.management_due_date.isoformat(),
                "status": task.status,
                "escalation_tier": tier_key,
                "escalation_label": tier_label,
                "escalation_color": tier_color,
                "filed_date": task.filed_date.isoformat() if task.filed_date else None,
                "acknowledgement_no": task.acknowledgement_no,
                "reminders_enabled": task.reminders_enabled,
                "snooze_until": task.snooze_until.isoformat() if task.snooze_until else None,
                "last_reminded_at": task.last_reminded_at.isoformat() if task.last_reminded_at else None,
                "reminder_count": task.reminder_count,
                "is_date_overridden": task.is_date_overridden,
                "version": task.version,
                "checklist_items": task.checklist_items or [],
                "last_rejection_reason": task.last_rejection_reason,
                "slippage_risk": slippage_risk,
                "risk_reason": risk_reason,
                "notes": task.notes,
                "makers": makers,
                "checkers": checkers,
                "escalation_cc": escalation_cc,
                "documents": docs,
            }
        )

    return results


@router.get("/kpis")
def get_kpis(
    group_id: int | None = None,
    company_id: int | None = None,
    branch_id: int | None = None,
    category_id: int | None = None,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Return KPI counts scoped to the caller's tenant."""
    tasks = query_enriched_tasks(
        db,
        tenant_id=user.tenant_id,
        group_id=group_id,
        company_id=company_id,
        branch_id=branch_id,
        category_id=category_id,
        auditor_only_completed=(user.role == "AUDITOR"),
    )
    return {
        "total_tasks": len(tasks),
        "total_open": sum(1 for t in tasks if t["status"] not in {"COMPLETED", "NOT_APPLICABLE"}),
        "due_soon": sum(1 for t in tasks if t["escalation_tier"] == "DUE_SOON"),
        "mgmt_overdue": sum(1 for t in tasks if t["escalation_tier"] == "MGMT_OVERDUE"),
        "stat_critical": sum(1 for t in tasks if t["escalation_tier"] == "STAT_CRITICAL"),
        "stat_overdue": sum(1 for t in tasks if t["escalation_tier"] == "STAT_OVERDUE"),
        "completed": sum(1 for t in tasks if t["status"] == "COMPLETED"),
    }


@router.get("")
def list_tasks(
    group_id: int | None = None,
    company_id: int | None = None,
    branch_id: int | None = None,
    category_id: int | None = None,
    frequency: str | None = None,
    status_filter: str | None = Query(None, alias="status"),
    assigned_user_id: int | None = None,
    due_from: date | None = None,
    due_to: date | None = None,
    financial_year: str | None = None,
    search: str | None = None,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """List compliance tasks strictly within the caller's tenant."""
    return query_enriched_tasks(
        db,
        tenant_id=user.tenant_id,
        group_id=group_id,
        company_id=company_id,
        branch_id=branch_id,
        category_id=category_id,
        frequency=frequency,
        status_filter=status_filter,
        assigned_user_id=assigned_user_id,
        due_from=due_from,
        due_to=due_to,
        financial_year=financial_year,
        search=search,
        auditor_only_completed=(user.role == "AUDITOR"),
    )


@router.get("/{task_id}")
def get_task_detail(
    task_id: int,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Return a single compliance task if it belongs to the caller's tenant."""
    tasks = query_enriched_tasks(
        db,
        tenant_id=user.tenant_id,
        auditor_only_completed=(user.role == "AUDITOR"),
    )
    for t in tasks:
        if t["id"] == task_id:
            return t
    raise HTTPException(status_code=404, detail="Compliance task not found.")


@router.post("", status_code=status.HTTP_201_CREATED)
def create_task(
    payload: TaskCreate,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Create an individual compliance task with dual due dates and multi-employee assignments."""
    tid = user.tenant_id
    assert tid is not None

    effective_stat = payload.extended_due_date or payload.statutory_due_date
    if payload.management_due_date > effective_stat and not payload.allow_mgmt_after_stat:
        raise HTTPException(
            status_code=400,
            detail="Management Due Date must be on or before Statutory / Extended Due Date.",
        )

    branch = db.scalar(select(Branch).where(Branch.id == payload.branch_id, Branch.tenant_id == tid))
    if not branch:
        raise HTTPException(status_code=404, detail="Branch not found in your workspace.")

    comp = db.scalar(
        select(Compliance).where(
            Compliance.id == payload.compliance_id,
            (Compliance.is_system.is_(True)) | (Compliance.tenant_id == tid),
        )
    )
    if not comp:
        raise HTTPException(status_code=404, detail="Compliance template not found.")

    task = ComplianceTask(
        tenant_id=tid,
        task_code=next_task_code(db, tid, payload.statutory_due_date.year),
        compliance_id=comp.id,
        branch_id=branch.id,
        period_label=payload.period_label.strip(),
        statutory_due_date=payload.statutory_due_date,
        extended_due_date=payload.extended_due_date,
        extension_circular_ref=payload.extension_circular_ref.strip() if payload.extension_circular_ref else None,
        management_due_date=payload.management_due_date,
        status="PENDING",
        checklist_items=[{"label": s, "done": False} for s in (comp.checklist_template or [])],
        notes=payload.notes,
    )
    db.add(task)
    db.flush()

    assignments = payload.assignments or [AssignmentInput(user_id=user.id, assignment_role="MAKER")]
    _validate_and_replace_assignments(db, tenant_id=tid, task=task, assignments=assignments)

    record_audit_log(
        db,
        tenant_id=tid,
        user_id=user.id,
        entity_type="ComplianceTask",
        entity_id=task.id,
        action="CREATE",
        new_value={"task_code": task.task_code, "period_label": task.period_label},
    )
    db.commit()
    return get_task_detail(task.id, user=user, db=db)


@router.patch("/{task_id}")
def update_task(
    task_id: int,
    payload: TaskUpdate,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER", "EMPLOYEE")),
    db: Session = Depends(get_db),
):
    """Update task progress, dual due dates, snooze, assignments, or complete with evidence gate."""
    tid = user.tenant_id
    assert tid is not None

    task = db.scalar(select(ComplianceTask).where(ComplianceTask.id == task_id, ComplianceTask.tenant_id == tid))
    if not task:
        raise HTTPException(status_code=404, detail="Compliance task not found.")

    if payload.expected_version is not None and payload.expected_version != task.version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Task was modified by another user (expected v{payload.expected_version}, current v{task.version}). Reload and retry.",
        )

    old_snapshot = {
        "status": task.status,
        "statutory_due_date": task.statutory_due_date.isoformat(),
        "extended_due_date": task.extended_due_date.isoformat() if task.extended_due_date else None,
        "management_due_date": task.management_due_date.isoformat(),
        "filed_date": task.filed_date.isoformat() if task.filed_date else None,
        "acknowledgement_no": task.acknowledgement_no,
    }

    if user.role == "EMPLOYEE":
        if any(
            x is not None
            for x in [
                payload.statutory_due_date,
                payload.extended_due_date,
                payload.management_due_date,
                payload.reminders_enabled,
                payload.snooze_until,
                payload.assignments,
            ]
        ) or payload.clear_snooze or payload.clear_extended_due:
            raise HTTPException(
                status_code=403,
                detail="Only Managers or Tenant Admins can change due dates, snooze settings, or assignments.",
            )

    new_stat = payload.statutory_due_date or task.statutory_due_date
    new_ext = None if payload.clear_extended_due else (payload.extended_due_date if payload.extended_due_date is not None else task.extended_due_date)
    new_eff = new_ext or new_stat
    new_mgmt = payload.management_due_date or task.management_due_date
    if new_mgmt > new_eff and not payload.allow_mgmt_after_stat:
        raise HTTPException(
            status_code=400,
            detail="Management Due Date must be on or before Statutory / Extended Due Date.",
        )

    if payload.statutory_due_date is not None and payload.statutory_due_date != task.statutory_due_date:
        task.statutory_due_date = payload.statutory_due_date
        task.is_date_overridden = True
    if payload.clear_extended_due:
        task.extended_due_date = None
        task.extension_circular_ref = None
        task.is_date_overridden = True
    elif payload.extended_due_date is not None and payload.extended_due_date != task.extended_due_date:
        task.extended_due_date = payload.extended_due_date
        task.is_date_overridden = True
    if payload.extension_circular_ref is not None and not payload.clear_extended_due:
        task.extension_circular_ref = payload.extension_circular_ref.strip() or None
    if payload.management_due_date is not None and payload.management_due_date != task.management_due_date:
        task.management_due_date = payload.management_due_date
        task.is_date_overridden = True

    if payload.filed_date is not None:
        task.filed_date = payload.filed_date
    if payload.acknowledgement_no is not None:
        task.acknowledgement_no = payload.acknowledgement_no.strip()
    if payload.reminders_enabled is not None:
        task.reminders_enabled = payload.reminders_enabled
    if payload.clear_snooze:
        task.snooze_until = None
    elif payload.snooze_until is not None:
        task.snooze_until = payload.snooze_until
    if payload.notes is not None:
        task.notes = payload.notes
    if payload.checklist_items is not None:
        task.checklist_items = [
            {"label": str(item.get("label", "")).strip(), "done": bool(item.get("done", False))}
            for item in payload.checklist_items
            if str(item.get("label", "")).strip()
        ]

    if payload.assignments is not None:
        _validate_and_replace_assignments(db, tenant_id=tid, task=task, assignments=payload.assignments)

    transitioned_to_completed = False
    if payload.status is not None:
        new_status = payload.status.upper()
        if new_status not in VALID_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid status '{new_status}'.")
        if new_status == "NOT_APPLICABLE" and user.role == "EMPLOYEE":
            raise HTTPException(status_code=403, detail="Only Managers or Tenant Admins can waive tasks as Not Applicable.")

        if new_status == "PENDING_REVIEW":
            task.last_rejection_reason = None

        if new_status == "COMPLETED":
            evidence_count = db.query(TaskDocument).filter(
                TaskDocument.task_id == task.id,
                TaskDocument.tenant_id == tid,
                TaskDocument.doc_type.in_(COMPLETION_EVIDENCE_TYPES),
                TaskDocument.is_hidden.is_(False),
            ).count()
            if not task.filed_date or not (task.acknowledgement_no and task.acknowledgement_no.strip()) or evidence_count == 0:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        "Completion Gate: Filed Date, Acknowledgement No, and at least one "
                        "Filed Return / Challan / Receipt document are required before marking Completed."
                    ),
                )
            if task.status != "COMPLETED":
                transitioned_to_completed = True
            task.last_rejection_reason = None

        task.status = new_status

    task.version += 1
    db.flush()
    if transitioned_to_completed:
        send_completion_confirmation(db, task)
        tenant_obj = db.get(Tenant, tid)
        dispatch_webhook_event(
            tenant_obj,
            "TASK_COMPLETED",
            {"summary": f"{task.task_code} marked COMPLETED (Ack: {task.acknowledgement_no})", "task_code": task.task_code},
        )

    new_snapshot = {
        "status": task.status,
        "statutory_due_date": task.statutory_due_date.isoformat(),
        "management_due_date": task.management_due_date.isoformat(),
        "filed_date": task.filed_date.isoformat() if task.filed_date else None,
        "acknowledgement_no": task.acknowledgement_no,
    }
    record_audit_log(
        db,
        tenant_id=tid,
        user_id=user.id,
        entity_type="ComplianceTask",
        entity_id=task.id,
        action="UPDATE",
        old_value=old_snapshot,
        new_value=new_snapshot,
    )
    db.commit()
    return get_task_detail(task.id, user=user, db=db)


@router.post("/{task_id}/reject")
def reject_task_review(
    task_id: int,
    payload: TaskRejectRequest,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER", "EMPLOYEE")),
    db: Session = Depends(get_db),
):
    """Reject a PENDING_REVIEW task back to IN_PROGRESS with a mandatory reason."""
    tid = user.tenant_id
    assert tid is not None
    task = db.scalar(select(ComplianceTask).where(ComplianceTask.id == task_id, ComplianceTask.tenant_id == tid))
    if not task:
        raise HTTPException(status_code=404, detail="Compliance task not found.")

    if user.role == "EMPLOYEE":
        is_checker = db.scalar(
            select(TaskAssignment.id).where(
                TaskAssignment.task_id == task.id,
                TaskAssignment.user_id == user.id,
                TaskAssignment.assignment_role == "CHECKER",
                TaskAssignment.is_hidden.is_(False),
            )
        )
        if not is_checker:
            raise HTTPException(status_code=403, detail="Only assigned Checkers, Managers, or Tenant Admins can reject a task.")

    if task.status != "PENDING_REVIEW":
        raise HTTPException(status_code=400, detail="Only tasks in PENDING_REVIEW can be rejected.")

    reason = payload.reason.strip()
    old_status = task.status
    task.status = "IN_PROGRESS"
    task.last_rejection_reason = reason
    task.version += 1
    db.flush()

    send_rejection_notification(db, task, rejected_by=user, reason=reason)
    record_audit_log(
        db,
        tenant_id=tid,
        user_id=user.id,
        entity_type="ComplianceTask",
        entity_id=task.id,
        action="REJECT_REVIEW",
        old_value={"status": old_status},
        new_value={"status": "IN_PROGRESS", "reason": reason},
    )
    db.commit()
    return get_task_detail(task.id, user=user, db=db)


@router.post("/bulk-action")
def bulk_task_action(
    payload: BulkTaskActionRequest,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Apply a bulk status, snooze, or assignment update across multiple tenant tasks."""
    tid = user.tenant_id
    assert tid is not None
    action = payload.action.strip().upper()
    tasks = list(
        db.scalars(
            select(ComplianceTask).where(
                ComplianceTask.tenant_id == tid,
                ComplianceTask.id.in_(payload.task_ids),
            )
        ).all()
    )
    if not tasks:
        raise HTTPException(status_code=404, detail="No matching tasks found in your workspace.")

    updated = 0
    for task in tasks:
        if action == "STATUS":
            if not payload.status:
                raise HTTPException(status_code=400, detail="status is required for STATUS bulk action.")
            st = payload.status.upper()
            if st not in VALID_STATUSES or st == "COMPLETED":
                raise HTTPException(status_code=400, detail="Bulk status supports PENDING, IN_PROGRESS, PENDING_REVIEW, or NOT_APPLICABLE (Completed requires evidence per task).")
            task.status = st
        elif action == "SNOOZE":
            if not payload.snooze_until:
                raise HTTPException(status_code=400, detail="snooze_until is required for SNOOZE.")
            task.snooze_until = payload.snooze_until
        elif action == "CLEAR_SNOOZE":
            task.snooze_until = None
        elif action == "ASSIGN":
            if payload.assignments is None:
                raise HTTPException(status_code=400, detail="assignments is required for ASSIGN.")
            _validate_and_replace_assignments(db, tenant_id=tid, task=task, assignments=payload.assignments)
        else:
            raise HTTPException(status_code=400, detail=f"Unsupported bulk action '{action}'.")
        task.version += 1
        updated += 1

    record_audit_log(
        db,
        tenant_id=tid,
        user_id=user.id,
        entity_type="ComplianceTask",
        entity_id=tasks[0].id,
        action=f"BULK_{action}",
        new_value={"task_ids": [t.id for t in tasks], "count": updated},
    )
    db.commit()
    return {"action": action, "updated_count": updated}


@router.post("/import")
def bulk_import_tasks(
    file: UploadFile = File(...),
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Import compliance tasks from CSV or Excel (.xlsx).

    Expected headers (case-insensitive):
    Group, Company, Branch, Compliance_Code, Period, Statutory_Due_Date, Management_Due_Date, Maker_Email
    """
    tid = user.tenant_id
    assert tid is not None
    filename = (file.filename or "").lower()
    raw = file.file.read()
    rows_dicts: list[dict[str, str]] = []

    if filename.endswith(".csv"):
        text_data = raw.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text_data))
        for r in reader:
            rows_dicts.append({(k or "").strip().lower(): str(v or "").strip() for k, v in r.items()})
    elif filename.endswith(".xlsx"):
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
        ws = wb.active
        iter_rows = list(ws.iter_rows(values_only=True))
        if not iter_rows:
            raise HTTPException(status_code=400, detail="Uploaded Excel file is empty.")
        headers = [str(h or "").strip().lower() for h in iter_rows[0]]
        for r in iter_rows[1:]:
            rows_dicts.append({headers[i]: str(r[i] if i < len(r) and r[i] is not None else "").strip() for i in range(len(headers))})
    else:
        raise HTTPException(status_code=400, detail="Only .csv or .xlsx files are supported for bulk import.")

    created_codes: list[str] = []
    skipped: list[str] = []

    for idx, row in enumerate(rows_dicts, start=2):
        comp_code = (row.get("compliance_code") or row.get("code") or "").upper()
        period = row.get("period") or row.get("period_label") or ""
        stat_raw = (row.get("statutory_due_date") or row.get("stat_due") or "")[:10]
        mgmt_raw = (row.get("management_due_date") or row.get("mgmt_due") or stat_raw)[:10]
        if not comp_code or not period or not stat_raw:
            skipped.append(f"Row {idx}: missing compliance_code, period, or statutory_due_date")
            continue

        comp = db.scalar(
            select(Compliance).where(
                Compliance.compliance_code == comp_code,
                (Compliance.is_system.is_(True)) | (Compliance.tenant_id == tid),
            )
        )
        if not comp:
            skipped.append(f"Row {idx}: compliance code '{comp_code}' not found")
            continue

        try:
            stat_due = date.fromisoformat(stat_raw)
            mgmt_due = date.fromisoformat(mgmt_raw)
        except ValueError:
            skipped.append(f"Row {idx}: invalid YYYY-MM-DD date format")
            continue

        grp_name = row.get("group") or "Default Group"
        comp_name = row.get("company") or "Default Company"
        br_name = row.get("branch") or "Head Office"

        grp = db.scalar(select(Group).where(Group.tenant_id == tid, Group.name == grp_name))
        if not grp:
            grp = Group(tenant_id=tid, name=grp_name)
            db.add(grp)
            db.flush()
        company = db.scalar(select(Company).where(Company.tenant_id == tid, Company.group_id == grp.id, Company.name == comp_name))
        if not company:
            company = Company(tenant_id=tid, group_id=grp.id, name=comp_name)
            db.add(company)
            db.flush()
        branch = db.scalar(select(Branch).where(Branch.tenant_id == tid, Branch.company_id == company.id, Branch.name == br_name))
        if not branch:
            branch = Branch(tenant_id=tid, company_id=company.id, name=br_name)
            db.add(branch)
            db.flush()

        tcode = next_task_code(db, tid, stat_due.year)
        t = ComplianceTask(
            tenant_id=tid,
            task_code=tcode,
            compliance_id=comp.id,
            branch_id=branch.id,
            period_label=period,
            statutory_due_date=stat_due,
            management_due_date=mgmt_due if mgmt_due <= stat_due else stat_due,
            status="PENDING",
            checklist_items=[{"label": s, "done": False} for s in (comp.checklist_template or [])],
        )
        db.add(t)
        db.flush()

        maker_email = (row.get("maker_email") or "").lower()
        maker = db.scalar(select(User).where(User.tenant_id == tid, User.email == maker_email)) if maker_email else None
        db.add(TaskAssignment(tenant_id=tid, task_id=t.id, user_id=(maker.id if maker else user.id), assignment_role="MAKER"))
        created_codes.append(tcode)

    db.commit()
    return {"created_count": len(created_codes), "created_codes": created_codes, "skipped": skipped}
