"""Intelligent compliance helpers: PDF extraction, slippage risk scoring, analytics, and copilot."""

from __future__ import annotations

import io
import re
from collections import defaultdict
from datetime import date, datetime
from typing import Any

from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Branch,
    Company,
    Compliance,
    ComplianceCategory,
    ComplianceTask,
    TaskAssignment,
    User,
)

ARN_PATTERNS = [
    re.compile(r"\b([A-Z]{2}\d{13,17})\b"),  # GST ARN format e.g. AA1912261234567
    re.compile(
        r"(?:ARN|Ack(?:nowledgement)?(?:\s*No\.?)?|Challan(?:\s*No\.?)?|TRRN|SRN|CIN|Receipt(?:\s*No\.?)?)"
        r"\s*[:#\-]?\s*([A-Z0-9][A-Z0-9\-\/]{4,24})",
        re.IGNORECASE,
    ),
]

DATE_PATTERNS = [
    (re.compile(r"(?:Filed|Filing|Payment|Challan|Receipt|Submission)\s*Date\s*[:\-]?\s*(\d{4}-\d{2}-\d{2})", re.IGNORECASE), "%Y-%m-%d"),
    (re.compile(r"(?:Filed|Filing|Payment|Challan|Receipt|Submission)\s*Date\s*[:\-]?\s*(\d{2}[\/\-]\d{2}[\/\-]\d{4})", re.IGNORECASE), "DMY"),
    (re.compile(r"(?:Filed|Filing|Payment|Challan|Receipt|Submission)\s*Date\s*[:\-]?\s*(\d{2}[\-\s][A-Za-z]{3}[\-\s]\d{4})", re.IGNORECASE), "%d-%b-%Y"),
    (re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"), "%Y-%m-%d"),
    (re.compile(r"\b(\d{2}[\/\-]\d{2}[\/\-]\d{4})\b"), "DMY"),
]


def _parse_date_match(raw: str, fmt: str) -> str | None:
    cleaned = raw.strip().replace("/", "-").replace(" ", "-")
    try:
        if fmt == "DMY":
            return datetime.strptime(cleaned, "%d-%m-%Y").date().isoformat()
        return datetime.strptime(cleaned, fmt).date().isoformat()
    except ValueError:
        return None


def extract_pdf_hints(
    raw_bytes: bytes,
    filename: str,
    *,
    expected_period: str | None = None,
) -> dict[str, Any]:
    """Extract acknowledgement numbers, filed dates, and sanity warnings from uploaded PDFs."""
    hints: dict[str, Any] = {
        "acknowledgement_no": None,
        "filed_date": None,
        "text_extracted": False,
        "warnings": [],
    }
    if not filename.lower().endswith(".pdf"):
        return hints

    try:
        reader = PdfReader(io.BytesIO(raw_bytes))
        text = "\n".join((page.extract_text() or "") for page in reader.pages[:5]).strip()
    except Exception:
        hints["warnings"].append("Could not parse PDF structure; manual verification recommended.")
        return hints

    if not text:
        hints["warnings"].append("Scanned/image-only PDF detected (no selectable text layer).")
        return hints

    hints["text_extracted"] = True
    for pat in ARN_PATTERNS:
        m = pat.search(text)
        if m:
            candidate = m.group(1).strip(" .,:;")
            if len(candidate) >= 5:
                hints["acknowledgement_no"] = candidate
                break

    for pat, fmt in DATE_PATTERNS:
        m = pat.search(text)
        if m:
            iso = _parse_date_match(m.group(1), fmt)
            if iso:
                hints["filed_date"] = iso
                break

    if expected_period:
        year_tokens = re.findall(r"\b(20\d{2})\b", expected_period)
        if year_tokens and not any(y in text for y in year_tokens):
            hints["warnings"].append(
                f"Document text does not mention year {year_tokens[0]} from period '{expected_period}'."
            )

    return hints


def compute_branch_lead_stats(tasks: list[ComplianceTask]) -> dict[int, float]:
    """Return average filing lead days (statutory_due - filed_date) per branch from historical closures."""
    leads_by_branch: dict[int, list[int]] = defaultdict(list)
    for t in tasks:
        if t.status == "COMPLETED" and t.filed_date is not None:
            eff_due = t.extended_due_date or t.statutory_due_date
            leads_by_branch[t.branch_id].append((eff_due - t.filed_date).days)
    return {
        bid: (sum(vals) / len(vals))
        for bid, vals in leads_by_branch.items()
        if vals
    }


def compute_task_slippage_risk(
    task: ComplianceTask,
    *,
    today: date,
    branch_avg_lead: dict[int, float],
) -> tuple[str, str]:
    """Score open tasks as LOW, MEDIUM, or HIGH slippage risk with a human-readable explanation."""
    if task.status in {"COMPLETED", "NOT_APPLICABLE"}:
        return "LOW", "Closed"

    days_to_mgmt = (task.management_due_date - today).days
    eff_stat = task.extended_due_date or task.statutory_due_date
    days_to_stat = (eff_stat - today).days
    checklist = task.checklist_items or []
    pending_steps = sum(1 for item in checklist if not item.get("done"))
    avg_lead = branch_avg_lead.get(task.branch_id)

    if days_to_stat < 0:
        return "HIGH", f"Statutory deadline missed by {abs(days_to_stat)}d"
    if days_to_stat <= 2 and task.status != "PENDING_REVIEW":
        return "HIGH", f"Only {days_to_stat}d left to statutory due date and not yet in review"
    if days_to_mgmt < 0:
        return "HIGH", f"Management deadline passed ({abs(days_to_mgmt)}d ago)"
    if task.last_rejection_reason:
        return "HIGH", "Returned by Checker for revision"
    if days_to_mgmt <= 3 and pending_steps > 0:
        return "MEDIUM", f"{pending_steps} checklist step(s) open with {days_to_mgmt}d to management due"
    if avg_lead is not None and avg_lead < 1.5 and days_to_mgmt <= 5:
        return "MEDIUM", f"Branch historically files near statutory deadline (avg {avg_lead:.1f}d buffer)"
    if days_to_mgmt <= 5:
        return "MEDIUM", f"Approaching management due date ({days_to_mgmt}d)"
    return "LOW", "On track"


def build_executive_analytics(db: Session, tenant_id: int) -> dict[str, Any]:
    """Compute category health, branch compliance scorecards, and Maker workload balance."""
    today = date.today()
    rows = list(
        db.execute(
            select(ComplianceTask, Compliance, ComplianceCategory.name, Branch, Company)
            .join(Compliance, Compliance.id == ComplianceTask.compliance_id)
            .join(ComplianceCategory, ComplianceCategory.id == Compliance.category_id)
            .join(Branch, Branch.id == ComplianceTask.branch_id)
            .join(Company, Company.id == Branch.company_id)
            .where(ComplianceTask.tenant_id == tenant_id)
        ).all()
    )

    cat_stats: dict[str, dict[str, Any]] = {}
    branch_stats: dict[int, dict[str, Any]] = {}
    all_tasks = [t for t, *_ in rows]
    lead_stats = compute_branch_lead_stats(all_tasks)

    risk_counts = {"HIGH": 0, "MEDIUM": 0, "LOW": 0}
    for t, _c, cat_name, branch, company in rows:
        risk, _ = compute_task_slippage_risk(t, today=today, branch_avg_lead=lead_stats)
        if t.status not in {"COMPLETED", "NOT_APPLICABLE"}:
            risk_counts[risk] += 1

        cs = cat_stats.setdefault(cat_name, {"category": cat_name, "total": 0, "completed": 0, "open": 0, "overdue": 0})
        cs["total"] += 1
        if t.status == "COMPLETED":
            cs["completed"] += 1
        elif t.status != "NOT_APPLICABLE":
            cs["open"] += 1
            if (t.extended_due_date or t.statutory_due_date) < today or t.management_due_date < today:
                cs["overdue"] += 1

        bs = branch_stats.setdefault(
            branch.id,
            {
                "branch_id": branch.id,
                "branch_name": branch.name,
                "company_name": company.name,
                "total": 0,
                "completed": 0,
                "overdue": 0,
                "completion_pct": 0,
            },
        )
        bs["total"] += 1
        if t.status == "COMPLETED":
            bs["completed"] += 1
        elif t.status != "NOT_APPLICABLE" and ((t.extended_due_date or t.statutory_due_date) < today or t.management_due_date < today):
            bs["overdue"] += 1

    for b in branch_stats.values():
        b["completion_pct"] = round((b["completed"] / b["total"]) * 100) if b["total"] else 0

    # Maker workload in the next 14 days
    horizon = today.toordinal() + 14
    users = list(db.scalars(select(User).where(User.tenant_id == tenant_id, User.is_active.is_(True), User.role != "AUDITOR")).all())
    user_load: dict[int, dict[str, Any]] = {
        u.id: {"user_id": u.id, "full_name": u.full_name, "role": u.role, "open_tasks": 0, "due_14d": 0}
        for u in users
    }
    task_map = {t.id: t for t in all_tasks}
    assignments = list(
        db.scalars(
            select(TaskAssignment).where(
                TaskAssignment.tenant_id == tenant_id,
                TaskAssignment.assignment_role == "MAKER",
                TaskAssignment.is_hidden.is_(False),
            )
        ).all()
    )
    for a in assignments:
        t = task_map.get(a.task_id)
        if not t or t.status in {"COMPLETED", "NOT_APPLICABLE"} or a.user_id not in user_load:
            continue
        user_load[a.user_id]["open_tasks"] += 1
        if t.management_due_date.toordinal() <= horizon:
            user_load[a.user_id]["due_14d"] += 1

    workload_list = sorted(user_load.values(), key=lambda x: -x["open_tasks"])
    suggestions: list[str] = []
    if len(workload_list) >= 2:
        top = workload_list[0]
        bottom = workload_list[-1]
        if top["open_tasks"] >= 4 and (top["open_tasks"] - bottom["open_tasks"]) >= 3:
            suggestions.append(
                f"{top['full_name']} has {top['open_tasks']} open Maker task(s) ({top['due_14d']} due within 14d), "
                f"while {bottom['full_name']} has {bottom['open_tasks']}. Consider rebalancing."
            )

    return {
        "risk_summary": risk_counts,
        "categories": sorted(cat_stats.values(), key=lambda x: -x["total"]),
        "branches": sorted(branch_stats.values(), key=lambda x: (-x["overdue"], x["completion_pct"])),
        "workload": workload_list,
        "workload_suggestions": suggestions,
    }


def run_copilot_query(db: Session, tenant_id: int, query_text: str) -> dict[str, Any]:
    """Parse natural-language compliance queries into structured task filters or library recommendations."""
    q = query_text.strip().lower()
    recommended_filters: dict[str, Any] = {}
    summary_parts: list[str] = []

    # Check recommendation intent
    if any(word in q for word in ["recommend", "suggest", "applicable", "new branch", "new plant", "checklist"]):
        sys_comps = list(
            db.execute(
                select(Compliance, ComplianceCategory.name)
                .join(ComplianceCategory, ComplianceCategory.id == Compliance.category_id)
                .where(Compliance.is_system.is_(True), Compliance.is_active.is_(True))
            ).all()
        )
        matched = []
        for comp, cat_name in sys_comps:
            hay = f"{comp.compliance_code} {comp.title} {cat_name} {comp.jurisdiction or ''}".lower()
            if any(tok in hay for tok in q.split() if len(tok) > 3) or "all" in q or "plant" in q or "branch" in q:
                matched.append(
                    {
                        "id": comp.id,
                        "compliance_code": comp.compliance_code,
                        "title": comp.title,
                        "category_name": cat_name,
                        "frequency": comp.frequency,
                        "jurisdiction": comp.jurisdiction,
                    }
                )
        return {
            "intent": "RECOMMEND_COMPLIANCES",
            "answer": f"Found {len(matched)} system compliance template(s) matching your operational profile.",
            "recommended_filters": {},
            "recommended_compliances": matched[:8],
        }

    # Filter extraction
    cats = list(
        db.scalars(
            select(ComplianceCategory).where(
                (ComplianceCategory.tenant_id.is_(None)) | (ComplianceCategory.tenant_id == tenant_id)
            )
        ).all()
    )
    for cat in cats:
        if cat.name.lower() in q or (cat.name == "Secretarial/ROC" and "roc" in q):
            recommended_filters["category_id"] = str(cat.id)
            summary_parts.append(f"Category = {cat.name}")
            break

    branches = list(db.scalars(select(Branch).where(Branch.tenant_id == tenant_id)).all())
    for br in branches:
        if br.name.lower() in q or (br.city and br.city.lower() in q) or (br.state and br.state.lower() in q):
            recommended_filters["branch_id"] = str(br.id)
            summary_parts.append(f"Branch = {br.name}")
            break

    if "completed" in q or "closed" in q or "filed" in q:
        recommended_filters["status"] = "COMPLETED"
        summary_parts.append("Status = COMPLETED")
    elif "review" in q:
        recommended_filters["status"] = "PENDING_REVIEW"
        summary_parts.append("Status = PENDING_REVIEW")
    elif "in progress" in q:
        recommended_filters["status"] = "IN_PROGRESS"
        summary_parts.append("Status = IN_PROGRESS")
    elif "pending" in q:
        recommended_filters["status"] = "PENDING"
        summary_parts.append("Status = PENDING")

    if "overdue" in q or "critical" in q or "risk" in q:
        summary_parts.append("Focusing on overdue / high-risk items")

    answer = (
        f"Applied smart filters ({', '.join(summary_parts)})."
        if summary_parts
        else "Showing matching compliance items across your workspace."
    )
    return {
        "intent": "FILTER_TASKS",
        "answer": answer,
        "recommended_filters": recommended_filters,
        "recommended_compliances": [],
    }
