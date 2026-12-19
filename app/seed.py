"""Idempotent database seeding for global system compliances and two isolated demo tenants."""

from __future__ import annotations

import hashlib
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Branch,
    Company,
    Compliance,
    ComplianceCategory,
    ComplianceTask,
    Group,
    Holiday,
    RelatedParty,
    RptActualTransaction,
    RptApproval,
    RptCategory,
    RptDisclosure,
    RptEntityProfile,
    TaskAssignment,
    TaskDocument,
    Tenant,
    TenantComplianceSubscription,
    TenantService,
    User,
)
from app.security import hash_password
from app.services.audit import record_audit_log
from app.services.due_dates import next_task_code
from app.services.entitlements import ensure_default_tenant_subscriptions, ensure_platform_services
from app.services.rpt_engine import (
    build_approval_steps,
    disclosure_due_date,
    ensure_rpt_categories,
    ensure_tenant_approval_levels,
    evaluate_materiality,
    evaluate_transaction_compliance,
    financial_year_for_date,
    next_rpt_code,
    period_half_for_date,
)


def _create_sample_pdf(tenant_id: int, company_id: int, branch_id: int, task_code: str, filename: str) -> tuple[str, int, str]:
    """Create a valid minimal PDF file on disk for seeded Completed task evidence."""
    d = date.today()
    fy_start = d.year if d.month >= 4 else d.year - 1
    fy = f"FY{str(fy_start)[-2:]}-{str(fy_start + 1)[-2:]}"
    rel_path = f"{tenant_id}/{company_id}/{branch_id}/{fy}/{task_code}/seed_{filename}"
    full_path = settings.storage_root.resolve() / rel_path
    full_path.parent.mkdir(parents=True, exist_ok=True)
    pdf_bytes = (
        b"%PDF-1.4\n1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
        b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
        b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] >>endobj\n"
        b"xref\n0 4\n0000000000 65535 f \n0000000010 00000 n \n0000000060 00000 n \n0000000117 00000 n \n"
        b"trailer<< /Size 4 /Root 1 0 R >>\nstartxref\n190\n%%EOF\n"
    )
    full_path.write_bytes(pdf_bytes)
    checksum = hashlib.sha256(pdf_bytes).hexdigest()
    return rel_path, len(pdf_bytes), checksum


def _seed_apex_rpt_demo(db: Session, apex: Tenant, c_mfg: Company, c_log: Company, apex_admin: User, apex_mgr: User, apex_maker: User) -> None:
    """Idempotently seed realistic listed-company RPT demo data for Apex Industrial Group."""
    if db.scalar(select(RelatedParty.id).where(RelatedParty.tenant_id == apex.id).limit(1)):
        return

    ensure_rpt_categories(db)
    ensure_tenant_approval_levels(db, apex.id)
    cats = {c.code: c for c in db.scalars(select(RptCategory).where(RptCategory.tenant_id.is_(None))).all()}
    today = date.today()
    fy = financial_year_for_date(today)
    fy_start = today.year if today.month >= 4 else today.year - 1
    fy_from = date(fy_start, 4, 1)
    fy_to = date(fy_start + 1, 3, 31)

    # 1. Listed Entity Profile (Apex Logistics Ltd — turnover ₹650 Cr -> 10% threshold = ₹65 Cr, 5% royalty = ₹32.5 Cr)
    db.add(
        RptEntityProfile(
            tenant_id=apex.id,
            company_id=c_log.id,
            is_listed=True,
            stock_exchanges="NSE, BSE",
            scrip_code="APEXLOG",
            isin="INE009A01021",
            financial_year=fy,
            consolidated_turnover_inr=6_500_000_000.0,
            standalone_turnover_inr=4_800_000_000.0,
            net_worth_inr=2_150_000_000.0,
            sebi_cap_inr=10_000_000_000.0,
            materiality_pct=10.0,
            brand_royalty_pct=5.0,
            omnibus_unforeseen_cap_inr=10_000_000.0,
            audit_committee_members="Dr. R. Subramanian (Independent Chair), Ms. Kavita Rao (ID), Mr. S. Banerjee (ID)",
            company_secretary_email="cs@apexgroup.in",
        )
    )
    db.flush()

    # 2. Related Party Ownership Hierarchy Tree
    rp_ultimate = RelatedParty(
        tenant_id=apex.id, party_code="RP-HOLD-01", name="Apex Global Holdings Pte Ltd",
        relationship_category="HOLDING", governing_standard="ALL",
        pan_tax_id="AABCA1100P", ownership_pct=62.5, country="Singapore",
    )
    db.add(rp_ultimate)
    db.flush()

    rp_mfg = RelatedParty(
        tenant_id=apex.id, party_code="RP-SUB-01", name="Apex Manufacturing Pvt Ltd",
        parent_party_id=rp_ultimate.id, linked_company_id=c_mfg.id,
        relationship_category="SUBSIDIARY", governing_standard="ALL",
        pan_tax_id="AAACA1234F", cin_or_llpin="U27100WB2015PTC102345", ownership_pct=85.0,
    )
    rp_wos = RelatedParty(
        tenant_id=apex.id, party_code="RP-WOS-01", name="Apex Infra Ventures Ltd",
        parent_party_id=rp_ultimate.id,
        relationship_category="WHOLLY_OWNED_SUBSIDIARY", governing_standard="SEBI_LODR_2_1_ZB",
        pan_tax_id="AADCA8844K", ownership_pct=100.0, is_wholly_owned_exempt=True,
        notes="Exempt from Reg 23(4) shareholder approval under Reg 23(5)(b) — accounts consolidated.",
    )
    rp_brand = RelatedParty(
        tenant_id=apex.id, party_code="RP-PRM-01", name="Apex Brand Trust",
        relationship_category="PROMOTER_GROUP", governing_standard="SEBI_LODR_2_1_ZB",
        pan_tax_id="AAATA7722M",
    )
    rp_assoc = RelatedParty(
        tenant_id=apex.id, party_code="RP-ASC-01", name="Apex Components Associate LLP",
        parent_party_id=rp_mfg.id,
        relationship_category="ASSOCIATE", governing_standard="IND_AS_24",
        pan_tax_id="ABKFA4411N", ownership_pct=32.0,
    )
    rp_kmp = RelatedParty(
        tenant_id=apex.id, party_code="RP-KMP-01", name="Rajesh Sharma (Managing Director)",
        relationship_category="KMP", governing_standard="COMPANIES_ACT_2_76",
        pan_tax_id="ABJPS9090D",
    )
    db.add_all([rp_mfg, rp_wos, rp_brand, rp_assoc, rp_kmp])
    db.flush()

    # 3. Approvals across lifecycle & materiality tiers
    is_mat1, th1 = evaluate_materiality(db, tenant_id=apex.id, company_id=c_log.id, category=cats["PURCHASE_OF_GOODS"], amount_inr=120_000_000.0)
    app1 = RptApproval(
        tenant_id=apex.id, approval_code=next_rpt_code(db, apex.id, "RPT-APP", RptApproval, "approval_code", fy_start),
        company_id=c_log.id, related_party_id=rp_mfg.id, category_id=cats["PURCHASE_OF_GOODS"].id,
        financial_year=fy, approval_type="OMNIBUS", transaction_direction="EXPENSE",
        nature_description="Annual omnibus procurement of industrial packaging & steel pallets.",
        approved_limit_inr=120_000_000.0, per_transaction_limit_inr=30_000_000.0,
        is_ordinary_course=True, is_arms_length=True, arms_length_basis="CUP / 3 Independent Vendor Quotes",
        is_material=is_mat1, threshold_snapshot_inr=th1,
        valid_from=fy_from, valid_to=fy_to,
        audit_committee_date=fy_from - timedelta(days=10), ac_resolution_ref="AC/2026-27/RES-04",
        status="ACTIVE", created_by=apex_mgr.id,
    )
    db.add(app1)
    db.flush()

    is_mat2, th2 = evaluate_materiality(db, tenant_id=apex.id, company_id=c_log.id, category=cats["AVAILING_OF_SERVICES"], amount_inr=40_000_000.0)
    app2 = RptApproval(
        tenant_id=apex.id, approval_code=next_rpt_code(db, apex.id, "RPT-APP", RptApproval, "approval_code", fy_start),
        company_id=c_log.id, related_party_id=rp_assoc.id, category_id=cats["AVAILING_OF_SERVICES"].id,
        financial_year=fy, approval_type="OMNIBUS", transaction_direction="EXPENSE",
        nature_description="Fleet maintenance & warehousing support services.",
        approved_limit_inr=40_000_000.0, per_transaction_limit_inr=15_000_000.0,
        is_ordinary_course=True, is_arms_length=True, arms_length_basis="TNMM Benchmark Study",
        is_material=is_mat2, threshold_snapshot_inr=th2,
        valid_from=fy_from, valid_to=fy_to,
        audit_committee_date=fy_from - timedelta(days=10), ac_resolution_ref="AC/2026-27/RES-05",
        status="ACTIVE", created_by=apex_mgr.id,
    )
    db.add(app2)
    db.flush()

    is_mat3, th3 = evaluate_materiality(db, tenant_id=apex.id, company_id=c_log.id, category=cats["BRAND_ROYALTY"], amount_inr=360_000_000.0)
    app3 = RptApproval(
        tenant_id=apex.id, approval_code=next_rpt_code(db, apex.id, "RPT-APP", RptApproval, "approval_code", fy_start),
        company_id=c_log.id, related_party_id=rp_brand.id, category_id=cats["BRAND_ROYALTY"].id,
        financial_year=fy, approval_type="SPECIFIC", transaction_direction="EXPENSE",
        nature_description="Apex trademark & brand usage royalty (exceeds 5% consolidated turnover threshold).",
        approved_limit_inr=360_000_000.0,
        is_ordinary_course=True, is_arms_length=True, arms_length_basis="Independent Valuation Report",
        is_material=is_mat3, threshold_snapshot_inr=th3,
        valid_from=fy_from, valid_to=fy_to,
        status="PENDING_APPROVAL", created_by=apex_mgr.id,
    )
    db.add(app3)
    db.flush()
    build_approval_steps(db, app3)

    is_mat4, th4 = evaluate_materiality(db, tenant_id=apex.id, company_id=c_log.id, category=cats["LEASING_PROPERTY"], amount_inr=15_000_000.0)
    app4 = RptApproval(
        tenant_id=apex.id, approval_code=next_rpt_code(db, apex.id, "RPT-APP", RptApproval, "approval_code", fy_start),
        company_id=c_log.id, related_party_id=rp_kmp.id, category_id=cats["LEASING_PROPERTY"].id,
        financial_year=fy, approval_type="SPECIFIC", transaction_direction="EXPENSE",
        nature_description="Lease of Mumbai executive guest house owned by Managing Director.",
        approved_limit_inr=15_000_000.0,
        is_ordinary_course=False, is_arms_length=True, arms_length_basis="Registered Valuer Market Rent Report",
        is_material=is_mat4, threshold_snapshot_inr=th4,
        valid_from=fy_from, valid_to=fy_to,
        status="DRAFT", created_by=apex_admin.id,
    )
    db.add(app4)
    db.flush()

    # 4. Realistic Actual Transactions (Compliant, >80% warning, Per-Txn breach, Unapproved CRITICAL!)
    t_specs = [
        (app1.id, rp_mfg.id, cats["PURCHASE_OF_GOODS"].id, today - timedelta(days=40), "INV-AM-2026-101", "Q2 pallet supply batch", 24_000_000.0),
        (app1.id, rp_mfg.id, cats["PURCHASE_OF_GOODS"].id, today - timedelta(days=15), "INV-AM-2026-119", "Bulk steel racks (exceeds ₹3 Cr per-txn cap!)", 35_000_000.0),
        (app2.id, rp_assoc.id, cats["AVAILING_OF_SERVICES"].id, today - timedelta(days=50), "SRV-AC-041", "H1 fleet maintenance billing", 14_500_000.0),
        (app2.id, rp_assoc.id, cats["AVAILING_OF_SERVICES"].id, today - timedelta(days=12), "SRV-AC-078", "Warehouse automation upgrade", 19_500_000.0),  # Pushes app2 to 85% warning!
        (None, rp_kmp.id, cats["LEASING_PROPERTY"].id, today - timedelta(days=5), "RENT-MD-009", "Advance lease deposit paid prior to AC/Board approval", 4_500_000.0),  # CRITICAL unapproved!
    ]
    for app_id, pid, cid, tdate, vno, desc, amt in t_specs:
        txn = RptActualTransaction(
            tenant_id=apex.id,
            transaction_code=next_rpt_code(db, apex.id, "RPT-TXN", RptActualTransaction, "transaction_code", tdate.year),
            company_id=c_log.id,
            related_party_id=pid,
            category_id=cid,
            approval_id=app_id,
            financial_year=financial_year_for_date(tdate),
            period_half=period_half_for_date(tdate),
            transaction_date=tdate,
            voucher_or_invoice_no=vno,
            description=desc,
            transaction_amount_inr=amt,
            tax_amount_inr=round(amt * 0.18, 2),
            outstanding_balance_inr=round(amt * 0.25, 2),
            is_ordinary_course=pid != rp_kmp.id,
            is_arms_length=True,
            recorded_by=apex_maker.id,
        )
        db.add(txn)
        db.flush()
        evaluate_transaction_compliance(db, txn, auto_log_nc=True)

    # 5. Half-Yearly Reg 23(9) Disclosure records
    prev_fy = f"FY{fy_start - 1}-{str(fy_start)[-2:]}"
    db.add_all([
        RptDisclosure(
            tenant_id=apex.id, company_id=c_log.id, financial_year=prev_fy, period_half="H2",
            due_date=disclosure_due_date(prev_fy, "H2"), filed_date=disclosure_due_date(prev_fy, "H2") - timedelta(days=4),
            exchange_ref_no="NSE/RPT/2026/08812", exchanges="NSE, BSE", status="FILED", updated_by=apex_admin.id,
        ),
        RptDisclosure(
            tenant_id=apex.id, company_id=c_log.id, financial_year=fy, period_half="H1",
            due_date=disclosure_due_date(fy, "H1"), exchanges="NSE, BSE", status="PREPARED", updated_by=apex_mgr.id,
        ),
    ])
    db.flush()


def seed_initial_data(db: Session) -> None:
    """Seed global categories, Super Admin, platform services, system library, and demo tenants."""
    # Always idempotently ensure platform service catalog & RPT categories exist (upgrade-safe)
    ensure_platform_services(db)
    ensure_rpt_categories(db)

    existing_admin = db.scalar(select(User.id).where(User.role == "SUPER_ADMIN"))
    if existing_admin:
        # Upgrade existing tenants safely with default service subscriptions
        for t in db.scalars(select(Tenant)).all():
            ensure_default_tenant_subscriptions(db, t.id)
        # If demo Apex tenant exists, make sure it has LISTED_RPT enabled & demo RPT records seeded
        apex = db.scalar(select(Tenant).where(Tenant.tenant_code == "APEX"))
        if apex:
            has_rpt = db.scalar(select(TenantService.id).where(TenantService.tenant_id == apex.id, TenantService.service_code == "LISTED_RPT"))
            if not has_rpt:
                db.add(TenantService(tenant_id=apex.id, service_code="LISTED_RPT", is_enabled=True, plan_tier="ENTERPRISE", valid_from=date.today()))
                db.flush()
            c_mfg = db.scalar(select(Company).where(Company.tenant_id == apex.id, Company.name.like("%Manufacturing%")))
            c_log = db.scalar(select(Company).where(Company.tenant_id == apex.id, Company.name.like("%Logistics%")))
            apex_admin = db.scalar(select(User).where(User.tenant_id == apex.id, User.role == "TENANT_ADMIN"))
            apex_mgr = db.scalar(select(User).where(User.tenant_id == apex.id, User.role == "MANAGER"))
            apex_maker = db.scalar(select(User).where(User.tenant_id == apex.id, User.role == "EMPLOYEE"))
            if c_mfg and c_log and apex_admin and apex_mgr and apex_maker:
                _seed_apex_rpt_demo(db, apex, c_mfg, c_log, apex_admin, apex_mgr, apex_maker)
        db.commit()
        return

    # 1. Global Compliance Categories
    cat_names = ["Tax", "HR", "Accounts", "Secretarial/ROC", "EHS", "IT", "Internal"]
    categories: dict[str, ComplianceCategory] = {}
    for name in cat_names:
        c = ComplianceCategory(tenant_id=None, name=name)
        db.add(c)
        categories[name] = c
    db.flush()

    # 2. SaaS Super Admin
    pw_hash = hash_password("Password@123")
    super_admin = User(
        tenant_id=None,
        full_name="Platform Super Admin",
        email="superadmin@complianceflow.io",
        password_hash=pw_hash,
        role="SUPER_ADMIN",
        is_active=True,
    )
    db.add(super_admin)
    db.flush()

    # 2b. Global National Holidays (India)
    yr = date.today().year
    for h_date, h_name, h_state in [
        (date(yr, 1, 26), "Republic Day", None),
        (date(yr, 5, 1), "Maharashtra Day / Labour Day", "Maharashtra"),
        (date(yr, 8, 15), "Independence Day", None),
        (date(yr, 10, 2), "Gandhi Jayanti", None),
        (date(yr, 12, 25), "Christmas Day", None),
    ]:
        db.add(Holiday(tenant_id=None, country="India", state=h_state, holiday_date=h_date, name=h_name))

    # 3. Global System Compliance Library
    checklist_defaults = {
        "GST-GSTR3B": ["Reconcile GSTR-2B vs Purchase Register", "Verify ITC & Reverse Charge", "Generate PMT-06 & File Return"],
        "GST-GSTR1": ["Verify B2B & Credit Note Invoices", "Reconcile E-Way Bills", "Submit & File GSTR-1"],
        "PF-ECR": ["Validate Employee UAN & Wages", "Generate ECR Text File & Challan", "Complete Payment & Save Receipt"],
        "TDS-CHALLAN": ["Compute Section-wise TDS Liability", "Generate Challan ITNS 281", "Pay & Record BSR/Challan No"],
    }
    system_defs = [
        ("GST-GSTR3B", "GSTR-3B Monthly Summary Return", "Tax", "India - All States", "MONTHLY", {"type": "DAY_OF_NEXT_MONTH", "day": 20}, 5, "CGST Act, 2017"),
        ("GST-GSTR1", "GSTR-1 Outward Supplies Return", "Tax", "India - All States", "MONTHLY", {"type": "DAY_OF_NEXT_MONTH", "day": 11}, 4, "CGST Act, 2017"),
        ("PF-ECR", "EPF Monthly ECR Challan & Return", "HR", "India - All States", "MONTHLY", {"type": "DAY_OF_NEXT_MONTH", "day": 15}, 4, "EPF & MP Act, 1952"),
        ("ESIC-MONTHLY", "ESIC Monthly Contribution Deposit", "HR", "India - All States", "MONTHLY", {"type": "DAY_OF_NEXT_MONTH", "day": 15}, 4, "ESI Act, 1948"),
        ("TDS-CHALLAN", "TDS Monthly Tax Deposit (Challan 281)", "Tax", "India - All States", "MONTHLY", {"type": "DAY_OF_NEXT_MONTH", "day": 7}, 3, "Income Tax Act, 1961"),
        ("TDS-24Q", "Quarterly TDS Statement (Salary - Form 24Q)", "Tax", "India - All States", "QUARTERLY", {"type": "QUARTERLY_DAY_AFTER", "day": 31, "q4_extra_months": 1}, 7, "Income Tax Act, 1961"),
        ("ROC-AOC4", "Annual Financial Statement Filing (Form AOC-4)", "Secretarial/ROC", "India - MCA", "ANNUAL", {"type": "FIXED_DATE", "month": 10, "day": 30}, 15, "Companies Act, 2013"),
        ("ITR-AUDIT", "Tax Audit Report & Income Tax Return", "Accounts", "India - All States", "ANNUAL", {"type": "FIXED_DATE", "month": 10, "day": 31}, 15, "Income Tax Act, 1961"),
        ("FACTORY-RENEWAL", "Annual Factory License Renewal", "EHS", "West Bengal", "ANNUAL", {"type": "FIXED_DATE", "month": 12, "day": 31}, 15, "Factories Act, 1948"),
    ]
    sys_comps: dict[str, Compliance] = {}
    for code, title, cat, juris, freq, rule, buf, act in system_defs:
        comp = Compliance(
            tenant_id=None,
            is_system=True,
            compliance_code=code,
            title=title,
            category_id=categories[cat].id,
            jurisdiction=juris,
            frequency=freq,
            due_date_rule=rule,
            default_buffer_days=buf,
            governing_act=act,
            checklist_template=checklist_defaults.get(code, ["Prepare Working Sheet", "Verify & File Compliance"]),
        )
        db.add(comp)
        sys_comps[code] = comp
    db.flush()

    if not settings.seed_demo_data:
        db.commit()
        return

    today = date.today()

    # 4. Tenant 1: Apex Industrial Group
    apex = Tenant(
        tenant_code="APEX",
        organization_name="Apex Industrial Group",
        subdomain="apex",
        plan_tier="ENTERPRISE",
        max_users=50,
        max_storage_mb=2048,
        timezone="Asia/Kolkata",
        status="ACTIVE",
    )
    db.add(apex)
    db.flush()

    apex_admin = User(tenant_id=apex.id, full_name="Rajesh Sharma", email="admin@apexgroup.in", password_hash=pw_hash, role="TENANT_ADMIN")
    apex_mgr = User(tenant_id=apex.id, full_name="Priya Nair", email="manager@apexgroup.in", password_hash=pw_hash, role="MANAGER")
    apex_maker = User(tenant_id=apex.id, full_name="Amit Verma", email="maker@apexgroup.in", password_hash=pw_hash, role="EMPLOYEE")
    apex_checker = User(tenant_id=apex.id, full_name="Sneha Kulkarni", email="checker@apexgroup.in", password_hash=pw_hash, role="EMPLOYEE")
    apex_auditor = User(tenant_id=apex.id, full_name="Vikram Mehta (Auditor)", email="auditor@apexgroup.in", password_hash=pw_hash, role="AUDITOR")
    db.add_all([apex_admin, apex_mgr, apex_maker, apex_checker, apex_auditor])
    db.flush()

    g_apex = Group(tenant_id=apex.id, name="Apex Holding Group", pan_or_tax_id="AAACA1234F")
    db.add(g_apex)
    db.flush()

    c_mfg = Company(tenant_id=apex.id, group_id=g_apex.id, name="Apex Manufacturing Pvt Ltd", cin_or_reg_no="U27100WB2015PTC102345", industry="Manufacturing")
    c_log = Company(tenant_id=apex.id, group_id=g_apex.id, name="Apex Logistics Ltd", cin_or_reg_no="U63090MH2018PLC209876", industry="Logistics")
    db.add_all([c_mfg, c_log])
    db.flush()

    b_howrah = Branch(tenant_id=apex.id, company_id=c_mfg.id, name="Howrah Plant", state="West Bengal", city="Howrah")
    b_kol = Branch(tenant_id=apex.id, company_id=c_mfg.id, name="Kolkata HQ", state="West Bengal", city="Kolkata")
    b_mum = Branch(tenant_id=apex.id, company_id=c_log.id, name="Mumbai Hub", state="Maharashtra", city="Mumbai")
    db.add_all([b_howrah, b_kol, b_mum])
    db.flush()

    apex_custom = Compliance(
        tenant_id=apex.id,
        is_system=False,
        compliance_code="CUSTOM-ISO-9001",
        title="Internal ISO 9001 Quality Surveillance Audit",
        category_id=categories["Internal"].id,
        jurisdiction="Internal Standard",
        frequency="HALF_YEARLY",
        due_date_rule={"type": "DAY_OF_NEXT_MONTH", "day": 25},
        default_buffer_days=7,
        governing_act="ISO 9001:2015",
    )
    db.add(apex_custom)
    db.flush()

    for comp_obj, br in [
        (sys_comps["GST-GSTR3B"], b_howrah),
        (sys_comps["PF-ECR"], b_howrah),
        (sys_comps["TDS-24Q"], b_kol),
        (apex_custom, b_howrah),
    ]:
        db.add(TenantComplianceSubscription(tenant_id=apex.id, compliance_id=comp_obj.id, branch_id=br.id))

    # Seed realistic tasks across every escalation tier
    seed_tasks_spec = [
        # (compliance, branch, period, stat_offset, mgmt_offset, status, filed_offset, ack_no)
        (sys_comps["TDS-CHALLAN"], b_kol, "Prev Month", -3, -6, "PENDING", None, None),          # STAT_OVERDUE
        (sys_comps["GST-GSTR1"], b_howrah, "Current Cycle", 1, -3, "IN_PROGRESS", None, None),   # STAT_CRITICAL
        (sys_comps["PF-ECR"], b_howrah, "Current Cycle", 5, -2, "PENDING", None, None),          # MGMT_OVERDUE
        (sys_comps["GST-GSTR3B"], b_howrah, "Current Cycle", 8, 3, "PENDING_REVIEW", None, None),# DUE_SOON (Pending Review)
        (sys_comps["TDS-24Q"], b_kol, "Q3 FY26-27", 25, 18, "PENDING", None, None),              # ON_TRACK
        (apex_custom, b_howrah, "H2 FY26-27", 10, 4, "IN_PROGRESS", None, None),                 # DUE_SOON (Custom Event)
        (sys_comps["ESIC-MONTHLY"], b_mum, "Prior Cycle", -10, -14, "COMPLETED", -11, "ESIC-ARN-99812"),  # COMPLETED
    ]

    for comp_obj, br, period, stat_off, mgmt_off, st, filed_off, ack in seed_tasks_spec:
        stat_d = today + timedelta(days=stat_off)
        mgmt_d = today + timedelta(days=mgmt_off)
        tcode = next_task_code(db, apex.id, stat_d.year)
        t = ComplianceTask(
            tenant_id=apex.id,
            task_code=tcode,
            compliance_id=comp_obj.id,
            branch_id=br.id,
            period_label=period,
            statutory_due_date=stat_d,
            management_due_date=mgmt_d,
            status=st,
            filed_date=(today + timedelta(days=filed_off)) if filed_off is not None else None,
            acknowledgement_no=ack,
            checklist_items=[
                {"label": step, "done": st == "COMPLETED"}
                for step in (comp_obj.checklist_template or ["Prepare Working Sheet", "Upload Filed Return"])
            ],
        )
        db.add(t)
        db.flush()

        db.add_all(
            [
                TaskAssignment(tenant_id=apex.id, task_id=t.id, user_id=apex_maker.id, assignment_role="MAKER"),
                TaskAssignment(tenant_id=apex.id, task_id=t.id, user_id=apex_checker.id, assignment_role="CHECKER"),
                TaskAssignment(tenant_id=apex.id, task_id=t.id, user_id=apex_mgr.id, assignment_role="ESCALATION_CC"),
            ]
        )

        if st == "COMPLETED":
            rel_path, size_b, csum = _create_sample_pdf(apex.id, br.company_id, br.id, tcode, "ESIC_Filed_Return.pdf")
            db.add(
                TaskDocument(
                    tenant_id=apex.id,
                    task_id=t.id,
                    doc_type="FILED_RETURN",
                    original_filename="ESIC_Filed_Return.pdf",
                    storage_path=rel_path,
                    mime_type="application/pdf",
                    file_size_bytes=size_b,
                    version=1,
                    checksum=csum,
                    uploaded_by=apex_maker.id,
                )
            )

    # 5. Tenant 2: Zenith Tech Solutions (for multi-tenant isolation verification)
    zenith = Tenant(
        tenant_code="ZENITH",
        organization_name="Zenith Tech Solutions",
        subdomain="zenith",
        plan_tier="STANDARD",
        max_users=15,
        max_storage_mb=512,
        timezone="Asia/Kolkata",
        status="ACTIVE",
    )
    db.add(zenith)
    db.flush()

    zen_admin = User(tenant_id=zenith.id, full_name="Ananya Iyer", email="admin@zenithtech.io", password_hash=pw_hash, role="TENANT_ADMIN")
    zen_maker = User(tenant_id=zenith.id, full_name="Karan Malhotra", email="devmaker@zenithtech.io", password_hash=pw_hash, role="EMPLOYEE")
    db.add_all([zen_admin, zen_maker])
    db.flush()

    g_zen = Group(tenant_id=zenith.id, name="Zenith Holdings")
    db.add(g_zen)
    db.flush()
    c_zen = Company(tenant_id=zenith.id, group_id=g_zen.id, name="Zenith Software Pvt Ltd", industry="Technology")
    db.add(c_zen)
    db.flush()
    b_blr = Branch(tenant_id=zenith.id, company_id=c_zen.id, name="Bengaluru Campus", state="Karnataka", city="Bengaluru")
    db.add(b_blr)
    db.flush()

    zen_custom = Compliance(
        tenant_id=zenith.id,
        is_system=False,
        compliance_code="CUSTOM-SOC2-REVIEW",
        title="SOC 2 Type II Quarterly Access Review",
        category_id=categories["IT"].id,
        jurisdiction="Internal Security",
        frequency="QUARTERLY",
        due_date_rule={"type": "QUARTERLY_DAY_AFTER", "day": 15},
        default_buffer_days=5,
        governing_act="AICPA SOC 2",
    )
    db.add(zen_custom)
    db.flush()

    db.add(TenantComplianceSubscription(tenant_id=zenith.id, compliance_id=sys_comps["GST-GSTR3B"].id, branch_id=b_blr.id))
    db.add(TenantComplianceSubscription(tenant_id=zenith.id, compliance_id=zen_custom.id, branch_id=b_blr.id))

    for comp_obj, period, s_off, m_off in [
        (sys_comps["GST-GSTR3B"], "Current Cycle", 6, 1),
        (zen_custom, "Q3 FY26-27", 14, 9),
    ]:
        t = ComplianceTask(
            tenant_id=zenith.id,
            task_code=next_task_code(db, zenith.id, (today + timedelta(days=s_off)).year),
            compliance_id=comp_obj.id,
            branch_id=b_blr.id,
            period_label=period,
            statutory_due_date=today + timedelta(days=s_off),
            management_due_date=today + timedelta(days=m_off),
            status="PENDING",
        )
        db.add(t)
        db.flush()
        db.add(TaskAssignment(tenant_id=zenith.id, task_id=t.id, user_id=zen_maker.id, assignment_role="MAKER"))
        db.add(TaskAssignment(tenant_id=zenith.id, task_id=t.id, user_id=zen_admin.id, assignment_role="ESCALATION_CC"))

    # 6. Platform Service Subscriptions per tenant
    # Apex subscribes to Compliance Tracker + Listed Company RPT Tracker
    # Zenith subscribes only to Compliance Tracker (demonstrating per-tenant service gating)
    ensure_default_tenant_subscriptions(db, apex.id, default_codes=["COMPLIANCE_TRACKER", "LISTED_RPT"])
    ensure_default_tenant_subscriptions(db, zenith.id, default_codes=["COMPLIANCE_TRACKER"])
    _seed_apex_rpt_demo(db, apex, c_mfg, c_log, apex_admin, apex_mgr, apex_maker)

    record_audit_log(
        db,
        tenant_id=apex.id,
        user_id=apex_admin.id,
        entity_type="Tenant",
        entity_id=apex.id,
        action="SEED_INITIALIZED",
        new_value={"organization": apex.organization_name},
    )
    db.commit()
