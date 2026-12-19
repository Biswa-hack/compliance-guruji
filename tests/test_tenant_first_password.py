"""Tests for first-time tenant admin password ownership & forced reset flow."""

from __future__ import annotations

import re

from sqlalchemy import select

from app.database import SessionLocal
from app.models import EmailLog
from app.services import reminders


def _login(client, email: str, password: str = "Password@123"):
    return client.post("/api/auth/login", json={"email": email, "password": password})


def _auth_hdr(client, email: str, password: str = "Password@123") -> dict[str, str]:
    res = _login(client, email, password)
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _extract_reset_token(body_html: str) -> str:
    m = re.search(r"reset=([A-Za-z0-9_\-]+)", body_html)
    assert m, f"Reset token not found in email body: {body_html}"
    return m.group(1)


def test_passwordless_tenant_onboarding_sends_setup_email_and_hides_secrets(client, monkeypatch):
    sent: list[dict[str, str]] = []

    def _capture(to_email, cc_emails, subject, html_body, db=None):
        sent.append({"to": to_email, "subject": subject, "body": html_body})
        return "SENT", None

    monkeypatch.setattr(reminders, "_dispatch_smtp_or_preview", _capture)
    sa_hdr = _auth_hdr(client, "superadmin@complianceflow.io")

    res = client.post(
        "/api/super-admin/tenants",
        headers=sa_hdr,
        json={
            "tenant_code": "KAVYA",
            "organization_name": "Kavya Exports LLP",
            "subdomain": "kavya",
            "admin_full_name": "Kavya Sharma",
            "admin_email": "owner@kavyaexports.in",
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["admin_must_change_password"] is True
    assert body["password_setup_email_sent"] is True
    assert "reset_token" not in body and "otp" not in body and "password" not in body

    assert len(sent) == 1
    assert sent[0]["to"] == "owner@kavyaexports.in"
    assert "24 hours" in sent[0]["body"]
    assert "Set My Password" in sent[0]["body"]
    reset_token = _extract_reset_token(sent[0]["body"])

    # EmailLog stores a redacted preview so even admins cannot extract the token
    with SessionLocal() as db:
        mail = db.scalar(
            select(EmailLog)
            .where(EmailLog.recipient_email == "owner@kavyaexports.in")
            .order_by(EmailLog.id.desc())
        )
        assert mail is not None
        assert reset_token not in mail.body_preview

    # Tenant sets their own strong password via reset link -> clears must_change_password
    conf = client.post(
        "/api/auth/password-reset/confirm",
        json={"reset_token": reset_token, "new_password": "KavyaOwn@2026!"},
    )
    assert conf.status_code == 200, conf.text

    login_res = _login(client, "owner@kavyaexports.in", "KavyaOwn@2026!")
    assert login_res.status_code == 200, login_res.text
    assert login_res.json()["user"]["must_change_password"] is False

    # Super Admin list reflects setup completed
    tenants = client.get("/api/super-admin/tenants", headers=sa_hdr).json()
    kavya = next(t for t in tenants if t["tenant_code"] == "KAVYA")
    assert kavya["admin_must_change_password"] is False
    assert kavya["admin_email"] == "owner@kavyaexports.in"


def test_temp_password_forces_change_on_first_login_and_resend_reset_rbac(client):
    sa_hdr = _auth_hdr(client, "superadmin@complianceflow.io")

    res = client.post(
        "/api/super-admin/tenants",
        headers=sa_hdr,
        json={
            "tenant_code": "NOVA",
            "organization_name": "Nova Systems Pvt Ltd",
            "subdomain": "nova",
            "admin_full_name": "Nova Admin",
            "admin_email": "ceo@novasys.in",
            "admin_password": "TempInit@2026!",
            "send_password_setup_email": False,
            "force_password_reset_on_first_login": True,
        },
    )
    assert res.status_code == 201, res.text
    tenant_id = res.json()["id"]
    assert res.json()["admin_must_change_password"] is True
    assert res.json()["password_setup_email_sent"] is False

    # First login flags must_change_password=True
    first_login = _login(client, "ceo@novasys.in", "TempInit@2026!")
    assert first_login.status_code == 200
    assert first_login.json()["user"]["must_change_password"] is True
    first_hdr = {"Authorization": f"Bearer {first_login.json()['access_token']}"}

    # Tenant cannot reuse temp password
    same_res = client.post(
        "/api/auth/change-password",
        headers=first_hdr,
        json={"current_password": "TempInit@2026!", "new_password": "TempInit@2026!"},
    )
    assert same_res.status_code == 400

    # Tenant sets their own password -> clears flag and revokes old token
    chg = client.post(
        "/api/auth/change-password",
        headers=first_hdr,
        json={"current_password": "TempInit@2026!", "new_password": "NovaPrivate#99"},
    )
    assert chg.status_code == 200, chg.text
    new_hdr = {"Authorization": f"Bearer {chg.json()['access_token']}"}

    assert client.get("/api/auth/me", headers=first_hdr).status_code == 401
    me = client.get("/api/auth/me", headers=new_hdr)
    assert me.status_code == 200
    assert me.json()["must_change_password"] is False

    # Tenant user cannot trigger send-admin-reset; Super Admin can
    assert client.post(f"/api/super-admin/tenants/{tenant_id}/send-admin-reset", headers=new_hdr).status_code == 403
    resend = client.post(f"/api/super-admin/tenants/{tenant_id}/send-admin-reset", headers=sa_hdr)
    assert resend.status_code == 200, resend.text
    assert resend.json()["admin_email"] == "ceo@novasys.in"
