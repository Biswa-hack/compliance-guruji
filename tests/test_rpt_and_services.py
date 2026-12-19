"""Tests for modular portal service subscriptions and Listed Company RPT Tracker."""

from __future__ import annotations

from datetime import date, timedelta


def _login(client, email: str, password: str = "Password@123") -> dict[str, str]:
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_portal_service_catalog_and_entitlement_gating(client):
    sa_hdr = _login(client, "superadmin@complianceflow.io")
    apex_hdr = _login(client, "admin@apexgroup.in")
    zenith_hdr = _login(client, "admin@zenithtech.io")

    # 1. Super Admin sees full catalog including upcoming GST & TDS Automation
    catalog = client.get("/api/super-admin/services", headers=sa_hdr)
    assert catalog.status_code == 200, catalog.text
    codes = {s["service_code"]: s["status"] for s in catalog.json()}
    assert codes["COMPLIANCE_TRACKER"] == "ACTIVE"
    assert codes["LISTED_RPT"] == "ACTIVE"
    assert codes["GST_AUTOMATION"] == "COMING_SOON"
    assert codes["TDS_AUTOMATION"] == "COMING_SOON"

    # 2. Apex has LISTED_RPT enabled; Zenith does NOT -> HTTP 403
    assert client.get("/api/rpt/overview", headers=apex_hdr).status_code == 200
    r_denied = client.get("/api/rpt/overview", headers=zenith_hdr)
    assert r_denied.status_code == 403
    assert "not enabled" in r_denied.json()["detail"].lower()

    # 3. Auth /me reports subscribed services accurately
    apex_me = client.get("/api/auth/me", headers=apex_hdr).json()
    zenith_me = client.get("/api/auth/me", headers=zenith_hdr).json()
    assert "LISTED_RPT" in apex_me["subscribed_services"]
    assert "LISTED_RPT" not in zenith_me["subscribed_services"]

    # 4. Super Admin cannot activate a COMING_SOON service (GST_AUTOMATION)
    tenants = client.get("/api/super-admin/tenants", headers=sa_hdr).json()
    zenith_id = next(t["id"] for t in tenants if t["tenant_code"] == "ZENITH")
    r_soon = client.put(
        f"/api/super-admin/tenants/{zenith_id}/services/GST_AUTOMATION",
        headers=sa_hdr,
        json={"is_enabled": True},
    )
    assert r_soon.status_code == 400

    # 5. Super Admin enables LISTED_RPT for Zenith -> Zenith immediately gets access & strict isolation
    r_on = client.put(
        f"/api/super-admin/tenants/{zenith_id}/services/LISTED_RPT",
        headers=sa_hdr,
        json={"is_enabled": True, "plan_tier": "ENTERPRISE"},
    )
    assert r_on.status_code == 200, r_on.text
    assert client.get("/api/rpt/overview", headers=zenith_hdr).status_code == 200

    # Zenith sees ZERO of Apex's related parties or approvals
    assert client.get("/api/rpt/parties", headers=zenith_hdr).json() == []
    assert client.get("/api/rpt/approvals", headers=zenith_hdr).json() == []
    assert len(client.get("/api/rpt/parties", headers=apex_hdr).json()) >= 5


def test_rpt_hierarchy_materiality_workflow_and_non_compliance(client):
    apex_admin = _login(client, "admin@apexgroup.in")
    apex_mgr = _login(client, "manager@apexgroup.in")
    apex_maker = _login(client, "maker@apexgroup.in")
    apex_auditor = _login(client, "auditor@apexgroup.in")

    # 1. Related party ownership tree & cycle protection
    tree = client.get("/api/rpt/parties/tree", headers=apex_admin).json()
    assert any(node["children"] for node in tree)
    root_party = next(n for n in tree if n["children"])
    child_party = next(c for c in root_party["children"] if not c["is_wholly_owned_exempt"])
    r_cycle = client.patch(
        f"/api/rpt/parties/{root_party['id']}",
        headers=apex_admin,
        json={"parent_party_id": child_party["id"]},
    )
    assert r_cycle.status_code == 400
    assert "circular" in r_cycle.json()["detail"].lower()

    # 2. Listed entity materiality thresholds (₹650 Cr turnover -> ₹65 Cr general, ₹32.5 Cr royalty)
    profiles = client.get("/api/rpt/profiles", headers=apex_admin).json()
    listed = next(p for p in profiles if p["is_listed"])
    assert listed["computed_thresholds"]["general_threshold_inr"] == 650_000_000.0
    assert listed["computed_thresholds"]["royalty_threshold_inr"] == 325_000_000.0

    # 3. Omnibus > 1 year rejected per SEBI LODR Reg 23(3)(e)
    cats = {c["code"]: c["id"] for c in client.get("/api/rpt/categories", headers=apex_admin).json()}
    today = date.today()
    r_long = client.post(
        "/api/rpt/approvals",
        headers=apex_admin,
        json={
            "company_id": listed["company_id"],
            "related_party_id": child_party["id"],
            "category_id": cats["PURCHASE_OF_GOODS"],
            "approval_type": "OMNIBUS",
            "nature_description": "Invalid 2-year omnibus request",
            "approved_limit_inr": 10_000_000.0,
            "valid_from": today.isoformat(),
            "valid_to": (today + timedelta(days=500)).isoformat(),
        },
    )
    assert r_long.status_code == 400

    # 4. Create non-OCB + Material RPT and step through full Approval Hierarchy
    r_app = client.post(
        "/api/rpt/approvals",
        headers=apex_admin,
        json={
            "company_id": listed["company_id"],
            "related_party_id": child_party["id"],
            "category_id": cats["PURCHASE_OF_GOODS"],
            "approval_type": "SPECIFIC",
            "nature_description": "Major capital equipment contract",
            "approved_limit_inr": 700_000_000.0,  # > ₹65 Cr -> MATERIAL!
            "is_ordinary_course": False,  # Triggers Board Approval (Sec 188)!
            "is_arms_length": True,
            "valid_from": (today - timedelta(days=5)).isoformat(),
            "valid_to": (today + timedelta(days=90)).isoformat(),
            "submit_immediately": True,
        },
    )
    assert r_app.status_code == 201, r_app.text
    app_data = r_app.json()
    assert app_data["is_material"] is True
    step_codes = [s["level_code"] for s in app_data["steps"]]
    assert step_codes == ["BUSINESS_UNIT", "FINANCE_CFO", "AUDIT_COMMITTEE", "BOARD_OF_DIRECTORS", "SHAREHOLDERS"]

    # Auditor cannot approve steps
    r_aud = client.post(
        f"/api/rpt/approvals/{app_data['id']}/steps/{app_data['steps'][0]['id']}/act",
        headers=apex_auditor,
        json={"action": "APPROVE"},
    )
    assert r_aud.status_code == 403

    # Out-of-order step rejected
    r_ooo = client.post(
        f"/api/rpt/approvals/{app_data['id']}/steps/{app_data['steps'][2]['id']}/act",
        headers=apex_admin,
        json={"action": "APPROVE", "resolution_ref": "AC/RES/1"},
    )
    assert r_ooo.status_code == 400

    # Complete each hierarchy step in order (Audit Committee requires resolution_ref)
    s0, s1, s2, s3, s4 = app_data["steps"]
    assert client.post(f"/api/rpt/approvals/{app_data['id']}/steps/{s0['id']}/act", headers=apex_maker, json={"action": "APPROVE"}).status_code == 200
    assert client.post(f"/api/rpt/approvals/{app_data['id']}/steps/{s1['id']}/act", headers=apex_mgr, json={"action": "APPROVE"}).status_code == 200
    # Missing resolution ref rejected for Audit Committee
    assert client.post(f"/api/rpt/approvals/{app_data['id']}/steps/{s2['id']}/act", headers=apex_mgr, json={"action": "APPROVE"}).status_code == 400
    assert client.post(f"/api/rpt/approvals/{app_data['id']}/steps/{s2['id']}/act", headers=apex_mgr, json={"action": "APPROVE", "resolution_ref": "AC/2026/RES-99"}).status_code == 200
    assert client.post(f"/api/rpt/approvals/{app_data['id']}/steps/{s3['id']}/act", headers=apex_admin, json={"action": "APPROVE", "resolution_ref": "BRD/2026/RES-14"}).status_code == 200
    final_app = client.post(f"/api/rpt/approvals/{app_data['id']}/steps/{s4['id']}/act", headers=apex_admin, json={"action": "APPROVE", "resolution_ref": "EGM/2026/ORD-02"}).json()
    assert final_app["status"] == "ACTIVE"
    assert final_app["ac_resolution_ref"] == "AC/2026/RES-99"
    assert final_app["board_resolution_ref"] == "BRD/2026/RES-14"
    assert final_app["shareholder_resolution_ref"] == "EGM/2026/ORD-02"

    # 5. Record actual transaction exceeding limit -> auto-logs LIMIT_EXCEEDED non-compliance
    r_txn = client.post(
        "/api/rpt/transactions",
        headers=apex_maker,
        json={
            "company_id": listed["company_id"],
            "related_party_id": child_party["id"],
            "category_id": cats["PURCHASE_OF_GOODS"],
            "approval_id": app_data["id"],
            "transaction_date": today.isoformat(),
            "transaction_amount_inr": 750_000_000.0,  # Exceeds ₹70 Cr limit by ₹5 Cr!
            "description": "Milestone billing exceeding sanctioned cap",
        },
    )
    assert r_txn.status_code == 201, r_txn.text
    assert r_txn.json()["compliance_status"] == "NON_COMPLIANT"

    ncs = client.get("/api/rpt/non-compliances", headers=apex_admin).json()
    breach = next(n for n in ncs if n["approval_id"] == app_data["id"] and n["issue_type"] == "LIMIT_EXCEEDED")
    assert breach["severity"] == "CRITICAL"
    assert breach["excess_amount_inr"] == 50_000_000.0

    # 6. Compliance scan & Reg 23(9) Excel/CSV exports
    scan = client.post("/api/rpt/non-compliances/scan", headers=apex_admin)
    assert scan.status_code == 200
    assert client.get("/api/rpt/exports/reg23-9.xlsx", headers=apex_auditor).status_code == 200
    assert client.get("/api/rpt/exports/reg23-9.csv", headers=apex_auditor).status_code == 200
    assert client.get("/api/rpt/exports/non-compliances.xlsx", headers=apex_auditor).status_code == 200
