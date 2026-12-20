"""Automated daily escalation reminder engine and completion notifications."""

from __future__ import annotations

import html
import json
import smtplib
import urllib.request
from collections import defaultdict
from datetime import date, datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Branch,
    Company,
    Compliance,
    ComplianceCategory,
    ComplianceTask,
    EmailLog,
    PlatformEmailConfig,
    TaskAssignment,
    Tenant,
    User,
    UserInvitation,
)

TIER_ORDER = {
    "DUE_SOON": 1,
    "MGMT_OVERDUE": 2,
    "STAT_CRITICAL": 3,
    "STAT_OVERDUE": 4,
    "COMPLETION": 0,
}


def determine_escalation_tier(
    days_to_mgmt: int,
    days_to_stat: int,
    *,
    due_soon_days: int = 5,
    stat_critical_days: int = 2,
) -> tuple[str, str, str, int] | None:
    """Return (tier_key, display_label, hex_color, severity_rank) or None if outside reminder window."""
    if days_to_stat < 0:
        return ("STAT_OVERDUE", f"STATUTORY OVERDUE ({abs(days_to_stat)}d)", "#b91c1c", 4)
    if days_to_stat <= stat_critical_days:
        label = "STATUTORY DUE TODAY" if days_to_stat == 0 else f"STATUTORY CRITICAL ({days_to_stat}d left)"
        return ("STAT_CRITICAL", label, "#dc2626", 3)
    if days_to_mgmt < 0:
        return ("MGMT_OVERDUE", f"MGMT OVERDUE ({abs(days_to_mgmt)}d)", "#d97706", 2)
    if days_to_mgmt <= due_soon_days:
        label = "MGMT DUE TODAY" if days_to_mgmt == 0 else f"DUE SOON ({days_to_mgmt}d to Mgmt)"
        return ("DUE_SOON", label, "#2563eb", 1)
    return None


def tenant_today(tenant: Tenant | None, ref_date: date | None = None) -> date:
    """Return today's date in the tenant's configured timezone when ref_date is not explicitly passed."""
    if ref_date is not None:
        return ref_date
    if tenant and tenant.timezone:
        try:
            return datetime.now(ZoneInfo(tenant.timezone)).date()
        except ZoneInfoNotFoundError:
            pass
    return date.today()


def dispatch_webhook_event(tenant: Tenant | None, event_type: str, payload: dict[str, Any]) -> bool:
    """Post a JSON notification to the tenant's Slack/Teams/Generic webhook if configured."""
    if not tenant or not tenant.webhook_url:
        return False
    url = tenant.webhook_url.strip()
    if not url.startswith(("http://", "https://")):
        return False
    body = json.dumps(
        {
            "event": event_type,
            "tenant_code": tenant.tenant_code,
            "organization": tenant.organization_name,
            "text": f"[{tenant.organization_name}] {event_type}: {payload.get('summary', '')}",
            "data": payload,
        }
    ).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5):
            return True
    except Exception:  # pragma: no cover - best-effort external webhook
        return False


def normalize_smtp_password(smtp_host: str, raw_password: str) -> str:
    """Accept both 16-char and 19-char spaced Gmail App Passwords by stripping group spaces."""
    host = smtp_host.strip().lower()
    if host.endswith(("gmail.com", "googlemail.com")):
        compact = raw_password.replace(" ", "").strip()
        if len(compact) == 16:
            return compact
    return raw_password


def get_effective_email_config(db: Session | None = None) -> dict[str, Any]:
    """Return DB-configured Super Admin SMTP settings with .env Settings fallback."""
    row = db.scalar(select(PlatformEmailConfig).order_by(PlatformEmailConfig.id.asc())) if db is not None else None
    if row is not None:
        smtp_host = row.smtp_host.strip()
        return {
            "smtp_host": smtp_host,
            "smtp_port": row.smtp_port,
            "smtp_user": row.smtp_user.strip(),
            "smtp_password": normalize_smtp_password(smtp_host, row.smtp_password),
            "has_password": bool(row.smtp_password),
            "smtp_use_tls": row.smtp_use_tls,
            "smtp_use_ssl": row.smtp_use_ssl,
            "from_email": row.from_email.strip() or settings.smtp_from_email,
            "from_name": row.from_name.strip() or settings.smtp_from_name,
            "reply_to_email": (row.reply_to_email or "").strip() or None,
            "app_base_url": (row.app_base_url.strip().rstrip("/") or settings.app_base_url.rstrip("/")),
            "is_enabled": row.is_enabled,
            "smtp_configured": bool(row.is_enabled and smtp_host),
            "source": "database",
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    smtp_host = settings.smtp_host.strip()
    return {
        "smtp_host": smtp_host,
        "smtp_port": settings.smtp_port,
        "smtp_user": settings.smtp_user.strip(),
        "smtp_password": normalize_smtp_password(smtp_host, settings.smtp_password),
        "has_password": bool(settings.smtp_password),
        "smtp_use_tls": settings.smtp_use_tls,
        "smtp_use_ssl": False,
        "from_email": settings.smtp_from_email,
        "from_name": settings.smtp_from_name,
        "reply_to_email": None,
        "app_base_url": settings.app_base_url.rstrip("/"),
        "is_enabled": True,
        "smtp_configured": bool(smtp_host),
        "source": "environment",
        "updated_at": None,
    }


def _dispatch_smtp_or_preview(
    to_email: str,
    cc_emails: list[str],
    subject: str,
    html_body: str,
    *,
    db: Session | None = None,
) -> tuple[str, str | None]:
    """Send email via configured SMTP when enabled; otherwise record as SENT (local preview mode)."""
    cfg = get_effective_email_config(db)
    if not cfg["smtp_configured"]:
        return "SENT", None

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = f"{cfg['from_name']} <{cfg['from_email']}>"
    msg["To"] = to_email
    if cfg["reply_to_email"]:
        msg["Reply-To"] = cfg["reply_to_email"]
    if cc_emails:
        msg["Cc"] = ", ".join(cc_emails)
    msg.attach(MIMEText(html_body, "html", "utf-8"))

    all_recipients = [to_email] + cc_emails
    try:
        if cfg["smtp_use_ssl"]:
            with smtplib.SMTP_SSL(cfg["smtp_host"], cfg["smtp_port"], timeout=15) as server:
                if cfg["smtp_user"] and cfg["smtp_password"]:
                    server.login(cfg["smtp_user"], cfg["smtp_password"])
                server.sendmail(cfg["from_email"], all_recipients, msg.as_string())
        else:
            with smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"], timeout=15) as server:
                if cfg["smtp_use_tls"]:
                    server.starttls()
                if cfg["smtp_user"] and cfg["smtp_password"]:
                    server.login(cfg["smtp_user"], cfg["smtp_password"])
                server.sendmail(cfg["from_email"], all_recipients, msg.as_string())
        return "SENT", None
    except Exception as exc:  # pragma: no cover - network SMTP errors
        return "FAILED", str(exc)


def _render_digest_html(
    org_name: str,
    recipient_name: str,
    items: list[dict[str, Any]],
    *,
    app_base_url: str | None = None,
    brand_color: str = "#1e1b4b",
    footer_text: str | None = None,
) -> str:
    base_url = (app_base_url or settings.app_base_url).rstrip("/")
    rows_html = []
    for item in items:
        task_url = f"{base_url}/#task-{item['task_id']}"
        rows_html.append(
            f"<tr>"
            f"<td style='padding:10px;border:1px solid #e2e8f0;'><b>{html.escape(item['compliance_code'])}</b>"
            f"<br><small style='color:#475569;'>{html.escape(item['compliance_title'])}</small></td>"
            f"<td style='padding:10px;border:1px solid #e2e8f0;'>{html.escape(item['company_name'])}"
            f"<br><small style='color:#475569;'>{html.escape(item['branch_name'])} ({html.escape(item['category_name'])})</small></td>"
            f"<td style='padding:10px;border:1px solid #e2e8f0;'>{html.escape(item['period_label'])}</td>"
            f"<td style='padding:10px;border:1px solid #e2e8f0;'>{item['management_due_date']}</td>"
            f"<td style='padding:10px;border:1px solid #e2e8f0;'>{item['statutory_due_date']}</td>"
            f"<td style='padding:10px;border:1px solid #e2e8f0;'>{item['extended_due_date']}</td>"
            f"<td style='padding:10px;border:1px solid #e2e8f0;color:{item['color']};font-weight:700;'>"
            f"{html.escape(item['tier_label'])}</td>"
            f"<td style='padding:10px;border:1px solid #e2e8f0;'>"
            f"<a href='{html.escape(task_url)}' style='color:{html.escape(brand_color)};font-weight:600;'>Open Task</a></td>"
            f"</tr>"
        )

    footer = html.escape(footer_text) if footer_text else "Sent automatically by ComplianceFlow SaaS."
    return (
        "<div style='font-family:Inter,Arial,sans-serif;font-size:14px;color:#0f172a;max-width:920px;'>"
        f"<div style='background:{html.escape(brand_color)};color:#ffffff;padding:16px 20px;border-radius:8px 8px 0 0;'>"
        f"<h2 style='margin:0;font-size:18px;'>{html.escape(org_name)} — Compliance Action Digest</h2>"
        "</div>"
        "<div style='padding:20px;border:1px solid #e2e8f0;border-top:none;border-radius:0 0 8px 8px;'>"
        f"<p>Hello {html.escape(recipient_name)},</p>"
        "<p>Below are your open compliance tasks requiring action. Automated reminders continue until each task is "
        "marked <b>Completed</b> with the filed document and acknowledgement number uploaded.</p>"
        "<table style='border-collapse:collapse;width:100%;font-size:13px;'>"
        "<thead><tr style='background:#f8fafc;text-align:left;'>"
        "<th style='padding:10px;border:1px solid #e2e8f0;'>Compliance</th>"
        "<th style='padding:10px;border:1px solid #e2e8f0;'>Entity / Branch</th>"
        "<th style='padding:10px;border:1px solid #e2e8f0;'>Period</th>"
        "<th style='padding:10px;border:1px solid #e2e8f0;'>Mgmt Due</th>"
        "<th style='padding:10px;border:1px solid #e2e8f0;'>Stat Due</th>"
        "<th style='padding:10px;border:1px solid #e2e8f0;'>Extended Due</th>"
        "<th style='padding:10px;border:1px solid #e2e8f0;'>Escalation Tier</th>"
        "<th style='padding:10px;border:1px solid #e2e8f0;'>Action</th>"
        "</tr></thead>"
        f"<tbody>{''.join(rows_html)}</tbody>"
        "</table>"
        f"<p style='margin-top:16px;font-size:12px;color:#64748b;'>{footer}</p>"
        "</div></div>"
    )


def run_reminder_engine(
    db: Session,
    *,
    ref_date: date | None = None,
    period_slot: str = "MORNING",
    tenant_id_filter: int | None = None,
) -> dict[str, Any]:
    """Scan incomplete tasks across active tenants and dispatch consolidated HTML digest emails."""
    slot = period_slot.upper()
    now_utc = datetime.now(timezone.utc)

    query = (
        select(ComplianceTask)
        .join(Tenant, Tenant.id == ComplianceTask.tenant_id)
        .where(
            Tenant.status != "SUSPENDED",
            ComplianceTask.status.notin_(["COMPLETED", "NOT_APPLICABLE"]),
            ComplianceTask.reminders_enabled.is_(True),
        )
    )
    if tenant_id_filter is not None:
        query = query.where(ComplianceTask.tenant_id == tenant_id_filter)

    tasks = list(db.scalars(query).all())
    # Keyed by (tenant_id, recipient_email)
    digests: dict[tuple[int, str], dict[str, Any]] = {}
    evaluated = 0
    matched_tasks = 0
    tenant_cache: dict[int, Tenant | None] = {}

    for task in tasks:
        if task.tenant_id not in tenant_cache:
            tenant_cache[task.tenant_id] = db.get(Tenant, task.tenant_id)
        tenant = tenant_cache[task.tenant_id]
        today = tenant_today(tenant, ref_date)

        if task.snooze_until and task.snooze_until > today:
            continue

        if task.last_reminded_at is not None:
            last_dt = task.last_reminded_at
            last_date = last_dt.date()
            if last_date == today:
                if slot == "MORNING":
                    continue
                if slot == "AFTERNOON" and last_dt.hour >= 12:
                    continue

        evaluated += 1
        days_to_mgmt = (task.management_due_date - today).days
        eff_stat = task.extended_due_date or task.statutory_due_date
        days_to_stat = (eff_stat - today).days
        tier_info = determine_escalation_tier(
            days_to_mgmt,
            days_to_stat,
            due_soon_days=tenant.due_soon_days if tenant else 5,
            stat_critical_days=tenant.stat_critical_days if tenant else 2,
        )
        if not tier_info:
            continue

        tier_key, tier_label, color, rank = tier_info
        if slot == "AFTERNOON" and tier_key != "STAT_CRITICAL":
            continue

        assignments = list(
            db.execute(
                select(TaskAssignment.assignment_role, User.email, User.full_name, User.is_active)
                .join(User, User.id == TaskAssignment.user_id)
                .where(TaskAssignment.task_id == task.id, TaskAssignment.is_hidden.is_(False))
            ).all()
        )
        makers = [(e, n) for role, e, n, active in assignments if active and role == "MAKER"]
        checkers = [(e, n) for role, e, n, active in assignments if active and role == "CHECKER"]
        esc_ccs = [e for role, e, _n, active in assignments if active and role == "ESCALATION_CC"]

        if task.status == "PENDING_REVIEW":
            to_targets = checkers or makers
        elif tier_key in {"MGMT_OVERDUE", "STAT_CRITICAL", "STAT_OVERDUE"}:
            to_targets = makers + checkers
        else:
            to_targets = makers

        if not to_targets:
            continue

        cc_list: list[str] = []
        if tier_key in {"MGMT_OVERDUE", "STAT_CRITICAL", "STAT_OVERDUE"}:
            cc_list.extend(esc_ccs)
        if tier_key == "STAT_OVERDUE":
            tenant_admins = db.scalars(
                select(User.email).where(
                    User.tenant_id == task.tenant_id,
                    User.role == "TENANT_ADMIN",
                    User.is_active.is_(True),
                )
            ).all()
            cc_list.extend(tenant_admins)

        compliance = db.get(Compliance, task.compliance_id)
        category = db.get(ComplianceCategory, compliance.category_id) if compliance else None
        branch = db.get(Branch, task.branch_id)
        company = db.get(Company, branch.company_id) if branch else None

        item = {
            "task_id": task.id,
            "task_code": task.task_code,
            "compliance_code": compliance.compliance_code if compliance else "",
            "compliance_title": compliance.title if compliance else "",
            "category_name": category.name if category else "General",
            "company_name": company.name if company else "",
            "branch_name": branch.name if branch else "",
            "period_label": task.period_label,
            "management_due_date": task.management_due_date.strftime("%d-%b-%Y"),
            "statutory_due_date": task.statutory_due_date.strftime("%d-%b-%Y"),
            "extended_due_date": task.extended_due_date.strftime("%d-%b-%Y") if task.extended_due_date else "—",
            "tier_key": tier_key,
            "tier_label": tier_label,
            "color": color,
            "rank": rank,
        }

        seen_to: set[str] = set()
        for email, full_name in to_targets:
            if email in seen_to:
                continue
            seen_to.add(email)
            key = (task.tenant_id, email)
            if key not in digests:
                digests[key] = {"name": full_name, "items": [], "cc": set()}
            digests[key]["items"].append(item)
            for cc in cc_list:
                if cc != email:
                    digests[key]["cc"].add(cc)

        task.last_reminded_at = now_utc
        task.reminder_count += 1
        matched_tasks += 1

    emails_sent = 0
    emails_failed = 0
    logs_created: list[dict[str, Any]] = []

    email_cfg = get_effective_email_config(db)
    for (tid, recipient_email), payload in digests.items():
        if tid not in tenant_cache:
            tenant_cache[tid] = db.get(Tenant, tid)
        tenant = tenant_cache[tid]
        org_name = tenant.organization_name if tenant else "ComplianceFlow"
        items = sorted(payload["items"], key=lambda x: (-x["rank"], x["statutory_due_date"]))
        highest_tier = items[0]["tier_key"]
        cc_emails = sorted(payload["cc"])

        prefix = "[CRITICAL] " if highest_tier in {"STAT_CRITICAL", "STAT_OVERDUE"} else ""
        subject = f"{prefix}{org_name}: {len(items)} Pending Compliance Item(s)"
        html_body = _render_digest_html(
            org_name,
            payload["name"],
            items,
            app_base_url=email_cfg["app_base_url"],
            brand_color=(tenant.brand_color if tenant else "#1e1b4b"),
            footer_text=(tenant.email_footer_text if tenant else None),
        )

        delivery_status, err_msg = _dispatch_smtp_or_preview(
            recipient_email, cc_emails, subject, html_body, db=db
        )
        if delivery_status == "SENT":
            emails_sent += 1
        else:
            emails_failed += 1

        log = EmailLog(
            tenant_id=tid,
            recipient_email=recipient_email,
            cc_emails=", ".join(cc_emails),
            task_ids=", ".join(i["task_code"] for i in items),
            escalation_tier=highest_tier,
            subject=subject,
            body_preview=html_body,
            delivery_status=delivery_status,
            error_message=err_msg,
        )
        db.add(log)
        logs_created.append(
            {
                "tenant_id": tid,
                "recipient_email": recipient_email,
                "cc_emails": cc_emails,
                "task_codes": [i["task_code"] for i in items],
                "escalation_tier": highest_tier,
                "delivery_status": delivery_status,
            }
        )
        if highest_tier in {"STAT_CRITICAL", "STAT_OVERDUE"}:
            dispatch_webhook_event(
                tenant,
                highest_tier,
                {"summary": f"{len(items)} critical/overdue task(s) for {recipient_email}", "tasks": [i["task_code"] for i in items]},
            )

    db.commit()
    return {
        "run_date": (ref_date or date.today()).isoformat(),
        "period_slot": slot,
        "tasks_evaluated": evaluated,
        "tasks_matched": matched_tasks,
        "emails_sent": emails_sent,
        "emails_failed": emails_failed,
        "digests": logs_created,
    }


def send_rejection_notification(db: Session, task: ComplianceTask, *, rejected_by: User, reason: str) -> None:
    """Notify assigned Makers when a Checker/Manager rejects a Pending Review task."""
    tenant = db.get(Tenant, task.tenant_id)
    compliance = db.get(Compliance, task.compliance_id)
    branch = db.get(Branch, task.branch_id)
    makers = list(
        db.scalars(
            select(User)
            .join(TaskAssignment, TaskAssignment.user_id == User.id)
            .where(
                TaskAssignment.task_id == task.id,
                TaskAssignment.assignment_role == "MAKER",
                TaskAssignment.is_hidden.is_(False),
                User.is_active.is_(True),
            )
        ).all()
    )
    if not makers:
        return

    unique_emails = sorted({u.email for u in makers})
    primary_to = unique_emails[0]
    cc_list = unique_emails[1:]
    org_name = tenant.organization_name if tenant else "ComplianceFlow"
    comp_label = f"{compliance.compliance_code} - {compliance.title}" if compliance else task.task_code
    subject = f"[Action Returned] {comp_label} ({task.period_label}) — Revision Required"
    html_body = (
        "<div style='font-family:Inter,Arial,sans-serif;font-size:14px;color:#0f172a;'>"
        f"<h3 style='color:#d97706;'>Task Returned for Revision — {html.escape(org_name)}</h3>"
        f"<p><b>Task:</b> {html.escape(task.task_code)} — {html.escape(comp_label)}</p>"
        f"<p><b>Branch:</b> {html.escape(branch.name if branch else '')} | <b>Returned By:</b> {html.escape(rejected_by.full_name)}</p>"
        f"<p><b>Reason:</b> {html.escape(reason)}</p>"
        "<p>Status has been moved back to <b>IN_PROGRESS</b>. Please address the feedback and resubmit for review.</p>"
        "</div>"
    )
    delivery_status, err_msg = _dispatch_smtp_or_preview(primary_to, cc_list, subject, html_body, db=db)
    db.add(
        EmailLog(
            tenant_id=task.tenant_id,
            recipient_email=primary_to,
            cc_emails=", ".join(cc_list),
            task_ids=task.task_code,
            escalation_tier="REJECTION",
            subject=subject,
            body_preview=html_body,
            delivery_status=delivery_status,
            error_message=err_msg,
        )
    )
    dispatch_webhook_event(
        tenant,
        "TASK_REJECTED",
        {"summary": f"{task.task_code} returned by {rejected_by.full_name}: {reason}", "task_code": task.task_code},
    )


def send_completion_confirmation(db: Session, task: ComplianceTask) -> None:
    """Send a closure confirmation email when a compliance task is marked COMPLETED."""
    tenant = db.get(Tenant, task.tenant_id)
    compliance = db.get(Compliance, task.compliance_id)
    branch = db.get(Branch, task.branch_id)
    users = list(
        db.scalars(
            select(User)
            .join(TaskAssignment, TaskAssignment.user_id == User.id)
            .where(
                TaskAssignment.task_id == task.id,
                TaskAssignment.is_hidden.is_(False),
                User.is_active.is_(True),
            )
        ).all()
    )
    if not users:
        return

    unique_emails = sorted({u.email for u in users})
    primary_to = unique_emails[0]
    cc_list = unique_emails[1:]
    org_name = tenant.organization_name if tenant else "ComplianceFlow"
    comp_label = f"{compliance.compliance_code} - {compliance.title}" if compliance else task.task_code
    subject = f"[Completed] {comp_label} ({task.period_label})"
    html_body = (
        "<div style='font-family:Inter,Arial,sans-serif;font-size:14px;color:#0f172a;'>"
        f"<h3 style='color:#059669;'>Compliance Filed & Closed — {html.escape(org_name)}</h3>"
        f"<p><b>Task:</b> {html.escape(task.task_code)} — {html.escape(comp_label)}</p>"
        f"<p><b>Branch:</b> {html.escape(branch.name if branch else '')} | <b>Period:</b> {html.escape(task.period_label)}</p>"
        f"<p><b>Filed Date:</b> {task.filed_date} | <b>Acknowledgement No:</b> {html.escape(task.acknowledgement_no or '')}</p>"
        "<p>Automated reminders for this task have now stopped.</p>"
        "</div>"
    )
    delivery_status, err_msg = _dispatch_smtp_or_preview(primary_to, cc_list, subject, html_body, db=db)
    db.add(
        EmailLog(
            tenant_id=task.tenant_id,
            recipient_email=primary_to,
            cc_emails=", ".join(cc_list),
            task_ids=task.task_code,
            escalation_tier="COMPLETION",
            subject=subject,
            body_preview=html_body,
            delivery_status=delivery_status,
            error_message=err_msg,
        )
    )


def send_invitation_email(
    db: Session,
    *,
    tenant: Tenant,
    invitation: UserInvitation,
    inviter: User,
) -> tuple[str, str | None, str]:
    """Send an onboarding invitation email with a link to verify via OTP and create an account."""
    cfg = get_effective_email_config(db)
    invite_link = f"{cfg['app_base_url']}/?invite={invitation.invite_token}"
    subject = f"Invitation to join {tenant.organization_name} on ComplianceFlow SaaS"
    html_body = (
        "<div style='font-family:Inter,Arial,sans-serif;font-size:14px;color:#0f172a;max-width:640px;'>"
        "<div style='background:#1e1b4b;color:#ffffff;padding:16px 20px;border-radius:8px 8px 0 0;'>"
        f"<h2 style='margin:0;font-size:18px;'>You're invited to {html.escape(tenant.organization_name)}</h2>"
        "</div>"
        "<div style='padding:20px;border:1px solid #e2e8f0;border-top:none;border-radius:0 0 8px 8px;'>"
        f"<p>Hello,</p>"
        f"<p><b>{html.escape(inviter.full_name)}</b> has invited you to join "
        f"<b>{html.escape(tenant.organization_name)}</b> on ComplianceFlow SaaS as "
        f"<b>{html.escape(invitation.employee_nature)}</b> (Access Role: <code>{html.escape(invitation.role)}</code>).</p>"
        "<p>Click below to open your invitation, request a one-time passcode (OTP) to this email address, and activate your account:</p>"
        f"<p style='margin:18px 0;'><a href='{html.escape(invite_link)}' "
        "style='display:inline-block;background:#4f46e5;color:#ffffff;padding:10px 18px;border-radius:8px;text-decoration:none;font-weight:600;'>"
        "Accept Invitation &amp; Verify via OTP</a></p>"
        f"<p style='font-size:12px;color:#475569;'>Or paste this invitation link in your browser:<br>{html.escape(invite_link)}</p>"
        "</div></div>"
    )
    delivery_status, err_msg = _dispatch_smtp_or_preview(invitation.email, [], subject, html_body, db=db)
    db.add(
        EmailLog(
            tenant_id=tenant.id,
            recipient_email=invitation.email,
            cc_emails="",
            task_ids="INVITE",
            escalation_tier="INVITATION",
            subject=subject,
            body_preview=html_body,
            delivery_status=delivery_status,
            error_message=err_msg,
        )
    )
    return delivery_status, err_msg, invite_link


def send_otp_email(
    db: Session,
    *,
    tenant_id: int | None,
    org_name: str,
    to_email: str,
    otp_code: str,
    purpose: str,
) -> tuple[str, str | None, bool]:
    """Dispatch a 6-digit OTP email and record a masked audit entry in EmailLog."""
    cfg = get_effective_email_config(db)
    purpose_label = "Account Activation" if purpose == "INVITE_SIGNUP" else "Workspace Sign-In"
    subject = f"{org_name} — Your {purpose_label} OTP Code"

    def _build_body(code_display: str) -> str:
        return (
            "<div style='font-family:Inter,Arial,sans-serif;font-size:14px;color:#0f172a;max-width:540px;'>"
            "<div style='background:#1e1b4b;color:#ffffff;padding:14px 18px;border-radius:8px 8px 0 0;'>"
            f"<h3 style='margin:0;'>{html.escape(org_name)} — {html.escape(purpose_label)}</h3>"
            "</div>"
            "<div style='padding:18px;border:1px solid #e2e8f0;border-top:none;border-radius:0 0 8px 8px;'>"
            "<p>Use the one-time passcode below to verify your email address. It expires in <b>10 minutes</b>.</p>"
            f"<div style='font-size:28px;font-weight:800;letter-spacing:6px;padding:12px 16px;background:#f8fafc;"
            f"border:1px dashed #94a3b8;border-radius:8px;text-align:center;color:#1e1b4b;'>{html.escape(code_display)}</div>"
            "<p style='margin-top:14px;font-size:12px;color:#64748b;'>If you did not request this code, you can ignore this email.</p>"
            "</div></div>"
        )

    delivery_status, err_msg = _dispatch_smtp_or_preview(
        to_email, [], subject, _build_body(otp_code), db=db
    )
    if tenant_id is not None:
        db.add(
            EmailLog(
                tenant_id=tenant_id,
                recipient_email=to_email,
                cc_emails="",
                task_ids=purpose,
                escalation_tier="OTP",
                subject=subject,
                body_preview=_build_body("••••••"),
                delivery_status=delivery_status,
                error_message=err_msg,
            )
        )
    return delivery_status, err_msg, bool(cfg["smtp_configured"])


def send_test_email(db: Session, *, to_email: str, requested_by: User) -> dict[str, Any]:
    """Send a platform SMTP test email requested by the SaaS Super Admin."""
    cfg = get_effective_email_config(db)
    subject = "ComplianceFlow SaaS — Automated Email Floating Test"
    html_body = (
        "<div style='font-family:Inter,Arial,sans-serif;font-size:14px;color:#0f172a;max-width:560px;'>"
        "<div style='background:#1e1b4b;color:#ffffff;padding:14px 18px;border-radius:8px 8px 0 0;'>"
        "<h3 style='margin:0;'>Automated Email Floating Verified</h3></div>"
        "<div style='padding:18px;border:1px solid #e2e8f0;border-top:none;border-radius:0 0 8px 8px;'>"
        f"<p>This test message confirms automated email dispatch from <b>{html.escape(cfg['from_name'])} "
        f"&lt;{html.escape(cfg['from_email'])}&gt;</b>.</p>"
        f"<p><b>Triggered by:</b> {html.escape(requested_by.email)}</p>"
        f"<p><b>SMTP Mode:</b> {'Live SMTP (' + html.escape(cfg['smtp_host']) + ')' if cfg['smtp_configured'] else 'Local Preview Mode (no SMTP host configured)'}</p>"
        "</div></div>"
    )
    delivery_status, err_msg = _dispatch_smtp_or_preview(to_email.strip(), [], subject, html_body, db=db)
    return {
        "to_email": to_email.strip(),
        "from_email": cfg["from_email"],
        "from_name": cfg["from_name"],
        "smtp_live": bool(cfg["smtp_configured"]),
        "delivery_status": delivery_status,
        "error_message": err_msg,
    }


def send_password_reset_email(
    db: Session,
    *,
    user: User,
    tenant: Tenant | None,
    reset_token: str,
    otp_code: str,
    ttl_minutes: int = 15,
    is_onboarding: bool = False,
) -> tuple[str, str | None, bool]:
    """Send an email-only password reset/setup link and 6-digit OTP code.

    The database EmailLog stores a masked preview so secrets are never persisted in plaintext.
    """
    cfg = get_effective_email_config(db)
    org_name = tenant.organization_name if tenant else "ComplianceFlow SaaS"
    reset_link = f"{cfg['app_base_url']}/?reset={reset_token}"
    if ttl_minutes >= 60 and ttl_minutes % 60 == 0:
        hrs = ttl_minutes // 60
        ttl_label = f"{hrs} hour{'s' if hrs != 1 else ''}"
    else:
        ttl_label = f"{ttl_minutes} minutes"
    heading = "Set Your Account Password" if is_onboarding else "Reset Your Password"
    subject = f"{org_name} — {'Set Up Your Admin Password' if is_onboarding else 'Password Reset Request'}"
    intro = (
        "Your organization workspace is ready. For your security, please set your own private password using your registered email address."
        if is_onboarding
        else "A password reset was requested for your account. For security, passwords can only be reset via your registered email address."
    )

    def _build_body(link_display: str, code_display: str) -> str:
        return (
            "<div style='font-family:Inter,Arial,sans-serif;font-size:14px;color:#0f172a;max-width:580px;'>"
            "<div style='background:#1e1b4b;color:#ffffff;padding:16px 20px;border-radius:8px 8px 0 0;'>"
            f"<h3 style='margin:0;'>{html.escape(org_name)} — {heading}</h3>"
            "</div>"
            "<div style='padding:20px;border:1px solid #e2e8f0;border-top:none;border-radius:0 0 8px 8px;'>"
            f"<p>Hello <b>{html.escape(user.full_name)}</b>,</p>"
            f"<p>{intro}</p>"
            "<p style='margin:16px 0;'>"
            f"<a href='{html.escape(link_display)}' style='display:inline-block;background:#4f46e5;color:#ffffff;padding:10px 18px;border-radius:8px;text-decoration:none;font-weight:600;'>"
            f"{'Set My Password via Secure Link' if is_onboarding else 'Reset Password via Secure Link'}</a></p>"
            "<p style='margin-top:14px;'>Or enter this 6-digit verification code on the Reset Password screen:</p>"
            f"<div style='font-size:28px;font-weight:800;letter-spacing:6px;padding:12px 16px;background:#f8fafc;"
            f"border:1px dashed #94a3b8;border-radius:8px;text-align:center;color:#1e1b4b;'>{html.escape(code_display)}</div>"
            f"<p style='margin-top:14px;font-size:12px;color:#64748b;'>This link and code expire in <b>{ttl_label}</b> and can only be used once. "
            "If you did not expect this email, please ignore it.</p>"
            "</div></div>"
        )

    delivery_status, err_msg = _dispatch_smtp_or_preview(
        user.email, [], subject, _build_body(reset_link, otp_code), db=db
    )
    masked_link = f"{cfg['app_base_url']}/?reset=••••••"
    db.add(
        EmailLog(
            tenant_id=user.tenant_id,
            recipient_email=user.email,
            cc_emails="",
            task_ids="PASSWORD_RESET",
            escalation_tier="PASSWORD_RESET",
            subject=subject,
            body_preview=_build_body(masked_link, "••••••"),
            delivery_status=delivery_status,
            error_message=err_msg,
        )
    )
    return delivery_status, err_msg, bool(cfg["smtp_configured"])


def send_password_changed_email(
    db: Session,
    *,
    user: User,
    tenant: Tenant | None,
) -> None:
    """Notify a user via email whenever their password has been changed or reset."""
    org_name = tenant.organization_name if tenant else "ComplianceFlow SaaS"
    subject = f"{org_name} — Security Alert: Password Changed"
    html_body = (
        "<div style='font-family:Inter,Arial,sans-serif;font-size:14px;color:#0f172a;max-width:560px;'>"
        "<div style='background:#0f766e;color:#ffffff;padding:14px 18px;border-radius:8px 8px 0 0;'>"
        f"<h3 style='margin:0;'>{html.escape(org_name)} — Password Updated</h3></div>"
        "<div style='padding:18px;border:1px solid #e2e8f0;border-top:none;border-radius:0 0 8px 8px;'>"
        f"<p>Hello <b>{html.escape(user.full_name)}</b>,</p>"
        "<p>Your account password was just updated, and all previous sign-in sessions have been invalidated for your security.</p>"
        "<p style='font-size:12px;color:#64748b;'>If you did not make this change, contact your workspace administrator immediately and reset your password via email.</p>"
        "</div></div>"
    )
    delivery_status, err_msg = _dispatch_smtp_or_preview(user.email, [], subject, html_body, db=db)
    db.add(
        EmailLog(
            tenant_id=user.tenant_id,
            recipient_email=user.email,
            cc_emails="",
            task_ids="PASSWORD_CHANGED",
            escalation_tier="SECURITY",
            subject=subject,
            body_preview=html_body,
            delivery_status=delivery_status,
            error_message=err_msg,
        )
    )
