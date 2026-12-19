"""Consultancy Services E-Commerce Portal API: public storefront, checkout, tracking & admin CRUD."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import (
    ConsultancyCategory,
    ConsultancyCoupon,
    ConsultancyOrder,
    ConsultancyOrderEvent,
    ConsultancyOrderItem,
    ConsultancyService,
    User,
)
from app.schemas import (
    CartQuoteRequest,
    ConsultancyCategoryCreate,
    ConsultancyCategoryUpdate,
    ConsultancyCouponCreate,
    ConsultancyCouponUpdate,
    ConsultancyOrderAdminUpdate,
    ConsultancyOrderCreate,
    ConsultancyOrderEventCreate,
    ConsultancyServiceCreate,
    ConsultancyServiceUpdate,
    ConsultancySettingsUpdate,
)
from app.security import bearer_scheme, decode_token, get_current_user, require_roles
from app.services.audit import record_audit_log
from app.services.consultancy import (
    VALID_BILLING_MODELS,
    VALID_ORDER_STATUSES,
    VALID_PAYMENT_METHODS,
    VALID_PAYMENT_STATUSES,
    VALID_PRACTICE_AREAS,
    calculate_cart_quote,
    ensure_consultancy_catalog,
    ensure_consultancy_settings,
    next_order_ref,
    render_invoice_html,
    serialize_category,
    serialize_coupon,
    serialize_order,
    serialize_service,
    serialize_settings,
    slugify,
)

router = APIRouter(prefix="/api/consultancy", tags=["Consultancy Storefront"])


def _get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    if not credentials or not credentials.credentials:
        return None
    try:
        payload = decode_token(credentials.credentials)
        uid = payload.get("sub")
        if not uid:
            return None
        user = db.get(User, int(uid))
        return user if user and user.is_active else None
    except HTTPException:
        return None


def _load_order_bundle(db: Session, order: ConsultancyOrder, include_internal: bool = False) -> dict:
    items = list(
        db.scalars(
            select(ConsultancyOrderItem)
            .where(ConsultancyOrderItem.order_id == order.id)
            .order_by(ConsultancyOrderItem.id)
        ).all()
    )
    events = list(
        db.scalars(
            select(ConsultancyOrderEvent)
            .where(ConsultancyOrderEvent.order_id == order.id)
            .order_by(ConsultancyOrderEvent.created_at.desc(), ConsultancyOrderEvent.id.desc())
        ).all()
    )
    return serialize_order(order, items, events, include_internal=include_internal)


def _unique_slug(db: Session, model, base_text: str) -> str:
    base = slugify(base_text)
    candidate = base
    n = 2
    while db.scalar(select(model.id).where(model.slug == candidate)) is not None:
        candidate = f"{base}-{n}"
        n += 1
    return candidate


# =============================================================================
# Public Storefront Endpoints (Accessible without login; richer when signed in)
# =============================================================================


@router.get("/catalog")
def get_public_catalog(
    practice_area: str | None = Query(None),
    category: str | None = Query(None),
    billing_model: str | None = Query(None),
    search: str | None = Query(None),
    featured_only: bool = Query(False),
    sort: str = Query("popular"),  # popular | price_asc | price_desc | newest | title
    db: Session = Depends(get_db),
):
    """Return active consultancy categories, filtered services, active coupons hint & store settings."""
    ensure_consultancy_catalog(db)
    cfg = ensure_consultancy_settings(db)

    all_cats = list(
        db.scalars(
            select(ConsultancyCategory)
            .where(ConsultancyCategory.is_active.is_(True), ConsultancyCategory.is_hidden.is_(False))
            .order_by(ConsultancyCategory.sort_order, ConsultancyCategory.id)
        ).all()
    )
    cat_by_id = {c.id: c for c in all_cats}
    cat_by_slug = {c.slug: c for c in all_cats}

    all_active_services = list(
        db.scalars(
            select(ConsultancyService).where(
                ConsultancyService.is_active.is_(True),
                ConsultancyService.is_hidden.is_(False),
            )
        ).all()
    )
    cat_counts: dict[int, int] = defaultdict(int)
    practice_counts: dict[str, int] = {"ALL": 0, "CA_CMA": 0, "SOFTWARE": 0, "JOINT": 0}
    for s in all_active_services:
        if s.category_id in cat_by_id:
            cat_counts[s.category_id] += 1
        practice_counts["ALL"] += 1
        if s.practice_area in practice_counts:
            practice_counts[s.practice_area] += 1

    filtered = [s for s in all_active_services if s.category_id in cat_by_id]
    if practice_area and practice_area.upper() in VALID_PRACTICE_AREAS:
        pa = practice_area.upper()
        filtered = [s for s in filtered if s.practice_area == pa]
    if category:
        target_cat = cat_by_slug.get(category.strip().lower())
        if not target_cat and category.isdigit():
            target_cat = cat_by_id.get(int(category))
        if target_cat:
            filtered = [s for s in filtered if s.category_id == target_cat.id]
        else:
            filtered = []
    if billing_model and billing_model.upper() in VALID_BILLING_MODELS:
        bm = billing_model.upper()
        filtered = [s for s in filtered if s.billing_model == bm]
    if featured_only:
        filtered = [s for s in filtered if s.is_featured]
    if search and search.strip():
        q = search.strip().lower()
        filtered = [
            s
            for s in filtered
            if q in s.title.lower()
            or q in s.tagline.lower()
            or q in s.description.lower()
            or q in s.sku.lower()
            or any(q in str(t).lower() for t in (s.tags or []))
        ]

    if sort == "price_asc":
        filtered.sort(key=lambda s: (s.base_price_inr, s.sort_order))
    elif sort == "price_desc":
        filtered.sort(key=lambda s: (-s.base_price_inr, s.sort_order))
    elif sort == "newest":
        filtered.sort(key=lambda s: s.id, reverse=True)
    elif sort == "title":
        filtered.sort(key=lambda s: s.title.lower())
    else:  # popular
        filtered.sort(key=lambda s: (not s.is_featured, -s.bookings_count, s.sort_order))

    active_coupons = list(
        db.scalars(
            select(ConsultancyCoupon)
            .where(ConsultancyCoupon.is_active.is_(True), ConsultancyCoupon.is_hidden.is_(False))
            .order_by(ConsultancyCoupon.id)
        ).all()
    )

    return {
        "settings": serialize_settings(cfg, public_only=True),
        "practice_counts": practice_counts,
        "categories": [serialize_category(c, cat_counts.get(c.id, 0)) for c in all_cats],
        "services": [serialize_service(s, cat_by_id.get(s.category_id)) for s in filtered],
        "coupons": [
            {
                "code": c.code,
                "description": c.description,
                "discount_type": c.discount_type,
                "discount_value": c.discount_value,
                "min_order_inr": c.min_order_inr,
            }
            for c in active_coupons
        ],
    }


@router.get("/services/{slug_or_id}")
def get_service_detail(slug_or_id: str, db: Session = Depends(get_db)):
    """Return full detail for a single consultancy service plus related recommendations."""
    ensure_consultancy_catalog(db)
    svc: ConsultancyService | None = None
    if slug_or_id.isdigit():
        svc = db.get(ConsultancyService, int(slug_or_id))
    if not svc:
        svc = db.scalar(select(ConsultancyService).where(ConsultancyService.slug == slug_or_id.strip().lower()))
    if not svc or not svc.is_active or svc.is_hidden:
        raise HTTPException(status_code=404, detail="Consultancy service not found.")

    cat = db.get(ConsultancyCategory, svc.category_id)
    related_rows = list(
        db.scalars(
            select(ConsultancyService)
            .where(
                ConsultancyService.is_active.is_(True),
                ConsultancyService.id != svc.id,
                or_(
                    ConsultancyService.category_id == svc.category_id,
                    ConsultancyService.practice_area == svc.practice_area,
                ),
            )
            .order_by(ConsultancyService.bookings_count.desc())
            .limit(3)
        ).all()
    )
    cats_map = {c.id: c for c in db.scalars(select(ConsultancyCategory)).all()}
    return {
        "service": serialize_service(svc, cat),
        "related": [serialize_service(r, cats_map.get(r.category_id)) for r in related_rows],
    }


@router.post("/cart/quote")
def preview_cart_quote(payload: CartQuoteRequest, db: Session = Depends(get_db)):
    """Calculate live cart subtotal, coupon discount, and GST split (CGST/SGST vs IGST)."""
    ensure_consultancy_catalog(db)
    return calculate_cart_quote(
        db,
        items_input=[i.model_dump() for i in payload.items],
        coupon_code=payload.coupon_code,
        billing_state=payload.billing_state,
        strict_coupon=False,
    )


@router.post("/orders", status_code=status.HTTP_201_CREATED)
def create_consultancy_order(
    payload: ConsultancyOrderCreate,
    user: User | None = Depends(_get_optional_user),
    db: Session = Depends(get_db),
):
    """Create a consultancy booking order for either a public visitor or signed-in tenant user."""
    ensure_consultancy_catalog(db)
    quote = calculate_cart_quote(
        db,
        items_input=[i.model_dump() for i in payload.items],
        coupon_code=payload.coupon_code,
        billing_state=payload.billing_state,
        strict_coupon=True,
    )

    method = payload.payment_method.upper()
    if method not in VALID_PAYMENT_METHODS:
        raise HTTPException(status_code=400, detail="Unsupported payment method.")

    if quote["total_inr"] == 0:
        method = "DISCOVERY_FREE"
        pay_status = "PAID"
        order_status = "CONFIRMED"
    elif method == "ONLINE_DEMO":
        pay_status = "PAID"
        order_status = "CONFIRMED"
    else:
        pay_status = "INVOICE_REQUESTED"
        order_status = "PENDING_CONFIRMATION"

    # Determine default lead partner from ordered items
    areas = {it["practice_area"] for it in quote["items"]}
    if "JOINT" in areas or ("CA_CMA" in areas and "SOFTWARE" in areas):
        assigned_partner = "Joint CA/CMA + Tech Team"
    elif "SOFTWARE" in areas:
        assigned_partner = "Software Engineering Partner"
    else:
        assigned_partner = "CA & CMA Partner"

    order_ref = next_order_ref(db)
    order = ConsultancyOrder(
        order_ref=order_ref,
        tenant_id=user.tenant_id if user else None,
        user_id=user.id if user else None,
        customer_name=payload.customer_name.strip(),
        customer_email=payload.customer_email.strip().lower(),
        customer_phone=payload.customer_phone.strip(),
        company_name=payload.company_name.strip() if payload.company_name else None,
        gstin=payload.gstin.strip().upper() if payload.gstin else None,
        billing_state=payload.billing_state.strip(),
        billing_address=payload.billing_address.strip() if payload.billing_address else None,
        preferred_date=payload.preferred_date,
        preferred_slot=payload.preferred_slot.strip() if payload.preferred_slot else None,
        project_brief=payload.project_brief.strip() if payload.project_brief else None,
        subtotal_inr=quote["subtotal_inr"],
        discount_inr=quote["discount_inr"],
        coupon_code=quote["coupon_code"],
        taxable_inr=quote["taxable_inr"],
        cgst_inr=quote["cgst_inr"],
        sgst_inr=quote["sgst_inr"],
        igst_inr=quote["igst_inr"],
        total_inr=quote["total_inr"],
        payment_method=method,
        payment_status=pay_status,
        payment_ref=(payload.payment_ref.strip() if payload.payment_ref else None)
        or (f"DEMO-{order_ref}" if method == "ONLINE_DEMO" else None),
        order_status=order_status,
        assigned_partner=assigned_partner,
    )
    db.add(order)
    db.flush()

    for ln in quote["items"]:
        db.add(
            ConsultancyOrderItem(
                order_id=order.id,
                service_id=ln["service_id"],
                service_sku=ln["service_sku"],
                service_title=ln["service_title"],
                practice_area=ln["practice_area"],
                sac_code=ln["sac_code"],
                tier_code=ln["tier_code"],
                tier_name=ln["tier_name"],
                billing_model=ln["billing_model"],
                unit_price_inr=ln["unit_price_inr"],
                quantity=ln["quantity"],
                line_total_inr=ln["line_total_inr"],
                gst_rate_pct=ln["gst_rate_pct"],
                gst_amount_inr=ln["gst_amount_inr"],
            )
        )
        svc = db.get(ConsultancyService, ln["service_id"])
        if svc:
            svc.bookings_count += int(ln["quantity"])

    if quote["coupon_code"]:
        coupon = db.scalar(
            select(ConsultancyCoupon).where(func.upper(ConsultancyCoupon.code) == quote["coupon_code"])
        )
        if coupon:
            coupon.used_count += 1

    db.add(
        ConsultancyOrderEvent(
            order_id=order.id,
            status=order_status,
            note=(
                f"Booking {order_ref} received via {method.replace('_', ' ')}. "
                f"Assigned to {assigned_partner}."
            ),
            is_client_visible=True,
            created_by_name=payload.customer_name.strip(),
        )
    )
    db.commit()
    db.refresh(order)
    return _load_order_bundle(db, order, include_internal=False)


@router.get("/orders/track")
def track_order(
    order_ref: str = Query(..., min_length=4),
    email: str = Query(..., min_length=4),
    db: Session = Depends(get_db),
):
    """Public order status & timeline lookup verified by both booking ref and customer email."""
    ref_clean = order_ref.strip().upper()
    email_clean = email.strip().lower()
    order = db.scalar(select(ConsultancyOrder).where(func.upper(ConsultancyOrder.order_ref) == ref_clean))
    if not order or order.customer_email.lower() != email_clean:
        raise HTTPException(
            status_code=404,
            detail="No booking found matching that reference number and email address.",
        )
    return _load_order_bundle(db, order, include_internal=False)


@router.get("/orders/{order_ref}/invoice", response_class=HTMLResponse)
def get_order_invoice_html(
    order_ref: str,
    email: str | None = Query(None),
    user: User | None = Depends(_get_optional_user),
    db: Session = Depends(get_db),
):
    """Return printable Tax Invoice / Receipt HTML if caller is Super Admin, order owner, or matches email."""
    ref_clean = order_ref.strip().upper()
    order = db.scalar(select(ConsultancyOrder).where(func.upper(ConsultancyOrder.order_ref) == ref_clean))
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")

    authorized = False
    if user:
        if user.role == "SUPER_ADMIN":
            authorized = True
        elif user.id == order.user_id:
            authorized = True
        elif user.tenant_id is not None and user.tenant_id == order.tenant_id:
            authorized = True
    if not authorized and email and email.strip().lower() == order.customer_email.lower():
        authorized = True
    if not authorized:
        raise HTTPException(status_code=403, detail="Provide the booking email address or sign in to view this invoice.")

    cfg = ensure_consultancy_settings(db)
    items = list(
        db.scalars(
            select(ConsultancyOrderItem)
            .where(ConsultancyOrderItem.order_id == order.id)
            .order_by(ConsultancyOrderItem.id)
        ).all()
    )
    return HTMLResponse(content=render_invoice_html(order, items, cfg))


# =============================================================================
# Authenticated User Bookings
# =============================================================================


@router.get("/my-orders")
def list_my_orders(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Return consultancy bookings placed by the signed-in user or their tenant."""
    if user.role == "SUPER_ADMIN":
        rows = list(db.scalars(select(ConsultancyOrder).order_by(ConsultancyOrder.created_at.desc())).all())
    else:
        conds = [ConsultancyOrder.user_id == user.id, func.lower(ConsultancyOrder.customer_email) == user.email.lower()]
        if user.tenant_id is not None:
            conds.append(ConsultancyOrder.tenant_id == user.tenant_id)
        rows = list(
            db.scalars(select(ConsultancyOrder).where(or_(*conds)).order_by(ConsultancyOrder.created_at.desc())).all()
        )
    return [_load_order_bundle(db, o, include_internal=(user.role == "SUPER_ADMIN")) for o in rows]


# =============================================================================
# Super Admin Console: Analytics, Catalog CRUD, Categories, Coupons & Orders
# =============================================================================


@router.get("/admin/overview")
def admin_store_overview(
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Return revenue, order counts, practice-area split, and top booked services."""
    ensure_consultancy_catalog(db)
    orders = list(db.scalars(select(ConsultancyOrder)).all())
    non_cancelled = [o for o in orders if o.order_status != "CANCELLED"]
    total_revenue = round(sum(float(o.total_inr) for o in non_cancelled if o.payment_status in {"PAID", "PARTIAL"}), 2)
    pipeline_value = round(sum(float(o.total_inr) for o in non_cancelled), 2)

    all_items = list(db.scalars(select(ConsultancyOrderItem)).all())
    active_order_ids = {o.id for o in non_cancelled}
    area_revenue: dict[str, float] = {"CA_CMA": 0.0, "SOFTWARE": 0.0, "JOINT": 0.0}
    area_bookings: dict[str, int] = {"CA_CMA": 0, "SOFTWARE": 0, "JOINT": 0}
    for it in all_items:
        if it.order_id not in active_order_ids:
            continue
        pa = it.practice_area if it.practice_area in area_revenue else "CA_CMA"
        area_revenue[pa] = round(area_revenue[pa] + float(it.line_total_inr), 2)
        area_bookings[pa] += it.quantity

    top_services = list(
        db.scalars(
            select(ConsultancyService)
            .where(ConsultancyService.is_active.is_(True))
            .order_by(ConsultancyService.bookings_count.desc())
            .limit(6)
        ).all()
    )

    return {
        "total_orders": len(orders),
        "pending_orders": sum(1 for o in orders if o.order_status == "PENDING_CONFIRMATION"),
        "active_orders": sum(1 for o in orders if o.order_status in {"CONFIRMED", "IN_PROGRESS", "AWAITING_DOCS"}),
        "completed_orders": sum(1 for o in orders if o.order_status == "COMPLETED"),
        "cancelled_orders": sum(1 for o in orders if o.order_status == "CANCELLED"),
        "collected_revenue_inr": total_revenue,
        "pipeline_value_inr": pipeline_value,
        "total_services": db.scalar(select(func.count(ConsultancyService.id))) or 0,
        "active_services": db.scalar(select(func.count(ConsultancyService.id)).where(ConsultancyService.is_active.is_(True))) or 0,
        "total_categories": db.scalar(select(func.count(ConsultancyCategory.id))) or 0,
        "active_coupons": db.scalar(select(func.count(ConsultancyCoupon.id)).where(ConsultancyCoupon.is_active.is_(True))) or 0,
        "practice_revenue": area_revenue,
        "practice_bookings": area_bookings,
        "top_services": [
            {
                "id": s.id,
                "sku": s.sku,
                "title": s.title,
                "practice_area": s.practice_area,
                "bookings_count": s.bookings_count,
                "base_price_inr": s.base_price_inr,
            }
            for s in top_services
        ],
    }


@router.get("/admin/settings")
def admin_get_settings(
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    cfg = ensure_consultancy_settings(db)
    return serialize_settings(cfg, public_only=False)


@router.put("/admin/settings")
def admin_update_settings(
    payload: ConsultancySettingsUpdate,
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    cfg = ensure_consultancy_settings(db)
    updates = payload.model_dump(exclude_unset=True)
    for k, v in updates.items():
        if v is not None:
            setattr(cfg, k, v.strip() if isinstance(v, str) else v)
    cfg.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(cfg)
    return serialize_settings(cfg, public_only=False)


@router.get("/admin/categories")
def admin_list_categories(
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    ensure_consultancy_catalog(db)
    cats = list(db.scalars(select(ConsultancyCategory).order_by(ConsultancyCategory.sort_order, ConsultancyCategory.id)).all())
    counts: dict[int, int] = defaultdict(int)
    for cid in db.scalars(select(ConsultancyService.category_id)).all():
        counts[cid] += 1
    return [serialize_category(c, counts.get(c.id, 0)) for c in cats]


@router.post("/admin/categories", status_code=status.HTTP_201_CREATED)
def admin_create_category(
    payload: ConsultancyCategoryCreate,
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    pa = payload.practice_area.upper()
    if pa not in VALID_PRACTICE_AREAS:
        raise HTTPException(status_code=400, detail="practice_area must be CA_CMA, SOFTWARE, or JOINT.")
    slug = slugify(payload.slug or payload.name)
    if db.scalar(select(ConsultancyCategory.id).where(ConsultancyCategory.slug == slug)):
        raise HTTPException(status_code=400, detail=f"Category slug '{slug}' already exists.")
    cat = ConsultancyCategory(
        slug=slug,
        name=payload.name.strip(),
        description=payload.description.strip() if payload.description else None,
        practice_area=pa,
        icon=payload.icon.strip() or "💼",
        color=payload.color.strip() or "#4f46e5",
        sort_order=payload.sort_order,
        is_active=payload.is_active,
    )
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return serialize_category(cat, 0)


@router.patch("/admin/categories/{category_id}")
def admin_update_category(
    category_id: int,
    payload: ConsultancyCategoryUpdate,
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    cat = db.get(ConsultancyCategory, category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found.")
    updates = payload.model_dump(exclude_unset=True)
    if "practice_area" in updates and updates["practice_area"]:
        pa = updates["practice_area"].upper()
        if pa not in VALID_PRACTICE_AREAS:
            raise HTTPException(status_code=400, detail="Invalid practice_area.")
        updates["practice_area"] = pa
    for k, v in updates.items():
        setattr(cat, k, v.strip() if isinstance(v, str) else v)
    db.commit()
    db.refresh(cat)
    count = db.scalar(select(func.count(ConsultancyService.id)).where(ConsultancyService.category_id == cat.id)) or 0
    return serialize_category(cat, count)


@router.delete("/admin/categories/{category_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_category(
    category_id: int,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Hide a consultancy category instead of deleting it (preserved for audit trail)."""
    cat = db.get(ConsultancyCategory, category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found.")
    cat.is_hidden = True
    cat.is_active = False
    cat.hidden_at = datetime.now(timezone.utc)
    cat.hidden_by = admin.id
    record_audit_log(
        db,
        tenant_id=None,
        user_id=admin.id,
        entity_type="ConsultancyCategory",
        entity_id=cat.id,
        action="HIDE",
        old_value={"is_hidden": False, "slug": cat.slug},
        new_value={"is_hidden": True, "is_active": False},
    )
    db.commit()


@router.post("/admin/categories/{category_id}/restore")
def admin_restore_category(
    category_id: int,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Restore a hidden consultancy category."""
    cat = db.get(ConsultancyCategory, category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found.")
    cat.is_hidden = False
    cat.is_active = True
    cat.hidden_at = None
    cat.hidden_by = None
    cat.hidden_reason = None
    record_audit_log(
        db,
        tenant_id=None,
        user_id=admin.id,
        entity_type="ConsultancyCategory",
        entity_id=cat.id,
        action="RESTORE",
        old_value={"is_hidden": True},
        new_value={"is_hidden": False, "is_active": True},
    )
    db.commit()
    db.refresh(cat)
    count = db.scalar(select(func.count(ConsultancyService.id)).where(ConsultancyService.category_id == cat.id, ConsultancyService.is_hidden.is_(False))) or 0
    return serialize_category(cat, count)


@router.get("/admin/services")
def admin_list_services(
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    ensure_consultancy_catalog(db)
    cats = {c.id: c for c in db.scalars(select(ConsultancyCategory)).all()}
    rows = list(db.scalars(select(ConsultancyService).order_by(ConsultancyService.sort_order, ConsultancyService.id)).all())
    return [serialize_service(s, cats.get(s.category_id)) for s in rows]


@router.post("/admin/services", status_code=status.HTTP_201_CREATED)
def admin_create_service(
    payload: ConsultancyServiceCreate,
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    sku = payload.sku.strip().upper()
    if db.scalar(select(ConsultancyService.id).where(ConsultancyService.sku == sku)):
        raise HTTPException(status_code=400, detail=f"SKU '{sku}' already exists.")
    cat = db.get(ConsultancyCategory, payload.category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="Selected category not found.")
    pa = payload.practice_area.upper()
    if pa not in VALID_PRACTICE_AREAS:
        raise HTTPException(status_code=400, detail="practice_area must be CA_CMA, SOFTWARE, or JOINT.")
    bm = payload.billing_model.upper()
    if bm not in VALID_BILLING_MODELS:
        raise HTTPException(status_code=400, detail="Invalid billing_model.")

    slug = _unique_slug(db, ConsultancyService, payload.slug or payload.title)
    tiers_json = [
        {**t.model_dump(), "code": t.code.strip().upper()}
        for t in payload.tiers
    ]
    svc = ConsultancyService(
        sku=sku,
        slug=slug,
        category_id=cat.id,
        title=payload.title.strip(),
        tagline=payload.tagline.strip(),
        description=payload.description.strip(),
        practice_area=pa,
        lead_partner=payload.lead_partner.strip(),
        billing_model=bm,
        base_price_inr=payload.base_price_inr,
        mrp_price_inr=payload.mrp_price_inr,
        gst_rate_pct=payload.gst_rate_pct,
        sac_code=payload.sac_code.strip(),
        turnaround_days=payload.turnaround_days,
        deliverables=[x.strip() for x in payload.deliverables if x.strip()],
        required_docs=[x.strip() for x in payload.required_docs if x.strip()],
        highlights=[x.strip() for x in payload.highlights if x.strip()],
        tiers=tiers_json,
        tags=[x.strip().lower() for x in payload.tags if x.strip()],
        has_discovery_call=payload.has_discovery_call,
        is_featured=payload.is_featured,
        is_popular=payload.is_popular,
        is_active=payload.is_active,
        sort_order=payload.sort_order,
    )
    db.add(svc)
    db.commit()
    db.refresh(svc)
    return serialize_service(svc, cat)


@router.patch("/admin/services/{service_id}")
def admin_update_service(
    service_id: int,
    payload: ConsultancyServiceUpdate,
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    svc = db.get(ConsultancyService, service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found.")
    updates = payload.model_dump(exclude_unset=True)
    if "category_id" in updates and updates["category_id"] is not None:
        if not db.get(ConsultancyCategory, updates["category_id"]):
            raise HTTPException(status_code=404, detail="Category not found.")
    if "practice_area" in updates and updates["practice_area"]:
        pa = updates["practice_area"].upper()
        if pa not in VALID_PRACTICE_AREAS:
            raise HTTPException(status_code=400, detail="Invalid practice_area.")
        updates["practice_area"] = pa
    if "billing_model" in updates and updates["billing_model"]:
        bm = updates["billing_model"].upper()
        if bm not in VALID_BILLING_MODELS:
            raise HTTPException(status_code=400, detail="Invalid billing_model.")
        updates["billing_model"] = bm
    if "tiers" in updates and updates["tiers"] is not None:
        updates["tiers"] = [{**t, "code": str(t["code"]).strip().upper()} for t in updates["tiers"]]
    for list_field in ("deliverables", "required_docs", "highlights"):
        if list_field in updates and updates[list_field] is not None:
            updates[list_field] = [str(x).strip() for x in updates[list_field] if str(x).strip()]
    if "tags" in updates and updates["tags"] is not None:
        updates["tags"] = [str(x).strip().lower() for x in updates["tags"] if str(x).strip()]

    for k, v in updates.items():
        setattr(svc, k, v.strip() if isinstance(v, str) else v)
    svc.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(svc)
    cat = db.get(ConsultancyCategory, svc.category_id)
    return serialize_service(svc, cat)


@router.delete("/admin/services/{service_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_service(
    service_id: int,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Hide a consultancy service instead of deleting it (preserved for audit trail)."""
    svc = db.get(ConsultancyService, service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found.")
    svc.is_hidden = True
    svc.is_active = False
    svc.hidden_at = datetime.now(timezone.utc)
    svc.hidden_by = admin.id
    record_audit_log(
        db,
        tenant_id=None,
        user_id=admin.id,
        entity_type="ConsultancyService",
        entity_id=svc.id,
        action="HIDE",
        old_value={"is_hidden": False, "sku": svc.sku},
        new_value={"is_hidden": True, "is_active": False},
    )
    db.commit()


@router.post("/admin/services/{service_id}/restore")
def admin_restore_service(
    service_id: int,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Restore a hidden consultancy service."""
    svc = db.get(ConsultancyService, service_id)
    if not svc:
        raise HTTPException(status_code=404, detail="Service not found.")
    svc.is_hidden = False
    svc.is_active = True
    svc.hidden_at = None
    svc.hidden_by = None
    svc.hidden_reason = None
    record_audit_log(
        db,
        tenant_id=None,
        user_id=admin.id,
        entity_type="ConsultancyService",
        entity_id=svc.id,
        action="RESTORE",
        old_value={"is_hidden": True},
        new_value={"is_hidden": False, "is_active": True},
    )
    db.commit()
    db.refresh(svc)
    cat = db.get(ConsultancyCategory, svc.category_id)
    return serialize_service(svc, cat)


@router.get("/admin/coupons")
def admin_list_coupons(
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    ensure_consultancy_catalog(db)
    rows = list(db.scalars(select(ConsultancyCoupon).order_by(ConsultancyCoupon.id.desc())).all())
    return [serialize_coupon(c) for c in rows]


@router.post("/admin/coupons", status_code=status.HTTP_201_CREATED)
def admin_create_coupon(
    payload: ConsultancyCouponCreate,
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    code = payload.code.strip().upper()
    if db.scalar(select(ConsultancyCoupon.id).where(func.upper(ConsultancyCoupon.code) == code)):
        raise HTTPException(status_code=400, detail=f"Coupon '{code}' already exists.")
    dtype = payload.discount_type.upper()
    if dtype not in {"PERCENT", "FLAT"}:
        raise HTTPException(status_code=400, detail="discount_type must be PERCENT or FLAT.")
    if dtype == "PERCENT" and payload.discount_value > 100:
        raise HTTPException(status_code=400, detail="Percentage discount cannot exceed 100%.")
    c = ConsultancyCoupon(
        code=code,
        description=payload.description.strip(),
        discount_type=dtype,
        discount_value=payload.discount_value,
        min_order_inr=payload.min_order_inr,
        max_discount_inr=payload.max_discount_inr,
        usage_limit=payload.usage_limit,
        valid_until=payload.valid_until,
        is_active=payload.is_active,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    return serialize_coupon(c)


@router.patch("/admin/coupons/{coupon_id}")
def admin_update_coupon(
    coupon_id: int,
    payload: ConsultancyCouponUpdate,
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    c = db.get(ConsultancyCoupon, coupon_id)
    if not c:
        raise HTTPException(status_code=404, detail="Coupon not found.")
    updates = payload.model_dump(exclude_unset=True)
    if "discount_type" in updates and updates["discount_type"]:
        dtype = updates["discount_type"].upper()
        if dtype not in {"PERCENT", "FLAT"}:
            raise HTTPException(status_code=400, detail="Invalid discount_type.")
        updates["discount_type"] = dtype
    for k, v in updates.items():
        setattr(c, k, v.strip() if isinstance(v, str) else v)
    db.commit()
    db.refresh(c)
    return serialize_coupon(c)


@router.delete("/admin/coupons/{coupon_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_delete_coupon(
    coupon_id: int,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Hide a promotional coupon instead of deleting it (preserved for audit trail)."""
    c = db.get(ConsultancyCoupon, coupon_id)
    if not c:
        raise HTTPException(status_code=404, detail="Coupon not found.")
    c.is_hidden = True
    c.is_active = False
    c.hidden_at = datetime.now(timezone.utc)
    c.hidden_by = admin.id
    record_audit_log(
        db,
        tenant_id=None,
        user_id=admin.id,
        entity_type="ConsultancyCoupon",
        entity_id=c.id,
        action="HIDE",
        old_value={"is_hidden": False, "code": c.code},
        new_value={"is_hidden": True, "is_active": False},
    )
    db.commit()


@router.post("/admin/coupons/{coupon_id}/restore")
def admin_restore_coupon(
    coupon_id: int,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    """Restore a hidden promotional coupon."""
    c = db.get(ConsultancyCoupon, coupon_id)
    if not c:
        raise HTTPException(status_code=404, detail="Coupon not found.")
    c.is_hidden = False
    c.is_active = True
    c.hidden_at = None
    c.hidden_by = None
    c.hidden_reason = None
    record_audit_log(
        db,
        tenant_id=None,
        user_id=admin.id,
        entity_type="ConsultancyCoupon",
        entity_id=c.id,
        action="RESTORE",
        old_value={"is_hidden": True},
        new_value={"is_hidden": False, "is_active": True},
    )
    db.commit()
    db.refresh(c)
    return serialize_coupon(c)


@router.get("/admin/orders")
def admin_list_orders(
    order_status: str | None = Query(None),
    payment_status: str | None = Query(None),
    search: str | None = Query(None),
    _admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    stmt = select(ConsultancyOrder).order_by(ConsultancyOrder.created_at.desc())
    if order_status and order_status.upper() in VALID_ORDER_STATUSES:
        stmt = stmt.where(ConsultancyOrder.order_status == order_status.upper())
    if payment_status and payment_status.upper() in VALID_PAYMENT_STATUSES:
        stmt = stmt.where(ConsultancyOrder.payment_status == payment_status.upper())
    rows = list(db.scalars(stmt).all())
    if search and search.strip():
        q = search.strip().lower()
        rows = [
            o
            for o in rows
            if q in o.order_ref.lower()
            or q in o.customer_name.lower()
            or q in o.customer_email.lower()
            or q in (o.company_name or "").lower()
            or q in (o.customer_phone or "").lower()
        ]
    return [_load_order_bundle(db, o, include_internal=True) for o in rows]


@router.patch("/admin/orders/{order_id}")
def admin_update_order(
    order_id: int,
    payload: ConsultancyOrderAdminUpdate,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    order = db.get(ConsultancyOrder, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")

    old_status = order.order_status
    old_pay = order.payment_status
    updates = payload.model_dump(exclude_unset=True)
    event_note = updates.pop("event_note", None)
    event_vis = updates.pop("event_client_visible", True)

    if "order_status" in updates and updates["order_status"]:
        st = updates["order_status"].upper()
        if st not in VALID_ORDER_STATUSES:
            raise HTTPException(status_code=400, detail="Invalid order_status.")
        order.order_status = st
    if "payment_status" in updates and updates["payment_status"]:
        ps = updates["payment_status"].upper()
        if ps not in VALID_PAYMENT_STATUSES:
            raise HTTPException(status_code=400, detail="Invalid payment_status.")
        order.payment_status = ps

    for f in ("payment_ref", "assigned_partner", "meeting_link", "scheduled_at", "internal_notes", "client_notes"):
        if f in updates:
            val = updates[f]
            setattr(order, f, val.strip() if isinstance(val, str) and val.strip() else (None if val == "" else val))

    order.updated_at = datetime.now(timezone.utc)

    auto_bits: list[str] = []
    if order.order_status != old_status:
        auto_bits.append(f"Order status changed from {old_status} to {order.order_status}")
    if order.payment_status != old_pay:
        auto_bits.append(f"Payment status changed from {old_pay} to {order.payment_status}")

    final_note = (event_note or "").strip() or (". ".join(auto_bits) + "." if auto_bits else "")
    if final_note:
        db.add(
            ConsultancyOrderEvent(
                order_id=order.id,
                status=order.order_status,
                note=final_note,
                is_client_visible=bool(event_vis),
                created_by_name=admin.full_name,
            )
        )
    db.commit()
    db.refresh(order)
    return _load_order_bundle(db, order, include_internal=True)


@router.post("/admin/orders/{order_id}/events", status_code=status.HTTP_201_CREATED)
def admin_add_order_event(
    order_id: int,
    payload: ConsultancyOrderEventCreate,
    admin: User = Depends(require_roles("SUPER_ADMIN")),
    db: Session = Depends(get_db),
):
    order = db.get(ConsultancyOrder, order_id)
    if not order:
        raise HTTPException(status_code=404, detail="Order not found.")
    st = (payload.status or order.order_status).upper()
    db.add(
        ConsultancyOrderEvent(
            order_id=order.id,
            status=st,
            note=payload.note.strip(),
            is_client_visible=payload.is_client_visible,
            created_by_name=admin.full_name,
        )
    )
    order.updated_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(order)
    return _load_order_bundle(db, order, include_internal=True)
