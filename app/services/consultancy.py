"""Consultancy Services E-Commerce Portal logic: seeding, pricing/GST engine, and invoicing."""

from __future__ import annotations

import html
import re
from datetime import date, datetime, timezone
from typing import Any

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import (
    ConsultancyCategory,
    ConsultancyCoupon,
    ConsultancyOrder,
    ConsultancyOrderEvent,
    ConsultancyOrderItem,
    ConsultancyService,
    ConsultancySettings,
)

INDIAN_STATES: list[str] = [
    "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh",
    "Delhi", "Goa", "Gujarat", "Haryana", "Himachal Pradesh", "Jharkhand",
    "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur",
    "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan",
    "Sikkim", "Tamil Nadu", "Telangana", "Tripura", "Uttar Pradesh",
    "Uttarakhand", "West Bengal", "Chandigarh", "Puducherry", "Jammu & Kashmir",
]

VALID_PRACTICE_AREAS = {"CA_CMA", "SOFTWARE", "JOINT"}
VALID_BILLING_MODELS = {"FIXED", "MONTHLY_RETAINER", "HOURLY", "CUSTOM_QUOTE"}
VALID_PAYMENT_METHODS = {"ONLINE_DEMO", "INVOICE_BANK", "DISCOVERY_FREE"}
VALID_PAYMENT_STATUSES = {"UNPAID", "PAID", "INVOICE_REQUESTED", "PARTIAL", "REFUNDED"}
VALID_ORDER_STATUSES = {
    "PENDING_CONFIRMATION",
    "CONFIRMED",
    "IN_PROGRESS",
    "AWAITING_DOCS",
    "COMPLETED",
    "CANCELLED",
}


def slugify(value: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9]+", "-", (value or "").strip().lower()).strip("-")
    return s[:120] or "service"


def ensure_consultancy_settings(db: Session) -> ConsultancySettings:
    """Return singleton storefront settings row, creating defaults if missing."""
    cfg = db.get(ConsultancySettings, 1)
    if not cfg:
        cfg = ConsultancySettings(id=1)
        db.add(cfg)
        db.flush()
    return cfg


def ensure_consultancy_catalog(db: Session) -> None:
    """Idempotently seed default CA, CMA, Software Engineering & Joint consultancy catalog."""
    ensure_consultancy_settings(db)

    if db.scalar(select(ConsultancyCategory.id).limit(1)) is not None:
        return

    categories_spec = [
        ("ca-audit-assurance", "CA & Audit Assurance", "Statutory, internal, tax & bank audits and financial statement prep.", "CA_CMA", "📊", "#4f46e5", 1),
        ("cma-cost-advisory", "CMA & Cost Advisory", "Cost audit, CAS-4 valuation, product costing, MIS & Virtual CFO.", "CA_CMA", "🧮", "#0d9488", 2),
        ("tax-gst-tds", "Tax, GST & TDS", "GST registration, monthly filings, ITC reconciliation, TDS & ITR.", "CA_CMA", "🧾", "#2563eb", 3),
        ("roc-corporate-law", "ROC & Corporate Law", "Company/LLP incorporation, MCA filings, FEMA & secretarial support.", "CA_CMA", "🏛️", "#7c3aed", 4),
        ("software-web-mobile", "Web, SaaS & Mobile Apps", "Custom web platforms, MVP builds, React/Python apps & mobile apps.", "SOFTWARE", "💻", "#0ea5e9", 5),
        ("automation-erp-apis", "ERP, Tally & API Automation", "Tally/Zoho/SAP integrations, internal portals & workflow automation.", "SOFTWARE", "⚙️", "#059669", 6),
        ("ai-data-bi", "AI, OCR & BI Dashboards", "Executive MIS dashboards, SQL pipelines, OCR bots & AI copilots.", "SOFTWARE", "🤖", "#db2777", 7),
        ("cloud-devops-security", "Cloud, DevOps & Security", "AWS/Docker deployment, CI/CD, backups & VAPT hardening.", "SOFTWARE", "☁️", "#d97706", 8),
        ("joint-fintech-combo", "Joint CA/CMA + Tech Suites", "End-to-end finance transformation powered by both CA/CMA & engineering.", "JOINT", "🚀", "#4338ca", 9),
    ]

    cat_map: dict[str, ConsultancyCategory] = {}
    for slug, name, desc, area, icon, color, sort_order in categories_spec:
        cat = ConsultancyCategory(
            slug=slug,
            name=name,
            description=desc,
            practice_area=area,
            icon=icon,
            color=color,
            sort_order=sort_order,
            is_active=True,
        )
        db.add(cat)
        cat_map[slug] = cat
    db.flush()

    services_spec: list[dict[str, Any]] = [
        # ---- JOINT / DISCOVERY ----
        {
            "sku": "JNT-DISC-00",
            "slug": "free-discovery-consultation",
            "cat": "joint-fintech-combo",
            "title": "30-Min Discovery Call (CA/CMA + Tech)",
            "tagline": "Talk directly with our CA/CMA & Software Engineer to scope your tax, costing, or software roadmap.",
            "description": "Not sure which package fits? Book a focused 30-minute consultation with our founding partners. Walk away with a clear action plan covering statutory compliance, cost optimization, and software automation opportunities.",
            "practice_area": "JOINT",
            "lead_partner": "Joint CA/CMA + Tech Team",
            "billing_model": "FIXED",
            "base_price_inr": 0,
            "mrp_price_inr": 2500,
            "gst_rate_pct": 0,
            "sac_code": "998231",
            "turnaround_days": 1,
            "is_featured": True,
            "is_popular": True,
            "bookings_count": 64,
            "highlights": ["Direct partner access", "No obligation", "Actionable roadmap PDF"],
            "deliverables": ["30-min Google Meet / Zoom session", "Written summary & effort estimate", "Recommended compliance or tech roadmap"],
            "required_docs": ["Brief note on your business & challenge"],
            "tiers": [
                {"code": "STANDARD", "name": "30-Min Discovery", "price_inr": 0, "mrp_price_inr": 2500, "turnaround_days": 1, "features": ["Live Q&A with partner", "Written follow-up summary"]},
                {"code": "DEEPDIVE", "name": "90-Min Architecture & Tax Clinic", "price_inr": 3500, "mrp_price_inr": 6000, "turnaround_days": 2, "features": ["Full 90-min deep dive", "High-level architecture / tax memo", "Credited toward project fee"]},
            ],
            "tags": ["free", "consultation", "ca", "cma", "software", "strategy"],
        },
        {
            "sku": "JNT-FINTECH-01",
            "slug": "finance-compliance-automation-suite",
            "cat": "joint-fintech-combo",
            "title": "Finance & Compliance Automation Suite",
            "tagline": "CA/CMA-designed SOPs implemented as custom software — dashboards, alerts, reconciliation & portals.",
            "description": "Our signature joint engagement: our CA & CMA partner designs the internal controls, chart of accounts, reconciliation logic, and statutory workflows while our Software Engineering partner builds a bespoke web portal integrated with Tally, Zoho Books, or ERP.",
            "practice_area": "JOINT",
            "lead_partner": "Joint CA/CMA + Tech Team",
            "billing_model": "FIXED",
            "base_price_inr": 75000,
            "mrp_price_inr": 110000,
            "sac_code": "998313",
            "turnaround_days": 30,
            "is_featured": True,
            "is_popular": True,
            "bookings_count": 19,
            "highlights": ["Designed by CA/CMA", "Built by Senior Engineer", "Tally/Zoho/ERP ready"],
            "deliverables": ["As-is process & control gap report", "Custom web dashboard & automation pipeline", "Automated exception & deadline email alerts", "User training & 30-day hypercare"],
            "required_docs": ["Sample MIS/ERP exports", "Current workflow checklist", "Stakeholder list"],
            "tiers": [
                {"code": "STARTER", "name": "Recon + MIS Pack", "price_inr": 75000, "mrp_price_inr": 110000, "turnaround_days": 30, "features": ["1 core workflow automated", "Executive MIS dashboard", "CA/CMA validation"]},
                {"code": "GROWTH", "name": "Multi-Entity Suite", "price_inr": 145000, "mrp_price_inr": 195000, "turnaround_days": 45, "features": ["Up to 4 automated workflows", "Role-based approval portal", "60-day priority support"]},
                {"code": "ENTERPRISE", "name": "Full Digital Finance Office", "price_inr": 265000, "mrp_price_inr": 350000, "turnaround_days": 75, "features": ["End-to-end ERP integration", "Audit-ready evidence vault", "Dedicated quarterly review"]},
            ],
            "tags": ["automation", "fintech", "compliance", "erp", "combo"],
        },
        # ---- CA & AUDIT ----
        {
            "sku": "CA-AUDIT-01",
            "slug": "statutory-internal-audit-readiness",
            "cat": "ca-audit-assurance",
            "title": "Internal & Statutory Audit Readiness",
            "tagline": "Comprehensive ledger scrutiny, CARO/Ind AS checks, and audit-ready working papers.",
            "description": "Prepare your organization for a smooth statutory or board audit. Includes ledger review, reconciliation of statutory dues, sampling of revenue & expense vouchers, draft schedules, and management representation checklist.",
            "practice_area": "CA_CMA",
            "lead_partner": "CA & CMA Partner",
            "billing_model": "FIXED",
            "base_price_inr": 25000,
            "mrp_price_inr": 35000,
            "sac_code": "998221",
            "turnaround_days": 14,
            "is_featured": True,
            "is_popular": False,
            "bookings_count": 28,
            "highlights": ["Partner-reviewed workpapers", "CARO & Schedule III checks", "Risk matrix report"],
            "deliverables": ["Trial balance scrutiny & red-flag memo", "Audit-ready schedules & reconciliations", "Internal control observation matrix", "Partner closing meeting"],
            "required_docs": ["Tally/ERP backup or Trial Balance", "Bank statements", "GST & TDS returns", "Prior year audit report"],
            "tiers": [
                {"code": "STARTUP", "name": "Startup / SME (< ₹5 Cr)", "price_inr": 25000, "mrp_price_inr": 35000, "turnaround_days": 10, "features": ["Single entity", "Key control & tax review", "1 closing call"]},
                {"code": "GROWTH", "name": "Growth Co (₹5–25 Cr)", "price_inr": 52000, "mrp_price_inr": 70000, "turnaround_days": 14, "features": ["Up to 3 branches", "IFC matrix + Schedule III check", "Audit committee deck"]},
                {"code": "ENTERPRISE", "name": "Group / Multi-Entity", "price_inr": 95000, "mrp_price_inr": 130000, "turnaround_days": 21, "features": ["Consolidation checks", "Related-party audit trail", "Dedicated CA manager"]},
            ],
            "tags": ["audit", "ca", "statutory", "internal audit", "caro"],
        },
        {
            "sku": "CA-DD-02",
            "slug": "financial-due-diligence-valuation",
            "cat": "ca-audit-assurance",
            "title": "Financial Due Diligence & Valuation",
            "tagline": "Investor-ready QoE analysis, DCF/NAV valuation support, and tax exposure review.",
            "description": "Built for startups raising funding, M&A transactions, or shareholder buyouts. Get clean quality-of-earnings metrics, working capital normalization, contingent liability review, and valuation modeling.",
            "practice_area": "CA_CMA",
            "lead_partner": "CA & CMA Partner",
            "billing_model": "FIXED",
            "base_price_inr": 45000,
            "mrp_price_inr": 65000,
            "sac_code": "998221",
            "turnaround_days": 15,
            "is_featured": False,
            "is_popular": False,
            "bookings_count": 11,
            "highlights": ["DCF & Comparable model", "Investor Q&A support", "Tax exposure check"],
            "deliverables": ["Quality of Earnings (QoE) report", "Interactive Excel financial & valuation model", "Statutory & tax risk summary"],
            "required_docs": ["3-year audited financials", "MIS & projections", "Cap table & shareholder agreements"],
            "tiers": [
                {"code": "SEED", "name": "Seed Valuation Model", "price_inr": 45000, "mrp_price_inr": 65000, "turnaround_days": 12, "features": ["3–5 yr financial model", "DCF valuation summary", "1 investor Q&A round"]},
                {"code": "FULL_FDD", "name": "Full Buy/Sell FDD", "price_inr": 110000, "mrp_price_inr": 150000, "turnaround_days": 21, "features": ["Complete ledger & tax DD", "Red-flag dataroom report", "Negotiation support"]},
            ],
            "tags": ["valuation", "due diligence", "fundraising", "ca", "dcf"],
        },
        # ---- CMA & COST ADVISORY ----
        {
            "sku": "CMA-COST-01",
            "slug": "cost-audit-cas4-cost-sheet",
            "cat": "cma-cost-advisory",
            "title": "Cost Audit & CAS-4 Cost Sheet Advisory",
            "tagline": "CRA-1/CRA-3 cost records, product-wise profitability, and captive consumption CAS-4 certificates.",
            "description": "End-to-end Cost & Management Accounting engagement covering maintenance of cost records under Companies Act Sec 148, CAS-4 valuation for GST/captive consumption, SKU/batch margin leakage analysis, and variance reporting.",
            "practice_area": "CA_CMA",
            "lead_partner": "CA & CMA Partner",
            "billing_model": "FIXED",
            "base_price_inr": 28000,
            "mrp_price_inr": 40000,
            "sac_code": "998223",
            "turnaround_days": 12,
            "is_featured": True,
            "is_popular": True,
            "bookings_count": 23,
            "highlights": ["Qualified CMA led", "CRA-1 / CAS-4 compliant", "Margin leakage insights"],
            "deliverables": ["Structured cost sheet workbook", "Material/overhead variance report", "Product/plant profitability scorecard", "Draft compliance disclosures"],
            "required_docs": ["Production & consumption logs", "BOM & inventory register", "Trial Balance & payroll summary"],
            "tiers": [
                {"code": "CAS4", "name": "CAS-4 / Single Product", "price_inr": 18000, "mrp_price_inr": 25000, "turnaround_days": 7, "features": ["Up to 3 SKUs cost sheet", "Overhead allocation model"]},
                {"code": "PLANT", "name": "Full Plant Cost System", "price_inr": 28000, "mrp_price_inr": 40000, "turnaround_days": 12, "features": ["Full CRA-1 readiness", "SKU-wise margin heatmap", "Monthly variance template"]},
                {"code": "ENTERPRISE", "name": "Multi-Plant Cost Audit", "price_inr": 65000, "mrp_price_inr": 90000, "turnaround_days": 21, "features": ["Multiple units", "Executive board review", "ERP cost-center mapping"]},
            ],
            "tags": ["cma", "cost audit", "cas-4", "manufacturing", "profitability"],
        },
        {
            "sku": "CMA-VCFO-02",
            "slug": "virtual-cfo-monthly-mis",
            "cat": "cma-cost-advisory",
            "title": "Virtual CFO & Monthly MIS Retainer",
            "tagline": "Board-ready MIS packs, cash-flow forecasting, unit economics & monthly partner review.",
            "description": "Get senior CA & CMA strategic finance leadership without a full-time CFO salary. Includes monthly P&L vs budget variance, 13-week rolling cash flow forecast, working capital tracking, and investor/board presentation decks.",
            "practice_area": "CA_CMA",
            "lead_partner": "CA & CMA Partner",
            "billing_model": "MONTHLY_RETAINER",
            "base_price_inr": 22000,
            "mrp_price_inr": 32000,
            "sac_code": "998222",
            "turnaround_days": 5,
            "is_featured": True,
            "is_popular": True,
            "bookings_count": 34,
            "highlights": ["Monthly CFO call", "Cash-flow runway model", "Budget vs Actual MIS"],
            "deliverables": ["Monthly MIS & KPI dashboard", "13-week cash-flow forecast", "Receivable/payable aging action plan", "60-min founder/board review call"],
            "required_docs": ["Monthly trial balance", "Bank feed summary", "Sales pipeline / budget"],
            "tiers": [
                {"code": "ESSENTIAL", "name": "Essential MIS", "price_inr": 22000, "mrp_price_inr": 32000, "turnaround_days": 5, "features": ["Monthly P&L/BS MIS", "Cash-flow tracker", "1 review call/month"]},
                {"code": "GROWTH", "name": "Growth Virtual CFO", "price_inr": 42000, "mrp_price_inr": 58000, "turnaround_days": 5, "features": ["Unit economics + budgeting", "Weekly cash-flow check", "Board deck + lender support"]},
            ],
            "tags": ["virtual cfo", "mis", "cma", "ca", "retainer", "startup"],
        },
        {
            "sku": "CMA-BANK-03",
            "slug": "cma-data-project-report-bank-loan",
            "cat": "cma-cost-advisory",
            "title": "CMA Data & Project Report for Bank Loans",
            "tagline": "Bank-accepted CMA projections, DSCR/ratio sheets & DPR for CC/OD and term loans.",
            "description": "Fast, bank-ready CMA data preparation and Detailed Project Report (DPR) aligned with PSU & private bank formats for working capital enhancement, CC/OD renewals, MUDRA, CGTMSE, or term loan sanctions.",
            "practice_area": "CA_CMA",
            "lead_partner": "CA & CMA Partner",
            "billing_model": "FIXED",
            "base_price_inr": 9500,
            "mrp_price_inr": 15000,
            "sac_code": "998223",
            "turnaround_days": 4,
            "is_featured": False,
            "is_popular": True,
            "bookings_count": 41,
            "highlights": ["Bank-approved format", "DSCR & MPBF sheets", "1 free revision cycle"],
            "deliverables": ["5–7 year CMA Data in Excel", "Detailed Project Report (PDF/Word)", "Ratio analysis & sensitivity notes"],
            "required_docs": ["Last 2 years ITR & financials", "Sanction letter (if renewal)", "Capex / loan requirement summary"],
            "tiers": [
                {"code": "STANDARD", "name": "CMA Data (< ₹2 Cr)", "price_inr": 9500, "mrp_price_inr": 15000, "turnaround_days": 4, "features": ["Standard bank CMA Excel", "Executive summary PDF"]},
                {"code": "DPR", "name": "CMA + Full DPR (> ₹2 Cr)", "price_inr": 19500, "mrp_price_inr": 28000, "turnaround_days": 6, "features": ["Detailed narrative DPR", "Break-even & sensitivity", "Bank query handling"]},
            ],
            "tags": ["cma data", "project report", "bank loan", "dpr", "working capital"],
        },
        # ---- TAX, GST & TDS ----
        {
            "sku": "TAX-GST-01",
            "slug": "gst-registration-setup",
            "cat": "tax-gst-tds",
            "title": "GST Registration & E-Invoicing Setup",
            "tagline": "Hassle-free GSTIN registration, HSN/SAC mapping, LUT filing & invoicing readiness.",
            "description": "Complete GST onboarding for proprietors, LLPs, Pvt Ltd companies, and SaaS exporters including document vetting, application filing, query clarification, and LUT setup for zero-rated exports.",
            "practice_area": "CA_CMA",
            "lead_partner": "CA & CMA Partner",
            "billing_model": "FIXED",
            "base_price_inr": 2499,
            "mrp_price_inr": 4500,
            "sac_code": "998231",
            "turnaround_days": 5,
            "is_featured": False,
            "is_popular": True,
            "bookings_count": 78,
            "highlights": ["Fast filing", "Clarification handling", "HSN/SAC matrix included"],
            "deliverables": ["Filed GST REG-01 ARN", "GSTIN Certificate", "HSN/SAC rate reference sheet", "LUT (in Export tier)"],
            "required_docs": ["PAN & Aadhaar of promoters", "Business address proof / NOC", "Bank proof & photo"],
            "tiers": [
                {"code": "BASIC", "name": "New GSTIN Registration", "price_inr": 2499, "mrp_price_inr": 4500, "turnaround_days": 5, "features": ["Application + ARN tracking", "1 clarification reply"]},
                {"code": "EXPORT", "name": "GSTIN + LUT + E-Invoice", "price_inr": 4999, "mrp_price_inr": 8000, "turnaround_days": 7, "features": ["Includes LUT (RFD-11)", "E-Invoice portal onboarding", "Invoice template review"]},
            ],
            "tags": ["gst", "registration", "gstin", "lut", "tax"],
        },
        {
            "sku": "TAX-GST-02",
            "slug": "gst-return-2b-reconciliation",
            "cat": "tax-gst-tds",
            "title": "Monthly GST Filing & 2B Reconciliation",
            "tagline": "GSTR-1, GSTR-3B, GSTR-2B ITC mismatch tracking & vendor follow-up reports.",
            "description": "Never lose Input Tax Credit or miss a GST deadline. We reconcile purchase registers against GSTR-2B every month, prepare vendor discrepancy lists, compute RCM liability, and file GSTR-1 & 3B on time.",
            "practice_area": "CA_CMA",
            "lead_partner": "CA & CMA Partner",
            "billing_model": "MONTHLY_RETAINER",
            "base_price_inr": 4500,
            "mrp_price_inr": 7000,
            "sac_code": "998231",
            "turnaround_days": 3,
            "is_featured": False,
            "is_popular": True,
            "bookings_count": 56,
            "highlights": ["100% 2B recon", "ITC protection report", "Filed ack in vault"],
            "deliverables": ["GSTR-1 & GSTR-3B filed acknowledgements", "GSTR-2B vs Books mismatch Excel", "Monthly GST liability summary"],
            "required_docs": ["Sales & purchase register", "Credit/debit notes", "Bank/RCM details"],
            "tiers": [
                {"code": "SMALL", "name": "Up to 100 Invoices/mo", "price_inr": 4500, "mrp_price_inr": 7000, "turnaround_days": 3, "features": ["1 GSTIN", "GSTR-1 + 3B + 2B recon"]},
                {"code": "MEDIUM", "name": "Up to 500 Invoices/mo", "price_inr": 9500, "mrp_price_inr": 14000, "turnaround_days": 3, "features": ["Vendor mismatch mail pack", "RCM & e-way check"]},
                {"code": "MULTI", "name": "Multi-State (up to 3 GSTIN)", "price_inr": 18500, "mrp_price_inr": 26000, "turnaround_days": 4, "features": ["3 GSTINs consolidated", "Quarterly health review"]},
            ],
            "tags": ["gst", "gstr-3b", "gstr-2b", "itc", "retainer"],
        },
        {
            "sku": "TAX-TDS-03",
            "slug": "tds-compliance-quarterly-returns",
            "cat": "tax-gst-tds",
            "title": "TDS Computation & Quarterly Return Pack",
            "tagline": "Challan 281 checks, Form 24Q/26Q/27Q filing, TRACES reconciliation & Form 16/16A.",
            "description": "End-to-end TDS governance covering section-wise deduction validation (194C, 194J, 194I, 194Q, 195), monthly challan tracking, quarterly FVU filing, default resolution, and Form 16/16A download.",
            "practice_area": "CA_CMA",
            "lead_partner": "CA & CMA Partner",
            "billing_model": "FIXED",
            "base_price_inr": 5999,
            "mrp_price_inr": 9000,
            "sac_code": "998231",
            "turnaround_days": 5,
            "is_featured": False,
            "is_popular": False,
            "bookings_count": 32,
            "highlights": ["Zero late-fee checks", "TRACES Form 16/16A", "Lower deduction check"],
            "deliverables": ["Filed Form 24Q/26Q acknowledgement", "Conso file & justification report", "Signed Form 16/16A ZIP"],
            "required_docs": ["Deductee PAN sheet", "Challan 281 receipts", "Salary/vendor breakup"],
            "tiers": [
                {"code": "QUARTERLY", "name": "Single Quarter Pack", "price_inr": 5999, "mrp_price_inr": 9000, "turnaround_days": 5, "features": ["1 return (24Q or 26Q)", "Form 16A generation"]},
                {"code": "COMBO", "name": "24Q + 26Q Quarter Combo", "price_inr": 9999, "mrp_price_inr": 15000, "turnaround_days": 5, "features": ["Both Salary & Non-Salary", "TRACES default review"]},
            ],
            "tags": ["tds", "24q", "26q", "form 16", "tax"],
        },
        # ---- ROC & CORPORATE LAW ----
        {
            "sku": "ROC-INC-01",
            "slug": "private-limited-llp-incorporation",
            "cat": "roc-corporate-law",
            "title": "Pvt Ltd / LLP Company Incorporation",
            "tagline": "Name reservation, SPICe+ filing, PAN/TAN, MOA/AOA, and post-incorporation checklist.",
            "description": "Launch your business cleanly with full MCA registration. Includes DSC guidance, name approval, drafting of MOA/AOA or LLP Agreement, COI, PAN/TAN, and a first-90-day compliance calendar.",
            "practice_area": "CA_CMA",
            "lead_partner": "CA & CMA Partner",
            "billing_model": "FIXED",
            "base_price_inr": 11999,
            "mrp_price_inr": 18000,
            "sac_code": "998212",
            "turnaround_days": 10,
            "is_featured": False,
            "is_popular": True,
            "bookings_count": 49,
            "highlights": ["COI + PAN + TAN", "MOA/AOA drafted", "90-day compliance kit"],
            "deliverables": ["Certificate of Incorporation (COI)", "PAN, TAN & DIN", "MOA, AOA / LLP Agreement", "Share certificates & INC-20A guide"],
            "required_docs": ["Director PAN/Aadhaar/Passport", "Registered office utility bill & NOC", "Proposed company names"],
            "tiers": [
                {"code": "LLP", "name": "LLP Incorporation", "price_inr": 9999, "mrp_price_inr": 15000, "turnaround_days": 10, "features": ["2 DPIN + FiLLiP", "LLP Agreement draft"]},
                {"code": "PVT", "name": "Pvt Ltd (2 Directors)", "price_inr": 11999, "mrp_price_inr": 18000, "turnaround_days": 10, "features": ["SPICe+ & PAN/TAN", "MOA/AOA + Share certs", "Excl. govt stamp duty"]},
                {"code": "LAUNCH", "name": "Launchpad (Pvt Ltd + GST + MSME)", "price_inr": 15999, "mrp_price_inr": 25000, "turnaround_days": 14, "features": ["Everything in Pvt Ltd", "GST + Udyam MSME", "1-month ComplianceFlow setup"]},
            ],
            "tags": ["incorporation", "pvt ltd", "llp", "roc", "mca", "startup"],
        },
        {
            "sku": "ROC-ANN-02",
            "slug": "roc-annual-filing-pack",
            "cat": "roc-corporate-law",
            "title": "ROC Annual Filing Pack (AOC-4, MGT-7, DIR-3)",
            "tagline": "Complete annual MCA compliance, board minutes templates & director KYC.",
            "description": "Stay penalty-free with Companies Act annual filings including AOC-4, MGT-7/7A, ADT-1, DIR-3 KYC for directors, and statutory register updates.",
            "practice_area": "CA_CMA",
            "lead_partner": "CA & CMA Partner",
            "billing_model": "FIXED",
            "base_price_inr": 12500,
            "mrp_price_inr": 18500,
            "sac_code": "998212",
            "turnaround_days": 7,
            "is_featured": False,
            "is_popular": False,
            "bookings_count": 37,
            "highlights": ["Zero penalty reminders", "Board minutes kit", "SRN receipts vaulted"],
            "deliverables": ["AOC-4 & MGT-7/7A SRN receipts", "DIR-3 KYC confirmations", "Board & AGM resolution templates"],
            "required_docs": ["Audited financial statements", "Director DSC", "Shareholding pattern"],
            "tiers": [
                {"code": "LLP_ANN", "name": "LLP Form 8 & 11", "price_inr": 7500, "mrp_price_inr": 11000, "turnaround_days": 5, "features": ["Form 8 + Form 11", "DIR-3 KYC (2 partners)"]},
                {"code": "PVT_ANN", "name": "Pvt Ltd Annual Pack", "price_inr": 12500, "mrp_price_inr": 18500, "turnaround_days": 7, "features": ["AOC-4 + MGT-7A", "DIR-3 KYC (2 directors)", "Minutes templates"]},
            ],
            "tags": ["roc", "aoc-4", "mgt-7", "mca", "secretarial"],
        },
        # ---- SOFTWARE ENGINEERING ----
        {
            "sku": "SWE-WEB-01",
            "slug": "custom-web-app-saas-mvp",
            "cat": "software-web-mobile",
            "title": "Custom Web Application / SaaS MVP",
            "tagline": "Full-stack FastAPI / React / Next.js web app built with clean architecture, auth & deployment.",
            "description": "Turn your product idea or internal spreadsheet nightmare into a production-ready web application. Includes UI/UX wireframes, REST APIs, database design, authentication, role-based access, cloud deployment, and source code ownership.",
            "practice_area": "SOFTWARE",
            "lead_partner": "Software Engineering Partner",
            "billing_model": "FIXED",
            "base_price_inr": 65000,
            "mrp_price_inr": 95000,
            "sac_code": "998314",
            "turnaround_days": 28,
            "is_featured": True,
            "is_popular": True,
            "bookings_count": 29,
            "highlights": ["100% source code owned", "Responsive UI + Dark mode", "Docker cloud deploy"],
            "deliverables": ["Responsive web frontend + backend API", "PostgreSQL / SQL schema & migrations", "JWT Auth + RBAC", "Deployment + OpenAPI documentation"],
            "required_docs": ["Feature wishlist or user stories", "Brand logo / color preference", "Reference sites (optional)"],
            "tiers": [
                {"code": "MVP", "name": "Rapid MVP (4 Weeks)", "price_inr": 65000, "mrp_price_inr": 95000, "turnaround_days": 28, "features": ["Up to 6 core screens", "Auth + CRUD + export", "1 cloud deployment"]},
                {"code": "PRO", "name": "Full SaaS v1.0", "price_inr": 140000, "mrp_price_inr": 195000, "turnaround_days": 45, "features": ["Multi-tenant architecture", "Payment/email integration", "30-day bug warranty"]},
                {"code": "SCALE", "name": "Enterprise Web Platform", "price_inr": 280000, "mrp_price_inr": 380000, "turnaround_days": 75, "features": ["Custom integrations & SSO", "Automated test suite", "CI/CD + monitoring"]},
            ],
            "tags": ["web app", "saas", "mvp", "react", "python", "fastapi", "software"],
        },
        {
            "sku": "SWE-MOB-02",
            "slug": "cross-platform-mobile-app",
            "cat": "software-web-mobile",
            "title": "Mobile App Development (Android & iOS)",
            "tagline": "Modern Flutter / React Native app with push notifications, offline sync & store submission.",
            "description": "Ship a smooth cross-platform mobile experience for customers, field staff, or executives from a single codebase. Covers API integration, authentication, notifications, and Play Store / App Store release guidance.",
            "practice_area": "SOFTWARE",
            "lead_partner": "Software Engineering Partner",
            "billing_model": "FIXED",
            "base_price_inr": 95000,
            "mrp_price_inr": 140000,
            "sac_code": "998314",
            "turnaround_days": 42,
            "is_featured": False,
            "is_popular": False,
            "bookings_count": 14,
            "highlights": ["Android + iOS codebase", "API & Push ready", "Store release help"],
            "deliverables": ["Android APK/AAB & iOS build", "REST API integration", "Push notifications & auth", "Store publishing checklist"],
            "required_docs": ["App flow outline", "Backend API specs (or add backend)", "Play/App Store dev account"],
            "tiers": [
                {"code": "CORE", "name": "Customer / Field App", "price_inr": 95000, "mrp_price_inr": 140000, "turnaround_days": 42, "features": ["Up to 10 screens", "Auth + push notifications"]},
                {"code": "COMPLETE", "name": "App + Admin Backend", "price_inr": 185000, "mrp_price_inr": 250000, "turnaround_days": 60, "features": ["Mobile app + web admin", "Payments & analytics"]},
            ],
            "tags": ["mobile app", "flutter", "react native", "ios", "android"],
        },
        {
            "sku": "SWE-AUTO-01",
            "slug": "tally-zoho-erp-api-integration",
            "cat": "automation-erp-apis",
            "title": "Tally / Zoho / SAP API Integration",
            "tagline": "Eliminate manual CSV uploads — sync invoices, ledgers, payments & stock automatically.",
            "description": "Bridge Tally Prime, Zoho Books, Razorpay, Shopify, Google Sheets, or custom ERPs with reliable automated sync pipelines, retry queues, and discrepancy alerts.",
            "practice_area": "SOFTWARE",
            "lead_partner": "Software Engineering Partner",
            "billing_model": "FIXED",
            "base_price_inr": 35000,
            "mrp_price_inr": 52000,
            "sac_code": "998313",
            "turnaround_days": 14,
            "is_featured": True,
            "is_popular": True,
            "bookings_count": 31,
            "highlights": ["Zero double-entry", "Error retry & alerts", "CA-verified ledger mapping"],
            "deliverables": ["Two-way or one-way API connector", "Automated sync schedule & logs", "Failure alert emails / webhook", "Runbook & handover"],
            "required_docs": ["Sample payloads / voucher XML", "API credentials (staging)", "Sync frequency rules"],
            "tiers": [
                {"code": "ONE_CONN", "name": "1-Pair Sync Connector", "price_inr": 35000, "mrp_price_inr": 52000, "turnaround_days": 14, "features": ["e.g., Razorpay ↔ Tally", "Daily scheduled sync"]},
                {"code": "MULTI", "name": "Multi-System Hub", "price_inr": 72000, "mrp_price_inr": 105000, "turnaround_days": 24, "features": ["Up to 3 connected systems", "Monitoring dashboard"]},
            ],
            "tags": ["tally", "zoho", "sap", "api", "integration", "automation"],
        },
        {
            "sku": "SWE-BOT-02",
            "slug": "workflow-whatsapp-email-automation",
            "cat": "automation-erp-apis",
            "title": "Business Process & Notification Automation",
            "tagline": "Automate approvals, reminders, report emails, Excel consolidation & WhatsApp/Slack alerts.",
            "description": "Save 15–40 staff hours every week by automating repetitive Excel macros, email chasing, invoice PDF splitting, vendor follow-ups, and scheduled MIS distribution.",
            "practice_area": "SOFTWARE",
            "lead_partner": "Software Engineering Partner",
            "billing_model": "FIXED",
            "base_price_inr": 18000,
            "mrp_price_inr": 26000,
            "sac_code": "998313",
            "turnaround_days": 7,
            "is_featured": False,
            "is_popular": True,
            "bookings_count": 44,
            "highlights": ["Quick 7-day delivery", "Works with Excel/Email", "Huge time savings"],
            "deliverables": ["Production Python/script or workflow app", "Automated scheduler & logs", "1-page maintenance guide"],
            "required_docs": ["Sample input/output files", "Current manual step list"],
            "tiers": [
                {"code": "SCRIPT", "name": "Single Workflow Bot", "price_inr": 18000, "mrp_price_inr": 26000, "turnaround_days": 7, "features": ["1 automated pipeline", "Email/Telegram alerts"]},
                {"code": "OPS", "name": "Operations Suite (3 Flows)", "price_inr": 42000, "mrp_price_inr": 60000, "turnaround_days": 14, "features": ["3 linked automations", "Web status dashboard"]},
            ],
            "tags": ["automation", "python", "excel", "whatsapp", "email", "workflow"],
        },
        {
            "sku": "SWE-AI-01",
            "slug": "ai-document-ocr-copilot",
            "cat": "ai-data-bi",
            "title": "AI Invoice OCR & Internal Copilot",
            "tagline": "Extract structured data from PDFs/bills automatically or deploy a private Q&A bot on your docs.",
            "description": "Harness practical AI for real operations: parse vendor invoices, bank statements, challans, and contracts into clean Excel/ERP rows with validation rules, or build a secure RAG knowledge assistant over your internal SOPs and policies.",
            "practice_area": "SOFTWARE",
            "lead_partner": "Software Engineering Partner",
            "billing_model": "FIXED",
            "base_price_inr": 48000,
            "mrp_price_inr": 72000,
            "sac_code": "998314",
            "turnaround_days": 21,
            "is_featured": True,
            "is_popular": False,
            "bookings_count": 17,
            "highlights": ["Private & secure data", "PDF/Scan to Excel/JSON", "Human-in-the-loop UI"],
            "deliverables": ["Working OCR / RAG pipeline", "Web review UI for verification", "Accuracy benchmark report", "Cloud/on-prem setup"],
            "required_docs": ["10–20 sample anonymized documents", "Target export schema"],
            "tiers": [
                {"code": "OCR", "name": "Invoice/Doc Parser", "price_inr": 48000, "mrp_price_inr": 72000, "turnaround_days": 21, "features": ["2 doc templates", "CSV/Excel export + review UI"]},
                {"code": "COPILOT", "name": "Private Knowledge Copilot", "price_inr": 85000, "mrp_price_inr": 125000, "turnaround_days": 30, "features": ["Citations to source PDFs", "Role-based access control"]},
            ],
            "tags": ["ai", "ocr", "rag", "copilot", "llm", "automation"],
        },
        {
            "sku": "SWE-BI-02",
            "slug": "executive-bi-dashboard-sql",
            "cat": "ai-data-bi",
            "title": "Executive BI Dashboard & Data Pipeline",
            "tagline": "Live Power BI / Metabase / Web dashboards for sales, margin, cash flow & inventory.",
            "description": "Replace stale spreadsheet decks with live interactive dashboards. We clean and model your data into a reliable SQL warehouse and craft clear executive visualizations.",
            "practice_area": "SOFTWARE",
            "lead_partner": "Software Engineering Partner",
            "billing_model": "FIXED",
            "base_price_inr": 30000,
            "mrp_price_inr": 45000,
            "sac_code": "998313",
            "turnaround_days": 12,
            "is_featured": False,
            "is_popular": True,
            "bookings_count": 26,
            "highlights": ["Auto-refreshing KPIs", "Mobile friendly", "Drill-down filters"],
            "deliverables": ["ETL data cleaning script", "Interactive dashboard (up to 4 views)", "KPI definition dictionary", "Team walkthrough"],
            "required_docs": ["Sample Excel/CSV or DB access", "Top 10 KPIs you want tracked"],
            "tiers": [
                {"code": "STARTER", "name": "1-Source Dashboard", "price_inr": 30000, "mrp_price_inr": 45000, "turnaround_days": 12, "features": ["1 data source", "Up to 3 dashboard pages"]},
                {"code": "EXEC", "name": "Multi-Source Analytics Hub", "price_inr": 62000, "mrp_price_inr": 88000, "turnaround_days": 20, "features": ["Sales + Finance + Ops", "Scheduled PDF/email snapshots"]},
            ],
            "tags": ["bi", "power bi", "metabase", "sql", "dashboard", "analytics"],
        },
        {
            "sku": "SWE-CLD-01",
            "slug": "cloud-deployment-devops-hardening",
            "cat": "cloud-devops-security",
            "title": "Cloud Setup, Docker CI/CD & Backups",
            "tagline": "Production AWS/VPS/Azure setup with HTTPS, Nginx, automated DB backups & uptime alerts.",
            "description": "Launch and maintain reliable infrastructure without hiring a full-time DevOps team. Includes server hardening, Docker Compose / CI-CD pipelines, SSL certificates, PostgreSQL automated backups, and monitoring.",
            "practice_area": "SOFTWARE",
            "lead_partner": "Software Engineering Partner",
            "billing_model": "FIXED",
            "base_price_inr": 19500,
            "mrp_price_inr": 29000,
            "sac_code": "998315",
            "turnaround_days": 5,
            "is_featured": False,
            "is_popular": False,
            "bookings_count": 22,
            "highlights": ["Automated backups", "HTTPS + firewall", "CI/CD GitHub Actions"],
            "deliverables": ["Hardened server + Docker setup", "SSL + Nginx reverse proxy", "Automated daily DB backup script", "Runbook & uptime alert hook"],
            "required_docs": ["Domain DNS access", "Cloud account (AWS/DO/Hetzner)", "Git repo URL"],
            "tiers": [
                {"code": "DEPLOY", "name": "Single App Launch", "price_inr": 19500, "mrp_price_inr": 29000, "turnaround_days": 5, "features": ["Nginx + SSL + Docker", "Auto DB backup"]},
                {"code": "MANAGED", "name": "Monthly DevOps Retainer", "price_inr": 15000, "mrp_price_inr": 22000, "turnaround_days": 3, "features": ["Patching & monitoring", "Up to 8 hrs/mo support"]},
            ],
            "tags": ["cloud", "aws", "docker", "devops", "cicd", "security"],
        },
        {
            "sku": "SWE-TECH-02",
            "slug": "hourly-engineering-architecture-advisory",
            "cat": "cloud-devops-security",
            "title": "Senior Engineer & Tech Architecture Advisory",
            "tagline": "On-demand code reviews, performance debugging, CTO mentoring & build-vs-buy guidance.",
            "description": "Flexible hourly consulting blocks with our Senior Software Engineer for code quality audits, database slowness fixes, API design reviews, hiring interviews, or vendor quote sanity checks.",
            "practice_area": "SOFTWARE",
            "lead_partner": "Software Engineering Partner",
            "billing_model": "HOURLY",
            "base_price_inr": 3000,
            "mrp_price_inr": 4500,
            "sac_code": "998313",
            "turnaround_days": 2,
            "is_featured": False,
            "is_popular": False,
            "bookings_count": 35,
            "highlights": ["Book 1 to 50 hrs", "Live screen-share", "Written recommendations"],
            "deliverables": ["Live engineering advisory session(s)", "Written issue & recommendation log", "Optional PR/architecture notes"],
            "required_docs": ["Repo/issue link or agenda"],
            "tiers": [
                {"code": "SINGLE_HR", "name": "1-Hour Advisory", "price_inr": 3000, "mrp_price_inr": 4500, "turnaround_days": 2, "features": ["Live session", "Summary notes"]},
                {"code": "PACK_5", "name": "5-Hour Sprint Pack", "price_inr": 13500, "mrp_price_inr": 20000, "turnaround_days": 7, "features": ["Save 10%", "Use across 30 days"]},
                {"code": "PACK_15", "name": "15-Hour Fractional CTO", "price_inr": 36000, "mrp_price_inr": 54000, "turnaround_days": 30, "features": ["Save 20%", "Architecture + code review"]},
            ],
            "tags": ["hourly", "cto", "code review", "architecture", "debugging"],
        },
    ]

    for idx, spec in enumerate(services_spec, start=1):
        cat = cat_map[spec["cat"]]
        svc = ConsultancyService(
            sku=spec["sku"],
            slug=spec["slug"],
            category_id=cat.id,
            title=spec["title"],
            tagline=spec["tagline"],
            description=spec["description"],
            practice_area=spec["practice_area"],
            lead_partner=spec["lead_partner"],
            billing_model=spec["billing_model"],
            base_price_inr=float(spec["base_price_inr"]),
            mrp_price_inr=float(spec["mrp_price_inr"]) if spec.get("mrp_price_inr") is not None else None,
            gst_rate_pct=float(spec.get("gst_rate_pct", 18.0)),
            sac_code=spec.get("sac_code", "998231"),
            turnaround_days=int(spec.get("turnaround_days", 7)),
            deliverables=spec.get("deliverables", []),
            required_docs=spec.get("required_docs", []),
            highlights=spec.get("highlights", []),
            tiers=spec.get("tiers", []),
            tags=spec.get("tags", []),
            has_discovery_call=True,
            is_featured=bool(spec.get("is_featured", False)),
            is_popular=bool(spec.get("is_popular", False)),
            is_active=True,
            rating_avg=float(spec.get("rating_avg", 4.9)),
            bookings_count=int(spec.get("bookings_count", 0)),
            sort_order=idx,
        )
        db.add(svc)

    coupons_spec = [
        ("WELCOME10", "10% off your first consultancy booking (max ₹5,000)", "PERCENT", 10.0, 0.0, 5000.0, 500),
        ("STARTUP15", "15% off bundled orders above ₹25,000", "PERCENT", 15.0, 25000.0, 15000.0, 200),
        ("COMBO2500", "Flat ₹2,500 off orders above ₹15,000", "FLAT", 2500.0, 15000.0, None, 250),
    ]
    for code, desc, dtype, val, min_ord, max_disc, limit in coupons_spec:
        db.add(
            ConsultancyCoupon(
                code=code,
                description=desc,
                discount_type=dtype,
                discount_value=val,
                min_order_inr=min_ord,
                max_discount_inr=max_disc,
                usage_limit=limit,
                is_active=True,
            )
        )
    db.commit()


def serialize_settings(cfg: ConsultancySettings, public_only: bool = False) -> dict[str, Any]:
    data = {
        "store_name": cfg.store_name,
        "tagline": cfg.tagline,
        "partners_summary": cfg.partners_summary,
        "support_email": cfg.support_email,
        "support_phone": cfg.support_phone,
        "seller_legal_name": cfg.seller_legal_name,
        "seller_gstin": cfg.seller_gstin,
        "seller_state": cfg.seller_state,
        "seller_address": cfg.seller_address,
        "bank_details": cfg.bank_details,
        "invoice_terms": cfg.invoice_terms,
        "time_slots": cfg.time_slots or [],
        "indian_states": INDIAN_STATES,
    }
    if not public_only:
        data["updated_at"] = cfg.updated_at.isoformat() if cfg.updated_at else None
    return data


def serialize_category(cat: ConsultancyCategory, service_count: int = 0) -> dict[str, Any]:
    return {
        "id": cat.id,
        "slug": cat.slug,
        "name": cat.name,
        "description": cat.description,
        "practice_area": cat.practice_area,
        "icon": cat.icon,
        "color": cat.color,
        "sort_order": cat.sort_order,
        "is_active": cat.is_active,
        "is_hidden": bool(getattr(cat, "is_hidden", False)),
        "service_count": service_count,
    }


def serialize_service(svc: ConsultancyService, cat: ConsultancyCategory | None = None) -> dict[str, Any]:
    return {
        "id": svc.id,
        "sku": svc.sku,
        "slug": svc.slug,
        "category_id": svc.category_id,
        "category_name": cat.name if cat else None,
        "category_slug": cat.slug if cat else None,
        "category_icon": cat.icon if cat else "💼",
        "category_color": cat.color if cat else "#4f46e5",
        "title": svc.title,
        "tagline": svc.tagline,
        "description": svc.description,
        "practice_area": svc.practice_area,
        "lead_partner": svc.lead_partner,
        "billing_model": svc.billing_model,
        "base_price_inr": round(float(svc.base_price_inr), 2),
        "mrp_price_inr": round(float(svc.mrp_price_inr), 2) if svc.mrp_price_inr is not None else None,
        "gst_rate_pct": round(float(svc.gst_rate_pct), 2),
        "sac_code": svc.sac_code,
        "turnaround_days": svc.turnaround_days,
        "deliverables": svc.deliverables or [],
        "required_docs": svc.required_docs or [],
        "highlights": svc.highlights or [],
        "tiers": svc.tiers or [],
        "tags": svc.tags or [],
        "has_discovery_call": svc.has_discovery_call,
        "is_featured": svc.is_featured,
        "is_popular": svc.is_popular,
        "is_active": svc.is_active,
        "is_hidden": bool(getattr(svc, "is_hidden", False)),
        "rating_avg": round(float(svc.rating_avg), 1),
        "bookings_count": svc.bookings_count,
        "sort_order": svc.sort_order,
    }


def serialize_coupon(c: ConsultancyCoupon) -> dict[str, Any]:
    return {
        "id": c.id,
        "code": c.code,
        "description": c.description,
        "discount_type": c.discount_type,
        "discount_value": round(float(c.discount_value), 2),
        "min_order_inr": round(float(c.min_order_inr), 2),
        "max_discount_inr": round(float(c.max_discount_inr), 2) if c.max_discount_inr is not None else None,
        "usage_limit": c.usage_limit,
        "used_count": c.used_count,
        "valid_until": c.valid_until.isoformat() if c.valid_until else None,
        "is_active": c.is_active,
        "is_hidden": bool(getattr(c, "is_hidden", False)),
    }


def serialize_order(
    order: ConsultancyOrder,
    items: list[ConsultancyOrderItem],
    events: list[ConsultancyOrderEvent],
    include_internal: bool = False,
) -> dict[str, Any]:
    filtered_events = events if include_internal else [e for e in events if e.is_client_visible]
    data: dict[str, Any] = {
        "id": order.id,
        "order_ref": order.order_ref,
        "tenant_id": order.tenant_id,
        "user_id": order.user_id,
        "customer_name": order.customer_name,
        "customer_email": order.customer_email,
        "customer_phone": order.customer_phone,
        "company_name": order.company_name,
        "gstin": order.gstin,
        "billing_state": order.billing_state,
        "billing_address": order.billing_address,
        "preferred_date": order.preferred_date.isoformat() if order.preferred_date else None,
        "preferred_slot": order.preferred_slot,
        "project_brief": order.project_brief,
        "subtotal_inr": round(float(order.subtotal_inr), 2),
        "discount_inr": round(float(order.discount_inr), 2),
        "coupon_code": order.coupon_code,
        "taxable_inr": round(float(order.taxable_inr), 2),
        "cgst_inr": round(float(order.cgst_inr), 2),
        "sgst_inr": round(float(order.sgst_inr), 2),
        "igst_inr": round(float(order.igst_inr), 2),
        "total_inr": round(float(order.total_inr), 2),
        "payment_method": order.payment_method,
        "payment_status": order.payment_status,
        "payment_ref": order.payment_ref,
        "order_status": order.order_status,
        "assigned_partner": order.assigned_partner,
        "meeting_link": order.meeting_link,
        "scheduled_at": order.scheduled_at,
        "client_notes": order.client_notes,
        "created_at": order.created_at.isoformat() if order.created_at else None,
        "updated_at": order.updated_at.isoformat() if order.updated_at else None,
        "items": [
            {
                "id": it.id,
                "service_id": it.service_id,
                "service_sku": it.service_sku,
                "service_title": it.service_title,
                "practice_area": it.practice_area,
                "sac_code": it.sac_code,
                "tier_code": it.tier_code,
                "tier_name": it.tier_name,
                "billing_model": it.billing_model,
                "unit_price_inr": round(float(it.unit_price_inr), 2),
                "quantity": it.quantity,
                "line_total_inr": round(float(it.line_total_inr), 2),
                "gst_rate_pct": round(float(it.gst_rate_pct), 2),
                "gst_amount_inr": round(float(it.gst_amount_inr), 2),
            }
            for it in items
        ],
        "events": [
            {
                "id": ev.id,
                "status": ev.status,
                "note": ev.note,
                "is_client_visible": ev.is_client_visible,
                "created_by_name": ev.created_by_name,
                "created_at": ev.created_at.isoformat() if ev.created_at else None,
            }
            for ev in filtered_events
        ],
    }
    if include_internal:
        data["internal_notes"] = order.internal_notes
    return data


def next_order_ref(db: Session) -> str:
    """Generate sequential booking reference like CS-2026-0001."""
    yr = datetime.now(timezone.utc).year
    prefix = f"CS-{yr}-"
    existing = list(
        db.scalars(select(ConsultancyOrder.order_ref).where(ConsultancyOrder.order_ref.like(f"{prefix}%"))).all()
    )
    max_seq = 0
    for ref in existing:
        try:
            seq = int(ref.split("-")[-1])
            if seq > max_seq:
                max_seq = seq
        except ValueError:
            continue
    return f"{prefix}{max_seq + 1:04d}"


def calculate_cart_quote(
    db: Session,
    items_input: list[dict[str, Any]],
    coupon_code: str | None = None,
    billing_state: str = "West Bengal",
    strict_coupon: bool = False,
) -> dict[str, Any]:
    """Compute server-authoritative pricing, coupon discount, and CGST/SGST vs IGST."""
    cfg = ensure_consultancy_settings(db)
    if not items_input:
        raise HTTPException(status_code=400, detail="Cart is empty.")

    lines: list[dict[str, Any]] = []
    subtotal = 0.0

    for raw in items_input:
        svc = db.get(ConsultancyService, int(raw["service_id"]))
        if not svc or not svc.is_active:
            raise HTTPException(status_code=404, detail=f"Service ID {raw['service_id']} is unavailable.")
        qty = max(1, min(50, int(raw.get("quantity", 1))))
        tier_code = (raw.get("tier_code") or "").strip().upper() or None
        unit_price = float(svc.base_price_inr)
        tier_name = None
        selected_tier_code = None
        if svc.tiers:
            chosen = None
            if tier_code:
                for t in svc.tiers:
                    if str(t.get("code", "")).upper() == tier_code:
                        chosen = t
                        break
            if chosen is None and not tier_code:
                chosen = svc.tiers[0]
            if chosen is None:
                raise HTTPException(status_code=400, detail=f"Invalid package tier '{tier_code}' for {svc.title}.")
            selected_tier_code = str(chosen.get("code", "")).upper()
            tier_name = str(chosen.get("name", selected_tier_code))
            unit_price = float(chosen.get("price_inr", svc.base_price_inr))

        line_total = round(unit_price * qty, 2)
        subtotal += line_total
        lines.append(
            {
                "service_id": svc.id,
                "service_sku": svc.sku,
                "service_title": svc.title,
                "practice_area": svc.practice_area,
                "lead_partner": svc.lead_partner,
                "sac_code": svc.sac_code,
                "tier_code": selected_tier_code,
                "tier_name": tier_name,
                "billing_model": svc.billing_model,
                "unit_price_inr": round(unit_price, 2),
                "quantity": qty,
                "line_total_inr": line_total,
                "gst_rate_pct": round(float(svc.gst_rate_pct), 2),
            }
        )

    subtotal = round(subtotal, 2)
    discount = 0.0
    applied_coupon: ConsultancyCoupon | None = None
    coupon_error: str | None = None

    clean_code = (coupon_code or "").strip().upper()
    if clean_code:
        c = db.scalar(select(ConsultancyCoupon).where(func.upper(ConsultancyCoupon.code) == clean_code))
        today = date.today()
        if not c or not c.is_active:
            coupon_error = f"Coupon '{clean_code}' is invalid or inactive."
        elif c.valid_until and c.valid_until < today:
            coupon_error = f"Coupon '{clean_code}' has expired."
        elif c.usage_limit is not None and c.used_count >= c.usage_limit:
            coupon_error = f"Coupon '{clean_code}' usage limit has been reached."
        elif subtotal < float(c.min_order_inr):
            coupon_error = f"Add ₹{round(float(c.min_order_inr) - subtotal, 2):,.0f} more to use '{clean_code}'."
        else:
            if c.discount_type == "PERCENT":
                raw_disc = subtotal * (float(c.discount_value) / 100.0)
                if c.max_discount_inr is not None:
                    raw_disc = min(raw_disc, float(c.max_discount_inr))
                discount = round(min(raw_disc, subtotal), 2)
            else:
                discount = round(min(float(c.discount_value), subtotal), 2)
            applied_coupon = c

        if coupon_error and strict_coupon:
            raise HTTPException(status_code=400, detail=coupon_error)

    taxable = round(max(0.0, subtotal - discount), 2)
    total_gst = 0.0
    for ln in lines:
        share = (ln["line_total_inr"] / subtotal) if subtotal > 0 else 0.0
        ln_taxable = round(ln["line_total_inr"] - (discount * share), 2)
        ln_gst = round(max(0.0, ln_taxable) * (ln["gst_rate_pct"] / 100.0), 2)
        ln["gst_amount_inr"] = ln_gst
        total_gst += ln_gst
    total_gst = round(total_gst, 2)

    is_intra_state = (billing_state or "").strip().lower() == (cfg.seller_state or "").strip().lower()
    if is_intra_state:
        cgst = round(total_gst / 2.0, 2)
        sgst = round(total_gst - cgst, 2)
        igst = 0.0
    else:
        cgst = 0.0
        sgst = 0.0
        igst = total_gst

    total_inr = round(taxable + total_gst, 2)

    return {
        "items": lines,
        "subtotal_inr": subtotal,
        "discount_inr": discount,
        "coupon_code": applied_coupon.code if applied_coupon else None,
        "coupon_description": applied_coupon.description if applied_coupon else None,
        "coupon_error": coupon_error,
        "taxable_inr": taxable,
        "is_intra_state": is_intra_state,
        "seller_state": cfg.seller_state,
        "billing_state": billing_state,
        "cgst_inr": cgst,
        "sgst_inr": sgst,
        "igst_inr": igst,
        "total_gst_inr": total_gst,
        "total_inr": total_inr,
    }


def _inr(val: float) -> str:
    return f"₹{val:,.2f}"


def render_invoice_html(
    order: ConsultancyOrder,
    items: list[ConsultancyOrderItem],
    cfg: ConsultancySettings,
) -> str:
    """Render a clean, printable GST-ready Tax Invoice / Booking Receipt HTML document."""
    e = html.escape
    is_intra = order.igst_inr == 0 and (order.cgst_inr > 0 or order.sgst_inr > 0)
    rows_html = []
    for idx, it in enumerate(items, start=1):
        tier_txt = f" — {e(it.tier_name)}" if it.tier_name else ""
        rows_html.append(
            f"""
            <tr>
              <td>{idx}</td>
              <td><b>{e(it.service_title)}{tier_txt}</b><br><small style="color:#64748b">SKU: {e(it.service_sku)} · {e(it.billing_model.replace('_', ' '))}</small></td>
              <td>{e(it.sac_code)}</td>
              <td style="text-align:center">{it.quantity}</td>
              <td style="text-align:right">{_inr(it.unit_price_inr)}</td>
              <td style="text-align:right">{_inr(it.line_total_inr)}</td>
              <td style="text-align:right">{it.gst_rate_pct:.0f}%<br><small style="color:#64748b">{_inr(it.gst_amount_inr)}</small></td>
            </tr>
            """
        )

    tax_rows = ""
    if is_intra:
        tax_rows = (
            f"<tr><td>CGST</td><td style='text-align:right'>{_inr(order.cgst_inr)}</td></tr>"
            f"<tr><td>SGST</td><td style='text-align:right'>{_inr(order.sgst_inr)}</td></tr>"
        )
    elif order.igst_inr > 0:
        tax_rows = f"<tr><td>IGST</td><td style='text-align:right'>{_inr(order.igst_inr)}</td></tr>"
    else:
        tax_rows = "<tr><td>GST</td><td style='text-align:right'>₹0.00</td></tr>"

    inv_date = order.created_at.strftime("%d %b %Y") if order.created_at else date.today().strftime("%d %b %Y")
    disc_row = (
        f"<tr><td>Discount ({e(order.coupon_code or 'PROMO')})</td><td style='text-align:right;color:#059669'>-{_inr(order.discount_inr)}</td></tr>"
        if order.discount_inr > 0
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8" />
<title>Invoice {e(order.order_ref)} — {e(cfg.store_name)}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; background:#f8fafc; color:#0f172a; margin:0; padding:24px; }}
  .sheet {{ max-width:860px; margin:0 auto; background:#fff; border:1px solid #e2e8f0; border-radius:12px; padding:32px; box-shadow:0 4px 20px rgba(15,23,42,.06); }}
  .top {{ display:flex; justify-content:space-between; gap:20px; border-bottom:2px solid #4f46e5; padding-bottom:18px; margin-bottom:20px; }}
  .brand h1 {{ margin:0; font-size:22px; color:#1e1b4b; }}
  .brand p {{ margin:4px 0 0; color:#475569; font-size:12px; }}
  .meta {{ text-align:right; font-size:13px; }}
  .badge {{ display:inline-block; padding:3px 10px; border-radius:999px; font-size:11px; font-weight:700; background:#e0e7ff; color:#3730a3; }}
  .cols {{ display:grid; grid-template-columns:1fr 1fr; gap:24px; margin-bottom:20px; font-size:13px; }}
  .box {{ background:#f8fafc; border:1px solid #e2e8f0; border-radius:8px; padding:12px 14px; }}
  .box h4 {{ margin:0 0 6px; font-size:11px; text-transform:uppercase; color:#64748b; letter-spacing:.04em; }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; margin-top:8px; }}
  th, td {{ padding:10px 8px; border-bottom:1px solid #e2e8f0; vertical-align:top; text-align:left; }}
  th {{ background:#f1f5f9; font-size:11px; text-transform:uppercase; color:#475569; }}
  .totals {{ width:320px; margin-left:auto; margin-top:16px; }}
  .totals td {{ padding:6px 8px; border-bottom:1px solid #f1f5f9; }}
  .totals .grand td {{ font-size:16px; font-weight:800; border-top:2px solid #0f172a; border-bottom:none; padding-top:10px; }}
  .foot {{ margin-top:26px; padding-top:14px; border-top:1px dashed #cbd5e1; font-size:12px; color:#475569; display:flex; justify-content:space-between; gap:16px; }}
  .actions {{ max-width:860px; margin:0 auto 14px; display:flex; justify-content:flex-end; gap:8px; }}
  .btn {{ padding:8px 14px; border-radius:8px; border:1px solid #4f46e5; background:#4f46e5; color:#fff; font-weight:600; cursor:pointer; }}
  @media print {{ body {{ background:#fff; padding:0; }} .sheet {{ box-shadow:none; border:none; }} .actions {{ display:none; }} }}
</style>
</head>
<body>
  <div class="actions">
    <button class="btn" onclick="window.print()">Print / Save as PDF</button>
  </div>
  <div class="sheet">
    <div class="top">
      <div class="brand">
        <h1>{e(cfg.seller_legal_name)}</h1>
        <p>{e(cfg.store_name)} · {e(cfg.partners_summary)}</p>
        <p>{e(cfg.seller_address)} · State: {e(cfg.seller_state)}</p>
        <p>Email: {e(cfg.support_email)} · Phone: {e(cfg.support_phone)}{f' · GSTIN: {e(cfg.seller_gstin)}' if cfg.seller_gstin else ''}</p>
      </div>
      <div class="meta">
        <div class="badge">TAX INVOICE / BOOKING RECEIPT</div>
        <p style="margin:8px 0 2px"><b>Ref:</b> {e(order.order_ref)}</p>
        <p style="margin:0 0 2px"><b>Date:</b> {e(inv_date)}</p>
        <p style="margin:0 0 2px"><b>Payment:</b> {e(order.payment_status)}</p>
        <p style="margin:0"><b>Status:</b> {e(order.order_status.replace('_', ' '))}</p>
      </div>
    </div>

    <div class="cols">
      <div class="box">
        <h4>Bill To</h4>
        <b>{e(order.customer_name)}</b><br>
        {f"{e(order.company_name)}<br>" if order.company_name else ""}
        {f"GSTIN: {e(order.gstin)}<br>" if order.gstin else ""}
        {f"{e(order.billing_address)}<br>" if order.billing_address else ""}
        Place of Supply: {e(order.billing_state)}<br>
        {e(order.customer_email)} · {e(order.customer_phone)}
      </div>
      <div class="box">
        <h4>Engagement Details</h4>
        <b>Payment Mode:</b> {e(order.payment_method.replace('_', ' '))}<br>
        {f"<b>Payment Ref:</b> {e(order.payment_ref)}<br>" if order.payment_ref else ""}
        <b>Preferred Slot:</b> {e(str(order.preferred_date or 'To be scheduled'))} {e(order.preferred_slot or '')}<br>
        <b>Lead Partner:</b> {e(order.assigned_partner or 'Assigning shortly')}<br>
        {f"<b>Meeting Link:</b> {e(order.meeting_link)}<br>" if order.meeting_link else ""}
      </div>
    </div>

    <table>
      <thead>
        <tr>
          <th style="width:32px">#</th>
          <th>Service Description</th>
          <th style="width:80px">SAC</th>
          <th style="width:48px;text-align:center">Qty</th>
          <th style="width:110px;text-align:right">Rate</th>
          <th style="width:115px;text-align:right">Amount</th>
          <th style="width:95px;text-align:right">GST</th>
        </tr>
      </thead>
      <tbody>
        {''.join(rows_html)}
      </tbody>
    </table>

    <table class="totals">
      <tr><td>Subtotal</td><td style="text-align:right">{_inr(order.subtotal_inr)}</td></tr>
      {disc_row}
      <tr><td>Taxable Value</td><td style="text-align:right">{_inr(order.taxable_inr)}</td></tr>
      {tax_rows}
      <tr class="grand"><td>Total Payable</td><td style="text-align:right">{_inr(order.total_inr)}</td></tr>
    </table>

    <div class="foot">
      <div style="max-width:58%">
        <b>Payment / Bank Instructions</b><br>{e(cfg.bank_details)}<br><br>
        <b>Terms</b><br>{e(cfg.invoice_terms)}
      </div>
      <div style="text-align:right">
        <b>For {e(cfg.seller_legal_name)}</b><br><br><br>
        <span style="color:#64748b">Computer-generated invoice — no signature required.</span>
      </div>
    </div>
  </div>
</body>
</html>"""
