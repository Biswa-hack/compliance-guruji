"""Excel-in / Excel-out batch reader, template generator, and formatted report writer."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .dcsa import TrackingResult
from .service import ContainerTrackingService

_HEADER_ALIASES: dict[str, str] = {
    "container": "container_no",
    "container no": "container_no",
    "container number": "container_no",
    "container_no": "container_no",
    "equipment": "container_no",
    "equipment no": "container_no",
    "cntr no": "container_no",
    "carrier": "carrier",
    "shipping line": "carrier",
    "line": "carrier",
    "scac": "carrier",
    "booking": "booking_bl",
    "booking no": "booking_bl",
    "bl": "booking_bl",
    "bl no": "booking_bl",
    "b/l": "booking_bl",
    "b/l no": "booking_bl",
    "booking / bl no": "booking_bl",
    "booking/bl": "booking_bl",
    "export ref": "export_ref",
    "export ref / invoice no": "export_ref",
    "invoice": "export_ref",
    "invoice no": "export_ref",
    "ref": "export_ref",
    "notes": "notes",
    "remarks": "notes",
}

_HEADER_FILL = PatternFill("solid", fgColor="1E3A5F")
_HEADER_FONT = Font(color="FFFFFF", bold=True, size=11)
_LINK_FONT = Font(color="0563C1", underline="single")

_FILL_GREEN = PatternFill("solid", fgColor="DCFCE7")
_FILL_BLUE = PatternFill("solid", fgColor="DBEAFE")
_FILL_AMBER = PatternFill("solid", fgColor="FEF3C7")
_FILL_RED = PatternFill("solid", fgColor="FEE2E2")
_FILL_GRAY = PatternFill("solid", fgColor="F3F4F6")


@dataclass
class ContainerInputRow:
    row_number: int
    container_no: str
    carrier: str = ""
    booking_bl: str = ""
    export_ref: str = ""
    notes: str = ""


def create_input_template(output_path: str | Path) -> Path:
    """Create a starter Excel input file with sample export containers."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    ws = wb.active
    ws.title = "Containers"

    headers = ["Container No", "Carrier", "Booking / BL No", "Export Ref / Invoice No", "Notes"]
    ws.append(headers)
    for col_idx in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_idx)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")

    # Valid ISO 6346 sample container numbers (check digits verified)
    sample_rows = [
        ["MSKU9070323", "MAERSK", "MAEU91234567", "EXP-2026-001", "Nhava Sheva to Rotterdam"],
        ["HLXU1234561", "", "HLCUIN260991", "EXP-2026-002", "Carrier auto-detected from HLXU"],
        ["CMAU0000010", "CMA CGM", "CMDUBKG88412", "EXP-2026-003", "Chennai to Hamburg"],
        ["MSCU1234567", "MSC", "", "EXP-2026-004", "Check digit mismatch test row"],
        ["ONEU0000012", "ONE", "ONEYNSA99021", "EXP-2026-005", "Nhava Sheva to Felixstowe"],
    ]
    for row in sample_rows:
        ws.append(row)

    ws.freeze_panes = "A2"
    _auto_fit_columns(ws)
    wb.save(path)
    return path


def read_input_excel(input_path: str | Path, sheet_name: str | None = None) -> list[ContainerInputRow]:
    """Read container rows from an .xlsx workbook with flexible column matching."""
    path = Path(input_path)
    if not path.exists():
        raise FileNotFoundError(f"Input Excel file not found: {path}")

    wb = load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb[sheet_name] if sheet_name else wb.active
        rows_iter = ws.iter_rows(values_only=True)
        header_row = next(rows_iter, None)
        if not header_row:
            return []

        col_map: dict[int, str] = {}
        for idx, raw_hdr in enumerate(header_row):
            if raw_hdr is None:
                continue
            key = str(raw_hdr).strip().lower()
            if key in _HEADER_ALIASES:
                col_map[idx] = _HEADER_ALIASES[key]

        if "container_no" not in col_map.values() and "booking_bl" not in col_map.values():
            raise ValueError(
                "Input Excel must contain a 'Container No' (or 'Booking / BL No') header column."
            )

        items: list[ContainerInputRow] = []
        for row_num, values in enumerate(rows_iter, start=2):
            if not values or all(v is None or str(v).strip() == "" for v in values):
                continue
            record: dict[str, str] = {}
            for idx, field_name in col_map.items():
                val = values[idx] if idx < len(values) else None
                record[field_name] = "" if val is None else str(val).strip()

            if not record.get("container_no") and not record.get("booking_bl"):
                continue

            items.append(
                ContainerInputRow(
                    row_number=row_num,
                    container_no=record.get("container_no", ""),
                    carrier=record.get("carrier", ""),
                    booking_bl=record.get("booking_bl", ""),
                    export_ref=record.get("export_ref", ""),
                    notes=record.get("notes", ""),
                )
            )
        return items
    finally:
        wb.close()


def _status_fill(status_text: str, error_text: str) -> PatternFill:
    low = (status_text or "").lower()
    if error_text and ("invalid" in low or "failed" in low or "not found" in low):
        return _FILL_RED
    if any(k in low for k in ("gate-out", "delivered", "released", "loaded on vessel", "departed")):
        return _FILL_GREEN
    if any(k in low for k in ("arrived", "discharged", "in transit", "available")):
        return _FILL_BLUE
    if any(k in low for k in ("gate-in", "stuffed", "requested", "not configured")):
        return _FILL_AMBER
    return _FILL_GRAY


def _auto_fit_columns(ws: Any, max_width: int = 48) -> None:
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            val_str = str(cell.value or "")
            if len(val_str) > max_len:
                max_len = len(val_str)
        ws.column_dimensions[col_letter].width = min(max(max_len + 3, 12), max_width)


def write_output_excel(
    output_path: str | Path,
    rows: list[tuple[ContainerInputRow, TrackingResult, bool, str]],
) -> Path:
    """Write a two-sheet formatted Excel report ('Container Status' + 'Milestone History')."""
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    ws_summary = wb.active
    ws_summary.title = "Container Status"

    summary_headers = [
        "Export Ref / Invoice No",
        "Container No",
        "ISO 6346 Valid",
        "Carrier",
        "Carrier Detection",
        "Booking / BL No",
        "Current Status",
        "Actual / Est",
        "Event Timestamp",
        "Current Location",
        "UN/LOCODE",
        "Vessel / Voyage",
        "Next ETA / ETD",
        "Milestones",
        "Data Source",
        "Carrier Tracking URL",
        "Notes",
        "API Message / Error",
        "Checked At (UTC)",
    ]
    ws_summary.append(summary_headers)
    for col_idx in range(1, len(summary_headers) + 1):
        c = ws_summary.cell(row=1, column=col_idx)
        c.fill = _HEADER_FILL
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center")

    checked_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    ws_history = wb.create_sheet("Milestone History")
    history_headers = [
        "Export Ref",
        "Container No",
        "Carrier",
        "Event Timestamp",
        "Classifier",
        "Event Type",
        "Code",
        "Milestone",
        "Location",
        "UN/LOCODE",
        "Vessel / Voyage",
    ]
    ws_history.append(history_headers)
    for col_idx in range(1, len(history_headers) + 1):
        c = ws_history.cell(row=1, column=col_idx)
        c.fill = _HEADER_FILL
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center")

    for row_idx, (inp, res, iso_valid, detect_note) in enumerate(rows, start=2):
        values = [
            inp.export_ref,
            res.container_no or inp.container_no,
            "YES" if iso_valid else "NO",
            res.carrier,
            detect_note,
            inp.booking_bl,
            res.status,
            res.classifier,
            res.event_time,
            res.location,
            res.un_locode,
            res.vessel_voyage,
            res.eta_etd,
            res.milestones_count,
            res.query_source,
            res.tracking_url,
            inp.notes,
            res.error,
            checked_at,
        ]
        ws_summary.append(values)

        status_cell = ws_summary.cell(row=row_idx, column=7)
        status_cell.fill = _status_fill(res.status, res.error)
        status_cell.font = Font(bold=True)

        iso_cell = ws_summary.cell(row=row_idx, column=3)
        iso_cell.fill = _FILL_GREEN if iso_valid else _FILL_RED

        url_cell = ws_summary.cell(row=row_idx, column=16)
        if res.tracking_url:
            url_cell.hyperlink = res.tracking_url
            url_cell.font = _LINK_FONT

        for m in res.milestones:
            vv = f"{m.vessel_name} / {m.voyage_number}".strip(" /")
            ws_history.append([
                inp.export_ref,
                res.container_no or inp.container_no,
                res.carrier,
                m.event_time,
                m.classifier,
                m.event_type,
                m.event_code,
                m.status_label,
                m.location_name,
                m.un_locode,
                vv,
            ])

    ws_summary.freeze_panes = "A2"
    ws_summary.auto_filter.ref = f"A1:{get_column_letter(len(summary_headers))}{max(1, len(rows) + 1)}"
    _auto_fit_columns(ws_summary)

    ws_history.freeze_panes = "A2"
    if ws_history.max_row > 1:
        ws_history.auto_filter.ref = f"A1:{get_column_letter(len(history_headers))}{ws_history.max_row}"
    _auto_fit_columns(ws_history)

    wb.save(path)
    return path


def process_excel_batch(
    input_path: str | Path,
    output_path: str | Path,
    service: ContainerTrackingService,
    sheet_name: str | None = None,
) -> tuple[Path, list[tuple[ContainerInputRow, TrackingResult, bool, str]]]:
    """Read input Excel, track all containers, and write the formatted output Excel."""
    input_rows = read_input_excel(input_path, sheet_name=sheet_name)
    results: list[tuple[ContainerInputRow, TrackingResult, bool, str]] = []
    for row in input_rows:
        res, iso_valid, detect_note = service.track_one(
            container_no=row.container_no,
            explicit_carrier=row.carrier,
            booking_bl=row.booking_bl,
        )
        results.append((row, res, iso_valid, detect_note))
    saved = write_output_excel(output_path, results)
    return saved, results
