"""Authoritative Indian Government Statutory Compliance Master (FY 2025-26 / FY 2026-27).

Verified against CBIC, CBDT (Circular No. 07/2026 dt. 28-Sep-2026),
MCA (General Circular No. 05/2026 dt. 24-Oct-2026 & 06/2026),
Companies (Appointment & Qualification of Directors) Amendment Rules 2025,
EPFO (Circular dt. 13-Oct-2026), and RBI FLAIR notifications (as of Dec 2026).
"""

from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Compliance, ComplianceCategory

GOVT_SYSTEM_COMPLIANCES: list[dict[str, Any]] = [
    # ---- GST / INDIRECT TAX ----
    {
        "compliance_code": "GST-GSTR1",
        "title": "GSTR-1 Outward Supplies Return (Monthly)",
        "category": "Tax",
        "jurisdiction": "India - All States (CBIC)",
        "frequency": "MONTHLY",
        "due_date_rule": {"type": "DAY_OF_NEXT_MONTH", "day": 11},
        "default_buffer_days": 4,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "CGST Act, 2017 (Sec 37)",
        "description": "Monthly statement of outward supplies due by the 11th of the succeeding month (no blanket extension).",
        "checklist_template": ["Verify B2B & Credit/Debit Note Invoices", "Reconcile E-Way Bills & HSN Summary", "Submit & File GSTR-1"],
    },
    {
        "compliance_code": "GST-GSTR3B",
        "title": "GSTR-3B Monthly Summary Return & Payment",
        "category": "Tax",
        "jurisdiction": "India - All States (CBIC)",
        "frequency": "MONTHLY",
        "due_date_rule": {"type": "DAY_OF_NEXT_MONTH", "day": 20},
        "default_buffer_days": 5,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "CGST Act, 2017 (Sec 39)",
        "description": "Monthly summary return & tax payment due by the 20th of the succeeding month (QRMP state-wise 22nd/24th).",
        "checklist_template": ["Reconcile GSTR-2B vs Purchase Register", "Verify Eligible ITC & Reverse Charge", "Generate PMT-06 & File GSTR-3B"],
    },
    {
        "compliance_code": "GST-CMP08",
        "title": "GST Composition Quarterly Statement (CMP-08)",
        "category": "Tax",
        "jurisdiction": "India - All States (CBIC)",
        "frequency": "QUARTERLY",
        "due_date_rule": {"type": "QUARTERLY_DAY_AFTER", "day": 18},
        "default_buffer_days": 5,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "CGST Act, 2017 (Rule 62)",
        "description": "Quarterly self-assessed tax statement & payment for Composition taxpayers due 18th of month after quarter.",
        "checklist_template": ["Compile Quarterly Turnover", "Compute Composition Tax Liability", "Pay & File CMP-08"],
    },
    {
        "compliance_code": "GST-GSTR4",
        "title": "GST Composition Annual Return (GSTR-4)",
        "category": "Tax",
        "jurisdiction": "India - All States (CBIC)",
        "frequency": "ANNUAL",
        "due_date_rule": {"type": "FIXED_DATE", "month": 4, "day": 30},
        "default_buffer_days": 10,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "CGST Act, 2017 (Sec 39(2))",
        "description": "Annual return for Composition scheme taxpayers due 30th April following the end of the financial year.",
        "checklist_template": ["Reconcile CMP-08 Payments", "Verify Inward RCM Supplies", "File GSTR-4"],
    },
    {
        "compliance_code": "GST-GSTR9",
        "title": "GST Annual Return & Reconciliation (GSTR-9 / 9C)",
        "category": "Tax",
        "jurisdiction": "India - All States (CBIC)",
        "frequency": "ANNUAL",
        "due_date_rule": {"type": "FIXED_DATE", "month": 12, "day": 31},
        "default_buffer_days": 15,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "CGST Act, 2017 (Sec 44 / Rule 80)",
        "description": "Mandatory for turnover > ₹2 Cr (GSTR-9) and > ₹5 Cr (self-certified GSTR-9C). FY 2025-26 due 31-Dec-2026.",
        "checklist_template": ["Confirm All GSTR-1 & 3B Filed", "Reconcile Books vs GSTR-9 & 2B", "Certify & File GSTR-9 / 9C"],
    },
    # ---- DIRECT TAX / TDS / ADVANCE TAX ----
    {
        "compliance_code": "TDS-CHALLAN",
        "title": "TDS/TCS Monthly Deposit (Challan ITNS 281)",
        "category": "Tax",
        "jurisdiction": "India - All States (CBDT)",
        "frequency": "MONTHLY",
        "due_date_rule": {"type": "DAY_OF_NEXT_MONTH", "day": 7, "march_due_month": 4, "march_due_day": 30},
        "default_buffer_days": 3,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "Income-tax Act, 1961 (Rule 30)",
        "description": "Due 7th of next month for Apr–Feb deductions, and 30th April for March deductions.",
        "checklist_template": ["Compute Section-wise TDS/TCS Liability", "Generate Challan ITNS 281", "Pay & Record BSR/Challan No"],
    },
    {
        "compliance_code": "TDS-24Q",
        "title": "Quarterly TDS Statement (Salary — Form 24Q)",
        "category": "Tax",
        "jurisdiction": "India - All States (CBDT)",
        "frequency": "QUARTERLY",
        "due_date_rule": {"type": "QUARTERLY_DAY_AFTER", "day": 31, "q4_extra_months": 1},
        "default_buffer_days": 7,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "Income-tax Act, 1961 (Rule 31A)",
        "description": "Q1: 31 Jul, Q2: 31 Oct, Q3: 31 Jan, Q4: 31 May (FY 2026-27 standard CBDT dates).",
        "checklist_template": ["Validate PAN & Salary Breakup", "Match Challan 281 Credits", "Generate FVU & File Form 24Q"],
    },
    {
        "compliance_code": "TDS-26Q",
        "title": "Quarterly TDS Statement (Non-Salary — Form 26Q)",
        "category": "Tax",
        "jurisdiction": "India - All States (CBDT)",
        "frequency": "QUARTERLY",
        "due_date_rule": {"type": "QUARTERLY_DAY_AFTER", "day": 31, "q4_extra_months": 1},
        "default_buffer_days": 7,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "Income-tax Act, 1961 (Rule 31A)",
        "description": "Q1: 31 Jul, Q2: 31 Oct, Q3: 31 Jan, Q4: 31 May (FY 2026-27 standard CBDT dates).",
        "checklist_template": ["Reconcile Vendor Deductions (194C/J/I/Q)", "Match Challans via OLTAS", "Generate FVU & File Form 26Q"],
    },
    {
        "compliance_code": "TDS-27Q",
        "title": "Quarterly TDS Statement (Non-Resident — Form 27Q)",
        "category": "Tax",
        "jurisdiction": "India - All States (CBDT)",
        "frequency": "QUARTERLY",
        "due_date_rule": {"type": "QUARTERLY_DAY_AFTER", "day": 31, "q4_extra_months": 1},
        "default_buffer_days": 7,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "Income-tax Act, 1961 (Sec 195 / Rule 31A)",
        "description": "Q1: 31 Jul, Q2: 31 Oct, Q3: 31 Jan, Q4: 31 May for payments to non-residents.",
        "checklist_template": ["Verify 15CA/15CB & DTAA Rates", "Match Challan 281 Payments", "Generate FVU & File Form 27Q"],
    },
    {
        "compliance_code": "ADV-TAX",
        "title": "Advance Tax Installment (Challan ITNS 280)",
        "category": "Tax",
        "jurisdiction": "India - All States (CBDT)",
        "frequency": "QUARTERLY",
        "due_date_rule": {"type": "ADVANCE_TAX", "day": 15},
        "default_buffer_days": 5,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "Income-tax Act, 1961 (Sec 211)",
        "description": "Cumulative installments: 15% by 15 Jun, 45% by 15 Sep, 75% by 15 Dec, 100% by 15 Mar.",
        "checklist_template": ["Estimate Annual Taxable Income", "Adjust TDS/TCS & Prior Installments", "Pay Challan 280 & Save Receipt"],
    },
    {
        "compliance_code": "TAX-AUDIT-44AB",
        "title": "Tax Audit Report (Form 3CA/3CB-3CD, Sec 44AB)",
        "category": "Accounts",
        "jurisdiction": "India - All States (CBDT)",
        "frequency": "ANNUAL",
        "due_date_rule": {"type": "FIXED_DATE", "month": 9, "day": 30},
        "default_buffer_days": 15,
        "extended_due_date": date(2026, 10, 21),
        "extension_circular_ref": "CBDT Circular No. 07/2026 dt. 28-Sep-2026",
        "governing_act": "Income-tax Act, 1961 (Sec 44AB)",
        "description": "Original due date 30 Sep 2026 (AY 2026-27); extended to 21 Oct 2026 by CBDT Circular No. 07/2026.",
        "checklist_template": ["Finalize Statutory Accounts & Tax Clauses", "Upload Form 3CA/3CB-3CD", "Assessee Approval on e-Filing Portal"],
    },
    {
        "compliance_code": "ITR-AUDIT",
        "title": "Income Tax Return — Audit Cases (AY 2026-27)",
        "category": "Accounts",
        "jurisdiction": "India - All States (CBDT)",
        "frequency": "ANNUAL",
        "due_date_rule": {"type": "FIXED_DATE", "month": 10, "day": 31},
        "default_buffer_days": 15,
        "extended_due_date": date(2026, 11, 21),
        "extension_circular_ref": "CBDT Circular No. 07/2026 dt. 28-Sep-2026",
        "governing_act": "Income-tax Act, 1961 (Sec 139(1))",
        "description": "Original due date 31 Oct 2026 for audit cases (AY 2026-27); extended to 21 Nov 2026 by CBDT Circular No. 07/2026.",
        "checklist_template": ["Confirm Tax Audit Report Approved", "Reconcile AIS/TIS & Form 26AS", "e-Verify & File ITR"],
    },
    # ---- MCA / ROC / CORPORATE SECRETARIAL / CMA ----
    {
        "compliance_code": "ROC-AOC4",
        "title": "Annual Financial Statement Filing (Form AOC-4)",
        "category": "Secretarial/ROC",
        "jurisdiction": "India - MCA",
        "frequency": "ANNUAL",
        "due_date_rule": {"type": "FIXED_DATE", "month": 10, "day": 30},
        "default_buffer_days": 15,
        "extended_due_date": date(2026, 12, 31),
        "extension_circular_ref": "MCA General Circular No. 05/2026 dt. 24-Oct-2026",
        "governing_act": "Companies Act, 2013 (Sec 137)",
        "description": "Original due 30 days post-AGM (30 Oct 2026); relaxed without additional fees to 31 Dec 2026 (late fees apply retroactively from original date if missed).",
        "checklist_template": ["Adopt Financials at AGM", "Prepare AOC-4 / CFS / XBRL", "Certify DSC & File on MCA V3"],
    },
    {
        "compliance_code": "ROC-MGT7",
        "title": "Annual Return Filing (Form MGT-7 / MGT-7A)",
        "category": "Secretarial/ROC",
        "jurisdiction": "India - MCA",
        "frequency": "ANNUAL",
        "due_date_rule": {"type": "FIXED_DATE", "month": 11, "day": 29},
        "default_buffer_days": 15,
        "extended_due_date": date(2027, 1, 31),
        "extension_circular_ref": "MCA General Circular No. 05/2026 dt. 24-Oct-2026",
        "governing_act": "Companies Act, 2013 (Sec 92)",
        "description": "Original due 60 days post-AGM (29 Nov 2026); relaxed without additional fees to 31 Jan 2027 under General Circular No. 05/2026.",
        "checklist_template": ["Verify Shareholding & Board Meetings", "Prepare MGT-7 / MGT-7A & MGT-8 if applicable", "File on MCA V3 & Save SRN"],
    },
    {
        "compliance_code": "CMA-CRA4",
        "title": "Cost Audit Report Filing in XBRL (Form CRA-4)",
        "category": "Secretarial/ROC",
        "jurisdiction": "India - MCA",
        "frequency": "ANNUAL",
        "due_date_rule": {"type": "FIXED_DATE", "month": 10, "day": 30},
        "default_buffer_days": 15,
        "extended_due_date": date(2026, 12, 31),
        "extension_circular_ref": "MCA General Circular No. 06/2026",
        "governing_act": "Companies Act, 2013 (Sec 148)",
        "description": "Standard due 30 days from receipt of Cost Audit Report; extended without additional fees to 31 Dec 2026 vide MCA General Circular No. 06/2026.",
        "checklist_template": ["Board Approval of CRA-3 Cost Audit Report", "Validate XBRL Taxonomy Instance", "File CRA-4 on MCA Portal"],
    },
    {
        "compliance_code": "ROC-DPT3",
        "title": "Return of Deposits / Loans (Form DPT-3)",
        "category": "Secretarial/ROC",
        "jurisdiction": "India - MCA",
        "frequency": "ANNUAL",
        "due_date_rule": {"type": "FIXED_DATE", "month": 6, "day": 30},
        "default_buffer_days": 12,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "Companies Act, 2013 (Rule 16)",
        "description": "Annual return of deposits / non-deposit outstanding receipts due strictly by 30 June (no extension).",
        "checklist_template": ["Reconcile Unsecured Loans & Advances", "Auditor Certificate (if Deposits)", "File DPT-3 on MCA V3"],
    },
    {
        "compliance_code": "ROC-MSME1",
        "title": "MSME-1 Half-Yearly Return (MSE Overdues > 45 Days)",
        "category": "Secretarial/ROC",
        "jurisdiction": "India - MCA",
        "frequency": "HALF_YEARLY",
        "due_date_rule": {"type": "HALF_YEARLY_CUSTOM", "h1_day": 31, "h2_day": 30},
        "default_buffer_days": 10,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "Companies Act, 2013 (Sec 405)",
        "description": "Half-yearly filing for dues to Micro & Small Enterprises: H1 (Apr–Sep) due 31 Oct; H2 (Oct–Mar) due 30 Apr.",
        "checklist_template": ["Identify Udyam-Registered MSE Vendors", "Filter Overdues > 45 Days", "File MSME-1 on MCA V3"],
    },
    {
        "compliance_code": "ROC-DIR3KYC",
        "title": "Director KYC (3-Year Cycle eff. 31-Mar-2026)",
        "category": "Secretarial/ROC",
        "jurisdiction": "India - MCA",
        "frequency": "ONE_TIME",
        "due_date_rule": {"type": "FIXED_DATE", "year": 2028, "month": 6, "day": 30},
        "default_buffer_days": 30,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "Companies (Appt. & Qual. of Directors) Amend. Rules, 2025",
        "description": "Annual DIR-3 KYC replaced with once-every-3-years cycle effective 31-Mar-2026. Next routine KYC due 30-Jun-2028 (contact changes require 30-day update).",
        "checklist_template": ["Confirm Active DINs & Contact Details", "Verify Email/Mobile OTPs", "File DIR-3 KYC Web / e-Form"],
    },
    {
        "compliance_code": "LLP-FORM11",
        "title": "LLP Annual Return (Form 11)",
        "category": "Secretarial/ROC",
        "jurisdiction": "India - MCA (LLP)",
        "frequency": "ANNUAL",
        "due_date_rule": {"type": "FIXED_DATE", "month": 5, "day": 30},
        "default_buffer_days": 12,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "LLP Act, 2008 (Sec 35)",
        "description": "Strictly due within 60 days of FY close (30 May). Company extensions do NOT apply to LLPs.",
        "checklist_template": ["Confirm Partner Details & Contributions", "Verify Penalties / Compounding", "File LLP Form 11"],
    },
    {
        "compliance_code": "LLP-FORM8",
        "title": "LLP Statement of Account & Solvency (Form 8)",
        "category": "Secretarial/ROC",
        "jurisdiction": "India - MCA (LLP)",
        "frequency": "ANNUAL",
        "due_date_rule": {"type": "FIXED_DATE", "month": 10, "day": 30},
        "default_buffer_days": 12,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "LLP Act, 2008 (Sec 34)",
        "description": "Due 30 October each year (within 30 days from 6 months of FY end). Not covered by company Circular 05/2026.",
        "checklist_template": ["Finalize LLP Balance Sheet & P&L", "Designated Partner Declarations", "File LLP Form 8"],
    },
    {
        "compliance_code": "RBI-FLA",
        "title": "RBI Annual FLA Return (FDI / ODI Entities)",
        "category": "Secretarial/ROC",
        "jurisdiction": "India - RBI (FLAIR)",
        "frequency": "ANNUAL",
        "due_date_rule": {"type": "FIXED_DATE", "month": 7, "day": 15},
        "default_buffer_days": 10,
        "extended_due_date": date(2026, 7, 31),
        "extension_circular_ref": "RBI FLAIR Extension Notification (FY 2025-26)",
        "governing_act": "FEMA, 1999 (RBI FLAIR)",
        "description": "Standard due 15 July annually for entities with FDI/ODI. FY 2025-26 extended to 31 July 2026.",
        "checklist_template": ["Compile Foreign Assets & Liabilities", "Check Provisional vs Audited Figures", "Submit on RBI FLAIR Portal"],
    },
    # ---- HR / LABOUR / EHS ----
    {
        "compliance_code": "PF-ECR",
        "title": "EPF Monthly ECR Challan & Return",
        "category": "HR",
        "jurisdiction": "India - All States (EPFO)",
        "frequency": "MONTHLY",
        "due_date_rule": {"type": "DAY_OF_NEXT_MONTH", "day": 15},
        "default_buffer_days": 4,
        "extended_due_date": None,
        "extension_circular_ref": "EPFO Circular dt. 13-Oct-2026 (Sep-2026 only -> 31-Oct-2026; Oct+ due 15th)",
        "governing_act": "EPF & MP Act, 1952",
        "description": "Standard due 15th of next month. Wage ceiling revised to ₹25,000 eff. 17-Sep-2026; Sep-2026 alone was extended to 31-Oct-2026.",
        "checklist_template": ["Validate UAN, Wages & Ceiling", "Generate ECR Text File & Challan", "Complete Payment & Save Receipt"],
    },
    {
        "compliance_code": "ESIC-MONTHLY",
        "title": "ESIC Monthly Contribution Deposit",
        "category": "HR",
        "jurisdiction": "India - All States (ESIC)",
        "frequency": "MONTHLY",
        "due_date_rule": {"type": "DAY_OF_NEXT_MONTH", "day": 15},
        "default_buffer_days": 4,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "ESI Act, 1948",
        "description": "Monthly ESIC contribution & challan due by 15th of the following month.",
        "checklist_template": ["Validate IP Numbers & Gross Wages", "Generate Monthly Contribution Challan", "Pay & Archive Receipt"],
    },
    {
        "compliance_code": "FACTORY-RENEWAL",
        "title": "Annual Factory License Renewal",
        "category": "EHS",
        "jurisdiction": "West Bengal",
        "frequency": "ANNUAL",
        "due_date_rule": {"type": "FIXED_DATE", "month": 12, "day": 31},
        "default_buffer_days": 15,
        "extended_due_date": None,
        "extension_circular_ref": None,
        "governing_act": "Factories Act, 1948",
        "description": "Annual factory license renewal before calendar year-end (31 December).",
        "checklist_template": ["Verify Horsepower & Worker Count", "Pay Renewal Fee Challan", "Download Renewed License"],
    },
]


def sync_system_compliances(db: Session) -> dict[str, Compliance]:
    """Idempotently create or update all global system compliance master entries."""
    cats = {
        c.name: c
        for c in db.scalars(select(ComplianceCategory).where(ComplianceCategory.tenant_id.is_(None))).all()
    }
    needed_cats = sorted({item["category"] for item in GOVT_SYSTEM_COMPLIANCES})
    for name in needed_cats:
        if name not in cats:
            c = ComplianceCategory(tenant_id=None, name=name)
            db.add(c)
            db.flush()
            cats[name] = c

    existing = {
        c.compliance_code: c
        for c in db.scalars(select(Compliance).where(Compliance.is_system.is_(True))).all()
    }

    changed = False
    for spec in GOVT_SYSTEM_COMPLIANCES:
        code = spec["compliance_code"]
        cat = cats[spec["category"]]
        comp = existing.get(code)
        if comp is None:
            comp = Compliance(
                tenant_id=None,
                is_system=True,
                compliance_code=code,
                title=spec["title"],
                category_id=cat.id,
                jurisdiction=spec["jurisdiction"],
                frequency=spec["frequency"],
                due_date_rule=spec["due_date_rule"],
                default_buffer_days=spec["default_buffer_days"],
                extended_due_date=spec["extended_due_date"],
                extension_circular_ref=spec["extension_circular_ref"],
                governing_act=spec["governing_act"],
                description=spec["description"],
                checklist_template=spec["checklist_template"],
                is_active=True,
            )
            db.add(comp)
            existing[code] = comp
            changed = True
        else:
            comp.title = spec["title"]
            comp.category_id = cat.id
            comp.jurisdiction = spec["jurisdiction"]
            comp.frequency = spec["frequency"]
            comp.due_date_rule = spec["due_date_rule"]
            comp.default_buffer_days = spec["default_buffer_days"]
            comp.extended_due_date = spec["extended_due_date"]
            comp.extension_circular_ref = spec["extension_circular_ref"]
            comp.governing_act = spec["governing_act"]
            comp.description = spec["description"]
            if not comp.checklist_template:
                comp.checklist_template = spec["checklist_template"]
            changed = True

    if changed:
        db.flush()
    return existing
