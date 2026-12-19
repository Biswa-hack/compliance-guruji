"""Tests verifying tamper-evident audit logs, no-delete soft-hide, edit logging, strong passwords, and email-only reset."""

from __future__ import annotations

import re

import pytest
from sqlalchemy import select, text

from app.database import SessionLocal, engine
from app.models import AuditLog, ComplianceTask, Holiday, TaskDocument, User
from app.services import reminders
from app.services.storage import resolve_document_path


def _login(client, email: str, password: str = "Password@123") -> dict[str, str]:
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_audit_log_hash_chain_and_tamper_protection(client):
    admin_hdr = _login(client, "admin@apexgroup.in")
    sa_hdr = _login(client, "superadmin@complianceflow.io")

    # Verify tenant audit chain is intact out-of-the-box
    r_ver = client.get("/api/reports/audit-logs/verify", headers=admin_hdr)
    assert r_ver.status_code == 200, r_ver.text
    assert r_ver.json()["intact"] is True
    assert r_ver.json()["total_checked"] > 0

    # Verify platform audit chain is intact
    r_pver = client.get("/api/super-admin/audit-logs/verify", headers=sa_hdr)
    assert r_pver.status_code == 200, r_pver.text
    assert r_pver.json()["intact"] is True

    # Any edit (even without explicit record_audit_log in endpoint) MUST produce an edit log with old/new diff
    users = client.get("/api/users", headers=admin_hdr).json()
    maker = next(u for u in users if u["email"] == "maker@apexgroup.in")
    r_upd = client.patch(
        f"/api/users/{maker['id']}",
        headers=admin_hdr,
        json={"employee_nature": "Senior Compliance Executive"},
    )
    assert r_upd.status_code == 200, r_upd.text

    logs = client.get("/api/reports/audit-logs?limit=50", headers=admin_hdr).json()
    edit_entry = next(
        (
            l
            for l in logs
            if l["entity_type"] == "User"
            and l["entity_id"] == maker["id"]
            and l["new_value"]
            and l["new_value"].get("employee_nature") == "Senior Compliance Executive"
        ),
        None,
    )
    assert edit_entry is not None, "Expected automatic edit log entry with old/new diff for User update"
    assert edit_entry["ip_address"] is not None
    assert edit_entry["entry_hash"] and len(edit_entry["entry_hash"]) == 64

    # Sensitive fields must NEVER leak in audit logs
    for entry in logs:
        combined = f"{entry.get('old_value') or ''} {entry.get('new_value') or ''}"
        assert "$2b$" not in combined
        assert "Password@123" not in combined

    # Hash chain remains intact after edits
    assert client.get("/api/reports/audit-logs/verify", headers=admin_hdr).json()["intact"] is True

    # Database-level triggers MUST block UPDATE and DELETE on audit_logs
    with pytest.raises(Exception):
        with engine.begin() as conn:
            conn.execute(text("UPDATE audit_logs SET action = 'TAMPERED' WHERE id = 1"))

    with pytest.raises(Exception):
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM audit_logs WHERE id = 1"))

    # Database-level trigger MUST block DELETE on business tables
    with pytest.raises(Exception):
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM compliance_tasks WHERE id = 1"))

    # ORM session.delete MUST be blocked
    with SessionLocal() as db:
        task = db.scalar(select(ComplianceTask).limit(1))
        assert task is not None
        db.delete(task)
        with pytest.raises(ValueError, match="deletion is disabled"):
            db.flush()
        db.rollback()


def test_nothing_deleted_only_hidden_and_restorable(client):
    admin_hdr = _login(client, "admin@apexgroup.in")
    maker_hdr = _login(client, "maker@apexgroup.in")
    auditor_hdr = _login(client, "auditor@apexgroup.in")

    # 1. Document upload -> hide (DELETE route) -> preserved on disk & DB -> restore
    tasks = client.get("/api/tasks", headers=maker_hdr).json()
    open_task = next(t for t in tasks if t["status"] == "PENDING")
    r_up = client.post(
        f"/api/tasks/{open_task['id']}/documents",
        headers=maker_hdr,
        data={"doc_type": "WORKING_SHEET"},
        files={"file": ("workings.pdf", b"%PDF-1.4\n%keep forever\n", "application/pdf")},
    )
    assert r_up.status_code == 201, r_up.text
    doc_id = r_up.json()["id"]

    with SessionLocal() as db:
        doc_row = db.get(TaskDocument, doc_id)
        assert doc_row is not None
        file_path = resolve_document_path(doc_row.storage_path)
        assert file_path.exists()

    # Calling DELETE hides the document instead of deleting row or file
    r_hide = client.delete(f"/api/documents/{doc_id}", headers=admin_hdr)
    assert r_hide.status_code == 200
    assert r_hide.json()["is_hidden"] is True
    assert r_hide.json()["deleted"] is False

    # Row AND file still exist!
    with SessionLocal() as db:
        doc_row = db.get(TaskDocument, doc_id)
        assert doc_row is not None
        assert doc_row.is_hidden is True
        assert resolve_document_path(doc_row.storage_path).exists()

    # Hidden document does not appear in active task documents
    refreshed = client.get(f"/api/tasks/{open_task['id']}", headers=admin_hdr).json()
    assert all(d["id"] != doc_id for d in refreshed["documents"])
    # Auditor cannot download hidden document
    assert client.get(f"/api/documents/{doc_id}/download", headers=auditor_hdr).status_code == 404

    # Restoring brings it right back
    r_rest = client.post(f"/api/documents/{doc_id}/restore", headers=admin_hdr)
    assert r_rest.status_code == 200
    refreshed2 = client.get(f"/api/tasks/{open_task['id']}", headers=admin_hdr).json()
    assert any(d["id"] == doc_id for d in refreshed2["documents"])

    # 2. Holiday create -> hide -> hidden from default list -> visible with include_hidden -> restore
    r_hol = client.post(
        "/api/settings/holidays",
        headers=admin_hdr,
        json={"holiday_date": "2026-12-29", "name": "Annual Audit Day", "state": "West Bengal"},
    )
    assert r_hol.status_code == 201
    hol_id = r_hol.json()["id"]
    assert client.delete(f"/api/settings/holidays/{hol_id}", headers=admin_hdr).status_code == 204

    with SessionLocal() as db:
        h = db.get(Holiday, hol_id)
        assert h is not None and h.is_hidden is True

    default_hols = client.get("/api/settings/holidays", headers=admin_hdr).json()
    assert all(h["id"] != hol_id for h in default_hols)
    all_hols = client.get("/api/settings/holidays?include_hidden=true", headers=admin_hdr).json()
    assert any(h["id"] == hol_id and h["is_hidden"] is True for h in all_hols)

    assert client.post(f"/api/settings/holidays/{hol_id}/restore", headers=admin_hdr).status_code == 200
    after_restore = client.get("/api/settings/holidays", headers=admin_hdr).json()
    assert any(h["id"] == hol_id for h in after_restore)


def test_password_strength_session_revocation_and_email_only_reset(client, monkeypatch):
    sent_emails: list[dict] = []

    def _capture_email(to_email, cc_emails, subject, html_body, db=None):
        sent_emails.append({"to": to_email, "subject": subject, "body": html_body})
        return "SENT", None

    monkeypatch.setattr(reminders, "_dispatch_smtp_or_preview", _capture_email)

    # Weak password rejected on change-password
    old_hdr = _login(client, "admin@zenithtech.io")
    assert (
        client.post(
            "/api/auth/change-password",
            headers=old_hdr,
            json={"current_password": "Password@123", "new_password": "password"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/auth/change-password",
            headers=old_hdr,
            json={"current_password": "Password@123", "new_password": "lowercaseonly123"},
        ).status_code
        == 400
    )

    # Reusing current password rejected
    assert (
        client.post(
            "/api/auth/change-password",
            headers=old_hdr,
            json={"current_password": "Password@123", "new_password": "Password@123"},
        ).status_code
        == 400
    )

    # Strong password change succeeds and IMMEDIATELY revokes the old JWT
    r_cp = client.post(
        "/api/auth/change-password",
        headers=old_hdr,
        json={"current_password": "Password@123", "new_password": "ZenithStrong@2026"},
    )
    assert r_cp.status_code == 200, r_cp.text
    new_token = r_cp.json()["access_token"]
    assert client.get("/api/auth/me", headers=old_hdr).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {new_token}"}).status_code == 200

    # Password reset request: NO enumeration & NO secret returned in HTTP response
    r_missing = client.post("/api/auth/password-reset/request", json={"email": "nobody@example.com"})
    r_real = client.post("/api/auth/password-reset/request", json={"email": "admin@zenithtech.io"})
    assert r_missing.status_code == 200
    assert r_real.status_code == 200
    assert r_missing.json() == r_real.json()
    assert "dev_otp" not in r_real.json()
    assert "reset_token" not in r_real.json()

    # Reset email WAS dispatched strictly to user's email (masked in EmailLog)
    reset_mail = next(m for m in sent_emails if "Password Reset Request" in m["subject"])
    assert reset_mail["to"] == "admin@zenithtech.io"
    token_match = re.search(r"\?reset=([A-Za-z0-9_-]+)", reset_mail["body"])
    otp_match = re.search(r">(\d{6})<", reset_mail["body"])
    assert token_match and otp_match
    reset_token = token_match.group(1)
    otp_code = otp_match.group(1)

    # Confirm EmailLog does NOT contain raw token or OTP
    logs = client.get("/api/reports/email-logs", headers={"Authorization": f"Bearer {new_token}"}).json()
    reset_log = next(l for l in logs if l["escalation_tier"] == "PASSWORD_RESET")
    assert reset_token not in reset_log["body_preview"]
    assert otp_code not in reset_log["body_preview"]

    # Confirm reset via emailed link token sets strong password & invalidates old JWT + token is single-use
    r_conf = client.post(
        "/api/auth/password-reset/confirm",
        json={"reset_token": reset_token, "new_password": "EmailReset@999"},
    )
    assert r_conf.status_code == 200, r_conf.text
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {new_token}"}).status_code == 401
    assert (
        client.post(
            "/api/auth/password-reset/confirm",
            json={"reset_token": reset_token, "new_password": "AnotherStrong@888"},
        ).status_code
        == 400
    )

    # Old password no longer works; new reset password works
    assert client.post("/api/auth/login", json={"email": "admin@zenithtech.io", "password": "ZenithStrong@2026"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "admin@zenithtech.io", "password": "EmailReset@999"}).status_code == 200
