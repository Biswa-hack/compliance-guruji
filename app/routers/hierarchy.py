"""Tenant entity hierarchy (Group -> Company -> Branch) and guided onboarding wizard."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Branch, Company, Compliance, Group, TenantComplianceSubscription, User
from app.schemas import BranchCreate, CompanyCreate, GroupCreate, OnboardingWizardRequest
from app.security import get_current_tenant_user, require_tenant_roles
from app.services.audit import record_audit_log
from app.services.due_dates import create_tasks_for_subscription

router = APIRouter(prefix="/api/hierarchy", tags=["Entity Hierarchy"])


@router.get("/tree")
def get_hierarchy_tree(
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Return the full Group -> Company -> Branch tree scoped to the caller's tenant."""
    tid = user.tenant_id
    groups = list(db.scalars(select(Group).where(Group.tenant_id == tid).order_by(Group.name)).all())
    companies = list(db.scalars(select(Company).where(Company.tenant_id == tid).order_by(Company.name)).all())
    branches = list(db.scalars(select(Branch).where(Branch.tenant_id == tid).order_by(Branch.name)).all())

    branches_by_company: dict[int, list[dict]] = {}
    for b in branches:
        branches_by_company.setdefault(b.company_id, []).append(
            {
                "id": b.id,
                "company_id": b.company_id,
                "name": b.name,
                "state": b.state,
                "city": b.city,
                "address": b.address,
                "is_active": b.is_active,
            }
        )

    companies_by_group: dict[int, list[dict]] = {}
    for c in companies:
        companies_by_group.setdefault(c.group_id, []).append(
            {
                "id": c.id,
                "group_id": c.group_id,
                "name": c.name,
                "cin_or_reg_no": c.cin_or_reg_no,
                "industry": c.industry,
                "country": c.country,
                "branches": branches_by_company.get(c.id, []),
            }
        )

    return [
        {
            "id": g.id,
            "name": g.name,
            "pan_or_tax_id": g.pan_or_tax_id,
            "companies": companies_by_group.get(g.id, []),
        }
        for g in groups
    ]


@router.post("/groups", status_code=status.HTTP_201_CREATED)
def create_group(
    payload: GroupCreate,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Create a corporate Group inside the caller's tenant."""
    tid = user.tenant_id
    exists = db.scalar(select(Group.id).where(Group.tenant_id == tid, Group.name == payload.name.strip()))
    if exists:
        raise HTTPException(status_code=400, detail="Group name already exists in your workspace.")

    group = Group(tenant_id=tid, name=payload.name.strip(), pan_or_tax_id=payload.pan_or_tax_id)
    db.add(group)
    db.flush()
    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="Group", entity_id=group.id, action="CREATE", new_value={"name": group.name})
    db.commit()
    db.refresh(group)
    return {"id": group.id, "name": group.name, "pan_or_tax_id": group.pan_or_tax_id}


@router.post("/companies", status_code=status.HTTP_201_CREATED)
def create_company(
    payload: CompanyCreate,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Create a legal Company under a tenant-owned Group."""
    tid = user.tenant_id
    group = db.scalar(select(Group).where(Group.id == payload.group_id, Group.tenant_id == tid))
    if not group:
        raise HTTPException(status_code=404, detail="Group not found in your workspace.")

    company = Company(
        tenant_id=tid,
        group_id=group.id,
        name=payload.name.strip(),
        cin_or_reg_no=payload.cin_or_reg_no,
        industry=payload.industry,
        country=payload.country,
    )
    db.add(company)
    db.flush()
    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="Company", entity_id=company.id, action="CREATE", new_value={"name": company.name})
    db.commit()
    db.refresh(company)
    return {"id": company.id, "group_id": company.group_id, "name": company.name}


@router.post("/branches", status_code=status.HTTP_201_CREATED)
def create_branch(
    payload: BranchCreate,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Create an operating Branch under a tenant-owned Company."""
    tid = user.tenant_id
    company = db.scalar(select(Company).where(Company.id == payload.company_id, Company.tenant_id == tid))
    if not company:
        raise HTTPException(status_code=404, detail="Company not found in your workspace.")

    branch = Branch(
        tenant_id=tid,
        company_id=company.id,
        name=payload.name.strip(),
        state=payload.state,
        city=payload.city,
        address=payload.address,
    )
    db.add(branch)
    db.flush()
    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="Branch", entity_id=branch.id, action="CREATE", new_value={"name": branch.name})
    db.commit()
    db.refresh(branch)
    return {"id": branch.id, "company_id": branch.company_id, "name": branch.name}


@router.post("/onboarding-wizard", status_code=status.HTTP_201_CREATED)
def run_onboarding_wizard(
    payload: OnboardingWizardRequest,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Create Group -> Company -> Branch, subscribe to selected compliances, and auto-generate tasks."""
    tid = user.tenant_id
    assert tid is not None

    group = db.scalar(select(Group).where(Group.tenant_id == tid, Group.name == payload.group_name.strip()))
    if not group:
        group = Group(tenant_id=tid, name=payload.group_name.strip(), pan_or_tax_id=payload.pan_or_tax_id)
        db.add(group)
        db.flush()

    company = db.scalar(select(Company).where(Company.tenant_id == tid, Company.group_id == group.id, Company.name == payload.company_name.strip()))
    if not company:
        company = Company(
            tenant_id=tid,
            group_id=group.id,
            name=payload.company_name.strip(),
            cin_or_reg_no=payload.cin_or_reg_no,
            industry=payload.industry,
        )
        db.add(company)
        db.flush()

    branch = db.scalar(select(Branch).where(Branch.tenant_id == tid, Branch.company_id == company.id, Branch.name == payload.branch_name.strip()))
    if not branch:
        branch = Branch(
            tenant_id=tid,
            company_id=company.id,
            name=payload.branch_name.strip(),
            state=payload.branch_state,
            city=payload.branch_city,
        )
        db.add(branch)
        db.flush()

    # Validate assignee user IDs belong to this tenant
    all_uids = set(payload.maker_user_ids + payload.checker_user_ids + payload.escalation_user_ids)
    if all_uids:
        valid_count = db.scalars(select(User.id).where(User.tenant_id == tid, User.id.in_(all_uids))).all()
        if len(valid_count) != len(all_uids):
            raise HTTPException(status_code=400, detail="One or more assigned users do not belong to your workspace.")

    makers = payload.maker_user_ids or [user.id]
    tasks_created = 0
    subscriptions_created = 0

    for comp_id in payload.compliance_ids:
        comp = db.scalar(
            select(Compliance).where(
                Compliance.id == comp_id,
                (Compliance.is_system.is_(True)) | (Compliance.tenant_id == tid),
            )
        )
        if not comp:
            continue

        sub = db.scalar(
            select(TenantComplianceSubscription).where(
                TenantComplianceSubscription.tenant_id == tid,
                TenantComplianceSubscription.compliance_id == comp.id,
                TenantComplianceSubscription.branch_id == branch.id,
            )
        )
        if not sub:
            sub = TenantComplianceSubscription(tenant_id=tid, compliance_id=comp.id, branch_id=branch.id)
            db.add(sub)
            subscriptions_created += 1

        created = create_tasks_for_subscription(
            db,
            tenant_id=tid,
            compliance=comp,
            branch_id=branch.id,
            buffer_days=comp.default_buffer_days,
            months_ahead=payload.generate_months,
            maker_user_ids=makers,
            checker_user_ids=payload.checker_user_ids,
            escalation_user_ids=payload.escalation_user_ids,
        )
        tasks_created += len(created)

    record_audit_log(
        db,
        tenant_id=tid,
        user_id=user.id,
        entity_type="OnboardingWizard",
        entity_id=branch.id,
        action="COMPLETE_ONBOARDING",
        new_value={"branch_id": branch.id, "subscriptions_created": subscriptions_created, "tasks_created": tasks_created},
    )
    db.commit()
    return {
        "group_id": group.id,
        "company_id": company.id,
        "branch_id": branch.id,
        "subscriptions_created": subscriptions_created,
        "tasks_created": tasks_created,
    }
