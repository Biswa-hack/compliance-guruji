"""Listed Company Related Party Transaction (RPT) Approval, Actual Record & Non-Compliance API.

Strictly gated by the 'LISTED_RPT' tenant service subscription and isolated by tenant_id.
Follows SEBI LODR Reg 23, Companies Act 2013 Sec 177/188, and Ind AS 24 standards.
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    Branch,
    Company,
    Group,
    RelatedParty,
    RptActualTransaction,
    RptApproval,
    RptApprovalLevel,
    RptApprovalStep,
    RptCategory,
    RptDisclosure,
    RptDocument,
    RptEntityProfile,
    RptNonCompliance,
    Tenant,
    User,
    utcnow,
)
from app.schemas import (
    RelatedPartyCreate,
    RelatedPartyUpdate,
    RptActualTransactionCreate,
    RptActualTransactionUpdate,
    RptApprovalCreate,
    RptApprovalLevelUpsert,
    RptApprovalStepAction,
    RptApprovalUpdate,
    RptCategoryCreate,
    RptDisclosureUpsert,
    RptEntityProfileUpsert,
    RptNonComplianceCreate,
    RptNonComplianceUpdate,
)
from app.security import get_current_tenant_user
from app.services.audit import record_audit_log
from app.services.entitlements import require_tenant_service
from app.services.rpt_engine import (
    build_approval_steps,
    build_non_compliance_excel,
    build_reg23_9_csv,
    build_reg23_9_excel,
    build_reg23_9_export_rows,
    compute_materiality_thresholds,
    disclosure_due_date,
    ensure_rpt_categories,
    ensure_tenant_approval_levels,
    evaluate_materiality,
    evaluate_transaction_compliance,
    financial_year_for_date,
    get_approval_utilization,
    next_rpt_code,
    period_half_for_date,
    run_rpt_compliance_scan,
)
from app.services.storage import resolve_document_path, save_rpt_document_file, verify_file_checksum

router = APIRouter(
    prefix="/api/rpt",
    tags=["Listed Company RPT Tracker"],
    dependencies=[Depends(require_tenant_service("LISTED_RPT"))],
)

ROLE_RANK = {"AUDITOR": 0, "EMPLOYEE": 1, "MANAGER": 2, "TENANT_ADMIN": 3, "SUPER_ADMIN": 4}
RPT_VALID_DOC_TYPES = {
    "AC_RESOLUTION",
    "BOARD_MINUTES",
    "SHAREHOLDER_RESOLUTION",
    "VALUATION_REPORT",
    "ARMS_LENGTH_MEMO",
    "CONTRACT",
    "INVOICE",
    "RATIFICATION_NOTE",
    "EXCHANGE_FILING",
    "SUPPORTING",
}
RPT_VALID_ENTITY_TYPES = {"APPROVAL", "TRANSACTION", "NON_COMPLIANCE", "DISCLOSURE"}


def _ensure_not_auditor(user: User) -> None:
    if user.role == "AUDITOR":
        raise HTTPException(status_code=403, detail="Auditors have read-only access to RPT records.")


def _ensure_manager(user: User) -> None:
    if user.role not in {"MANAGER", "TENANT_ADMIN"}:
        raise HTTPException(status_code=403, detail="Manager or Tenant Admin role required for this action.")


def _get_tenant_company(db: Session, tenant_id: int, company_id: int) -> Company:
    comp = db.scalar(select(Company).where(Company.id == company_id, Company.tenant_id == tenant_id))
    if not comp:
        raise HTTPException(status_code=404, detail="Company not found in your workspace.")
    return comp


def _get_tenant_party(db: Session, tenant_id: int, party_id: int) -> RelatedParty:
    party = db.scalar(select(RelatedParty).where(RelatedParty.id == party_id, RelatedParty.tenant_id == tenant_id))
    if not party:
        raise HTTPException(status_code=404, detail="Related party not found in your workspace.")
    return party


def _get_accessible_category(db: Session, tenant_id: int, category_id: int) -> RptCategory:
    cat = db.scalar(
        select(RptCategory).where(
            RptCategory.id == category_id,
            (RptCategory.tenant_id.is_(None)) | (RptCategory.tenant_id == tenant_id),
        )
    )
    if not cat:
        raise HTTPException(status_code=404, detail="RPT category not found.")
    return cat


def _check_party_cycle(db: Session, tenant_id: int, party_id: int, new_parent_id: int | None) -> None:
    if new_parent_id is None:
        return
    if new_parent_id == party_id:
        raise HTTPException(status_code=400, detail="A related party cannot be its own parent.")
    visited = {party_id}
    curr = new_parent_id
    while curr is not None:
        if curr in visited:
            raise HTTPException(status_code=400, detail="Circular hierarchy detected in Related Party tree.")
        visited.add(curr)
        parent = db.scalar(
            select(RelatedParty.parent_party_id).where(
                RelatedParty.id == curr, RelatedParty.tenant_id == tenant_id
            )
        )
        curr = parent


def _serialize_party(p: RelatedParty, parent_names: dict[int, str], company_names: dict[int, str]) -> dict[str, Any]:
    return {
        "id": p.id,
        "party_code": p.party_code,
        "name": p.name,
        "parent_party_id": p.parent_party_id,
        "parent_party_name": parent_names.get(p.parent_party_id) if p.parent_party_id else None,
        "linked_company_id": p.linked_company_id,
        "linked_company_name": company_names.get(p.linked_company_id) if p.linked_company_id else None,
        "relationship_category": p.relationship_category,
        "governing_standard": p.governing_standard,
        "pan_tax_id": p.pan_tax_id,
        "cin_or_llpin": p.cin_or_llpin,
        "ownership_pct": p.ownership_pct,
        "country": p.country,
        "is_wholly_owned_exempt": p.is_wholly_owned_exempt,
        "effective_from": p.effective_from.isoformat() if p.effective_from else None,
        "effective_to": p.effective_to.isoformat() if p.effective_to else None,
        "is_active": p.is_active,
        "notes": p.notes,
    }


def _serialize_approval(
    db: Session,
    a: RptApproval,
    *,
    companies: dict[int, str],
    parties: dict[int, RelatedParty],
    cats: dict[int, RptCategory],
    users: dict[int, str],
    include_steps: bool = True,
) -> dict[str, Any]:
    utilized = get_approval_utilization(db, a.id)
    limit_val = float(a.approved_limit_inr or 0.0)
    balance = round(limit_val - utilized, 2)
    util_pct = round((utilized / limit_val) * 100.0, 2) if limit_val > 0 else 0.0
    party = parties.get(a.related_party_id)
    cat = cats.get(a.category_id)
    data: dict[str, Any] = {
        "id": a.id,
        "approval_code": a.approval_code,
        "company_id": a.company_id,
        "company_name": companies.get(a.company_id, ""),
        "branch_id": a.branch_id,
        "related_party_id": a.related_party_id,
        "related_party_name": party.name if party else "",
        "related_party_code": party.party_code if party else "",
        "relationship_category": party.relationship_category if party else "",
        "category_id": a.category_id,
        "category_name": cat.name if cat else "",
        "category_code": cat.code if cat else "",
        "parent_approval_id": a.parent_approval_id,
        "financial_year": a.financial_year,
        "approval_type": a.approval_type,
        "transaction_direction": a.transaction_direction,
        "nature_description": a.nature_description,
        "approved_limit_inr": round(limit_val, 2),
        "per_transaction_limit_inr": round(a.per_transaction_limit_inr, 2) if a.per_transaction_limit_inr is not None else None,
        "utilized_amount_inr": utilized,
        "balance_amount_inr": balance,
        "utilization_pct": util_pct,
        "is_ordinary_course": a.is_ordinary_course,
        "is_arms_length": a.is_arms_length,
        "arms_length_basis": a.arms_length_basis,
        "pricing_justification": a.pricing_justification,
        "is_material": a.is_material,
        "is_material_modification": a.is_material_modification,
        "is_wos_exempt": a.is_wos_exempt,
        "threshold_snapshot_inr": a.threshold_snapshot_inr,
        "valid_from": a.valid_from.isoformat(),
        "valid_to": a.valid_to.isoformat(),
        "audit_committee_date": a.audit_committee_date.isoformat() if a.audit_committee_date else None,
        "ac_resolution_ref": a.ac_resolution_ref,
        "board_approval_date": a.board_approval_date.isoformat() if a.board_approval_date else None,
        "board_resolution_ref": a.board_resolution_ref,
        "shareholder_approval_date": a.shareholder_approval_date.isoformat() if a.shareholder_approval_date else None,
        "shareholder_resolution_ref": a.shareholder_resolution_ref,
        "status": a.status,
        "current_level_order": a.current_level_order,
        "created_by": a.created_by,
        "created_by_name": users.get(a.created_by, ""),
        "notes": a.notes,
        "created_at": a.created_at.isoformat(),
    }
    if include_steps:
        steps = list(
            db.scalars(
                select(RptApprovalStep)
                .where(RptApprovalStep.approval_id == a.id, RptApprovalStep.is_hidden.is_(False))
                .order_by(RptApprovalStep.level_order)
            ).all()
        )
        data["steps"] = [
            {
                "id": s.id,
                "level_order": s.level_order,
                "level_code": s.level_code,
                "level_name": s.level_name,
                "required_role": s.required_role,
                "assigned_user_id": s.assigned_user_id,
                "assigned_user_name": users.get(s.assigned_user_id) if s.assigned_user_id else None,
                "requires_resolution_ref": s.requires_resolution_ref,
                "status": s.status,
                "resolution_ref": s.resolution_ref,
                "meeting_date": s.meeting_date.isoformat() if s.meeting_date else None,
                "comments": s.comments,
                "acted_by": s.acted_by,
                "acted_by_name": users.get(s.acted_by) if s.acted_by else None,
                "acted_at": s.acted_at.isoformat() if s.acted_at else None,
            }
            for s in steps
        ]
    return data


def _serialize_transaction(
    t: RptActualTransaction,
    *,
    companies: dict[int, str],
    parties: dict[int, RelatedParty],
    cats: dict[int, RptCategory],
    approvals: dict[int, RptApproval],
    users: dict[int, str],
) -> dict[str, Any]:
    party = parties.get(t.related_party_id)
    cat = cats.get(t.category_id)
    app = approvals.get(t.approval_id) if t.approval_id else None
    return {
        "id": t.id,
        "transaction_code": t.transaction_code,
        "company_id": t.company_id,
        "company_name": companies.get(t.company_id, ""),
        "branch_id": t.branch_id,
        "related_party_id": t.related_party_id,
        "related_party_name": party.name if party else "",
        "relationship_category": party.relationship_category if party else "",
        "category_id": t.category_id,
        "category_name": cat.name if cat else "",
        "approval_id": t.approval_id,
        "approval_code": app.approval_code if app else None,
        "financial_year": t.financial_year,
        "period_half": t.period_half,
        "transaction_date": t.transaction_date.isoformat(),
        "voucher_or_invoice_no": t.voucher_or_invoice_no,
        "description": t.description,
        "transaction_amount_inr": round(t.transaction_amount_inr, 2),
        "tax_amount_inr": round(t.tax_amount_inr, 2),
        "outstanding_balance_inr": round(t.outstanding_balance_inr, 2),
        "is_ordinary_course": t.is_ordinary_course,
        "is_arms_length": t.is_arms_length,
        "interest_rate_pct": t.interest_rate_pct,
        "tenure_months": t.tenure_months,
        "security_details": t.security_details,
        "compliance_status": t.compliance_status,
        "compliance_remarks": t.compliance_remarks,
        "verification_status": t.verification_status,
        "recorded_by": t.recorded_by,
        "recorded_by_name": users.get(t.recorded_by, ""),
        "verified_by_name": users.get(t.verified_by) if t.verified_by else None,
        "notes": t.notes,
        "created_at": t.created_at.isoformat(),
    }


def _lookups(db: Session, tenant_id: int):
    companies = {c.id: c.name for c in db.scalars(select(Company).where(Company.tenant_id == tenant_id)).all()}
    parties = {p.id: p for p in db.scalars(select(RelatedParty).where(RelatedParty.tenant_id == tenant_id)).all()}
    cats = {
        c.id: c
        for c in db.scalars(
            select(RptCategory).where((RptCategory.tenant_id.is_(None)) | (RptCategory.tenant_id == tenant_id))
        ).all()
    }
    users = {u.id: u.full_name for u in db.scalars(select(User).where(User.tenant_id == tenant_id)).all()}
    approvals = {a.id: a for a in db.scalars(select(RptApproval).where(RptApproval.tenant_id == tenant_id)).all()}
    return companies, parties, cats, users, approvals


# =============================================================================
# Dashboard Overview & KPIs
# =============================================================================


@router.get("/overview")
def rpt_overview(
    company_id: int | None = None,
    financial_year: str | None = None,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Return executive KPIs and risk alerts for the Listed Company RPT Tracker."""
    tid = user.tenant_id
    assert tid is not None
    ensure_rpt_categories(db)
    ensure_tenant_approval_levels(db, tid)
    db.commit()

    app_q = select(RptApproval).where(RptApproval.tenant_id == tid)
    txn_q = select(RptActualTransaction).where(RptActualTransaction.tenant_id == tid)
    nc_q = select(RptNonCompliance).where(RptNonCompliance.tenant_id == tid)
    if company_id:
        app_q = app_q.where(RptApproval.company_id == company_id)
        txn_q = txn_q.where(RptActualTransaction.company_id == company_id)
        nc_q = nc_q.where(RptNonCompliance.company_id == company_id)
    if financial_year:
        app_q = app_q.where(RptApproval.financial_year == financial_year)
        txn_q = txn_q.where(RptActualTransaction.financial_year == financial_year)

    approvals = list(db.scalars(app_q).all())
    txns = list(db.scalars(txn_q).all())
    ncs = list(db.scalars(nc_q).all())

    active_apps = [a for a in approvals if a.status in {"APPROVED", "ACTIVE"}]
    total_approved_limit = sum(a.approved_limit_inr for a in active_apps)
    total_utilized_against_active = sum(get_approval_utilization(db, a.id) for a in active_apps)
    total_actual_value = sum(t.transaction_amount_inr for t in txns)
    unapproved_txns = [t for t in txns if t.approval_id is None]
    non_compliant_txns = [t for t in txns if t.compliance_status == "NON_COMPLIANT"]
    material_apps = [a for a in approvals if a.is_material]
    pending_apps = [a for a in approvals if a.status == "PENDING_APPROVAL"]
    open_ncs = [n for n in ncs if n.status not in {"CLOSED", "WAIVED_BY_AC"}]
    critical_ncs = [n for n in open_ncs if n.severity == "CRITICAL"]
    total_parties = db.scalar(select(func.count(RelatedParty.id)).where(RelatedParty.tenant_id == tid, RelatedParty.is_active.is_(True))) or 0

    utilization_alerts = []
    companies, parties, _, _, _ = _lookups(db, tid)
    for a in active_apps:
        used = get_approval_utilization(db, a.id)
        pct = (used / a.approved_limit_inr * 100.0) if a.approved_limit_inr > 0 else 0.0
        if pct >= 75.0:
            utilization_alerts.append({
                "approval_id": a.id,
                "approval_code": a.approval_code,
                "company_name": companies.get(a.company_id, ""),
                "related_party_name": parties[a.related_party_id].name if a.related_party_id in parties else "",
                "approved_limit_inr": round(a.approved_limit_inr, 2),
                "utilized_amount_inr": round(used, 2),
                "utilization_pct": round(pct, 1),
                "is_breached": used > a.approved_limit_inr,
            })
    utilization_alerts.sort(key=lambda x: x["utilization_pct"], reverse=True)

    return {
        "total_related_parties": int(total_parties),
        "total_approvals": len(approvals),
        "active_approvals": len(active_apps),
        "pending_approvals": len(pending_apps),
        "material_approvals": len(material_apps),
        "total_approved_limit_inr": round(total_approved_limit, 2),
        "total_utilized_inr": round(total_utilized_against_active, 2),
        "total_balance_inr": round(max(total_approved_limit - total_utilized_against_active, 0.0), 2),
        "total_actual_value_inr": round(total_actual_value, 2),
        "total_transactions": len(txns),
        "unapproved_transactions": len(unapproved_txns),
        "non_compliant_transactions": len(non_compliant_txns),
        "open_non_compliances": len(open_ncs),
        "critical_non_compliances": len(critical_ncs),
        "total_exposure_inr": round(sum(n.excess_amount_inr for n in open_ncs), 2),
        "utilization_alerts": utilization_alerts[:8],
    }


# =============================================================================
# Listed Entity Profiles & Materiality Thresholds
# =============================================================================


@router.get("/profiles")
def list_entity_profiles(
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """List all companies in the tenant with their listed-entity RPT materiality profiles."""
    tid = user.tenant_id
    assert tid is not None
    groups = {g.id: g.name for g in db.scalars(select(Group).where(Group.tenant_id == tid)).all()}
    companies = list(db.scalars(select(Company).where(Company.tenant_id == tid).order_by(Company.name)).all())
    profiles = {
        p.company_id: p
        for p in db.scalars(select(RptEntityProfile).where(RptEntityProfile.tenant_id == tid)).all()
    }
    result = []
    for c in companies:
        p = profiles.get(c.id)
        thresholds = compute_materiality_thresholds(p)
        result.append({
            "company_id": c.id,
            "company_name": c.name,
            "group_name": groups.get(c.group_id, ""),
            "cin_or_reg_no": c.cin_or_reg_no,
            "has_profile": p is not None,
            "is_listed": p.is_listed if p else False,
            "stock_exchanges": p.stock_exchanges if p else "NSE, BSE",
            "scrip_code": p.scrip_code if p else None,
            "isin": p.isin if p else None,
            "financial_year": p.financial_year if p else financial_year_for_date(date.today()),
            "consolidated_turnover_inr": p.consolidated_turnover_inr if p else 0.0,
            "standalone_turnover_inr": p.standalone_turnover_inr if p else 0.0,
            "net_worth_inr": p.net_worth_inr if p else 0.0,
            "sebi_cap_inr": p.sebi_cap_inr if p else 10_000_000_000.0,
            "materiality_pct": p.materiality_pct if p else 10.0,
            "brand_royalty_pct": p.brand_royalty_pct if p else 5.0,
            "custom_threshold_inr": p.custom_threshold_inr if p else None,
            "omnibus_unforeseen_cap_inr": p.omnibus_unforeseen_cap_inr if p else 10_000_000.0,
            "audit_committee_members": p.audit_committee_members if p else None,
            "company_secretary_email": p.company_secretary_email if p else None,
            "computed_thresholds": thresholds,
        })
    return result


@router.put("/profiles")
def upsert_entity_profile(
    payload: RptEntityProfileUpsert,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Create or update listed entity configuration and SEBI materiality thresholds."""
    _ensure_manager(user)
    tid = user.tenant_id
    assert tid is not None
    company = _get_tenant_company(db, tid, payload.company_id)

    profile = db.scalar(
        select(RptEntityProfile).where(
            RptEntityProfile.tenant_id == tid, RptEntityProfile.company_id == company.id
        )
    )
    if not profile:
        profile = RptEntityProfile(tenant_id=tid, company_id=company.id)
        db.add(profile)

    for field in [
        "is_listed", "stock_exchanges", "scrip_code", "isin", "financial_year",
        "consolidated_turnover_inr", "standalone_turnover_inr", "net_worth_inr",
        "sebi_cap_inr", "materiality_pct", "brand_royalty_pct", "custom_threshold_inr",
        "omnibus_unforeseen_cap_inr", "audit_committee_members", "company_secretary_email",
    ]:
        setattr(profile, field, getattr(payload, field))

    db.flush()
    thresholds = compute_materiality_thresholds(profile)
    record_audit_log(
        db,
        tenant_id=tid,
        user_id=user.id,
        entity_type="RptEntityProfile",
        entity_id=profile.id,
        action="UPSERT",
        new_value={"company": company.name, "consolidated_turnover_inr": profile.consolidated_turnover_inr, "thresholds": thresholds},
    )
    db.commit()
    return {"id": profile.id, "company_id": company.id, "computed_thresholds": thresholds}


# =============================================================================
# RPT Category Master Maintenance
# =============================================================================


@router.get("/categories")
def list_rpt_categories(
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    tid = user.tenant_id
    assert tid is not None
    ensure_rpt_categories(db)
    db.commit()
    cats = list(
        db.scalars(
            select(RptCategory)
            .where((RptCategory.tenant_id.is_(None)) | (RptCategory.tenant_id == tid))
            .order_by(RptCategory.name)
        ).all()
    )
    return [
        {
            "id": c.id,
            "code": c.code,
            "name": c.name,
            "description": c.description,
            "is_system": c.tenant_id is None,
            "section_188_applicable": c.section_188_applicable,
            "is_brand_royalty": c.is_brand_royalty,
            "is_loan_or_guarantee": c.is_loan_or_guarantee,
            "requires_valuation_report": c.requires_valuation_report,
            "default_arms_length_method": c.default_arms_length_method,
            "is_active": c.is_active,
        }
        for c in cats
    ]


@router.post("/categories", status_code=status.HTTP_201_CREATED)
def create_rpt_category(
    payload: RptCategoryCreate,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    _ensure_manager(user)
    tid = user.tenant_id
    assert tid is not None
    code = payload.code.strip().upper().replace(" ", "_")
    exists = db.scalar(
        select(RptCategory.id).where(RptCategory.tenant_id == tid, RptCategory.code == code)
    )
    if exists:
        raise HTTPException(status_code=400, detail="RPT category code already exists in your workspace.")

    cat = RptCategory(
        tenant_id=tid,
        code=code,
        name=payload.name.strip(),
        description=payload.description,
        section_188_applicable=payload.section_188_applicable,
        is_brand_royalty=payload.is_brand_royalty,
        is_loan_or_guarantee=payload.is_loan_or_guarantee,
        requires_valuation_report=payload.requires_valuation_report,
        default_arms_length_method=payload.default_arms_length_method,
    )
    db.add(cat)
    db.flush()
    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="RptCategory", entity_id=cat.id, action="CREATE", new_value={"code": cat.code, "name": cat.name})
    db.commit()
    return {"id": cat.id, "code": cat.code, "name": cat.name}


# =============================================================================
# Related Party Master & Ownership Hierarchy Tree
# =============================================================================


@router.get("/parties")
def list_related_parties(
    relationship_category: str | None = None,
    active_only: bool = False,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    tid = user.tenant_id
    assert tid is not None
    q = select(RelatedParty).where(RelatedParty.tenant_id == tid)
    if relationship_category:
        q = q.where(RelatedParty.relationship_category == relationship_category)
    if active_only:
        q = q.where(RelatedParty.is_active.is_(True))
    parties = list(db.scalars(q.order_by(RelatedParty.name)).all())
    all_names = {p.id: p.name for p in db.scalars(select(RelatedParty).where(RelatedParty.tenant_id == tid)).all()}
    company_names = {c.id: c.name for c in db.scalars(select(Company).where(Company.tenant_id == tid)).all()}
    return [_serialize_party(p, all_names, company_names) for p in parties]


@router.get("/parties/tree")
def get_related_parties_tree(
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Return hierarchical Ultimate Holding -> Holding -> Subsidiary -> Step-down / Associate tree."""
    tid = user.tenant_id
    assert tid is not None
    parties = list(db.scalars(select(RelatedParty).where(RelatedParty.tenant_id == tid).order_by(RelatedParty.name)).all())
    all_names = {p.id: p.name for p in parties}
    company_names = {c.id: c.name for c in db.scalars(select(Company).where(Company.tenant_id == tid)).all()}
    nodes = {p.id: {**_serialize_party(p, all_names, company_names), "children": []} for p in parties}
    roots = []
    for p in parties:
        node = nodes[p.id]
        if p.parent_party_id and p.parent_party_id in nodes:
            nodes[p.parent_party_id]["children"].append(node)
        else:
            roots.append(node)
    return roots


@router.post("/parties", status_code=status.HTTP_201_CREATED)
def create_related_party(
    payload: RelatedPartyCreate,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    _ensure_manager(user)
    tid = user.tenant_id
    assert tid is not None
    code = payload.party_code.strip().upper()
    if db.scalar(select(RelatedParty.id).where(RelatedParty.tenant_id == tid, RelatedParty.party_code == code)):
        raise HTTPException(status_code=400, detail="Related party code already exists.")
    if payload.parent_party_id:
        _get_tenant_party(db, tid, payload.parent_party_id)
    if payload.linked_company_id:
        _get_tenant_company(db, tid, payload.linked_company_id)

    party = RelatedParty(
        tenant_id=tid,
        party_code=code,
        name=payload.name.strip(),
        parent_party_id=payload.parent_party_id,
        linked_company_id=payload.linked_company_id,
        relationship_category=payload.relationship_category.upper(),
        governing_standard=payload.governing_standard.upper(),
        pan_tax_id=payload.pan_tax_id.strip().upper() if payload.pan_tax_id else None,
        cin_or_llpin=payload.cin_or_llpin,
        ownership_pct=payload.ownership_pct,
        country=payload.country,
        is_wholly_owned_exempt=payload.is_wholly_owned_exempt,
        effective_from=payload.effective_from,
        effective_to=payload.effective_to,
        notes=payload.notes,
    )
    db.add(party)
    db.flush()
    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="RelatedParty", entity_id=party.id, action="CREATE", new_value={"party_code": party.party_code, "name": party.name, "relationship": party.relationship_category})
    db.commit()
    return {"id": party.id, "party_code": party.party_code, "name": party.name}


@router.patch("/parties/{party_id}")
def update_related_party(
    party_id: int,
    payload: RelatedPartyUpdate,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    _ensure_manager(user)
    tid = user.tenant_id
    assert tid is not None
    party = _get_tenant_party(db, tid, party_id)

    data = payload.model_dump(exclude_unset=True)
    if "parent_party_id" in data:
        if data["parent_party_id"] is not None:
            _get_tenant_party(db, tid, data["parent_party_id"])
        _check_party_cycle(db, tid, party.id, data["parent_party_id"])
    if "linked_company_id" in data and data["linked_company_id"] is not None:
        _get_tenant_company(db, tid, data["linked_company_id"])

    for k, v in data.items():
        if k in {"relationship_category", "governing_standard"} and v is not None:
            v = v.upper()
        setattr(party, k, v)

    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="RelatedParty", entity_id=party.id, action="UPDATE", new_value={"name": party.name, "is_active": party.is_active})
    db.commit()
    return {"id": party.id, "name": party.name, "is_active": party.is_active}


# =============================================================================
# Configurable Approval Hierarchy Matrix Maintenance
# =============================================================================


@router.get("/approval-levels")
def list_approval_levels(
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    tid = user.tenant_id
    assert tid is not None
    levels = ensure_tenant_approval_levels(db, tid)
    db.commit()
    users = {u.id: u.full_name for u in db.scalars(select(User).where(User.tenant_id == tid)).all()}
    return [
        {
            "id": l.id,
            "company_id": l.company_id,
            "level_order": l.level_order,
            "level_code": l.level_code,
            "level_name": l.level_name,
            "description": l.description,
            "required_role": l.required_role,
            "default_approver_user_id": l.default_approver_user_id,
            "default_approver_name": users.get(l.default_approver_user_id) if l.default_approver_user_id else None,
            "applies_when": l.applies_when,
            "min_value_inr": l.min_value_inr,
            "requires_resolution_ref": l.requires_resolution_ref,
            "is_independent_only": l.is_independent_only,
            "is_active": l.is_active,
        }
        for l in levels
    ]


@router.post("/approval-levels", status_code=status.HTTP_201_CREATED)
def upsert_approval_level(
    payload: RptApprovalLevelUpsert,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    _ensure_manager(user)
    tid = user.tenant_id
    assert tid is not None
    if payload.company_id:
        _get_tenant_company(db, tid, payload.company_id)
    if payload.default_approver_user_id:
        u = db.scalar(select(User).where(User.id == payload.default_approver_user_id, User.tenant_id == tid))
        if not u:
            raise HTTPException(status_code=400, detail="Default approver user not found in your workspace.")

    code = payload.level_code.strip().upper().replace(" ", "_")
    lvl = db.scalar(
        select(RptApprovalLevel).where(
            RptApprovalLevel.tenant_id == tid, RptApprovalLevel.level_code == code
        )
    )
    if not lvl:
        lvl = RptApprovalLevel(tenant_id=tid, level_code=code)
        db.add(lvl)

    lvl.company_id = payload.company_id
    lvl.level_order = payload.level_order
    lvl.level_name = payload.level_name.strip()
    lvl.description = payload.description
    lvl.required_role = payload.required_role.upper()
    lvl.default_approver_user_id = payload.default_approver_user_id
    lvl.applies_when = payload.applies_when.upper()
    lvl.min_value_inr = payload.min_value_inr
    lvl.requires_resolution_ref = payload.requires_resolution_ref
    lvl.is_independent_only = payload.is_independent_only
    lvl.is_active = payload.is_active

    db.flush()
    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="RptApprovalLevel", entity_id=lvl.id, action="UPSERT", new_value={"level_code": lvl.level_code, "level_order": lvl.level_order})
    db.commit()
    return {"id": lvl.id, "level_code": lvl.level_code, "level_name": lvl.level_name}


@router.delete("/approval-levels/{level_id}")
def delete_approval_level(
    level_id: int,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Hide an approval level instead of deleting it (preserved permanently for audit history)."""
    _ensure_manager(user)
    tid = user.tenant_id
    assert tid is not None
    lvl = db.scalar(select(RptApprovalLevel).where(RptApprovalLevel.id == level_id, RptApprovalLevel.tenant_id == tid))
    if not lvl:
        raise HTTPException(status_code=404, detail="Approval level not found.")
    lvl.is_hidden = True
    lvl.is_active = False
    lvl.hidden_at = utcnow()
    lvl.hidden_by = user.id
    record_audit_log(
        db,
        tenant_id=tid,
        user_id=user.id,
        entity_type="RptApprovalLevel",
        entity_id=level_id,
        action="HIDE",
        old_value={"is_hidden": False, "level_code": lvl.level_code},
        new_value={"is_hidden": True, "is_active": False},
    )
    db.commit()
    return {"hidden": True, "deleted": False, "id": lvl.id}


@router.post("/approval-levels/{level_id}/restore")
def restore_approval_level(
    level_id: int,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Restore a previously hidden RPT approval level."""
    _ensure_manager(user)
    tid = user.tenant_id
    assert tid is not None
    lvl = db.scalar(select(RptApprovalLevel).where(RptApprovalLevel.id == level_id, RptApprovalLevel.tenant_id == tid))
    if not lvl:
        raise HTTPException(status_code=404, detail="Approval level not found.")
    lvl.is_hidden = False
    lvl.is_active = True
    lvl.hidden_at = None
    lvl.hidden_by = None
    lvl.hidden_reason = None
    record_audit_log(
        db,
        tenant_id=tid,
        user_id=user.id,
        entity_type="RptApprovalLevel",
        entity_id=level_id,
        action="RESTORE",
        old_value={"is_hidden": True},
        new_value={"is_hidden": False, "is_active": True, "level_code": lvl.level_code},
    )
    db.commit()
    return {"hidden": False, "id": lvl.id}


# =============================================================================
# RPT Approval Register & Multi-Level Workflow
# =============================================================================


@router.get("/approvals")
def list_rpt_approvals(
    company_id: int | None = None,
    related_party_id: int | None = None,
    financial_year: str | None = None,
    approval_type: str | None = None,
    status_filter: str | None = Query(None, alias="status"),
    material_only: bool = False,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    tid = user.tenant_id
    assert tid is not None
    q = select(RptApproval).where(RptApproval.tenant_id == tid)
    if company_id:
        q = q.where(RptApproval.company_id == company_id)
    if related_party_id:
        q = q.where(RptApproval.related_party_id == related_party_id)
    if financial_year:
        q = q.where(RptApproval.financial_year == financial_year)
    if approval_type:
        q = q.where(RptApproval.approval_type == approval_type.upper())
    if status_filter:
        q = q.where(RptApproval.status == status_filter.upper())
    if material_only:
        q = q.where(RptApproval.is_material.is_(True))

    items = list(db.scalars(q.order_by(RptApproval.id.desc())).all())
    companies, parties, cats, users, _ = _lookups(db, tid)
    return [_serialize_approval(db, a, companies=companies, parties=parties, cats=cats, users=users) for a in items]


@router.get("/approvals/{approval_id}")
def get_rpt_approval(
    approval_id: int,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    tid = user.tenant_id
    assert tid is not None
    app = db.scalar(select(RptApproval).where(RptApproval.id == approval_id, RptApproval.tenant_id == tid))
    if not app:
        raise HTTPException(status_code=404, detail="RPT approval record not found.")
    companies, parties, cats, users, _ = _lookups(db, tid)
    return _serialize_approval(db, app, companies=companies, parties=parties, cats=cats, users=users, include_steps=True)


@router.post("/approvals", status_code=status.HTTP_201_CREATED)
def create_rpt_approval(
    payload: RptApprovalCreate,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    _ensure_not_auditor(user)
    tid = user.tenant_id
    assert tid is not None
    company = _get_tenant_company(db, tid, payload.company_id)
    party = _get_tenant_party(db, tid, payload.related_party_id)
    cat = _get_accessible_category(db, tid, payload.category_id)
    if payload.branch_id:
        br = db.scalar(select(Branch).where(Branch.id == payload.branch_id, Branch.tenant_id == tid))
        if not br:
            raise HTTPException(status_code=404, detail="Branch not found in your workspace.")
    if payload.valid_to < payload.valid_from:
        raise HTTPException(status_code=400, detail="Valid To date must be on or after Valid From date.")

    app_type = payload.approval_type.upper()
    if app_type == "OMNIBUS" and (payload.valid_to - payload.valid_from).days > 366:
        raise HTTPException(
            status_code=400,
            detail="SEBI LODR Reg 23(3)(e): Omnibus approvals cannot exceed 1 financial year (366 days).",
        )

    is_material, threshold = evaluate_materiality(
        db, tenant_id=tid, company_id=company.id, category=cat, amount_inr=payload.approved_limit_inr
    )
    app_code = next_rpt_code(db, tid, "RPT-APP", RptApproval, "approval_code", payload.valid_from.year)
    approval = RptApproval(
        tenant_id=tid,
        approval_code=app_code,
        company_id=company.id,
        branch_id=payload.branch_id,
        related_party_id=party.id,
        category_id=cat.id,
        parent_approval_id=payload.parent_approval_id,
        financial_year=payload.financial_year,
        approval_type=app_type,
        transaction_direction=payload.transaction_direction.upper(),
        nature_description=payload.nature_description.strip(),
        approved_limit_inr=round(payload.approved_limit_inr, 2),
        per_transaction_limit_inr=round(payload.per_transaction_limit_inr, 2) if payload.per_transaction_limit_inr else None,
        is_ordinary_course=payload.is_ordinary_course,
        is_arms_length=payload.is_arms_length,
        arms_length_basis=payload.arms_length_basis or cat.default_arms_length_method,
        pricing_justification=payload.pricing_justification,
        is_material=is_material,
        is_material_modification=payload.is_material_modification,
        is_wos_exempt=party.is_wholly_owned_exempt,
        threshold_snapshot_inr=threshold,
        valid_from=payload.valid_from,
        valid_to=payload.valid_to,
        status="PENDING_APPROVAL" if payload.submit_immediately else "DRAFT",
        created_by=user.id,
        notes=payload.notes,
    )
    db.add(approval)
    db.flush()
    if payload.submit_immediately:
        build_approval_steps(db, approval)

    record_audit_log(
        db,
        tenant_id=tid,
        user_id=user.id,
        entity_type="RptApproval",
        entity_id=approval.id,
        action="CREATE",
        new_value={"approval_code": approval.approval_code, "limit": approval.approved_limit_inr, "is_material": approval.is_material},
    )
    db.commit()
    companies, parties, cats, users, _ = _lookups(db, tid)
    return _serialize_approval(db, approval, companies=companies, parties=parties, cats=cats, users=users)


@router.patch("/approvals/{approval_id}")
def update_rpt_approval(
    approval_id: int,
    payload: RptApprovalUpdate,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    _ensure_manager(user)
    tid = user.tenant_id
    assert tid is not None
    app = db.scalar(select(RptApproval).where(RptApproval.id == approval_id, RptApproval.tenant_id == tid))
    if not app:
        raise HTTPException(status_code=404, detail="RPT approval record not found.")

    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        if k == "status" and v is not None:
            v = v.upper()
        setattr(app, k, v)

    if app.approved_limit_inr:
        cat = db.get(RptCategory, app.category_id)
        if cat:
            app.is_material, app.threshold_snapshot_inr = evaluate_materiality(
                db, tenant_id=tid, company_id=app.company_id, category=cat, amount_inr=app.approved_limit_inr
            )

    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="RptApproval", entity_id=app.id, action="UPDATE", new_value={"status": app.status, "approved_limit_inr": app.approved_limit_inr})
    db.commit()
    companies, parties, cats, users, _ = _lookups(db, tid)
    return _serialize_approval(db, app, companies=companies, parties=parties, cats=cats, users=users)


@router.post("/approvals/{approval_id}/submit")
def submit_rpt_approval(
    approval_id: int,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Submit a DRAFT or REJECTED RPT approval into the configured Approval Hierarchy."""
    _ensure_not_auditor(user)
    tid = user.tenant_id
    assert tid is not None
    app = db.scalar(select(RptApproval).where(RptApproval.id == approval_id, RptApproval.tenant_id == tid))
    if not app:
        raise HTTPException(status_code=404, detail="RPT approval record not found.")
    if app.status not in {"DRAFT", "REJECTED"}:
        raise HTTPException(status_code=400, detail=f"Cannot submit approval in status '{app.status}'.")

    steps = build_approval_steps(db, app)
    if not steps:
        app.status = "ACTIVE" if app.valid_from <= date.today() <= app.valid_to else "APPROVED"
    else:
        app.status = "PENDING_APPROVAL"

    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="RptApproval", entity_id=app.id, action="SUBMIT_FOR_APPROVAL", new_value={"steps_count": len(steps)})
    db.commit()
    companies, parties, cats, users, _ = _lookups(db, tid)
    return _serialize_approval(db, app, companies=companies, parties=parties, cats=cats, users=users)


@router.post("/approvals/{approval_id}/steps/{step_id}/act")
def act_on_approval_step(
    approval_id: int,
    step_id: int,
    payload: RptApprovalStepAction,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Approve or reject the current pending step in the RPT Approval Hierarchy."""
    _ensure_not_auditor(user)
    tid = user.tenant_id
    assert tid is not None
    app = db.scalar(select(RptApproval).where(RptApproval.id == approval_id, RptApproval.tenant_id == tid))
    if not app:
        raise HTTPException(status_code=404, detail="RPT approval record not found.")
    step = db.scalar(
        select(RptApprovalStep).where(
            RptApprovalStep.id == step_id,
            RptApprovalStep.approval_id == app.id,
            RptApprovalStep.tenant_id == tid,
            RptApprovalStep.is_hidden.is_(False),
        )
    )
    if not step:
        raise HTTPException(status_code=404, detail="Approval step not found.")
    if step.status != "PENDING":
        raise HTTPException(status_code=400, detail=f"Step already processed ({step.status}).")

    # Enforce hierarchy order: earlier steps must be approved first
    prior_pending = db.scalar(
        select(RptApprovalStep.id).where(
            RptApprovalStep.approval_id == app.id,
            RptApprovalStep.level_order < step.level_order,
            RptApprovalStep.status == "PENDING",
            RptApprovalStep.is_hidden.is_(False),
        )
    )
    if prior_pending:
        raise HTTPException(status_code=400, detail="Earlier hierarchy approval level must be completed first.")

    # Enforce role rank
    if ROLE_RANK.get(user.role, 0) < ROLE_RANK.get(step.required_role, 1):
        raise HTTPException(
            status_code=403,
            detail=f"Role '{step.required_role}' or higher is required to act on '{step.level_name}'.",
        )

    action = payload.action.upper()
    if action not in {"APPROVE", "REJECT"}:
        raise HTTPException(status_code=400, detail="Action must be APPROVE or REJECT.")

    if action == "APPROVE" and step.requires_resolution_ref and not (payload.resolution_ref and payload.resolution_ref.strip()):
        raise HTTPException(status_code=400, detail=f"Resolution reference is mandatory for '{step.level_name}'.")

    step.status = "APPROVED" if action == "APPROVE" else "REJECTED"
    step.resolution_ref = payload.resolution_ref.strip() if payload.resolution_ref else None
    step.meeting_date = payload.meeting_date or date.today()
    step.comments = payload.comments
    step.acted_by = user.id
    step.acted_at = utcnow()
    db.flush()

    if action == "APPROVE":
        # Mirror key statutory resolutions onto the approval header
        if step.level_code == "AUDIT_COMMITTEE":
            app.ac_resolution_ref = step.resolution_ref
            app.audit_committee_date = step.meeting_date
        elif step.level_code == "BOARD_OF_DIRECTORS":
            app.board_resolution_ref = step.resolution_ref
            app.board_approval_date = step.meeting_date
        elif step.level_code == "SHAREHOLDERS":
            app.shareholder_resolution_ref = step.resolution_ref
            app.shareholder_approval_date = step.meeting_date

        next_pending = db.scalar(
            select(RptApprovalStep)
            .where(
                RptApprovalStep.approval_id == app.id,
                RptApprovalStep.status == "PENDING",
                RptApprovalStep.is_hidden.is_(False),
            )
            .order_by(RptApprovalStep.level_order)
        )
        if next_pending:
            app.current_level_order = next_pending.level_order
        else:
            app.status = "ACTIVE" if app.valid_from <= date.today() <= app.valid_to else "APPROVED"
    else:
        app.status = "REJECTED"

    record_audit_log(
        db,
        tenant_id=tid,
        user_id=user.id,
        entity_type="RptApprovalStep",
        entity_id=step.id,
        action=f"STEP_{action}",
        new_value={"approval_code": app.approval_code, "level": step.level_code, "resolution_ref": step.resolution_ref},
    )
    db.commit()
    companies, parties, cats, users, _ = _lookups(db, tid)
    return _serialize_approval(db, app, companies=companies, parties=parties, cats=cats, users=users)


# =============================================================================
# Actual RPT Transaction Records & CSV Import
# =============================================================================


@router.get("/transactions")
def list_rpt_transactions(
    company_id: int | None = None,
    related_party_id: int | None = None,
    approval_id: int | None = None,
    financial_year: str | None = None,
    period_half: str | None = None,
    compliance_status: str | None = None,
    unapproved_only: bool = False,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    tid = user.tenant_id
    assert tid is not None
    q = select(RptActualTransaction).where(RptActualTransaction.tenant_id == tid)
    if company_id:
        q = q.where(RptActualTransaction.company_id == company_id)
    if related_party_id:
        q = q.where(RptActualTransaction.related_party_id == related_party_id)
    if approval_id:
        q = q.where(RptActualTransaction.approval_id == approval_id)
    if financial_year:
        q = q.where(RptActualTransaction.financial_year == financial_year)
    if period_half:
        q = q.where(RptActualTransaction.period_half == period_half.upper())
    if compliance_status:
        q = q.where(RptActualTransaction.compliance_status == compliance_status.upper())
    if unapproved_only:
        q = q.where(RptActualTransaction.approval_id.is_(None))

    txns = list(db.scalars(q.order_by(RptActualTransaction.transaction_date.desc(), RptActualTransaction.id.desc())).all())
    companies, parties, cats, users, approvals = _lookups(db, tid)
    return [
        _serialize_transaction(t, companies=companies, parties=parties, cats=cats, approvals=approvals, users=users)
        for t in txns
    ]


@router.post("/transactions", status_code=status.HTTP_201_CREATED)
def record_rpt_transaction(
    payload: RptActualTransactionCreate,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Record an actual RPT transaction and automatically evaluate compliance / log breaches."""
    _ensure_not_auditor(user)
    tid = user.tenant_id
    assert tid is not None
    company = _get_tenant_company(db, tid, payload.company_id)
    party = _get_tenant_party(db, tid, payload.related_party_id)
    cat = _get_accessible_category(db, tid, payload.category_id)
    if payload.approval_id:
        app = db.scalar(select(RptApproval).where(RptApproval.id == payload.approval_id, RptApproval.tenant_id == tid))
        if not app:
            raise HTTPException(status_code=404, detail="Linked RPT approval not found in your workspace.")

    txn_code = next_rpt_code(db, tid, "RPT-TXN", RptActualTransaction, "transaction_code", payload.transaction_date.year)
    txn = RptActualTransaction(
        tenant_id=tid,
        transaction_code=txn_code,
        company_id=company.id,
        branch_id=payload.branch_id,
        related_party_id=party.id,
        category_id=cat.id,
        approval_id=payload.approval_id,
        financial_year=financial_year_for_date(payload.transaction_date),
        period_half=period_half_for_date(payload.transaction_date),
        transaction_date=payload.transaction_date,
        voucher_or_invoice_no=payload.voucher_or_invoice_no,
        description=payload.description.strip(),
        transaction_amount_inr=round(payload.transaction_amount_inr, 2),
        tax_amount_inr=round(payload.tax_amount_inr, 2),
        outstanding_balance_inr=round(payload.outstanding_balance_inr, 2),
        is_ordinary_course=payload.is_ordinary_course,
        is_arms_length=payload.is_arms_length,
        interest_rate_pct=payload.interest_rate_pct,
        tenure_months=payload.tenure_months,
        security_details=payload.security_details,
        recorded_by=user.id,
        notes=payload.notes,
    )
    db.add(txn)
    db.flush()

    eval_result = evaluate_transaction_compliance(db, txn, auto_log_nc=True)
    record_audit_log(
        db,
        tenant_id=tid,
        user_id=user.id,
        entity_type="RptActualTransaction",
        entity_id=txn.id,
        action="RECORD_ACTUAL",
        new_value={
            "transaction_code": txn.transaction_code,
            "amount_inr": txn.transaction_amount_inr,
            "compliance_status": txn.compliance_status,
        },
    )
    db.commit()
    companies, parties, cats, users, approvals = _lookups(db, tid)
    out = _serialize_transaction(txn, companies=companies, parties=parties, cats=cats, approvals=approvals, users=users)
    out["compliance_findings"] = eval_result["findings"]
    return out


@router.patch("/transactions/{txn_id}")
def update_rpt_transaction(
    txn_id: int,
    payload: RptActualTransactionUpdate,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    _ensure_manager(user)
    tid = user.tenant_id
    assert tid is not None
    txn = db.scalar(select(RptActualTransaction).where(RptActualTransaction.id == txn_id, RptActualTransaction.tenant_id == tid))
    if not txn:
        raise HTTPException(status_code=404, detail="Transaction record not found.")

    data = payload.model_dump(exclude_unset=True)
    if data.pop("unlink_approval", False):
        txn.approval_id = None
    elif "approval_id" in data and data["approval_id"] is not None:
        app = db.scalar(select(RptApproval).where(RptApproval.id == data["approval_id"], RptApproval.tenant_id == tid))
        if not app:
            raise HTTPException(status_code=404, detail="Linked approval not found.")
        txn.approval_id = app.id
        data.pop("approval_id", None)

    for k, v in data.items():
        if k == "verification_status" and v is not None:
            v = v.upper()
            if v == "VERIFIED":
                txn.verified_by = user.id
                txn.verified_at = utcnow()
        setattr(txn, k, v)

    evaluate_transaction_compliance(db, txn, auto_log_nc=True)
    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="RptActualTransaction", entity_id=txn.id, action="UPDATE", new_value={"compliance_status": txn.compliance_status, "verification_status": txn.verification_status})
    db.commit()
    companies, parties, cats, users, approvals = _lookups(db, tid)
    return _serialize_transaction(txn, companies=companies, parties=parties, cats=cats, approvals=approvals, users=users)


@router.post("/transactions/import-csv")
def import_transactions_csv(
    file: UploadFile = File(...),
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Bulk import actual RPT transactions from CSV and run automatic compliance checks.

    Expected columns: company_name, party_code, category_code, transaction_date (YYYY-MM-DD),
    amount_inr, description, [approval_code], [voucher_no], [tax_inr], [outstanding_inr],
    [is_ordinary_course], [is_arms_length]
    """
    _ensure_manager(user)
    tid = user.tenant_id
    assert tid is not None
    raw = file.file.read().decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(raw))

    companies_by_name = {c.name.lower(): c for c in db.scalars(select(Company).where(Company.tenant_id == tid)).all()}
    parties_by_code = {p.party_code.upper(): p for p in db.scalars(select(RelatedParty).where(RelatedParty.tenant_id == tid)).all()}
    cats_by_code = {
        c.code.upper(): c
        for c in db.scalars(select(RptCategory).where((RptCategory.tenant_id.is_(None)) | (RptCategory.tenant_id == tid))).all()
    }
    apps_by_code = {a.approval_code.upper(): a for a in db.scalars(select(RptApproval).where(RptApproval.tenant_id == tid)).all()}

    imported = 0
    flagged = 0
    errors: list[str] = []

    for idx, row in enumerate(reader, start=2):
        try:
            comp = companies_by_name.get((row.get("company_name") or "").strip().lower())
            party = parties_by_code.get((row.get("party_code") or "").strip().upper())
            cat = cats_by_code.get((row.get("category_code") or "").strip().upper())
            if not comp or not party or not cat:
                raise ValueError("Invalid company_name, party_code, or category_code.")
            t_date = date.fromisoformat((row.get("transaction_date") or "").strip())
            amt = float((row.get("amount_inr") or "0").strip().replace(",", ""))
            if amt <= 0:
                raise ValueError("amount_inr must be > 0.")
            app_code = (row.get("approval_code") or "").strip().upper()
            app = apps_by_code.get(app_code) if app_code else None

            def _bool_val(v: str | None) -> bool:
                if v is None or v.strip() == "":
                    return True
                return v.strip().lower() in {"1", "true", "yes", "y"}

            txn_code = next_rpt_code(db, tid, "RPT-TXN", RptActualTransaction, "transaction_code", t_date.year)
            txn = RptActualTransaction(
                tenant_id=tid,
                transaction_code=txn_code,
                company_id=comp.id,
                related_party_id=party.id,
                category_id=cat.id,
                approval_id=app.id if app else None,
                financial_year=financial_year_for_date(t_date),
                period_half=period_half_for_date(t_date),
                transaction_date=t_date,
                voucher_or_invoice_no=(row.get("voucher_no") or "").strip() or None,
                description=(row.get("description") or "Imported RPT Transaction").strip(),
                transaction_amount_inr=round(amt, 2),
                tax_amount_inr=round(float((row.get("tax_inr") or "0").strip().replace(",", "") or 0), 2),
                outstanding_balance_inr=round(float((row.get("outstanding_inr") or "0").strip().replace(",", "") or 0), 2),
                is_ordinary_course=_bool_val(row.get("is_ordinary_course")),
                is_arms_length=_bool_val(row.get("is_arms_length")),
                recorded_by=user.id,
            )
            db.add(txn)
            db.flush()
            res = evaluate_transaction_compliance(db, txn, auto_log_nc=True)
            imported += 1
            if res["compliance_status"] != "COMPLIANT":
                flagged += 1
        except Exception as exc:
            errors.append(f"Row {idx}: {exc}")

    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="RptActualTransaction", entity_id=0, action="CSV_IMPORT", new_value={"imported": imported, "flagged": flagged, "errors": len(errors)})
    db.commit()
    return {"imported": imported, "flagged": flagged, "errors": errors}


# =============================================================================
# Non-Compliance & Exception Tracker
# =============================================================================


@router.get("/non-compliances")
def list_non_compliances(
    company_id: int | None = None,
    severity: str | None = None,
    status_filter: str | None = Query(None, alias="status"),
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    tid = user.tenant_id
    assert tid is not None
    q = select(RptNonCompliance).where(RptNonCompliance.tenant_id == tid)
    if company_id:
        q = q.where(RptNonCompliance.company_id == company_id)
    if severity:
        q = q.where(RptNonCompliance.severity == severity.upper())
    if status_filter:
        q = q.where(RptNonCompliance.status == status_filter.upper())

    items = list(db.scalars(q.order_by(RptNonCompliance.detected_date.desc(), RptNonCompliance.id.desc())).all())
    companies, parties, _, users, approvals = _lookups(db, tid)
    txns = {t.id: t.transaction_code for t in db.scalars(select(RptActualTransaction).where(RptActualTransaction.tenant_id == tid)).all()}
    return [
        {
            "id": n.id,
            "nc_code": n.nc_code,
            "company_id": n.company_id,
            "company_name": companies.get(n.company_id, ""),
            "related_party_id": n.related_party_id,
            "related_party_name": parties[n.related_party_id].name if n.related_party_id in parties else None,
            "approval_id": n.approval_id,
            "approval_code": approvals[n.approval_id].approval_code if n.approval_id in approvals else None,
            "transaction_id": n.transaction_id,
            "transaction_code": txns.get(n.transaction_id) if n.transaction_id else None,
            "issue_type": n.issue_type,
            "severity": n.severity,
            "title": n.title,
            "description": n.description,
            "regulatory_reference": n.regulatory_reference,
            "excess_amount_inr": round(n.excess_amount_inr, 2),
            "auto_detected": n.auto_detected,
            "detected_date": n.detected_date.isoformat(),
            "target_remediation_date": n.target_remediation_date.isoformat() if n.target_remediation_date else None,
            "status": n.status,
            "owner_user_id": n.owner_user_id,
            "owner_name": users.get(n.owner_user_id) if n.owner_user_id else None,
            "root_cause": n.root_cause,
            "remediation_plan": n.remediation_plan,
            "ac_note_ref": n.ac_note_ref,
            "closure_remarks": n.closure_remarks,
            "closed_by_name": users.get(n.closed_by) if n.closed_by else None,
            "closed_at": n.closed_at.isoformat() if n.closed_at else None,
        }
        for n in items
    ]


@router.post("/non-compliances", status_code=status.HTTP_201_CREATED)
def create_manual_non_compliance(
    payload: RptNonComplianceCreate,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    _ensure_manager(user)
    tid = user.tenant_id
    assert tid is not None
    _get_tenant_company(db, tid, payload.company_id)
    nc_code = next_rpt_code(db, tid, "RPT-NC", RptNonCompliance, "nc_code")
    nc = RptNonCompliance(
        tenant_id=tid,
        nc_code=nc_code,
        company_id=payload.company_id,
        related_party_id=payload.related_party_id,
        approval_id=payload.approval_id,
        transaction_id=payload.transaction_id,
        issue_type=payload.issue_type.upper(),
        severity=payload.severity.upper(),
        title=payload.title.strip(),
        description=payload.description.strip(),
        regulatory_reference=payload.regulatory_reference,
        excess_amount_inr=round(payload.excess_amount_inr, 2),
        auto_detected=False,
        detected_date=date.today(),
        target_remediation_date=payload.target_remediation_date,
        owner_user_id=payload.owner_user_id,
        root_cause=payload.root_cause,
        remediation_plan=payload.remediation_plan,
        status="OPEN",
    )
    db.add(nc)
    db.flush()
    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="RptNonCompliance", entity_id=nc.id, action="CREATE", new_value={"nc_code": nc.nc_code, "severity": nc.severity})
    db.commit()
    return {"id": nc.id, "nc_code": nc.nc_code, "status": nc.status}


@router.patch("/non-compliances/{nc_id}")
def update_non_compliance(
    nc_id: int,
    payload: RptNonComplianceUpdate,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    _ensure_manager(user)
    tid = user.tenant_id
    assert tid is not None
    nc = db.scalar(select(RptNonCompliance).where(RptNonCompliance.id == nc_id, RptNonCompliance.tenant_id == tid))
    if not nc:
        raise HTTPException(status_code=404, detail="Non-compliance entry not found.")

    data = payload.model_dump(exclude_unset=True)
    for k, v in data.items():
        if k in {"severity", "status"} and v is not None:
            v = v.upper()
        setattr(nc, k, v)

    if nc.status in {"CLOSED", "WAIVED_BY_AC"} and nc.closed_at is None:
        nc.closed_by = user.id
        nc.closed_at = utcnow()

    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="RptNonCompliance", entity_id=nc.id, action="UPDATE", new_value={"status": nc.status, "ac_note_ref": nc.ac_note_ref})
    db.commit()
    return {"id": nc.id, "nc_code": nc.nc_code, "status": nc.status}


@router.post("/non-compliances/scan")
def trigger_compliance_scan(
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Run automated RPT compliance scan across all approvals, actuals, and disclosures."""
    _ensure_manager(user)
    tid = user.tenant_id
    assert tid is not None
    result = run_rpt_compliance_scan(db, tid)
    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="RptComplianceScan", entity_id=tid, action="SCAN", new_value=result)
    db.commit()
    return result


# =============================================================================
# Half-Yearly SEBI Reg 23(9) Disclosures & Exports
# =============================================================================


@router.get("/disclosures")
def list_disclosures(
    company_id: int | None = None,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    tid = user.tenant_id
    assert tid is not None
    q = select(RptDisclosure).where(RptDisclosure.tenant_id == tid)
    if company_id:
        q = q.where(RptDisclosure.company_id == company_id)
    discs = list(db.scalars(q.order_by(RptDisclosure.due_date.desc())).all())
    companies = {c.id: c.name for c in db.scalars(select(Company).where(Company.tenant_id == tid)).all()}
    result = []
    for d in discs:
        stats = db.execute(
            select(
                func.count(RptActualTransaction.id),
                func.coalesce(func.sum(RptActualTransaction.transaction_amount_inr), 0.0),
            ).where(
                RptActualTransaction.tenant_id == tid,
                RptActualTransaction.company_id == d.company_id,
                RptActualTransaction.financial_year == d.financial_year,
                RptActualTransaction.period_half == d.period_half,
            )
        ).one()
        result.append({
            "id": d.id,
            "company_id": d.company_id,
            "company_name": companies.get(d.company_id, ""),
            "financial_year": d.financial_year,
            "period_half": d.period_half,
            "due_date": d.due_date.isoformat(),
            "filed_date": d.filed_date.isoformat() if d.filed_date else None,
            "exchange_ref_no": d.exchange_ref_no,
            "exchanges": d.exchanges,
            "status": d.status,
            "transaction_count": int(stats[0] or 0),
            "total_value_inr": round(float(stats[1] or 0.0), 2),
            "notes": d.notes,
        })
    return result


@router.put("/disclosures")
def upsert_disclosure(
    payload: RptDisclosureUpsert,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    _ensure_manager(user)
    tid = user.tenant_id
    assert tid is not None
    _get_tenant_company(db, tid, payload.company_id)
    half = payload.period_half.upper()
    if half not in {"H1", "H2"}:
        raise HTTPException(status_code=400, detail="period_half must be H1 or H2.")

    disc = db.scalar(
        select(RptDisclosure).where(
            RptDisclosure.tenant_id == tid,
            RptDisclosure.company_id == payload.company_id,
            RptDisclosure.financial_year == payload.financial_year,
            RptDisclosure.period_half == half,
        )
    )
    if not disc:
        disc = RptDisclosure(
            tenant_id=tid,
            company_id=payload.company_id,
            financial_year=payload.financial_year,
            period_half=half,
            due_date=payload.due_date or disclosure_due_date(payload.financial_year, half),
        )
        db.add(disc)
    elif payload.due_date:
        disc.due_date = payload.due_date

    disc.filed_date = payload.filed_date
    disc.exchange_ref_no = payload.exchange_ref_no
    disc.exchanges = payload.exchanges
    disc.status = payload.status.upper()
    disc.notes = payload.notes
    disc.updated_by = user.id
    db.flush()
    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="RptDisclosure", entity_id=disc.id, action="UPSERT", new_value={"fy": disc.financial_year, "half": disc.period_half, "status": disc.status})
    db.commit()
    return {"id": disc.id, "status": disc.status, "due_date": disc.due_date.isoformat()}


@router.get("/exports/reg23-9.xlsx")
def export_reg23_9_excel(
    company_id: int | None = None,
    financial_year: str | None = None,
    period_half: str | None = None,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    tid = user.tenant_id
    assert tid is not None
    rows = build_reg23_9_export_rows(db, tid, company_id=company_id, financial_year=financial_year, period_half=period_half)
    xlsx_bytes = build_reg23_9_excel(rows)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="SEBI_Reg_23_9_RPT_Disclosure.xlsx"'},
    )


@router.get("/exports/reg23-9.csv")
def export_reg23_9_csv(
    company_id: int | None = None,
    financial_year: str | None = None,
    period_half: str | None = None,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    tid = user.tenant_id
    assert tid is not None
    rows = build_reg23_9_export_rows(db, tid, company_id=company_id, financial_year=financial_year, period_half=period_half)
    csv_bytes = build_reg23_9_csv(rows)
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="SEBI_Reg_23_9_RPT_Disclosure.csv"'},
    )


@router.get("/exports/non-compliances.xlsx")
def export_non_compliances_excel(
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    tid = user.tenant_id
    assert tid is not None
    xlsx_bytes = build_non_compliance_excel(db, tid)
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="RPT_Non_Compliance_Tracker.xlsx"'},
    )


# =============================================================================
# RPT Evidence Vault Documents
# =============================================================================


@router.get("/documents")
def list_rpt_documents(
    entity_type: str,
    entity_id: int,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    tid = user.tenant_id
    assert tid is not None
    et = entity_type.upper()
    docs = list(
        db.scalars(
            select(RptDocument)
            .where(RptDocument.tenant_id == tid, RptDocument.entity_type == et, RptDocument.entity_id == entity_id)
            .order_by(RptDocument.uploaded_at.desc())
        ).all()
    )
    users = {u.id: u.full_name for u in db.scalars(select(User).where(User.tenant_id == tid)).all()}
    return [
        {
            "id": d.id,
            "entity_type": d.entity_type,
            "entity_id": d.entity_id,
            "doc_type": d.doc_type,
            "original_filename": d.original_filename,
            "file_size_bytes": d.file_size_bytes,
            "uploaded_by_name": users.get(d.uploaded_by, ""),
            "uploaded_at": d.uploaded_at.isoformat(),
        }
        for d in docs
    ]


@router.post("/documents", status_code=status.HTTP_201_CREATED)
def upload_rpt_document(
    entity_type: str = Form(...),
    entity_id: int = Form(...),
    doc_type: str = Form("SUPPORTING"),
    file: UploadFile = File(...),
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    _ensure_not_auditor(user)
    tid = user.tenant_id
    assert tid is not None
    et = entity_type.upper()
    dt = doc_type.upper()
    if et not in RPT_VALID_ENTITY_TYPES:
        raise HTTPException(status_code=400, detail=f"entity_type must be one of {sorted(RPT_VALID_ENTITY_TYPES)}.")
    if dt not in RPT_VALID_DOC_TYPES:
        raise HTTPException(status_code=400, detail=f"doc_type must be one of {sorted(RPT_VALID_DOC_TYPES)}.")

    tenant = db.get(Tenant, tid)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found.")
    rel_path, mime_type, size_bytes, checksum = save_rpt_document_file(
        db, tenant=tenant, entity_type=et, entity_id=entity_id, upload=file
    )
    doc = RptDocument(
        tenant_id=tid,
        entity_type=et,
        entity_id=entity_id,
        doc_type=dt,
        original_filename=file.filename or "document.bin",
        storage_path=rel_path,
        mime_type=mime_type,
        file_size_bytes=size_bytes,
        checksum=checksum,
        uploaded_by=user.id,
    )
    db.add(doc)
    db.flush()
    record_audit_log(db, tenant_id=tid, user_id=user.id, entity_type="RptDocument", entity_id=doc.id, action="UPLOAD", new_value={"filename": doc.original_filename, "ref": f"{et}:{entity_id}"})
    db.commit()
    return {"id": doc.id, "original_filename": doc.original_filename, "doc_type": doc.doc_type}


@router.get("/documents/{doc_id}/download")
def download_rpt_document(
    doc_id: int,
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    tid = user.tenant_id
    assert tid is not None
    doc = db.scalar(select(RptDocument).where(RptDocument.id == doc_id, RptDocument.tenant_id == tid))
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    file_path = resolve_document_path(doc.storage_path)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Stored file not found on server.")
    if not verify_file_checksum(file_path, doc.checksum):
        raise HTTPException(status_code=500, detail="File integrity verification failed.")
    return FileResponse(path=str(file_path), media_type=doc.mime_type, filename=doc.original_filename)
