"""Database engine, session factory, and multi-tenant RLS context helpers."""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    """Base class for all SQLAlchemy ORM models."""


def _ensure_sqlite_parent(db_url: str) -> None:
    if not db_url.startswith("sqlite:///"):
        return
    raw_path = db_url.replace("sqlite:///", "", 1)
    if raw_path == ":memory:":
        return
    Path(raw_path).parent.mkdir(parents=True, exist_ok=True)


def create_app_engine(db_url: str | None = None):
    """Create a configured SQLAlchemy engine for SQLite or PostgreSQL."""
    url = db_url or settings.database_url
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+psycopg2://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+psycopg2://", 1)
    _ensure_sqlite_parent(url)
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)

    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


engine = create_app_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def set_postgres_tenant_context(db: Session, tenant_id: int | None, is_super_admin: bool = False) -> None:
    """Bind PostgreSQL session GUCs used by Row-Level Security (RLS) policies."""
    if db.bind is None or db.bind.dialect.name != "postgresql":
        return
    db.execute(
        text("SELECT set_config('app.current_tenant_id', :tid, true), set_config('app.is_super_admin', :sa, true)"),
        {"tid": "" if tenant_id is None else str(tenant_id), "sa": "true" if is_super_admin else "false"},
    )


def get_db() -> Generator[Session, None, None]:
    """Yield a database session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _install_sqlite_immutability_triggers(conn, table_names: set[str]) -> None:
    """Install SQLite triggers preventing deletion of records and tampering with audit logs."""
    if conn.dialect.name != "sqlite":
        return
    if "audit_logs" in table_names:
        conn.execute(
            text(
                """
                CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_update
                BEFORE UPDATE ON audit_logs
                BEGIN
                    SELECT RAISE(ABORT, 'Audit logs are immutable and cannot be modified.');
                END;
                """
            )
        )
        conn.execute(
            text(
                """
                CREATE TRIGGER IF NOT EXISTS trg_audit_logs_no_delete
                BEFORE DELETE ON audit_logs
                BEGIN
                    SELECT RAISE(ABORT, 'Audit logs are immutable and cannot be deleted.');
                END;
                """
            )
        )
    for tbl in sorted(table_names):
        if tbl == "audit_logs" or tbl == "alembic_version":
            continue
        conn.execute(
            text(
                f"""
                CREATE TRIGGER IF NOT EXISTS trg_{tbl}_no_delete
                BEFORE DELETE ON "{tbl}"
                BEGIN
                    SELECT RAISE(ABORT, 'Records cannot be deleted; hide or archive them instead.');
                END;
                """
            )
        )


def _backfill_audit_hash_chain(conn) -> None:
    """If upgrading a legacy DB with blank audit_logs hashes, compute initial hash chain once."""
    from app.services.audit import GENESIS_HASH, compute_audit_hash

    rows = conn.execute(
        text(
            "SELECT id, tenant_id, user_id, entity_type, entity_id, action, old_value, new_value, ip_address, created_at, prev_hash, entry_hash "
            "FROM audit_logs ORDER BY id ASC"
        )
    ).mappings().all()
    if not rows or all(r["entry_hash"] for r in rows):
        return
    # Drop update trigger temporarily only if backfilling legacy unhashed rows
    if conn.dialect.name == "sqlite":
        conn.execute(text("DROP TRIGGER IF EXISTS trg_audit_logs_no_update"))
    import json
    from datetime import datetime

    tips: dict[int | None, str] = {}
    for r in rows:
        tid = r["tenant_id"]
        prev_h = tips.get(tid, GENESIS_HASH)
        old_v = json.loads(r["old_value"]) if isinstance(r["old_value"], str) else r["old_value"]
        new_v = json.loads(r["new_value"]) if isinstance(r["new_value"], str) else r["new_value"]
        created_raw = r["created_at"]
        created_dt = (
            datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
            if isinstance(created_raw, str)
            else created_raw
        )
        new_h = compute_audit_hash(
            prev_hash=prev_h,
            tenant_id=tid,
            user_id=r["user_id"],
            entity_type=r["entity_type"],
            entity_id=r["entity_id"],
            action=r["action"],
            old_value=old_v,
            new_value=new_v,
            ip_address=r["ip_address"],
            created_at=created_dt,
        )
        if not r["entry_hash"]:
            conn.execute(
                text("UPDATE audit_logs SET prev_hash = :p, entry_hash = :h WHERE id = :id"),
                {"p": prev_h, "h": new_h, "id": r["id"]},
            )
            tips[tid] = new_h
        else:
            tips[tid] = str(r["entry_hash"])


def init_db() -> None:
    """Create all database tables if they do not exist, apply additive migrations, and enforce immutability."""
    from app import models  # noqa: F401
    from app.services.audit import install_audit_and_immutability_listeners

    install_audit_and_immutability_listeners()
    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    additive_columns: list[tuple[str, str, str]] = [
        ("users", "employee_nature", "VARCHAR(80)"),
        ("users", "token_version", "INTEGER NOT NULL DEFAULT 1"),
        ("users", "must_change_password", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("users", "password_changed_at", "DATETIME"),
        ("tenants", "brand_color", "VARCHAR(20) NOT NULL DEFAULT '#4f46e5'"),
        ("tenants", "logo_data_url", "TEXT"),
        ("tenants", "email_footer_text", "TEXT"),
        ("tenants", "due_soon_days", "INTEGER NOT NULL DEFAULT 5"),
        ("tenants", "stat_critical_days", "INTEGER NOT NULL DEFAULT 2"),
        ("tenants", "skip_saturdays", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("tenants", "webhook_url", "VARCHAR(500)"),
        ("compliances", "checklist_template", "JSON NOT NULL DEFAULT '[]'"),
        ("compliances", "extended_due_date", "DATE"),
        ("compliances", "extension_circular_ref", "VARCHAR(250)"),
        ("compliance_tasks", "version", "INTEGER NOT NULL DEFAULT 1"),
        ("compliance_tasks", "checklist_items", "JSON NOT NULL DEFAULT '[]'"),
        ("compliance_tasks", "last_rejection_reason", "TEXT"),
        ("compliance_tasks", "extended_due_date", "DATE"),
        ("compliance_tasks", "extension_circular_ref", "VARCHAR(250)"),
        ("audit_logs", "ip_address", "VARCHAR(64)"),
        ("audit_logs", "prev_hash", "VARCHAR(64) NOT NULL DEFAULT '0000000000000000000000000000000000000000000000000000000000000000'"),
        ("audit_logs", "entry_hash", "VARCHAR(64) NOT NULL DEFAULT ''"),
        ("task_documents", "is_hidden", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("task_documents", "hidden_at", "DATETIME"),
        ("task_documents", "hidden_by", "INTEGER"),
        ("task_documents", "hidden_reason", "TEXT"),
        ("task_assignments", "is_hidden", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("task_assignments", "hidden_at", "DATETIME"),
        ("task_assignments", "hidden_by", "INTEGER"),
        ("task_assignments", "hidden_reason", "TEXT"),
        ("holidays", "is_hidden", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("holidays", "hidden_at", "DATETIME"),
        ("holidays", "hidden_by", "INTEGER"),
        ("holidays", "hidden_reason", "TEXT"),
        ("rpt_approval_levels", "is_hidden", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("rpt_approval_levels", "hidden_at", "DATETIME"),
        ("rpt_approval_levels", "hidden_by", "INTEGER"),
        ("rpt_approval_levels", "hidden_reason", "TEXT"),
        ("rpt_approval_steps", "is_hidden", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("rpt_approval_steps", "hidden_at", "DATETIME"),
        ("rpt_approval_steps", "hidden_by", "INTEGER"),
        ("rpt_approval_steps", "hidden_reason", "TEXT"),
        ("consultancy_categories", "is_hidden", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("consultancy_categories", "hidden_at", "DATETIME"),
        ("consultancy_categories", "hidden_by", "INTEGER"),
        ("consultancy_categories", "hidden_reason", "TEXT"),
        ("consultancy_services", "is_hidden", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("consultancy_services", "hidden_at", "DATETIME"),
        ("consultancy_services", "hidden_by", "INTEGER"),
        ("consultancy_services", "hidden_reason", "TEXT"),
        ("consultancy_coupons", "is_hidden", "BOOLEAN NOT NULL DEFAULT FALSE"),
        ("consultancy_coupons", "hidden_at", "DATETIME"),
        ("consultancy_coupons", "hidden_by", "INTEGER"),
        ("consultancy_coupons", "hidden_reason", "TEXT"),
    ]
    with engine.begin() as conn:
        for tbl, col_name, col_def in additive_columns:
            if tbl not in existing_tables:
                continue
            cols = {col["name"] for col in inspector.get_columns(tbl)}
            if col_name not in cols:
                conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN {col_name} {col_def}"))
        if "audit_logs" in existing_tables:
            _backfill_audit_hash_chain(conn)
        _install_sqlite_immutability_triggers(conn, existing_tables)
