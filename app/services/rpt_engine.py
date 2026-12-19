"""Industry-standard Listed Company Related Party Transaction (RPT) engine.

Implements SEBI LODR Regulation 23, Companies Act 2013 Sections 177/188, and Ind AS 24 rules:
- Materiality threshold calculation: lower of ₹1,000 Cr or 10% of annual consolidated turnover
  (and 5% for brand usage / royalty payments under Reg 23(1A), plus optional stricter policy cap).
- Multi-level approval hierarchy evaluation & step generation.
- Live utilization, balance, and early-warning calculation for Omnibus & Specific approvals.
- Automated non-compliance detection & remediation scanner.
- SEBI LODR Reg 23(9) half-yearly disclosure Excel/CSV export builders.
"""

from __future__ import annotations

import csv
import io
from datetime import date, timedelta
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    Company,
    RelatedParty,
    RptActualTransaction,
    RptApproval,
    RptApprovalLevel,
    RptApprovalStep,
    RptCategory,
    RptDisclosure,
    RptEntityProfile,
    RptNonCompliance,
    utcnow,
)

SEBI_MATERIALITY_CAP_INR = 10_000_000_000.0  # ₹1,000 Crore
SEBI_OMNIBUS_UNFORESEEN_CAP_INR = 10_000_000.0  # ₹1 Crore

DEFAULT_RPT_CATEGORIES: list[dict[str, Any]] = [
    {"code": "SALE_OF_GOODS", "name": "Sale of Goods / Products", "section_188_applicable": True, "is_brand_royalty": False, "is_loan_or_guarantee": False, "requires_valuation_report": False, "default_arms_length_method": "CUP / Comparable Market Price"},
    {"code": "PURCHASE_OF_GOODS", "name": "Purchase of Goods / Raw Materials", "section_188_applicable": True, "is_brand_royalty": False, "is_loan_or_guarantee": False, "requires_valuation_report": False, "default_arms_length_method": "CUP / Multiple Vendor Quotes"},
    {"code": "RENDERING_OF_SERVICES", "name": "Rendering of Services", "section_188_applicable": True, "is_brand_royalty": False, "is_loan_or_guarantee": False, "requires_valuation_report": False, "default_arms_length_method": "Cost Plus / TNMM"},
    {"code": "AVAILING_OF_SERVICES", "name": "Availing of Services", "section_188_applicable": True, "is_brand_royalty": False, "is_loan_or_guarantee": False, "requires_valuation_report": False, "default_arms_length_method": "Benchmark Quote / TNMM"},
    {"code": "BRAND_ROYALTY", "name": "Brand Usage / Royalty Payments", "section_188_applicable": True, "is_brand_royalty": True, "is_loan_or_guarantee": False, "requires_valuation_report": True, "default_arms_length_method": "Independent Valuation / Royalty Benchmark"},
    {"code": "LOAN_ADVANCE_GIVEN", "name": "Loans / ICDs / Advances Given", "section_188_applicable": False, "is_brand_royalty": False, "is_loan_or_guarantee": True, "requires_valuation_report": False, "default_arms_length_method": "Prevailing Bank G-Sec Yield (Sec 186(7))"},
    {"code": "LOAN_ADVANCE_TAKEN", "name": "Loans / Borrowings Taken", "section_188_applicable": False, "is_brand_royalty": False, "is_loan_or_guarantee": True, "requires_valuation_report": False, "default_arms_length_method": "Bank Borrowing Benchmark Rate"},
    {"code": "INVESTMENT", "name": "Investments / Equity Subscription", "section_188_applicable": False, "is_brand_royalty": False, "is_loan_or_guarantee": False, "requires_valuation_report": True, "default_arms_length_method": "Registered Valuer DCF Report"},
    {"code": "GUARANTEE_SECURITY", "name": "Corporate Guarantee / Collateral / Security", "section_188_applicable": False, "is_brand_royalty": False, "is_loan_or_guarantee": True, "requires_valuation_report": False, "default_arms_length_method": "Bank Guarantee Commission Benchmark"},
    {"code": "LEASING_PROPERTY", "name": "Leasing / Renting of Property", "section_188_applicable": True, "is_brand_royalty": False, "is_loan_or_guarantee": False, "requires_valuation_report": True, "default_arms_length_method": "Independent Rental Valuation"},
    {"code": "REMUNERATION_KMP", "name": "KMP Remuneration / Sitting Fees / Commission", "section_188_applicable": True, "is_brand_royalty": False, "is_loan_or_guarantee": False, "requires_valuation_report": False, "default_arms_length_method": "NRC Recommendation / Benchmark"},
    {"code": "DIVIDEND_OTHER", "name": "Dividend / Reimbursement / Other", "section_188_applicable": False, "is_brand_royalty": False, "is_loan_or_guarantee": False, "requires_valuation_report": False, "default_arms_length_method": "Actual Cost / Board Approved Ratio"},
]

DEFAULT_APPROVAL_LEVELS: list[dict[str, Any]] = [
    {
        "level_order": 1,
        "level_code": "BUSINESS_UNIT",
        "level_name": "Business Unit / Department Head",
        "description": "Initial verification of business rationale, vendor justification, and ordinary course assessment.",
        "required_role": "EMPLOYEE",
        "applies_when": "ALWAYS",
        "requires_resolution_ref": False,
        "is_independent_only": False,
    },
    {
        "level_order": 2,
        "level_code": "FINANCE_CFO",
        "level_name": "Finance / CFO Arm's Length Review",
        "description": "Review of arm's length pricing methodology, materiality threshold check, and valuation report completeness.",
        "required_role": "MANAGER",
        "applies_when": "ALWAYS",
        "requires_resolution_ref": False,
        "is_independent_only": False,
    },
    {
        "level_order": 3,
        "level_code": "AUDIT_COMMITTEE",
        "level_name": "Audit Committee Prior Approval",
        "description": "Mandatory prior approval by Independent Directors of the Audit Committee under SEBI LODR Reg 23(2) & Companies Act Sec 177.",
        "required_role": "MANAGER",
        "applies_when": "ALWAYS",
        "requires_resolution_ref": True,
        "is_independent_only": True,
    },
    {
        "level_order": 4,
        "level_code": "BOARD_OF_DIRECTORS",
        "level_name": "Board of Directors Approval",
        "description": "Mandatory for transactions not in the ordinary course of business or not on an arm's length basis (Companies Act Sec 188).",
        "required_role": "TENANT_ADMIN",
        "applies_when": "NON_OCB_OR_NON_AL",
        "requires_resolution_ref": True,
        "is_independent_only": False,
    },
    {
        "level_order": 5,
        "level_code": "SHAREHOLDERS",
        "level_name": "Shareholders' Ordinary Resolution",
        "description": "Mandatory for Material RPTs (>= lower of ₹1,000 Cr or 10% of consolidated turnover) or Brand/Royalty >= 5% (SEBI LODR Reg 23(4)). Related parties must abstain from voting.",
        "required_role": "TENANT_ADMIN",
        "applies_when": "MATERIAL_OR_ROYALTY",
        "requires_resolution_ref": True,
        "is_independent_only": False,
    },
]


def financial_year_for_date(d: date) -> str:
    """Return Indian financial year string (e.g. 'FY2026-27') for a given date."""
    start = d.year if d.month >= 4 else d.year - 1
    return f"FY{start}-{str(start + 1)[-2:]}"


def period_half_for_date(d: date) -> str:
    """Return SEBI Reg 23(9) half-year period: H1 (Apr-Sep) or H2 (Oct-Mar)."""
    return "H1" if 4 <= d.month <= 9 else "H2"


def disclosure_due_date(financial_year: str, period_half: str) -> date:
    """Return indicative SEBI Reg 23(9) half-yearly disclosure due date."""
    # FY2026-27 -> start_year = 2026
    try:
        start_year = int(financial_year.replace("FY", "").split("-")[0])
    except (ValueError, IndexError):
        start_year = date.today().year
    if period_half == "H1":
        return date(start_year, 11, 14)  # Within 45 days of Sep 30 / publication of H1 results
    return date(start_year + 1, 5, 30)  # Within 60 days of Mar 31 / publication of annual results


def ensure_rpt_categories(db: Session) -> None:
    """Idempotently seed global default RPT categories."""
    existing_codes = {
        c.code
        for c in db.scalars(select(RptCategory).where(RptCategory.tenant_id.is_(None))).all()
    }
    changed = False
    for spec in DEFAULT_RPT_CATEGORIES:
        if spec["code"] not in existing_codes:
            db.add(RptCategory(tenant_id=None, **spec))
            changed = True
    if changed:
        db.flush()


def ensure_tenant_approval_levels(db: Session, tenant_id: int, include_hidden: bool = False) -> list[RptApprovalLevel]:
    """Ensure a tenant has the standard 5-tier RPT approval hierarchy matrix."""
    all_levels = list(
        db.scalars(
            select(RptApprovalLevel)
            .where(RptApprovalLevel.tenant_id == tenant_id)
            .order_by(RptApprovalLevel.level_order)
        ).all()
    )
    if all_levels:
        return all_levels if include_hidden else [lvl for lvl in all_levels if not getattr(lvl, "is_hidden", False)]

    for spec in DEFAULT_APPROVAL_LEVELS:
        lvl = RptApprovalLevel(tenant_id=tenant_id, **spec)
        db.add(lvl)
        all_levels.append(lvl)
    db.flush()
    return all_levels


def next_rpt_code(db: Session, tenant_id: int, prefix: str, model_cls: type, col_name: str, year: int | None = None) -> str:
    """Generate sequential human-readable RPT identifier (e.g., RPT-APP-2026-0001)."""
    yr = year or date.today().year
    code_col = getattr(model_cls, col_name)
    like_pattern = f"{prefix}-{yr}-%"
    existing = list(
        db.scalars(
            select(code_col).where(model_cls.tenant_id == tenant_id, code_col.like(like_pattern))
        ).all()
    )
    max_seq = 0
    for code in existing:
        parts = str(code).split("-")
        if parts and parts[-1].isdigit():
            max_seq = max(max_seq, int(parts[-1]))
    return f"{prefix}-{yr}-{max_seq + 1:04d}"


def compute_materiality_thresholds(profile: RptEntityProfile | None) -> dict[str, float]:
    """Compute effective SEBI general materiality and brand/royalty thresholds in INR."""
    if not profile:
        return {
            "general_threshold_inr": SEBI_MATERIALITY_CAP_INR,
            "royalty_threshold_inr": SEBI_MATERIALITY_CAP_INR,
            "sebi_statutory_threshold_inr": SEBI_MATERIALITY_CAP_INR,
            "omnibus_unforeseen_cap_inr": SEBI_OMNIBUS_UNFORESEEN_CAP_INR,
        }

    turnover = float(profile.consolidated_turnover_inr or 0.0)
    pct_value = turnover * (float(profile.materiality_pct or 10.0) / 100.0) if turnover > 0 else float(profile.sebi_cap_inr or SEBI_MATERIALITY_CAP_INR)
    sebi_statutory = min(float(profile.sebi_cap_inr or SEBI_MATERIALITY_CAP_INR), pct_value)
    general = sebi_statutory
    if profile.custom_threshold_inr and profile.custom_threshold_inr > 0:
        general = min(general, float(profile.custom_threshold_inr))

    royalty = turnover * (float(profile.brand_royalty_pct or 5.0) / 100.0) if turnover > 0 else general
    royalty = min(royalty, general)

    return {
        "general_threshold_inr": round(general, 2),
        "royalty_threshold_inr": round(royalty, 2),
        "sebi_statutory_threshold_inr": round(sebi_statutory, 2),
        "omnibus_unforeseen_cap_inr": round(float(profile.omnibus_unforeseen_cap_inr or SEBI_OMNIBUS_UNFORESEEN_CAP_INR), 2),
    }


def evaluate_materiality(
    db: Session,
    *,
    tenant_id: int,
    company_id: int,
    category: RptCategory,
    amount_inr: float,
) -> tuple[bool, float]:
    """Return (is_material, applicable_threshold_inr) for a proposed RPT."""
    profile = db.scalar(
        select(RptEntityProfile).where(
            RptEntityProfile.tenant_id == tenant_id,
            RptEntityProfile.company_id == company_id,
        )
    )
    thresholds = compute_materiality_thresholds(profile)
    threshold = thresholds["royalty_threshold_inr"] if category.is_brand_royalty else thresholds["general_threshold_inr"]
    return (float(amount_inr) >= threshold and threshold > 0), threshold


def build_approval_steps(db: Session, approval: RptApproval) -> list[RptApprovalStep]:
    """Generate workflow approval steps based on the tenant's Approval Hierarchy Matrix."""
    levels = ensure_tenant_approval_levels(db, approval.tenant_id)
    applicable_levels = [
        lvl for lvl in levels
        if lvl.is_active and (lvl.company_id is None or lvl.company_id == approval.company_id)
    ]
    applicable_levels.sort(key=lambda x: x.level_order)

    # Preserve existing steps (never delete!) — reactivate applicable levels and soft-hide others
    existing_by_code = {
        step.level_code: step
        for step in db.scalars(select(RptApprovalStep).where(RptApprovalStep.approval_id == approval.id)).all()
    }
    now = utcnow()
    applicable_codes: set[str] = set()
    created_steps: list[RptApprovalStep] = []
    for lvl in applicable_levels:
        rule = (lvl.applies_when or "ALWAYS").upper()
        required = False
        if rule == "ALWAYS":
            required = True
        elif rule == "NON_OCB_OR_NON_AL":
            required = (not approval.is_ordinary_course) or (not approval.is_arms_length)
        elif rule == "MATERIAL_OR_ROYALTY":
            required = bool(approval.is_material or approval.is_material_modification) and (not approval.is_wos_exempt)
        elif rule == "VALUE_ABOVE_THRESHOLD":
            required = float(approval.approved_limit_inr) >= float(lvl.min_value_inr or 0.0)

        # WOS exemption note: under SEBI LODR Reg 23(5)(b), WOS transactions are exempt from shareholder approval
        if not required:
            continue

        applicable_codes.add(lvl.level_code)
        step = existing_by_code.get(lvl.level_code)
        if step is not None:
            step.level_order = lvl.level_order
            step.level_name = lvl.level_name
            step.required_role = lvl.required_role
            step.assigned_user_id = lvl.default_approver_user_id
            step.requires_resolution_ref = lvl.requires_resolution_ref
            step.status = "PENDING"
            step.resolution_ref = None
            step.meeting_date = None
            step.comments = None
            step.acted_by = None
            step.acted_at = None
            step.is_hidden = False
            step.hidden_at = None
            step.hidden_by = None
            step.hidden_reason = None
        else:
            step = RptApprovalStep(
                tenant_id=approval.tenant_id,
                approval_id=approval.id,
                level_order=lvl.level_order,
                level_code=lvl.level_code,
                level_name=lvl.level_name,
                required_role=lvl.required_role,
                assigned_user_id=lvl.default_approver_user_id,
                requires_resolution_ref=lvl.requires_resolution_ref,
                status="PENDING",
            )
            db.add(step)
        created_steps.append(step)

    for code, step in existing_by_code.items():
        if code not in applicable_codes and not step.is_hidden:
            step.is_hidden = True
            step.hidden_at = now
            step.hidden_reason = "Regenerated approval workflow steps"

    db.flush()
    if created_steps:
        approval.current_level_order = created_steps[0].level_order
    return created_steps


def get_approval_utilization(db: Session, approval_id: int) -> float:
    """Return total actual INR amount utilized against an approval."""
    total = db.scalar(
        select(func.coalesce(func.sum(RptActualTransaction.transaction_amount_inr), 0.0)).where(
            RptActualTransaction.approval_id == approval_id
        )
    )
    return round(float(total or 0.0), 2)


def _create_or_refresh_nc(
    db: Session,
    *,
    tenant_id: int,
    company_id: int,
    dedupe_key: str,
    issue_type: str,
    severity: str,
    title: str,
    description: str,
    regulatory_reference: str,
    excess_amount_inr: float = 0.0,
    related_party_id: int | None = None,
    approval_id: int | None = None,
    transaction_id: int | None = None,
) -> tuple[RptNonCompliance, bool]:
    """Create a new non-compliance record if an open/active one with dedupe_key doesn't exist."""
    existing = db.scalar(
        select(RptNonCompliance).where(
            RptNonCompliance.tenant_id == tenant_id,
            RptNonCompliance.dedupe_key == dedupe_key,
            RptNonCompliance.status.notin_(["CLOSED", "WAIVED_BY_AC"]),
        )
    )
    if existing:
        existing.severity = severity
        existing.description = description
        existing.excess_amount_inr = round(float(excess_amount_inr), 2)
        return existing, False

    nc_code = next_rpt_code(db, tenant_id, "RPT-NC", RptNonCompliance, "nc_code")
    nc = RptNonCompliance(
        tenant_id=tenant_id,
        nc_code=nc_code,
        company_id=company_id,
        related_party_id=related_party_id,
        approval_id=approval_id,
        transaction_id=transaction_id,
        issue_type=issue_type,
        severity=severity,
        title=title,
        description=description,
        regulatory_reference=regulatory_reference,
        excess_amount_inr=round(float(excess_amount_inr), 2),
        auto_detected=True,
        dedupe_key=dedupe_key,
        detected_date=date.today(),
        target_remediation_date=date.today() + timedelta(days=15 if severity == "CRITICAL" else 30),
        status="OPEN",
    )
    db.add(nc)
    db.flush()
    return nc, True


def evaluate_transaction_compliance(db: Session, txn: RptActualTransaction, *, auto_log_nc: bool = True) -> dict[str, Any]:
    """Evaluate a single actual transaction against its linked RPT Approval & SEBI/Act rules."""
    findings: list[dict[str, Any]] = []
    worst_status = "COMPLIANT"

    def _add(issue_type: str, severity: str, title: str, desc: str, ref: str, excess: float = 0.0, dedupe: str | None = None):
        nonlocal worst_status
        findings.append({"issue_type": issue_type, "severity": severity, "title": title, "description": desc, "ref": ref, "excess": excess})
        if severity in {"CRITICAL", "HIGH"}:
            worst_status = "NON_COMPLIANT"
        elif severity == "MEDIUM" and worst_status == "COMPLIANT":
            worst_status = "WARNING"
        if auto_log_nc and dedupe:
            _create_or_refresh_nc(
                db,
                tenant_id=txn.tenant_id,
                company_id=txn.company_id,
                dedupe_key=dedupe,
                issue_type=issue_type,
                severity=severity,
                title=title,
                description=desc,
                regulatory_reference=ref,
                excess_amount_inr=excess,
                related_party_id=txn.related_party_id,
                approval_id=txn.approval_id,
                transaction_id=txn.id,
            )

    party = db.get(RelatedParty, txn.related_party_id)
    is_wos_exempt = bool(party and party.is_wholly_owned_exempt)

    if txn.approval_id is None:
        if not is_wos_exempt:
            _add(
                "NO_PRIOR_APPROVAL",
                "CRITICAL",
                f"Unapproved RPT: {txn.transaction_code}",
                f"Transaction of ₹{txn.transaction_amount_inr:,.2f} recorded on {txn.transaction_date.isoformat()} has no linked Audit Committee / Board prior approval.",
                "SEBI LODR Reg 23(2) & Companies Act Sec 177(4)(iv)",
                excess=txn.transaction_amount_inr,
                dedupe=f"TXN_NO_APP_{txn.id}",
            )
    else:
        approval = db.get(RptApproval, txn.approval_id)
        if not approval or approval.tenant_id != txn.tenant_id:
            _add(
                "NO_PRIOR_APPROVAL",
                "CRITICAL",
                f"Invalid Approval Link: {txn.transaction_code}",
                "Transaction references a missing or unauthorized approval record.",
                "SEBI LODR Reg 23(2)",
                excess=txn.transaction_amount_inr,
                dedupe=f"TXN_BAD_APP_{txn.id}",
            )
        else:
            # 1. Party / Category / Company mismatch
            if approval.company_id != txn.company_id or approval.related_party_id != txn.related_party_id or approval.category_id != txn.category_id:
                _add(
                    "PARTY_MISMATCH",
                    "HIGH",
                    f"Approval Scope Mismatch: {txn.transaction_code}",
                    f"Actual transaction company/party/category does not match linked approval {approval.approval_code}.",
                    "SEBI LODR Reg 23(3)(b)",
                    excess=txn.transaction_amount_inr,
                    dedupe=f"TXN_MISMATCH_{txn.id}",
                )

            # 2. Approval status not active/approved
            if approval.status not in {"APPROVED", "ACTIVE"}:
                _add(
                    "NO_PRIOR_APPROVAL",
                    "CRITICAL",
                    f"Transaction Against Non-Approved Record: {txn.transaction_code}",
                    f"Linked approval {approval.approval_code} is in status '{approval.status}', not APPROVED/ACTIVE.",
                    "SEBI LODR Reg 23(2)",
                    excess=txn.transaction_amount_inr,
                    dedupe=f"TXN_APP_STATUS_{txn.id}",
                )

            # 3. Date validity check
            if txn.transaction_date < approval.valid_from or txn.transaction_date > approval.valid_to:
                _add(
                    "APPROVAL_EXPIRED",
                    "HIGH",
                    f"Transaction Outside Approval Validity: {txn.transaction_code}",
                    f"Transaction date {txn.transaction_date.isoformat()} falls outside approval {approval.approval_code} validity ({approval.valid_from.isoformat()} to {approval.valid_to.isoformat()}).",
                    "SEBI LODR Reg 23(3)(e)",
                    excess=txn.transaction_amount_inr,
                    dedupe=f"TXN_EXPIRED_{txn.id}",
                )

            # 4. Per-transaction cap breach (Omnibus rule)
            if approval.per_transaction_limit_inr and txn.transaction_amount_inr > approval.per_transaction_limit_inr:
                excess = txn.transaction_amount_inr - approval.per_transaction_limit_inr
                _add(
                    "PER_TXN_LIMIT_BREACH",
                    "HIGH",
                    f"Per-Transaction Limit Breach: {txn.transaction_code}",
                    f"Single transaction of ₹{txn.transaction_amount_inr:,.2f} exceeds per-transaction cap of ₹{approval.per_transaction_limit_inr:,.2f} under {approval.approval_code} by ₹{excess:,.2f}.",
                    "SEBI LODR Reg 23(3)(c)",
                    excess=excess,
                    dedupe=f"TXN_PER_CAP_{txn.id}",
                )

            # 5. Cumulative limit breach / high utilization warning
            utilized = get_approval_utilization(db, approval.id)
            if approval.approved_limit_inr > 0:
                util_pct = (utilized / approval.approved_limit_inr) * 100.0
                if utilized > approval.approved_limit_inr:
                    excess = utilized - approval.approved_limit_inr
                    _add(
                        "LIMIT_EXCEEDED",
                        "CRITICAL",
                        f"Approved Limit Exceeded: {approval.approval_code}",
                        f"Cumulative actuals (₹{utilized:,.2f}) exceed approved limit (₹{approval.approved_limit_inr:,.2f}) by ₹{excess:,.2f} ({util_pct:.1f}% utilized).",
                        "SEBI LODR Reg 23(2) & Reg 23(3)",
                        excess=excess,
                        dedupe=f"APP_LIMIT_EXCEEDED_{approval.id}",
                    )
                elif util_pct >= 80.0:
                    _add(
                        "OMNIBUS_UTILIZATION_HIGH",
                        "MEDIUM",
                        f"Omnibus Limit Near Exhaustion ({util_pct:.1f}%): {approval.approval_code}",
                        f"Cumulative utilization reached ₹{utilized:,.2f} of ₹{approval.approved_limit_inr:,.2f} ({util_pct:.1f}%). Consider seeking enhanced approval prior to breach.",
                        "SEBI LODR Reg 23(3) Monitoring",
                        excess=0.0,
                        dedupe=f"APP_UTIL_HIGH_{approval.id}",
                    )

            # 6. Sec 188 Board Approval check
            if ((not txn.is_ordinary_course) or (not txn.is_arms_length)) and not approval.board_resolution_ref:
                _add(
                    "MISSING_BOARD_APPROVAL",
                    "HIGH",
                    f"Missing Board Approval (Sec 188): {txn.transaction_code}",
                    "Transaction is outside Ordinary Course of Business or not at Arm's Length without a recorded Board Resolution reference.",
                    "Companies Act 2013 Sec 188(1)",
                    excess=txn.transaction_amount_inr,
                    dedupe=f"TXN_NO_BOARD_{txn.id}",
                )

            # 7. Material RPT Shareholder Approval check
            if approval.is_material and (not approval.is_wos_exempt) and not approval.shareholder_resolution_ref:
                _add(
                    "MISSING_SHAREHOLDER_APPROVAL",
                    "CRITICAL",
                    f"Material RPT Missing Shareholder Approval: {approval.approval_code}",
                    f"Approval {approval.approval_code} (₹{approval.approved_limit_inr:,.2f}) crosses materiality threshold (₹{(approval.threshold_snapshot_inr or 0):,.2f}) without Shareholder Ordinary Resolution.",
                    "SEBI LODR Reg 23(4)",
                    excess=approval.approved_limit_inr,
                    dedupe=f"APP_NO_SHAREHOLDER_{approval.id}",
                )

    txn.compliance_status = worst_status
    txn.compliance_remarks = "; ".join(f["title"] for f in findings) if findings else "Compliant with approval & statutory limits."
    return {"compliance_status": worst_status, "findings": findings}


def run_rpt_compliance_scan(db: Session, tenant_id: int) -> dict[str, Any]:
    """Run a comprehensive compliance & exception scan across all tenant RPT records."""
    today = date.today()
    new_nc_count = 0
    txns_scanned = 0
    approvals_scanned = 0

    # 1. Scan all actual transactions
    txns = list(db.scalars(select(RptActualTransaction).where(RptActualTransaction.tenant_id == tenant_id)).all())
    for txn in txns:
        before_ids = set(
            db.scalars(
                select(RptNonCompliance.id).where(
                    RptNonCompliance.tenant_id == tenant_id,
                    RptNonCompliance.status.notin_(["CLOSED", "WAIVED_BY_AC"]),
                )
            ).all()
        )
        evaluate_transaction_compliance(db, txn, auto_log_nc=True)
        after_ids = set(
            db.scalars(
                select(RptNonCompliance.id).where(
                    RptNonCompliance.tenant_id == tenant_id,
                    RptNonCompliance.status.notin_(["CLOSED", "WAIVED_BY_AC"]),
                )
            ).all()
        )
        new_nc_count += len(after_ids - before_ids)
        txns_scanned += 1

    # 2. Scan approvals for Materiality / Ratification / Expiry issues
    approvals = list(db.scalars(select(RptApproval).where(RptApproval.tenant_id == tenant_id)).all())
    for app in approvals:
        approvals_scanned += 1
        # Auto-expire active approvals past valid_to
        if app.status == "ACTIVE" and app.valid_to < today:
            app.status = "EXPIRED"

        # Omnibus validity > 1 year (366 days) check
        if app.approval_type == "OMNIBUS" and (app.valid_to - app.valid_from).days > 366:
            _, created = _create_or_refresh_nc(
                db,
                tenant_id=tenant_id,
                company_id=app.company_id,
                dedupe_key=f"APP_OMNIBUS_OVER_1YR_{app.id}",
                issue_type="APPROVAL_EXPIRED",
                severity="MEDIUM",
                title=f"Omnibus Validity Exceeds 1 Year: {app.approval_code}",
                description=f"Omnibus approval validity ({app.valid_from.isoformat()} to {app.valid_to.isoformat()}) exceeds the 1-year statutory cap under SEBI LODR Reg 23(3)(e).",
                regulatory_reference="SEBI LODR Reg 23(3)(e)",
                related_party_id=app.related_party_id,
                approval_id=app.id,
            )
            if created:
                new_nc_count += 1

        # Material RPT missing shareholder approval
        if app.is_material and not app.is_wos_exempt and app.status in {"APPROVED", "ACTIVE"} and not app.shareholder_resolution_ref:
            _, created = _create_or_refresh_nc(
                db,
                tenant_id=tenant_id,
                company_id=app.company_id,
                dedupe_key=f"APP_NO_SHAREHOLDER_{app.id}",
                issue_type="MISSING_SHAREHOLDER_APPROVAL",
                severity="CRITICAL",
                title=f"Material RPT Missing Shareholder Approval: {app.approval_code}",
                description=f"Approved limit ₹{app.approved_limit_inr:,.2f} exceeds materiality threshold ₹{(app.threshold_snapshot_inr or 0):,.2f} without Shareholder Ordinary Resolution.",
                regulatory_reference="SEBI LODR Reg 23(4)",
                excess_amount_inr=app.approved_limit_inr,
                related_party_id=app.related_party_id,
                approval_id=app.id,
            )
            if created:
                new_nc_count += 1

        # Pending ratification overdue (> 90 days)
        if app.approval_type == "RATIFICATION" and app.status in {"DRAFT", "PENDING_APPROVAL"}:
            age_days = (today - app.valid_from).days
            if age_days > 90:
                _, created = _create_or_refresh_nc(
                    db,
                    tenant_id=tenant_id,
                    company_id=app.company_id,
                    dedupe_key=f"APP_RATIF_OVERDUE_{app.id}",
                    issue_type="RATIFICATION_OVERDUE",
                    severity="HIGH",
                    title=f"Ratification Overdue (>90 Days): {app.approval_code}",
                    description=f"Ratification request has been pending for {age_days} days, exceeding the 3-month window for Independent Directors ratification.",
                    regulatory_reference="SEBI LODR Reg 23(2) Proviso",
                    excess_amount_inr=app.approved_limit_inr,
                    related_party_id=app.related_party_id,
                    approval_id=app.id,
                )
                if created:
                    new_nc_count += 1

    # 3. Scan overdue Half-Yearly Disclosures
    disclosures = list(db.scalars(select(RptDisclosure).where(RptDisclosure.tenant_id == tenant_id)).all())
    for disc in disclosures:
        if disc.status != "FILED" and disc.due_date < today:
            _, created = _create_or_refresh_nc(
                db,
                tenant_id=tenant_id,
                company_id=disc.company_id,
                dedupe_key=f"DISC_OVERDUE_{disc.id}",
                issue_type="HALF_YEARLY_DISCLOSURE_PENDING",
                severity="HIGH",
                title=f"Reg 23(9) Disclosure Overdue: {disc.financial_year} {disc.period_half}",
                description=f"Half-yearly RPT stock exchange disclosure due on {disc.due_date.isoformat()} has not been filed.",
                regulatory_reference="SEBI LODR Reg 23(9)",
            )
            if created:
                new_nc_count += 1

    db.commit()
    open_nc = db.scalar(
        select(func.count(RptNonCompliance.id)).where(
            RptNonCompliance.tenant_id == tenant_id,
            RptNonCompliance.status.notin_(["CLOSED", "WAIVED_BY_AC"]),
        )
    ) or 0
    return {
        "scanned_at": utcnow().isoformat(),
        "approvals_scanned": approvals_scanned,
        "transactions_scanned": txns_scanned,
        "new_non_compliances": new_nc_count,
        "total_open_non_compliances": int(open_nc),
    }


REG_23_9_HEADERS = [
    "Listed Entity",
    "Listed Entity PAN/CIN",
    "Counterparty (Related Party)",
    "Party Code",
    "Counterparty PAN",
    "Relationship Category",
    "Transaction Type / Nature",
    "Approval Ref",
    "Approval Type",
    "Approved Limit (INR)",
    "Financial Year",
    "Half-Year",
    "Transaction Code",
    "Transaction Date",
    "Invoice / Voucher No",
    "Transaction Value (INR)",
    "Tax Amount (INR)",
    "Outstanding Balance (INR)",
    "Ordinary Course?",
    "Arm's Length?",
    "Interest Rate (%)",
    "Tenure (Months)",
    "Security Details",
    "Compliance Status",
    "Remarks",
]


def build_reg23_9_export_rows(db: Session, tenant_id: int, company_id: int | None = None, financial_year: str | None = None, period_half: str | None = None) -> list[list[Any]]:
    """Build standard SEBI LODR Reg 23(9) half-yearly disclosure rows."""
    q = select(RptActualTransaction).where(RptActualTransaction.tenant_id == tenant_id)
    if company_id:
        q = q.where(RptActualTransaction.company_id == company_id)
    if financial_year:
        q = q.where(RptActualTransaction.financial_year == financial_year)
    if period_half:
        q = q.where(RptActualTransaction.period_half == period_half)
    txns = list(db.scalars(q.order_by(RptActualTransaction.transaction_date.desc())).all())

    companies = {c.id: c for c in db.scalars(select(Company).where(Company.tenant_id == tenant_id)).all()}
    parties = {p.id: p for p in db.scalars(select(RelatedParty).where(RelatedParty.tenant_id == tenant_id)).all()}
    cats = {c.id: c for c in db.scalars(select(RptCategory).where((RptCategory.tenant_id.is_(None)) | (RptCategory.tenant_id == tenant_id))).all()}
    apps = {a.id: a for a in db.scalars(select(RptApproval).where(RptApproval.tenant_id == tenant_id)).all()}

    rows: list[list[Any]] = []
    for t in txns:
        comp = companies.get(t.company_id)
        party = parties.get(t.related_party_id)
        cat = cats.get(t.category_id)
        app = apps.get(t.approval_id) if t.approval_id else None
        rows.append([
            comp.name if comp else "",
            comp.cin_or_reg_no if comp else "",
            party.name if party else "",
            party.party_code if party else "",
            party.pan_tax_id if party else "",
            party.relationship_category if party else "",
            cat.name if cat else "",
            app.approval_code if app else "UNAPPROVED",
            app.approval_type if app else "NONE",
            round(app.approved_limit_inr, 2) if app else 0.0,
            t.financial_year,
            t.period_half,
            t.transaction_code,
            t.transaction_date.isoformat(),
            t.voucher_or_invoice_no or "",
            round(t.transaction_amount_inr, 2),
            round(t.tax_amount_inr, 2),
            round(t.outstanding_balance_inr, 2),
            "Yes" if t.is_ordinary_course else "No",
            "Yes" if t.is_arms_length else "No",
            t.interest_rate_pct if t.interest_rate_pct is not None else "",
            t.tenure_months if t.tenure_months is not None else "",
            t.security_details or "",
            t.compliance_status,
            t.compliance_remarks or "",
        ])
    return rows


def build_reg23_9_excel(rows: list[list[Any]]) -> bytes:
    """Render SEBI Reg 23(9) half-yearly RPT disclosure as a styled Excel workbook."""
    wb = Workbook()
    ws = wb.active
    ws.title = "SEBI Reg 23(9) RPT Disclosure"

    header_fill = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    ws.append(REG_23_9_HEADERS)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font

    for r in rows:
        ws.append(r)

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=12)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 42)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_reg23_9_csv(rows: list[list[Any]]) -> bytes:
    """Render SEBI Reg 23(9) half-yearly RPT disclosure as UTF-8 CSV."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(REG_23_9_HEADERS)
    for r in rows:
        writer.writerow(r)
    return output.getvalue().encode("utf-8-sig")


def build_non_compliance_excel(db: Session, tenant_id: int) -> bytes:
    """Export all tenant RPT non-compliance / exception tracker entries to Excel."""
    items = list(
        db.scalars(
            select(RptNonCompliance)
            .where(RptNonCompliance.tenant_id == tenant_id)
            .order_by(RptNonCompliance.detected_date.desc(), RptNonCompliance.id.desc())
        ).all()
    )
    companies = {c.id: c.name for c in db.scalars(select(Company).where(Company.tenant_id == tenant_id)).all()}
    parties = {p.id: p.name for p in db.scalars(select(RelatedParty).where(RelatedParty.tenant_id == tenant_id)).all()}

    wb = Workbook()
    ws = wb.active
    ws.title = "RPT Non-Compliance Tracker"
    headers = [
        "NC Code", "Company", "Related Party", "Issue Type", "Severity", "Status",
        "Title", "Regulatory Reference", "Excess / Exposure (INR)", "Detected Date",
        "Target Remediation", "Root Cause", "Remediation Plan", "AC Note Ref", "Closure Remarks",
    ]
    header_fill = PatternFill(start_color="7F1D1D", end_color="7F1D1D", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    ws.append(headers)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font

    for nc in items:
        ws.append([
            nc.nc_code,
            companies.get(nc.company_id, ""),
            parties.get(nc.related_party_id, "") if nc.related_party_id else "",
            nc.issue_type,
            nc.severity,
            nc.status,
            nc.title,
            nc.regulatory_reference or "",
            round(nc.excess_amount_inr, 2),
            nc.detected_date.isoformat(),
            nc.target_remediation_date.isoformat() if nc.target_remediation_date else "",
            nc.root_cause or "",
            nc.remediation_plan or "",
            nc.ac_note_ref or "",
            nc.closure_remarks or "",
        ])

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=12)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 42)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
