"""FastAPI application entry point, lifespan scheduler, and static SPA hosting."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.config import BASE_DIR, settings
from app.database import SessionLocal, init_db
from app.services.audit import reset_audit_context, set_audit_context
from app.routers import (
    auth,
    compliances,
    consultancy,
    documents,
    enterprise,
    hierarchy,
    reports,
    rpt,
    services,
    super_admin,
    tasks,
    users,
)
from app.seed import seed_initial_data
from app.services.consultancy import ensure_consultancy_catalog
from app.services.govt_master import sync_system_compliances
from app.services.reminders import run_reminder_engine

STATIC_DIR = BASE_DIR / "static"


def _scheduled_reminder_job(slot: str) -> None:
    db = SessionLocal()
    try:
        run_reminder_engine(db, period_slot=slot)
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize DB tables, seed demo data, and run daily escalation scheduler."""
    settings.storage_root.mkdir(parents=True, exist_ok=True)
    init_db()
    with SessionLocal() as db:
        seed_initial_data(db)
        sync_system_compliances(db)
        db.commit()
        ensure_consultancy_catalog(db)

    scheduler: BackgroundScheduler | None = None
    if settings.scheduler_enabled:
        scheduler = BackgroundScheduler()
        scheduler.add_job(
            _scheduled_reminder_job,
            "cron",
            args=["MORNING"],
            hour=settings.reminder_morning_hour,
            minute=settings.reminder_morning_minute,
            id="daily_morning_reminders",
            replace_existing=True,
        )
        scheduler.add_job(
            _scheduled_reminder_job,
            "cron",
            args=["AFTERNOON"],
            hour=settings.reminder_afternoon_hour,
            minute=settings.reminder_afternoon_minute,
            id="daily_afternoon_critical_reminders",
            replace_existing=True,
        )
        scheduler.start()

    try:
        yield
    finally:
        if scheduler and scheduler.running:
            scheduler.shutdown(wait=False)


app = FastAPI(
    title=settings.app_name,
    version="3.0.0",
    description="Multi-Tenant Self-Hosted Compliance Management SaaS Platform",
    lifespan=lifespan,
)


@app.middleware("http")
async def audit_request_context_middleware(request: Request, call_next):
    """Capture client IP in audit context and reset cleanly after each request."""
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    client_ip = forwarded or (request.client.host if request.client else "unknown")
    tokens = set_audit_context(user_id=None, tenant_id=None, ip_address=client_ip)
    try:
        return await call_next(request)
    finally:
        reset_audit_context(tokens)

app.include_router(auth.router)
app.include_router(super_admin.router)
app.include_router(hierarchy.router)
app.include_router(users.router)
app.include_router(compliances.router)
app.include_router(tasks.router)
app.include_router(documents.router)
app.include_router(reports.router)
app.include_router(services.router)
app.include_router(rpt.router)
app.include_router(enterprise.router)
app.include_router(consultancy.router)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/health", tags=["Health"])
def health_check():
    """Health check endpoint for container orchestration and reverse proxies."""
    return {"status": "ok", "app": settings.app_name, "version": "3.0.0"}


@app.get("/", include_in_schema=False)
@app.get("/store", include_in_schema=False)
def serve_spa():
    """Serve the single-page web application."""
    index_path = STATIC_DIR / "index.html"
    if index_path.exists():
        return FileResponse(str(index_path))
    return {"message": f"{settings.app_name} API is running. Visit /docs for OpenAPI documentation."}
