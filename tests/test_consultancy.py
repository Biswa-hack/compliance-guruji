"""Tests for Consultancy Services E-Commerce Portal (public catalog, GST quotes, booking, invoice & admin)."""

from __future__ import annotations


def _login(client, email: str, password: str = "Password@123") -> dict[str, str]:
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_public_catalog_filters_and_store_route(client):
    # /store serves the SPA cleanly without login
    page = client.get("/store")
    assert page.status_code == 200
    assert "storefront-public-view" in page.text

    # Catalog loads seeded CA/CMA, Software & Joint offerings
    res = client.get("/api/consultancy/catalog")
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["practice_counts"]["CA_CMA"] >= 8
    assert data["practice_counts"]["SOFTWARE"] >= 6
    assert data["practice_counts"]["JOINT"] >= 2
    assert len(data["categories"]) >= 8
    assert len(data["coupons"]) >= 2

    # Practice filter works
    sw = client.get("/api/consultancy/catalog?practice_area=SOFTWARE").json()
    assert all(s["practice_area"] == "SOFTWARE" for s in sw["services"])

    # Search filter works
    gst = client.get("/api/consultancy/catalog?search=GSTR").json()
    assert len(gst["services"]) >= 1

    # Service detail works by slug and includes related recommendations
    det = client.get("/api/consultancy/services/custom-web-app-saas-mvp")
    assert det.status_code == 200
    detail = det.json()
    assert detail["service"]["practice_area"] == "SOFTWARE"
    assert len(detail["service"]["tiers"]) >= 2
    assert len(detail["related"]) >= 1


def test_cart_quote_gst_split_and_coupon(client):
    services = client.get("/api/consultancy/catalog").json()["services"]
    web_svc = next(s for s in services if s["slug"] == "custom-web-app-saas-mvp")
    cost_svc = next(s for s in services if s["slug"] == "cost-audit-cas4-cost-sheet")

    # Intra-state (seller default = West Bengal) -> CGST + SGST, no IGST
    q_intra = client.post(
        "/api/consultancy/cart/quote",
        json={
            "items": [
                {"service_id": web_svc["id"], "tier_code": "MVP", "quantity": 1},
                {"service_id": cost_svc["id"], "tier_code": "CAS4", "quantity": 1},
            ],
            "coupon_code": "STARTUP15",
            "billing_state": "West Bengal",
        },
    )
    assert q_intra.status_code == 200, q_intra.text
    qi = q_intra.json()
    assert qi["is_intra_state"] is True
    assert qi["subtotal_inr"] == 65000 + 18000
    assert qi["discount_inr"] == round(83000 * 0.15, 2)
    assert qi["cgst_inr"] > 0 and qi["sgst_inr"] > 0 and qi["igst_inr"] == 0
    assert round(qi["taxable_inr"] + qi["cgst_inr"] + qi["sgst_inr"], 2) == qi["total_inr"]

    # Inter-state (Maharashtra) -> IGST only
    q_inter = client.post(
        "/api/consultancy/cart/quote",
        json={
            "items": [{"service_id": cost_svc["id"], "tier_code": "CAS4", "quantity": 1}],
            "coupon_code": "WELCOME10",
            "billing_state": "Maharashtra",
        },
    )
    assert q_inter.status_code == 200
    qe = q_inter.json()
    assert qe["is_intra_state"] is False
    assert qe["cgst_inr"] == 0 and qe["sgst_inr"] == 0 and qe["igst_inr"] > 0
    assert qe["discount_inr"] == 1800.0

    # Invalid coupon returns non-fatal coupon_error during preview
    q_bad = client.post(
        "/api/consultancy/cart/quote",
        json={
            "items": [{"service_id": cost_svc["id"], "quantity": 1}],
            "coupon_code": "BOGUS99",
            "billing_state": "West Bengal",
        },
    )
    assert q_bad.status_code == 200
    assert q_bad.json()["coupon_error"] is not None
    assert q_bad.json()["discount_inr"] == 0


def test_guest_checkout_tracking_security_and_invoice(client):
    services = client.get("/api/consultancy/catalog").json()["services"]
    disc = next(s for s in services if s["slug"] == "free-discovery-consultation")
    web = next(s for s in services if s["slug"] == "custom-web-app-saas-mvp")

    # Free discovery call confirms immediately
    free_res = client.post(
        "/api/consultancy/orders",
        json={
            "items": [{"service_id": disc["id"], "tier_code": "STANDARD", "quantity": 1}],
            "customer_name": "Riya Sen",
            "customer_email": "riya@startup.in",
            "customer_phone": "+91 9000011111",
            "billing_state": "West Bengal",
        },
    )
    assert free_res.status_code == 201, free_res.text
    free_ord = free_res.json()
    assert free_ord["total_inr"] == 0
    assert free_ord["order_status"] == "CONFIRMED"
    assert free_ord["payment_status"] == "PAID"

    # Paid joint booking (INVOICE_BANK)
    ord_res = client.post(
        "/api/consultancy/orders",
        json={
            "items": [{"service_id": web["id"], "tier_code": "MVP", "quantity": 1}],
            "coupon_code": "COMBO2500",
            "customer_name": "Arjun Mehta",
            "customer_email": "arjun@mehtaexports.com",
            "customer_phone": "+91 9888877777",
            "company_name": "Mehta Exports Pvt Ltd",
            "gstin": "27AABCM1234F1Z5",
            "billing_state": "Maharashtra",
            "preferred_date": "2026-12-28",
            "preferred_slot": "11:30 AM - 12:30 PM",
            "project_brief": "Need custom inventory & GST portal.",
            "payment_method": "INVOICE_BANK",
        },
    )
    assert ord_res.status_code == 201, ord_res.text
    order = ord_res.json()
    ref = order["order_ref"]
    assert order["discount_inr"] == 2500.0
    assert order["igst_inr"] > 0
    assert order["assigned_partner"] == "Software Engineering Partner"
    assert order["payment_status"] == "INVOICE_REQUESTED"

    # Tracking with wrong email is rejected
    bad_track = client.get(f"/api/consultancy/orders/track?order_ref={ref}&email=hacker@evil.com")
    assert bad_track.status_code == 404

    # Tracking with correct email works
    ok_track = client.get(f"/api/consultancy/orders/track?order_ref={ref}&email=arjun@mehtaexports.com")
    assert ok_track.status_code == 200
    assert ok_track.json()["order_ref"] == ref

    # Invoice HTML protected unless email or auth matches
    unauth_inv = client.get(f"/api/consultancy/orders/{ref}/invoice")
    assert unauth_inv.status_code == 403

    ok_inv = client.get(f"/api/consultancy/orders/{ref}/invoice?email=arjun@mehtaexports.com")
    assert ok_inv.status_code == 200
    assert "TAX INVOICE" in ok_inv.text
    assert ref in ok_inv.text
    assert "Mehta Exports Pvt Ltd" in ok_inv.text
    assert "IGST" in ok_inv.text


def test_admin_catalog_crud_and_order_workflow(client):
    sa_headers = _login(client, "superadmin@complianceflow.io")

    # Tenant user cannot access admin endpoints
    tenant_headers = _login(client, "admin@apexgroup.in")
    assert client.get("/api/consultancy/admin/overview", headers=tenant_headers).status_code == 403

    # Create new custom category & service
    cat_res = client.post(
        "/api/consultancy/admin/categories",
        headers=sa_headers,
        json={
            "slug": "fema-export-advisory",
            "name": "FEMA & Export Advisory",
            "practice_area": "CA_CMA",
            "icon": "🌐",
            "color": "#0f766e",
        },
    )
    assert cat_res.status_code == 201, cat_res.text
    cat_id = cat_res.json()["id"]

    svc_res = client.post(
        "/api/consultancy/admin/services",
        headers=sa_headers,
        json={
            "sku": "FEMA-01",
            "category_id": cat_id,
            "title": "FEMA ODI / FDI Compliance Pack",
            "tagline": "Complete RBI reporting including FC-GPR and FLA return.",
            "description": "End-to-end FEMA filing support by CA/CMA partner.",
            "practice_area": "CA_CMA",
            "lead_partner": "CA & CMA Partner",
            "billing_model": "FIXED",
            "base_price_inr": 15000,
            "sac_code": "998231",
            "tiers": [
                {"code": "BASIC", "name": "FLA Annual Return", "price_inr": 15000, "turnaround_days": 5, "features": ["RBI filing"]},
                {"code": "FULL", "name": "FC-GPR + Valuation", "price_inr": 35000, "turnaround_days": 10, "features": ["Full filing"]},
            ],
        },
    )
    assert svc_res.status_code == 201, svc_res.text
    svc_id = svc_res.json()["id"]

    # Create coupon
    cp_res = client.post(
        "/api/consultancy/admin/coupons",
        headers=sa_headers,
        json={
            "code": "NEWCAT500",
            "description": "Flat 500 off",
            "discount_type": "FLAT",
            "discount_value": 500,
            "min_order_inr": 5000,
        },
    )
    assert cp_res.status_code == 201

    # Tenant user books the newly added service
    ord_res = client.post(
        "/api/consultancy/orders",
        headers=tenant_headers,
        json={
            "items": [{"service_id": svc_id, "tier_code": "BASIC", "quantity": 1}],
            "coupon_code": "NEWCAT500",
            "customer_name": "Apex Admin",
            "customer_email": "admin@apexgroup.in",
            "customer_phone": "+91 9123456789",
            "billing_state": "West Bengal",
            "payment_method": "ONLINE_DEMO",
        },
    )
    assert ord_res.status_code == 201, ord_res.text
    ord_id = ord_res.json()["id"]
    ref = ord_res.json()["order_ref"]

    # Tenant sees it in /my-orders
    my_ords = client.get("/api/consultancy/my-orders", headers=tenant_headers)
    assert my_ords.status_code == 200
    assert any(o["order_ref"] == ref for o in my_ords.json())

    # Admin updates status, adds meeting link + private internal note + client note
    upd = client.patch(
        f"/api/consultancy/admin/orders/{ord_id}",
        headers=sa_headers,
        json={
            "order_status": "IN_PROGRESS",
            "payment_status": "PAID",
            "meeting_link": "https://meet.google.com/abc-defg-hij",
            "internal_notes": "Check FEMA valuation certificate",
            "event_note": "Kick-off call completed; drafting FC-GPR annexures.",
            "event_client_visible": True,
        },
    )
    assert upd.status_code == 200, upd.text
    assert upd.json()["internal_notes"] == "Check FEMA valuation certificate"

    # Public tracker shows client-visible event and hides internal notes
    tr = client.get(f"/api/consultancy/orders/track?order_ref={ref}&email=admin@apexgroup.in").json()
    assert tr["order_status"] == "IN_PROGRESS"
    assert tr["meeting_link"] == "https://meet.google.com/abc-defg-hij"
    assert "internal_notes" not in tr
    assert any("Kick-off call completed" in ev["note"] for ev in tr["events"])

    # Admin overview reflects the order revenue
    ov = client.get("/api/consultancy/admin/overview", headers=sa_headers).json()
    assert ov["total_orders"] == 1
    assert ov["collected_revenue_inr"] > 0
    assert ov["practice_revenue"]["CA_CMA"] == 15000.0
