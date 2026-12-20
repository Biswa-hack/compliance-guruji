"""Excel (.xlsx), CSV, and Audit Evidence ZIP export builders."""

from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from app.services.storage import resolve_document_path

TASK_EXPORT_HEADERS = [
    "Task Code",
    "Group",
    "Company",
    "Branch",
    "Category",
    "Compliance Code",
    "Compliance Title",
    "Frequency",
    "Period",
    "Management Due Date",
    "Statutory Due Date",
    "Extended Due Date",
    "Status",
    "Escalation Tier",
    "Makers",
    "Checkers",
    "Escalation CC",
    "Filed Date",
    "Acknowledgement No",
    "Documents Count",
]


def _task_to_row(t: dict[str, Any]) -> list[Any]:
    return [
        t["task_code"],
        t["group_name"],
        t["company_name"],
        t["branch_name"],
        t["category_name"],
        t["compliance_code"],
        t["compliance_title"],
        t["frequency"],
        t["period_label"],
        t["management_due_date"],
        t["statutory_due_date"],
        t.get("extended_due_date") or "",
        t["status"],
        t["escalation_tier"] or "ON_TRACK",
        ", ".join(u["full_name"] for u in t["makers"]),
        ", ".join(u["full_name"] for u in t["checkers"]),
        ", ".join(u["full_name"] for u in t["escalation_cc"]),
        t["filed_date"] or "",
        t["acknowledgement_no"] or "",
        len(t["documents"]),
    ]


def build_tasks_excel(tasks: list[dict[str, Any]]) -> bytes:
    """Generate an Excel (.xlsx) report buffer for filtered compliance tasks."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Compliance Tasks"

    header_fill = PatternFill(start_color="1E1B4B", end_color="1E1B4B", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    ws.append(TASK_EXPORT_HEADERS)
    for cell in ws[1]:
        cell.fill = header_fill
        cell.font = header_font

    for t in tasks:
        ws.append(_task_to_row(t))

    for col in ws.columns:
        max_len = max((len(str(c.value or "")) for c in col), default=12)
        ws.column_dimensions[col[0].column_letter].width = min(max_len + 4, 42)

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_tasks_csv(tasks: list[dict[str, Any]]) -> bytes:
    """Generate a UTF-8 CSV report buffer for filtered compliance tasks."""
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(TASK_EXPORT_HEADERS)
    for t in tasks:
        writer.writerow(_task_to_row(t))
    return output.getvalue().encode("utf-8-sig")


def build_evidence_zip(tasks: list[dict[str, Any]], storage_root: Path | None = None) -> bytes:
    """Build an Audit-Ready Evidence ZIP containing an Excel summary and all attached documents."""
    buf = io.BytesIO()
    excel_bytes = build_tasks_excel(tasks)

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Compliance_Summary.xlsx", excel_bytes)
        for t in tasks:
            branch_folder = t["branch_name"].replace("/", "_").replace("\\", "_")
            comp_folder = t["compliance_code"].replace("/", "_").replace("\\", "_")
            for doc in t["documents"]:
                file_path = resolve_document_path(doc["storage_path"], storage_root=storage_root)
                if file_path.exists():
                    arcname = f"evidence/{branch_folder}/{comp_folder}/{t['task_code']}_v{doc['version']}_{doc['original_filename']}"
                    zf.write(file_path, arcname=arcname)

    return buf.getvalue()
