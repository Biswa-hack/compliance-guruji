"""End-to-end UAT tests verifying all BRD v3.0 acceptance criteria."""

from __future__ import annotations

import io
import zipfile
from datetime import date, timedelta


def _login(client, email: str, password: str = "Password@123") -> dict[str, str]:
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_health_and_frontend_served(client):
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_spa = client.get("/")
    assert r_spa.status_code == 200
    assert "ComplianceFlow SaaS" in r_spa.text


def test_strict_tenant_isolation(client):
    apex_hdr = _login(client, "admin@apexgroup.in")
    zenith_hdr = _login(client, "admin@zenithtech.io")

    # Apex creates a private custom compliance
    r_custom = client.post(
        "/api/compliances/custom",
        headers=apex_hdr,
        json={
            "compliance_code": "INTERNAL-FIRE-DRILL",
            "title": "Internal Fire Evacuation Drill",
            "category_id": 7,
            "frequency": "QUARTERLY",
            "default_buffer_days": 5,
        },
    )
    assert r_custom.status_code == 201, r_custom.text

    # Apex sees it, Zenith does NOT
    apex_lib = client.get("/api/compliances/library", headers=apex_hdr).json()
    zenith_lib = client.get("/api/compliances/library", headers=zenith_hdr).json()
    assert any(c["compliance_code"] == "INTERNAL-FIRE-DRILL" for c in apex_lib)
    assert all(c["compliance_code"] != "INTERNAL-FIRE-DRILL" for c in zenith_lib)

    # Zenith cannot view Apex's task or download Apex's seeded PDF even by guessing IDs
    apex_tasks = client.get("/api/tasks", headers=apex_hdr).json()
    completed_apex = next(t for t in apex_tasks if t["status"] == "COMPLETED")
    doc_id = completed_apex["documents"][0]["id"]

    assert client.get(f"/api/tasks/{completed_apex['id']}", headers=zenith_hdr).status_code == 404
    assert client.get(f"/api/documents/{doc_id}/download", headers=zenith_hdr).status_code == 404


def test_system_subscription_auto_generation_and_global_date_extension(client):
    sa_hdr = _login(client, "superadmin@complianceflow.io")
    zenith_hdr = _login(client, "admin@zenithtech.io")

    # Super Admin creates a new system compliance
    r_sys = client.post(
        "/api/super-admin/system-compliances",
        headers=sa_hdr,
        json={
            "compliance_code": "TDS-26Q-NEW",
            "title": "Quarterly TDS Non-Salary Return",
            "category_id": 1,
            "jurisdiction": "India - All States",
            "frequency": "MONTHLY",
            "due_date_rule": {"type": "DAY_OF_NEXT_MONTH", "day": 15},
            "default_buffer_days": 5,
            "governing_act": "Income Tax Act",
        },
    )
    assert r_sys.status_code == 201, r_sys.text
    sys_id = r_sys.json()["id"]

    # Zenith subscribes its Bengaluru branch and auto-generates 4 monthly tasks
    tree = client.get("/api/hierarchy/tree", headers=zenith_hdr).json()
    blr_branch_id = tree[0]["companies"][0]["branches"][0]["id"]
    r_sub = client.post(
        "/api/compliances/subscribe",
        headers=zenith_hdr,
        json={
            "compliance_id": sys_id,
            "branch_id": blr_branch_id,
            "generate_months": 4,
            "start_date": "2026-12-01",
        },
    )
    assert r_sub.status_code == 201, r_sub.text
    assert r_sub.json()["tasks_generated"] == 4

    tasks_before = [t for t in client.get("/api/tasks", headers=zenith_hdr).json() if t["compliance_id"] == sys_id]
    assert len(tasks_before) == 4
    first_task = tasks_before[0]
    second_task = tasks_before[1]
    assert first_task["management_due_date"] <= first_task["statutory_due_date"]

    # Manually override the first task's statutory due date so it's protected from global push
    manual_date = (date.fromisoformat(first_task["statutory_due_date"]) + timedelta(days=2)).isoformat()
    r_override = client.patch(
        f"/api/tasks/{first_task['id']}",
        headers=zenith_hdr,
        json={"statutory_due_date": manual_date},
    )
    assert r_override.status_code == 200
    assert r_override.json()["is_date_overridden"] is True

    # Super Admin pushes +10 days global date extension
    r_push = client.post(
        "/api/super-admin/push-date-extension",
        headers=sa_hdr,
        json={"compliance_id": sys_id, "extend_days": 10, "adjust_management_due": True},
    )
    assert r_push.status_code == 200
    assert r_push.json()["tasks_updated"] == 3  # 4 total minus 1 overridden

    updated_first = client.get(f"/api/tasks/{first_task['id']}", headers=zenith_hdr).json()
    updated_second = client.get(f"/api/tasks/{second_task['id']}", headers=zenith_hdr).json()
    assert updated_first["statutory_due_date"] == manual_date
    assert updated_first["extended_due_date"] is None
    expected_second = (date.fromisoformat(second_task["statutory_due_date"]) + timedelta(days=10)).isoformat()
    assert updated_second["statutory_due_date"] == second_task["statutory_due_date"]
    assert updated_second["extended_due_date"] == expected_second
    assert updated_second["effective_due_date"] == expected_second
    assert updated_second["management_due_date"] <= updated_second["effective_due_date"]


def test_completion_gate_evidence_vault_and_reminder_stop_rule(client):
    apex_maker_hdr = _login(client, "maker@apexgroup.in")
    apex_admin_hdr = _login(client, "admin@apexgroup.in")

    tasks = client.get("/api/tasks", headers=apex_maker_hdr).json()
    open_task = next(t for t in tasks if t["status"] == "PENDING")
    tid = open_task["id"]

    # Attempt to mark COMPLETED without evidence -> blocked by Completion Gate
    r_fail = client.patch(
        f"/api/tasks/{tid}",
        headers=apex_maker_hdr,
        json={"status": "COMPLETED", "filed_date": date.today().isoformat(), "acknowledgement_no": "ACK-123"},
    )
    assert r_fail.status_code == 400
    assert "Completion Gate" in r_fail.json()["detail"]

    # Run reminder engine before completion -> should dispatch consolidated digests
    r_rem1 = client.post("/api/reports/reminders/run", headers=apex_admin_hdr, json={})
    assert r_rem1.status_code == 200
    assert r_rem1.json()["emails_sent"] >= 1

    # Duplicate prevention on same day morning run
    r_rem_dup = client.post("/api/reports/reminders/run", headers=apex_admin_hdr, json={})
    assert r_rem_dup.status_code == 200
    assert r_rem_dup.json()["tasks_matched"] == 0

    # Upload a filed return PDF
    r_up = client.post(
        f"/api/tasks/{tid}/documents",
        headers=apex_maker_hdr,
        data={"doc_type": "FILED_RETURN"},
        files={"file": ("gstr3b_filed.pdf", b"%PDF-1.4\n%test evidence\n", "application/pdf")},
    )
    assert r_up.status_code == 201, r_up.text
    doc_id = r_up.json()["id"]

    # Mark COMPLETED now succeeds
    r_ok = client.patch(
        f"/api/tasks/{tid}",
        headers=apex_maker_hdr,
        json={"status": "COMPLETED", "filed_date": date.today().isoformat(), "acknowledgement_no": "ARN-2026-7788"},
    )
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["status"] == "COMPLETED"

    # Download document works for Apex user
    r_dl = client.get(f"/api/documents/{doc_id}/download", headers=apex_admin_hdr)
    assert r_dl.status_code == 200
    assert r_dl.content.startswith(b"%PDF-1.4")

    # Next-day reminder run must NOT include the completed task
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    r_rem2 = client.post("/api/reports/reminders/run", headers=apex_admin_hdr, json={"run_date": tomorrow})
    assert r_rem2.status_code == 200
    all_reminded_codes = [c for d in r_rem2.json()["digests"] for c in d["task_codes"]]
    assert open_task["task_code"] not in all_reminded_codes


def test_rbac_auditor_readonly_exports_and_quotas(client):
    auditor_hdr = _login(client, "auditor@apexgroup.in")
    maker_hdr = _login(client, "maker@apexgroup.in")
    sa_hdr = _login(client, "superadmin@complianceflow.io")

    # Auditor sees only COMPLETED tasks and cannot mutate
    auditor_tasks = client.get("/api/tasks", headers=auditor_hdr).json()
    assert len(auditor_tasks) >= 1
    assert all(t["status"] == "COMPLETED" for t in auditor_tasks)
    assert client.patch(
        f"/api/tasks/{auditor_tasks[0]['id']}",
        headers=auditor_hdr,
        json={"notes": "tamper"},
    ).status_code == 403

    # Auditor can export Excel, CSV, and Evidence ZIP
    assert client.get("/api/reports/export/excel", headers=auditor_hdr).status_code == 200
    assert client.get("/api/reports/export/csv", headers=auditor_hdr).status_code == 200
    r_zip = client.get("/api/reports/export/evidence-zip", headers=auditor_hdr)
    assert r_zip.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
        names = zf.namelist()
        assert "Compliance_Summary.xlsx" in names
        assert any(n.startswith("evidence/") for n in names)

    # Employee cannot alter due dates or snooze reminders
    maker_tasks = client.get("/api/tasks", headers=maker_hdr).json()
    pending = next(t for t in maker_tasks if t["status"] != "COMPLETED")
    assert client.patch(
        f"/api/tasks/{pending['id']}",
        headers=maker_hdr,
        json={"snooze_until": (date.today() + timedelta(days=5)).isoformat()},
    ).status_code == 403

    # Super Admin tenant suspension blocks tenant login
    tenants = client.get("/api/super-admin/tenants", headers=sa_hdr).json()
    zenith_id = next(t["id"] for t in tenants if t["tenant_code"] == "ZENITH")
    assert client.patch(f"/api/super-admin/tenants/{zenith_id}", headers=sa_hdr, json={"status": "SUSPENDED"}).status_code == 200
    assert client.post("/api/auth/login", json={"email": "admin@zenithtech.io", "password": "Password@123"}).status_code == 403


def test_employee_invitation_otp_signup_login_and_task_assignment(client):
    apex_admin_hdr = _login(client, "admin@apexgroup.in")
    apex_mgr_hdr = _login(client, "manager@apexgroup.in")
    zenith_hdr = _login(client, "admin@zenithtech.io")

    # 1. Company admin invites a Guest Executive by email + nature
    r_inv = client.post(
        "/api/users/invitations",
        headers=apex_admin_hdr,
        json={"email": "guest.exec@apexgroup.in", "employee_nature": "Guest Executive"},
    )
    assert r_inv.status_code == 201, r_inv.text
    inv_data = r_inv.json()
    assert inv_data["employee_nature"] == "Guest Executive"
    assert inv_data["role"] == "EMPLOYEE"
    assert inv_data["status"] == "PENDING"
    invite_token = inv_data["invite_token"]

    # Zenith cannot revoke Apex's invitation
    assert client.delete(f"/api/users/invitations/{inv_data['id']}", headers=zenith_hdr).status_code == 404

    # 2. Employee inspects invitation and requests OTP
    r_lookup = client.get(f"/api/auth/invitations/{invite_token}")
    assert r_lookup.status_code == 200
    assert r_lookup.json()["organization_name"] == "Apex Industrial Group"

    r_otp = client.post("/api/auth/invitations/send-otp", json={"invite_token": invite_token})
    assert r_otp.status_code == 200, r_otp.text
    otp_code = r_otp.json()["dev_otp"]
    assert otp_code and len(otp_code) == 6

    # Invalid OTP fails
    r_bad = client.post(
        "/api/auth/invitations/accept",
        json={"invite_token": invite_token, "otp_code": "000000", "full_name": "Rohan Kapoor"},
    )
    assert r_bad.status_code == 400

    # Valid OTP activates account and logs employee in
    r_acc = client.post(
        "/api/auth/invitations/accept",
        json={"invite_token": invite_token, "otp_code": otp_code, "full_name": "Rohan Kapoor"},
    )
    assert r_acc.status_code == 200, r_acc.text
    joined_user = r_acc.json()["user"]
    assert joined_user["email"] == "guest.exec@apexgroup.in"
    assert joined_user["employee_nature"] == "Guest Executive"
    assert joined_user["role"] == "EMPLOYEE"

    # 3. Employee can subsequently sign in via Email OTP
    r_req = client.post("/api/auth/otp/request", json={"email": "guest.exec@apexgroup.in"})
    assert r_req.status_code == 200
    login_otp = r_req.json()["dev_otp"]
    r_ver = client.post("/api/auth/otp/verify", json={"email": "guest.exec@apexgroup.in", "otp_code": login_otp})
    assert r_ver.status_code == 200, r_ver.text
    emp_hdr = {"Authorization": f"Bearer {r_ver.json()['access_token']}"}

    # 4. Hierarchy (Manager) assigns an open task to the newly joined employee
    tasks = client.get("/api/tasks", headers=apex_mgr_hdr).json()
    target_task = next(t for t in tasks if t["status"] != "COMPLETED")
    r_assign = client.patch(
        f"/api/tasks/{target_task['id']}",
        headers=apex_mgr_hdr,
        json={"assignments": [{"user_id": joined_user["id"], "assignment_role": "MAKER"}]},
    )
    assert r_assign.status_code == 200, r_assign.text
    assert any(m["id"] == joined_user["id"] for m in r_assign.json()["makers"])

    assigned_tasks = client.get(f"/api/tasks?assigned_user_id={joined_user['id']}", headers=emp_hdr).json()
    assert any(t["id"] == target_task["id"] for t in assigned_tasks)


def test_super_admin_email_settings_and_test_dispatch(client):
    apex_admin_hdr = _login(client, "admin@apexgroup.in")
    sa_hdr = _login(client, "superadmin@complianceflow.io")

    # Tenant Admin cannot access Super Admin SMTP panel API
    assert client.get("/api/super-admin/email-settings", headers=apex_admin_hdr).status_code == 403

    r_get = client.get("/api/super-admin/email-settings", headers=sa_hdr)
    assert r_get.status_code == 200

    # Save automated email config with password (password stays masked in responses)
    r_put = client.put(
        "/api/super-admin/email-settings",
        headers=sa_hdr,
        json={
            "from_email": "alerts@complianceflow.io",
            "from_name": "ComplianceFlow Bot",
            "reply_to_email": "support@complianceflow.io",
            "smtp_host": "smtp.gmail.com",
            "smtp_port": 587,
            "smtp_user": "alerts@complianceflow.io",
            "smtp_password": "secret-app-password",
            "smtp_use_tls": True,
            "smtp_use_ssl": False,
            "app_base_url": "https://compliance.example.com",
            "is_enabled": False,
        },
    )
    assert r_put.status_code == 200, r_put.text
    saved = r_put.json()
    assert saved["from_email"] == "alerts@complianceflow.io"
    assert saved["has_password"] is True
    assert "smtp_password" not in saved

    # Updating without smtp_password preserves saved password
    r_put2 = client.put(
        "/api/super-admin/email-settings",
        headers=sa_hdr,
        json={
            "from_email": "alerts@complianceflow.io",
            "from_name": "ComplianceFlow Bot",
            "smtp_host": "smtp.gmail.com",
            "smtp_port": 587,
            "smtp_user": "alerts@complianceflow.io",
            "smtp_use_tls": True,
            "smtp_use_ssl": False,
            "app_base_url": "https://compliance.example.com",
            "is_enabled": False,
        },
    )
    assert r_put2.status_code == 200
    assert r_put2.json()["has_password"] is True

    # Test email dispatch in preview mode
    r_test = client.post(
        "/api/super-admin/email-settings/test",
        headers=sa_hdr,
        json={"to_email": "verify@complianceflow.io"},
    )
    assert r_test.status_code == 200
    assert r_test.json()["from_email"] == "alerts@complianceflow.io"
    assert r_test.json()["delivery_status"] == "SENT"

    # Clear password flag removes saved password
    r_clr = client.put(
        "/api/super-admin/email-settings",
        headers=sa_hdr,
        json={
            "from_email": "alerts@complianceflow.io",
            "from_name": "ComplianceFlow Bot",
            "smtp_host": "",
            "smtp_port": 587,
            "smtp_user": "",
            "clear_password": True,
            "smtp_use_tls": True,
            "smtp_use_ssl": False,
            "app_base_url": "http://localhost:8000",
            "is_enabled": False,
        },
    )
    assert r_clr.status_code == 200
    assert r_clr.json()["has_password"] is False


def test_gmail_app_password_accepts_16_and_19_char_formats():
    from app.services.reminders import normalize_smtp_password

    assert normalize_smtp_password("smtp.gmail.com", "abcd efgh ijkl mnop") == "abcdefghijklmnop"
    assert normalize_smtp_password("smtp.gmail.com", "abcdefghijklmnop") == "abcdefghijklmnop"
    assert normalize_smtp_password("smtp.office365.com", "abcd efgh ijkl mnop") == "abcd efgh ijkl mnop"


def test_optimistic_locking_checklist_and_checker_rejection(client):
    maker_hdr = _login(client, "maker@apexgroup.in")
    checker_hdr = _login(client, "checker@apexgroup.in")

    tasks = client.get("/api/tasks", headers=maker_hdr).json()
    task = next(t for t in tasks if t["status"] == "PENDING")
    tid = task["id"]
    v1 = task["version"]

    # Maker updates checklist & submits for review
    updated_chk = [{"label": item["label"], "done": True} for item in (task["checklist_items"] or [{"label": "Step 1", "done": False}])]
    r_sub = client.patch(
        f"/api/tasks/{tid}",
        headers=maker_hdr,
        json={"status": "PENDING_REVIEW", "checklist_items": updated_chk, "expected_version": v1},
    )
    assert r_sub.status_code == 200, r_sub.text
    assert r_sub.json()["version"] == v1 + 1
    assert all(i["done"] for i in r_sub.json()["checklist_items"])

    # Stale version update is rejected with 409 Conflict
    r_stale = client.patch(
        f"/api/tasks/{tid}",
        headers=maker_hdr,
        json={"notes": "stale overwrite", "expected_version": v1},
    )
    assert r_stale.status_code == 409

    # Checker rejects back to IN_PROGRESS with mandatory reason
    r_rej = client.post(
        f"/api/tasks/{tid}/reject",
        headers=checker_hdr,
        json={"reason": "GSTR-2B reconciliation mismatch of Rs 1,200"},
    )
    assert r_rej.status_code == 200, r_rej.text
    rej_data = r_rej.json()
    assert rej_data["status"] == "IN_PROGRESS"
    assert "mismatch" in rej_data["last_rejection_reason"]

    logs = client.get("/api/reports/email-logs", headers=_login(client, "admin@apexgroup.in")).json()
    assert any(l["escalation_tier"] == "REJECTION" and l["task_ids"] == task["task_code"] for l in logs)


def test_settings_holidays_pdf_extraction_and_inline_preview(client):
    admin_hdr = _login(client, "admin@apexgroup.in")
    maker_hdr = _login(client, "maker@apexgroup.in")

    # Update branding & custom escalation rules
    r_set = client.patch(
        "/api/settings",
        headers=admin_hdr,
        json={
            "brand_color": "#0ea5e9",
            "due_soon_days": 7,
            "stat_critical_days": 3,
            "skip_saturdays": True,
            "email_footer_text": "Apex Internal Compliance Team",
        },
    )
    assert r_set.status_code == 200
    assert r_set.json()["brand_color"] == "#0ea5e9"
    assert r_set.json()["skip_saturdays"] is True

    # Holiday adjustment unit verification
    from app.services.due_dates import adjust_management_date

    # Dec 20, 2026 is Sunday; 1 day buffer from Dec 21 (Mon) lands on Dec 20 (Sun) -> shifts to Dec 19 (Sat) -> with skip_saturdays shifts to Dec 18 (Fri)
    # If Dec 18 is a holiday, shifts further to Dec 17 (Thu)
    adjusted = adjust_management_date(
        date(2026, 12, 21),
        1,
        holiday_dates={date(2026, 12, 18)},
        skip_saturdays=True,
    )
    assert adjusted == date(2026, 12, 17)

    # Create tenant holiday via API
    r_hol = client.post(
        "/api/settings/holidays",
        headers=admin_hdr,
        json={"holiday_date": "2026-12-24", "name": "Plant Foundation Day", "state": "West Bengal"},
    )
    assert r_hol.status_code == 201
    hol_id = r_hol.json()["id"]
    assert client.delete(f"/api/settings/holidays/{hol_id}", headers=admin_hdr).status_code == 204

    # Smart PDF text extraction on upload
    # Build a minimal valid PDF with selectable text containing ARN and Filed Date
    stream = b"BT /F1 12 Tf 72 720 Td (GST ARN: AA1912269876543 Filed Date: 2026-12-18) Tj ET"
    pdf_bytes = (
        b"%PDF-1.4\n"
        b"1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
        b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
        b"3 0 obj<< /Type /Page /Parent 2 0 R /Resources << /Font << /F1 4 0 R >> >> /MediaBox [0 0 612 792] /Contents 5 0 R >>endobj\n"
        b"4 0 obj<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>endobj\n"
        + f"5 0 obj<< /Length {len(stream)} >>stream\n".encode("ascii")
        + stream
        + b"\nendstream\nendobj\n"
        b"xref\n0 6\n0000000000 65535 f \n0000000009 00000 n \n0000000058 00000 n \n0000000115 00000 n \n0000000241 00000 n \n0000000309 00000 n \n"
        b"trailer<< /Size 6 /Root 1 0 R >>\nstartxref\n430\n%%EOF\n"
    )
    tasks = client.get("/api/tasks", headers=maker_hdr).json()
    open_t = next(t for t in tasks if t["status"] != "COMPLETED")
    r_up = client.post(
        f"/api/tasks/{open_t['id']}/documents",
        headers=maker_hdr,
        data={"doc_type": "FILED_RETURN"},
        files={"file": ("gst_ack.pdf", pdf_bytes, "application/pdf")},
    )
    assert r_up.status_code == 201, r_up.text
    hints = r_up.json()["extracted_hints"]
    assert hints["acknowledgement_no"] == "AA1912269876543"
    assert hints["filed_date"] == "2026-12-18"

    # Inline preview download preserves integrity
    doc_id = r_up.json()["id"]
    r_inline = client.get(f"/api/documents/{doc_id}/download?inline=1", headers=maker_hdr)
    assert r_inline.status_code == 200
    assert "inline" in r_inline.headers.get("content-disposition", "")


def test_bulk_actions_import_analytics_copilot_and_auditor_pass(client):
    admin_hdr = _login(client, "admin@apexgroup.in")
    zenith_hdr = _login(client, "admin@zenithtech.io")

    # Bulk CSV import
    csv_payload = (
        "Group,Company,Branch,Compliance_Code,Period,Statutory_Due_Date,Management_Due_Date,Maker_Email\n"
        "Apex Holding Group,Apex Manufacturing Pvt Ltd,Howrah Plant,GST-GSTR3B,Jan-2027,2027-02-20,2027-02-15,maker@apexgroup.in\n"
    ).encode("utf-8")
    r_imp = client.post(
        "/api/tasks/import",
        headers=admin_hdr,
        files={"file": ("import_tasks.csv", csv_payload, "text/csv")},
    )
    assert r_imp.status_code == 200, r_imp.text
    assert r_imp.json()["created_count"] == 1

    # Bulk action
    tasks = client.get("/api/tasks", headers=admin_hdr).json()
    pending_ids = [t["id"] for t in tasks if t["status"] == "PENDING"][:2]
    r_bulk = client.post(
        "/api/tasks/bulk-action",
        headers=admin_hdr,
        json={"task_ids": pending_ids, "action": "STATUS", "status": "IN_PROGRESS"},
    )
    assert r_bulk.status_code == 200
    assert r_bulk.json()["updated_count"] == len(pending_ids)

    # Executive analytics & Copilot
    r_ana = client.get("/api/analytics/executive", headers=admin_hdr)
    assert r_ana.status_code == 200
    assert len(r_ana.json()["branches"]) >= 1

    r_cop1 = client.post("/api/analytics/copilot", headers=admin_hdr, json={"query": "tax tasks in Howrah"})
    assert r_cop1.status_code == 200
    assert r_cop1.json()["intent"] == "FILTER_TASKS"
    assert "branch_id" in r_cop1.json()["recommended_filters"]

    r_cop2 = client.post("/api/analytics/copilot", headers=admin_hdr, json={"query": "recommend compliances for new plant"})
    assert r_cop2.status_code == 200
    assert r_cop2.json()["intent"] == "RECOMMEND_COMPLIANCES"
    assert len(r_cop2.json()["recommended_compliances"]) >= 1

    # Time-boxed External Auditor Pass
    r_pass = client.post(
        "/api/audit-passes",
        headers=admin_hdr,
        json={"label": "FY26 Statutory Audit", "valid_days": 5},
    )
    assert r_pass.status_code == 201, r_pass.text
    pass_token = r_pass.json()["token"]
    pass_id = r_pass.json()["id"]

    # Zenith cannot revoke Apex's audit pass
    assert client.delete(f"/api/audit-passes/{pass_id}", headers=zenith_hdr).status_code == 404

    # Guest portal exposes ONLY completed Apex tasks & evidence
    r_portal = client.get(f"/api/audit-portal/{pass_token}")
    assert r_portal.status_code == 200
    portal_tasks = r_portal.json()["tasks"]
    assert len(portal_tasks) >= 1
    assert all(t["status"] == "COMPLETED" for t in portal_tasks)

    doc_id = portal_tasks[0]["documents"][0]["id"]
    assert client.get(f"/api/audit-portal/{pass_token}/documents/{doc_id}/download").status_code == 200

    # Revoking pass immediately blocks guest access
    assert client.delete(f"/api/audit-passes/{pass_id}", headers=admin_hdr).status_code == 204
    assert client.get(f"/api/audit-portal/{pass_token}").status_code == 403


def test_login_rate_limiting_and_change_password(client):
    for _ in range(10):
        r = client.post("/api/auth/login", json={"email": "maker@apexgroup.in", "password": "wrong"})
        assert r.status_code == 401

    r_blocked = client.post("/api/auth/login", json={"email": "maker@apexgroup.in", "password": "wrong"})
    assert r_blocked.status_code == 429

    # Another user can change their password cleanly
    zen_hdr = _login(client, "admin@zenithtech.io")
    r_cp = client.post(
        "/api/auth/change-password",
        headers=zen_hdr,
        json={"current_password": "Password@123", "new_password": "NewStrongPass@456"},
    )
    assert r_cp.status_code == 200
    assert client.post("/api/auth/login", json={"email": "admin@zenithtech.io", "password": "NewStrongPass@456"}).status_code == 200
