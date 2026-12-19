"""Tenant-facing service subscription & portal module catalog routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import User
from app.security import get_current_tenant_user
from app.services.entitlements import get_tenant_services_detail

router = APIRouter(prefix="/api/services", tags=["Portal Services & Subscriptions"])


@router.get("/my-subscriptions")
def my_service_subscriptions(
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Return all portal services annotated with the caller tenant's subscription status."""
    assert user.tenant_id is not None
    return get_tenant_services_detail(db, user.tenant_id)
