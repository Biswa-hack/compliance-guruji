"""Compliance library (system + custom tenant events) and branch subscriptions."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    Branch,
    Company,
    Compliance,
    ComplianceCategory,
    TenantComplianceSubscription,
    User,
)
from app.schemas import ComplianceCreate, SubscriptionCreate
from app.security import get_current_tenant_user, get_current_user, require_tenant_roles
from app.services.audit import record_audit_log
from app.services.due_dates import compute_master_three_dates, create_tasks_for_subscription

router = APIRouter(prefix="/api/compliances", tags=["Compliance Library & Subscriptions"])


@router.get("/categories")
def list_categories(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List global compliance categories plus any custom categories for the caller's tenant."""
    if user.tenant_id is None:
        cats = list(db.scalars(select(ComplianceCategory).where(ComplianceCategory.tenant_id.is_(None)).order_by(ComplianceCategory.id)).all())
    else:
        cats = list(
            db.scalars(
                select(ComplianceCategory)
                .where((ComplianceCategory.tenant_id.is_(None)) | (ComplianceCategory.tenant_id == user.tenant_id))
                .order_by(ComplianceCategory.id)
            ).all()
        )
    return [{"id": c.id, "name": c.name, "is_global": c.tenant_id is None} for c in cats]


@router.get("/library")
def list_library(
    category_id: int | None = None,
    scope: str | None = None,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """List global system compliances and the caller tenant's private custom compliances."""
    tid = user.tenant_id
    query = (
        select(Compliance, ComplianceCategory.name)
        .join(ComplianceCategory, ComplianceCategory.id == Compliance.category_id)
        .where(
            Compliance.is_active.is_(True),
            (Compliance.is_system.is_(True)) | (Compliance.tenant_id == tid),
        )
    )
    if category_id is not None:
        query = query.where(Compliance.category_id == category_id)
    if scope == "system":
        query = query.where(Compliance.is_system.is_(True))
    elif scope == "custom":
        query = query.where(Compliance.is_system.is_(False), Compliance.tenant_id == tid)

    rows = list(db.execute(query.order_by(Compliance.is_system.desc(), Compliance.compliance_code)).all())
    return [
        {
            "id": c.id,
            "is_system": c.is_system,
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
        }
        for c, cat_name in rows
    ]


@router.post("/custom", status_code=status.HTTP_201_CREATED)
def create_custom_compliance(
    payload: ComplianceCreate,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Create a private custom compliance template visible only to the caller's tenant."""
    tid = user.tenant_id
    code = payload.compliance_code.strip().upper()
    exists = db.scalar(
        select(Compliance.id).where(Compliance.tenant_id == tid, Compliance.compliance_code == code)
    )
    if exists:
        raise HTTPException(status_code=400, detail="Custom compliance code already exists in your workspace.")

    cat = db.scalar(
        select(ComplianceCategory).where(
            ComplianceCategory.id == payload.category_id,
            (ComplianceCategory.tenant_id.is_(None)) | (ComplianceCategory.tenant_id == tid),
        )
    )
    if not cat:
        raise HTTPException(status_code=404, detail="Compliance category not found.")

    comp = Compliance(
        tenant_id=tid,
        is_system=False,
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
        tenant_id=tid,
        user_id=user.id,
        entity_type="CustomCompliance",
        entity_id=comp.id,
        action="CREATE",
        new_value={"compliance_code": comp.compliance_code, "title": comp.title},
    )
    db.commit()
    db.refresh(comp)
    return {
        "id": comp.id,
        "is_system": False,
        "compliance_code": comp.compliance_code,
        "title": comp.title,
        "frequency": comp.frequency,
    }


@router.get("/subscriptions")
def list_subscriptions(
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """List active branch compliance subscriptions for the caller's tenant."""
    tid = user.tenant_id
    rows = list(
        db.execute(
            select(TenantComplianceSubscription, Compliance, Branch.name, Company.name)
            .join(Compliance, Compliance.id == TenantComplianceSubscription.compliance_id)
            .join(Branch, Branch.id == TenantComplianceSubscription.branch_id)
            .join(Company, Company.id == Branch.company_id)
            .where(TenantComplianceSubscription.tenant_id == tid)
            .order_by(TenantComplianceSubscription.id.desc())
        ).all()
    )
    return [
        {
            "id": sub.id,
            "compliance_id": comp.id,
            "compliance_code": comp.compliance_code,
            "compliance_title": comp.title,
            "is_system": comp.is_system,
            "frequency": comp.frequency,
            "branch_id": sub.branch_id,
            "branch_name": branch_name,
            "company_name": company_name,
            "effective_buffer_days": sub.custom_buffer_days if sub.custom_buffer_days is not None else comp.default_buffer_days,
            "is_active": sub.is_active,
        }
        for sub, comp, branch_name, company_name in rows
    ]


@router.post("/subscribe", status_code=status.HTTP_201_CREATED)
def subscribe_and_generate_tasks(
    payload: SubscriptionCreate,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Subscribe a branch to a compliance and auto-generate recurring tasks."""
    tid = user.tenant_id
    assert tid is not None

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

    all_uids = set(payload.maker_user_ids + payload.checker_user_ids + payload.escalation_user_ids)
    if all_uids:
        valid_ids = db.scalars(select(User.id).where(User.tenant_id == tid, User.id.in_(all_uids))).all()
        if len(valid_ids) != len(all_uids):
            raise HTTPException(status_code=400, detail="Assigned users must belong to your workspace.")

    sub = db.scalar(
        select(TenantComplianceSubscription).where(
            TenantComplianceSubscription.tenant_id == tid,
            TenantComplianceSubscription.compliance_id == comp.id,
            TenantComplianceSubscription.branch_id == branch.id,
        )
    )
    if not sub:
        sub = TenantComplianceSubscription(
            tenant_id=tid,
            compliance_id=comp.id,
            branch_id=branch.id,
            custom_buffer_days=payload.custom_buffer_days,
        )
        db.add(sub)
        db.flush()
    elif payload.custom_buffer_days is not None:
        sub.custom_buffer_days = payload.custom_buffer_days

    buffer_days = payload.custom_buffer_days if payload.custom_buffer_days is not None else comp.default_buffer_days
    created_tasks = []
    if payload.generate_months > 0:
        created_tasks = create_tasks_for_subscription(
            db,
            tenant_id=tid,
            compliance=comp,
            branch_id=branch.id,
            buffer_days=buffer_days,
            months_ahead=payload.generate_months,
            start_date=payload.start_date,
            maker_user_ids=payload.maker_user_ids or [user.id],
            checker_user_ids=payload.checker_user_ids,
            escalation_user_ids=payload.escalation_user_ids,
        )

    record_audit_log(
        db,
        tenant_id=tid,
        user_id=user.id,
        entity_type="Subscription",
        entity_id=sub.id,
        action="SUBSCRIBE_AND_GENERATE",
        new_value={"compliance_code": comp.compliance_code, "branch_id": branch.id, "tasks_generated": len(created_tasks)},
    )
    db.commit()
    return {
        "subscription_id": sub.id,
        "tasks_generated": len(created_tasks),
        "task_codes": [t.task_code for t in created_tasks],
    }
