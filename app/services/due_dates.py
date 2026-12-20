"""Dual due-date computation and recurring compliance task auto-generation."""

from __future__ import annotations

import calendar
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Branch, Compliance, ComplianceTask, Holiday, TaskAssignment, Tenant


def _clamp_day(year: int, month: int, day: int) -> date:
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(max(day, 1), last_day))


def _add_months(year: int, month: int, delta: int) -> tuple[int, int]:
    total = (year * 12 + (month - 1)) + delta
    return total // 12, (total % 12) + 1


def get_tenant_holiday_dates(db: Session, tenant_id: int, state: str | None = None) -> set[date]:
    """Return global + tenant holiday dates optionally filtered to matching state."""
    rows = list(
        db.scalars(
            select(Holiday).where(
                Holiday.is_hidden.is_(False),
                (Holiday.tenant_id.is_(None)) | (Holiday.tenant_id == tenant_id),
            )
        ).all()
    )
    state_norm = state.strip().lower() if state else None
    dates: set[date] = set()
    for h in rows:
        if h.state is None or (state_norm and h.state.strip().lower() == state_norm):
            dates.add(h.holiday_date)
    return dates


def adjust_management_date(
    stat_due: date,
    buffer_days: int,
    *,
    holiday_dates: set[date] | None = None,
    skip_saturdays: bool = False,
) -> date:
    """Compute management due date by subtracting buffer days and shifting off weekends/holidays."""
    mgmt = stat_due - timedelta(days=max(buffer_days, 0))
    if buffer_days <= 0:
        return mgmt
    holidays = holiday_dates or set()
    for _ in range(14):  # Guard against pathological holiday loops
        is_sunday = mgmt.weekday() == 6
        is_saturday = skip_saturdays and mgmt.weekday() == 5
        if is_sunday or is_saturday or mgmt in holidays:
            mgmt -= timedelta(days=1)
        else:
            break
    return mgmt


def next_task_code(db: Session, tenant_id: int, year: int) -> str:
    """Generate the next monotonic task_code (e.g., CMP-2026-0001) safely."""
    prefix = f"CMP-{year}-"
    existing_codes = list(
        db.scalars(
            select(ComplianceTask.task_code).where(
                ComplianceTask.tenant_id == tenant_id,
                ComplianceTask.task_code.like(f"{prefix}%"),
            )
        ).all()
    )
    max_seq = 0
    for code in existing_codes:
        tail = code[len(prefix):]
        if tail.isdigit():
            max_seq = max(max_seq, int(tail))
    seq = max_seq + 1
    while True:
        candidate = f"{prefix}{seq:04d}"
        exists = db.scalar(
            select(ComplianceTask.id).where(
                ComplianceTask.tenant_id == tenant_id,
                ComplianceTask.task_code == candidate,
            )
        )
        if not exists:
            return candidate
        seq += 1


def _indian_fy_label(ref: date) -> str:
    fy_start = ref.year if ref.month >= 4 else ref.year - 1
    return f"FY{str(fy_start)[-2:]}-{str(fy_start + 1)[-2:]}"


def extension_applies_to_due_date(compliance: Compliance, stat_due: date) -> bool:
    """Return True if a compliance master's extended_due_date applies to the given statutory due date."""
    ext = compliance.extended_due_date
    if ext is None:
        return False
    delta = (ext - stat_due).days
    return 0 <= delta <= 180


def compute_master_three_dates(
    compliance: Compliance,
    *,
    ref_date: date | None = None,
    buffer_days: int | None = None,
) -> dict[str, str | None]:
    """Compute the 3 date types for a Compliance master record: management, statutory, and extended."""
    base = ref_date or date.today()
    buf = buffer_days if buffer_days is not None else int(compliance.default_buffer_days or 0)
    months = 12 if compliance.frequency.upper() in {"ANNUAL", "HALF_YEARLY", "QUARTERLY"} else 2
    sched = generate_schedule_occurrences(compliance, base, months, buf)
    if sched:
        _lbl, stat_due, mgmt_due = sched[0]
    else:
        stat_due = base
        mgmt_due = adjust_management_date(base, buf)

    # For annual items whose current-cycle extension is active (e.g. Tax Audit / ITR / AOC-4 / MGT-7),
    # prefer showing the compliance's extended_due_date if it falls within the cycle window.
    ext_due: date | None = None
    if compliance.extended_due_date is not None:
        if extension_applies_to_due_date(compliance, stat_due):
            ext_due = compliance.extended_due_date
            mgmt_due = adjust_management_date(ext_due, buf)
        elif compliance.frequency.upper() == "ANNUAL":
            rule = compliance.due_date_rule or {}
            if rule.get("month") and rule.get("day"):
                ext_yr_stat = _clamp_day(compliance.extended_due_date.year, int(rule["month"]), int(rule["day"]))
                if ext_yr_stat > compliance.extended_due_date:
                    ext_yr_stat = _clamp_day(compliance.extended_due_date.year - 1, int(rule["month"]), int(rule["day"]))
                if (compliance.extended_due_date - ext_yr_stat).days <= 180 and compliance.extended_due_date >= base - timedelta(days=90):
                    stat_due = ext_yr_stat
                    ext_due = compliance.extended_due_date
                    mgmt_due = adjust_management_date(ext_due, buf)

    eff_due = ext_due or stat_due
    return {
        "management_due_date": mgmt_due.isoformat(),
        "statutory_due_date": stat_due.isoformat(),
        "extended_due_date": ext_due.isoformat() if ext_due else None,
        "effective_due_date": eff_due.isoformat(),
        "extension_circular_ref": compliance.extension_circular_ref,
    }


def generate_schedule_occurrences(
    compliance: Compliance,
    start_date: date,
    months_ahead: int,
    buffer_days: int,
    *,
    holiday_dates: set[date] | None = None,
    skip_saturdays: bool = False,
) -> list[tuple[str, date, date]]:
    """Return a list of (period_label, statutory_due_date, management_due_date) tuples."""
    freq = compliance.frequency.upper()
    rule: dict[str, Any] = compliance.due_date_rule or {}
    rule_type = rule.get("type", "DAY_OF_NEXT_MONTH")
    occurrences: list[tuple[str, date, date]] = []

    def _mgmt(sd: date) -> date:
        return adjust_management_date(sd, buffer_days, holiday_dates=holiday_dates, skip_saturdays=skip_saturdays)

    if freq in {"ONE_TIME", "EVENT_BASED"}:
        if rule_type == "FIXED_DATE":
            fixed_year = int(rule["year"]) if rule.get("year") else start_date.year
            stat_due = _clamp_day(fixed_year, int(rule.get("month", start_date.month)), int(rule.get("day", start_date.day)))
            if not rule.get("year") and stat_due < start_date:
                stat_due = _clamp_day(start_date.year + 1, stat_due.month, stat_due.day)
        else:
            stat_due = start_date + timedelta(days=int(rule.get("days", 15)))
        label = f"{compliance.compliance_code} ({stat_due.strftime('%b-%Y')})"
        eff_due = compliance.extended_due_date if (compliance.extended_due_date and compliance.extended_due_date >= stat_due) else stat_due
        occurrences.append((label, stat_due, _mgmt(eff_due)))
        return occurrences

    if freq == "MONTHLY":
        due_day = int(rule.get("day", 20))
        march_due_month = int(rule["march_due_month"]) if rule.get("march_due_month") else None
        march_due_day = int(rule["march_due_day"]) if rule.get("march_due_day") else None
        for offset in range(max(months_ahead, 1)):
            p_year, p_month = _add_months(start_date.year, start_date.month, offset)
            if p_month == 3 and march_due_month and march_due_day:
                stat_due = _clamp_day(p_year, march_due_month, march_due_day)
            elif rule_type == "DAY_OF_SAME_MONTH":
                stat_due = _clamp_day(p_year, p_month, due_day)
            else:
                d_year, d_month = _add_months(p_year, p_month, 1)
                stat_due = _clamp_day(d_year, d_month, due_day)
            label = date(p_year, p_month, 1).strftime("%b-%Y")
            occurrences.append((label, stat_due, _mgmt(stat_due)))
        return occurrences

    if freq == "QUARTERLY":
        # Indian FY quarters: Q1 Apr-Jun, Q2 Jul-Sep, Q3 Oct-Dec, Q4 Jan-Mar
        due_day = int(rule.get("day", 30))
        if rule_type == "ADVANCE_TAX":
            adv_months = [(6, "Q1 (15%)"), (9, "Q2 (45%)"), (12, "Q3 (75%)"), (3, "Q4 (100%)")]
            seen_adv: set[str] = set()
            for offset in range(max(months_ahead, 1)):
                y, m = _add_months(start_date.year, start_date.month, offset)
                for adv_m, adv_name in adv_months:
                    if m == adv_m:
                        stat_due = _clamp_day(y, m, due_day)
                        fy = _indian_fy_label(date(y, m, 1))
                        label = f"{adv_name} {fy}"
                        if label not in seen_adv:
                            seen_adv.add(label)
                            occurrences.append((label, stat_due, _mgmt(stat_due)))
            if not occurrences:
                stat_due = start_date + timedelta(days=30)
                occurrences.append((f"ADV-Next {_indian_fy_label(start_date)}", stat_due, _mgmt(stat_due)))
            return occurrences

        quarter_ends = [(6, "Q1"), (9, "Q2"), (12, "Q3"), (3, "Q4")]
        seen: set[str] = set()
        for offset in range(max(months_ahead, 1)):
            y, m = _add_months(start_date.year, start_date.month, offset)
            for q_end_month, q_name in quarter_ends:
                if m == q_end_month:
                    d_year, d_month = _add_months(y, m, 1)
                    # Q4 (Mar) TDS/GST often due Apr 30 or May 31 if specified
                    extra_months = int(rule.get("q4_extra_months", 0)) if q_name == "Q4" else 0
                    if extra_months:
                        d_year, d_month = _add_months(d_year, d_month, extra_months)
                    stat_due = _clamp_day(d_year, d_month, due_day)
                    fy = _indian_fy_label(date(y, m, 1))
                    label = f"{q_name} {fy}"
                    if label not in seen:
                        seen.add(label)
                        occurrences.append((label, stat_due, _mgmt(stat_due)))
        if not occurrences:
            # Ensure at least next 4 quarters if months_ahead < 3
            stat_due = start_date + timedelta(days=30)
            occurrences.append((f"Q-Next {_indian_fy_label(start_date)}", stat_due, _mgmt(stat_due)))
        return occurrences

    if freq == "HALF_YEARLY":
        due_day = int(rule.get("day", 30))
        h1_day = int(rule.get("h1_day", due_day))
        h2_day = int(rule.get("h2_day", due_day))
        seen_hy: set[str] = set()
        for offset in range(max(months_ahead, 1)):
            y, m = _add_months(start_date.year, start_date.month, offset)
            if m in (9, 3):
                d_year, d_month = _add_months(y, m, 1)
                day_val = h1_day if m == 9 else h2_day
                stat_due = _clamp_day(d_year, d_month, day_val)
                half_label = "H1" if m == 9 else "H2"
                label = f"{half_label} {_indian_fy_label(date(y, m, 1))}"
                if label not in seen_hy:
                    seen_hy.add(label)
                    occurrences.append((label, stat_due, _mgmt(stat_due)))
        return occurrences

    if freq == "ANNUAL":
        due_month = int(rule.get("month", 9))
        due_day = int(rule.get("day", 30))
        years_span = max(1, (months_ahead + 11) // 12)
        for y_off in range(years_span):
            target_year = start_date.year + y_off
            stat_due = _clamp_day(target_year, due_month, due_day)
            ext_applies = extension_applies_to_due_date(compliance, stat_due)
            eff_due = compliance.extended_due_date if ext_applies else stat_due
            if y_off == 0 and eff_due < start_date:
                stat_due = _clamp_day(target_year + 1, due_month, due_day)
                eff_due = compliance.extended_due_date if extension_applies_to_due_date(compliance, stat_due) else stat_due
            label = _indian_fy_label(date(stat_due.year - 1, 10, 1))
            occurrences.append((label, stat_due, _mgmt(eff_due)))
        return occurrences

    return occurrences


def create_tasks_for_subscription(
    db: Session,
    *,
    tenant_id: int,
    compliance: Compliance,
    branch_id: int,
    buffer_days: int,
    months_ahead: int,
    start_date: date | None = None,
    maker_user_ids: list[int] | None = None,
    checker_user_ids: list[int] | None = None,
    escalation_user_ids: list[int] | None = None,
) -> list[ComplianceTask]:
    """Auto-generate non-duplicate ComplianceTask rows for a branch subscription."""
    base_date = start_date or date.today()
    tenant = db.get(Tenant, tenant_id)
    branch = db.get(Branch, branch_id)
    holiday_dates = get_tenant_holiday_dates(db, tenant_id, state=branch.state if branch else None)
    skip_saturdays = bool(tenant.skip_saturdays) if tenant else False

    schedule = generate_schedule_occurrences(
        compliance,
        base_date,
        months_ahead,
        buffer_days,
        holiday_dates=holiday_dates,
        skip_saturdays=skip_saturdays,
    )
    created: list[ComplianceTask] = []
    template_items = [{"label": step, "done": False} for step in (compliance.checklist_template or [])]

    for period_label, stat_due, mgmt_due in schedule:
        existing = db.scalar(
            select(ComplianceTask.id).where(
                ComplianceTask.tenant_id == tenant_id,
                ComplianceTask.compliance_id == compliance.id,
                ComplianceTask.branch_id == branch_id,
                ComplianceTask.period_label == period_label,
            )
        )
        if existing:
            continue

        ext_due = compliance.extended_due_date if extension_applies_to_due_date(compliance, stat_due) else None
        task = ComplianceTask(
            tenant_id=tenant_id,
            task_code=next_task_code(db, tenant_id, stat_due.year),
            compliance_id=compliance.id,
            branch_id=branch_id,
            period_label=period_label,
            statutory_due_date=stat_due,
            extended_due_date=ext_due,
            extension_circular_ref=compliance.extension_circular_ref if ext_due else None,
            management_due_date=mgmt_due,
            status="PENDING",
            checklist_items=list(template_items),
        )
        db.add(task)
        db.flush()

        role_map = [
            ("MAKER", maker_user_ids or []),
            ("CHECKER", checker_user_ids or []),
            ("ESCALATION_CC", escalation_user_ids or []),
        ]
        seen_pairs: set[tuple[int, str]] = set()
        for role_name, user_ids in role_map:
            for uid in user_ids:
                if (uid, role_name) in seen_pairs:
                    continue
                seen_pairs.add((uid, role_name))
                db.add(
                    TaskAssignment(
                        tenant_id=tenant_id,
                        task_id=task.id,
                        user_id=uid,
                        assignment_role=role_name,
                    )
                )
        created.append(task)

    return created
