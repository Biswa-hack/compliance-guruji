"""Tamper-evident hash-chained audit logging, automatic edit tracking, and no-delete enforcement."""

from __future__ import annotations

import hashlib
import json
import threading
from contextvars import ContextVar, Token
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any

from sqlalchemy import event, func, insert, inspect, select
from sqlalchemy.orm import Session

from app.models import AuditLog, RptDocument, TaskDocument, utcnow

GENESIS_HASH = "0" * 64
_HASH_CHAIN_LOCK = threading.Lock()

# Request-scoped actor metadata populated by auth/middleware
_AUDIT_USER_ID: ContextVar[int | None] = ContextVar("audit_user_id", default=None)
_AUDIT_TENANT_ID: ContextVar[int | None] = ContextVar("audit_tenant_id", default=None)
_AUDIT_IP: ContextVar[str | None] = ContextVar("audit_ip", default=None)

# Fields whose values must NEVER appear in plaintext in any audit log
_REDACTED_FIELDS = {
    "password",
    "password_hash",
    "smtp_password",
    "current_password",
    "new_password",
    "admin_password",
    "code_hash",
    "token_hash",
    "otp_hash",
    "otp_code",
    "token",
    "invite_token",
    "secret",
    "secret_key",
}

# Internal bookkeeping models skipped from automatic ORM diff logging
# (auth/security events for these are logged explicitly without secrets)
_AUTO_AUDIT_SKIP_TABLES = {
    "audit_logs",
    "otp_codes",
    "password_reset_tokens",
    "email_logs",
}

# Columns ignored as noise when calculating update diffs
_NOISE_COLUMNS = {"updated_at"}


def set_audit_context(
    *,
    user_id: int | None = None,
    tenant_id: int | None = None,
    ip_address: str | None = None,
) -> dict[str, Token]:
    """Bind request actor metadata to context variables for automatic audit logging."""
    tokens: dict[str, Token] = {}
    if user_id is not None:
        tokens["user_id"] = _AUDIT_USER_ID.set(user_id)
    if tenant_id is not None:
        tokens["tenant_id"] = _AUDIT_TENANT_ID.set(tenant_id)
    if ip_address is not None:
        tokens["ip_address"] = _AUDIT_IP.set(ip_address)
    return tokens


def reset_audit_context(tokens: dict[str, Token]) -> None:
    """Restore previous request audit context variables."""
    if "user_id" in tokens:
        _AUDIT_USER_ID.reset(tokens["user_id"])
    if "tenant_id" in tokens:
        _AUDIT_TENANT_ID.reset(tokens["tenant_id"])
    if "ip_address" in tokens:
        _AUDIT_IP.reset(tokens["ip_address"])


def get_audit_context() -> dict[str, Any]:
    """Return current actor metadata from context variables."""
    return {
        "user_id": _AUDIT_USER_ID.get(),
        "tenant_id": _AUDIT_TENANT_ID.get(),
        "ip_address": _AUDIT_IP.get(),
    }


def _json_safe(value: Any, *, key: str | None = None) -> Any:
    """Convert arbitrary ORM values into deterministic JSON-serializable structures with secret redaction."""
    if key and key.lower() in _REDACTED_FIELDS:
        return "[REDACTED]" if value not in (None, "") else None
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, datetime):
        return _canonical_timestamp(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {str(k): _json_safe(v, key=str(k)) for k, v in sorted(value.items(), key=lambda x: str(x[0]))}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    return str(value)


def _canonical_timestamp(dt: datetime | None) -> str:
    if dt is None:
        dt = utcnow()
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def compute_audit_hash(
    *,
    prev_hash: str,
    tenant_id: int | None,
    user_id: int | None,
    entity_type: str,
    entity_id: int,
    action: str,
    old_value: dict[str, Any] | None,
    new_value: dict[str, Any] | None,
    ip_address: str | None,
    created_at: datetime,
) -> str:
    """Compute a deterministic SHA-256 hash linking an audit record to the prior entry."""
    payload = {
        "prev_hash": prev_hash or GENESIS_HASH,
        "tenant_id": tenant_id,
        "user_id": user_id,
        "entity_type": entity_type,
        "entity_id": int(entity_id),
        "action": action,
        "old_value": _json_safe(old_value) if old_value is not None else None,
        "new_value": _json_safe(new_value) if new_value is not None else None,
        "ip_address": ip_address,
        "created_at": _canonical_timestamp(created_at),
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _get_last_chain_hash(connection, tenant_id: int | None) -> str:
    """Fetch the latest entry_hash for the given tenant scope (or platform scope when None)."""
    tbl = AuditLog.__table__
    cond = tbl.c.tenant_id.is_(None) if tenant_id is None else (tbl.c.tenant_id == tenant_id)
    row = connection.execute(
        select(tbl.c.entry_hash).where(cond).order_by(tbl.c.id.desc()).limit(1)
    ).first()
    if row and row[0]:
        return str(row[0])
    return GENESIS_HASH


def _next_chain_pair(
    session: Session,
    connection,
    *,
    tenant_id: int | None,
    user_id: int | None,
    entity_type: str,
    entity_id: int,
    action: str,
    old_value: dict[str, Any] | None,
    new_value: dict[str, Any] | None,
    ip_address: str | None,
    created_at: datetime,
) -> tuple[str, str]:
    chain_cache: dict[int | None, str] = session.info.setdefault("_audit_chain_tip", {})
    if tenant_id in chain_cache:
        prev_hash = chain_cache[tenant_id]
    else:
        prev_hash = _get_last_chain_hash(connection, tenant_id)
    entry_hash = compute_audit_hash(
        prev_hash=prev_hash,
        tenant_id=tenant_id,
        user_id=user_id,
        entity_type=entity_type,
        entity_id=entity_id,
        action=action,
        old_value=old_value,
        new_value=new_value,
        ip_address=ip_address,
        created_at=created_at,
    )
    chain_cache[tenant_id] = entry_hash
    return prev_hash, entry_hash


def _insert_chained_audit_row(
    session: Session,
    connection,
    *,
    tenant_id: int | None,
    user_id: int | None,
    entity_type: str,
    entity_id: int,
    action: str,
    old_value: dict[str, Any] | None,
    new_value: dict[str, Any] | None,
    ip_address: str | None,
    created_at: datetime | None = None,
) -> None:
    safe_old = _json_safe(old_value) if old_value is not None else None
    safe_new = _json_safe(new_value) if new_value is not None else None
    ts = created_at or utcnow()
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    else:
        ts = ts.astimezone(timezone.utc)
    with _HASH_CHAIN_LOCK:
        prev_hash = _get_last_chain_hash(connection, tenant_id)
        entry_hash = compute_audit_hash(
            prev_hash=prev_hash,
            tenant_id=tenant_id,
            user_id=user_id,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            old_value=safe_old,
            new_value=safe_new,
            ip_address=ip_address,
            created_at=ts,
        )
        connection.execute(
            insert(AuditLog.__table__).values(
                tenant_id=tenant_id,
                user_id=user_id,
                entity_type=entity_type,
                entity_id=int(entity_id),
                action=action,
                old_value=safe_old,
                new_value=safe_new,
                ip_address=ip_address,
                prev_hash=prev_hash,
                entry_hash=entry_hash,
                created_at=ts,
            )
        )


def record_audit_log(
    db: Session,
    *,
    tenant_id: int | None,
    user_id: int | None,
    entity_type: str,
    entity_id: int,
    action: str,
    old_value: dict[str, Any] | None = None,
    new_value: dict[str, Any] | None = None,
    ip_address: str | None = None,
) -> AuditLog:
    """Append an immutable, redacted, SHA-256 hash-chained audit log entry."""
    ctx = get_audit_context()
    resolved_ip = ip_address if ip_address is not None else ctx["ip_address"]
    resolved_user = user_id if user_id is not None else ctx["user_id"]
    safe_old = _json_safe(old_value) if old_value is not None else None
    safe_new = _json_safe(new_value) if new_value is not None else None
    ts = utcnow()

    entry = AuditLog(
        tenant_id=tenant_id,
        user_id=resolved_user,
        entity_type=entity_type,
        entity_id=int(entity_id),
        action=action,
        old_value=safe_old,
        new_value=safe_new,
        ip_address=resolved_ip,
        prev_hash=GENESIS_HASH,
        entry_hash="",
        created_at=ts,
    )
    # Mark explicit entry so automatic ORM diff logger avoids duplicating identical edit metadata
    explicit_keys: set[tuple[str, int]] = db.info.setdefault("_explicit_audit_keys", set())
    explicit_keys.add((entity_type, int(entity_id)))
    db.add(entry)
    return entry


def verify_audit_log_chain(db: Session, *, tenant_id: int | None) -> dict[str, Any]:
    """Verify cryptographic integrity of the hash-chained audit trail for a scope."""
    stmt = select(AuditLog).order_by(AuditLog.id.asc())
    if tenant_id is None:
        stmt = stmt.where(AuditLog.tenant_id.is_(None))
    else:
        stmt = stmt.where(AuditLog.tenant_id == tenant_id)
    rows = list(db.scalars(stmt).all())

    expected_prev = GENESIS_HASH
    issues: list[dict[str, Any]] = []
    for row in rows:
        recomputed = compute_audit_hash(
            prev_hash=row.prev_hash or GENESIS_HASH,
            tenant_id=row.tenant_id,
            user_id=row.user_id,
            entity_type=row.entity_type,
            entity_id=row.entity_id,
            action=row.action,
            old_value=row.old_value,
            new_value=row.new_value,
            ip_address=row.ip_address,
            created_at=row.created_at,
        )
        if row.prev_hash != expected_prev:
            issues.append(
                {
                    "audit_id": row.id,
                    "error": "PREV_HASH_MISMATCH",
                    "expected_prev_hash": expected_prev,
                    "actual_prev_hash": row.prev_hash,
                }
            )
        if row.entry_hash != recomputed:
            issues.append(
                {
                    "audit_id": row.id,
                    "error": "ENTRY_HASH_TAMPERED",
                    "expected_hash": recomputed,
                    "actual_hash": row.entry_hash,
                }
            )
        expected_prev = row.entry_hash or expected_prev

    return {
        "intact": len(issues) == 0,
        "scope": "PLATFORM" if tenant_id is None else f"TENANT:{tenant_id}",
        "total_checked": len(rows),
        "broken_count": len(issues),
        "latest_hash": expected_prev if rows else GENESIS_HASH,
        "issues": issues[:20],
    }


def _collect_object_diff(obj: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    state = inspect(obj)
    old_vals: dict[str, Any] = {}
    new_vals: dict[str, Any] = {}
    for attr in state.mapper.column_attrs:
        col_name = attr.key
        if col_name in _NOISE_COLUMNS:
            continue
        hist = state.attrs[col_name].history
        if not hist.has_changes():
            continue
        before = hist.deleted[0] if hist.deleted else None
        after = hist.added[0] if hist.added else getattr(obj, col_name, None)
        if before == after:
            continue
        old_vals[col_name] = _json_safe(before, key=col_name)
        new_vals[col_name] = _json_safe(after, key=col_name)
    return old_vals, new_vals


def _collect_insert_snapshot(obj: Any) -> dict[str, Any]:
    state = inspect(obj)
    snap: dict[str, Any] = {}
    for attr in state.mapper.column_attrs:
        col_name = attr.key
        if col_name in _NOISE_COLUMNS:
            continue
        snap[col_name] = _json_safe(getattr(obj, col_name, None), key=col_name)
    return snap


def _infer_tenant_id(obj: Any, ctx_tenant_id: int | None) -> int | None:
    if hasattr(obj, "tenant_id"):
        return getattr(obj, "tenant_id", None)
    if obj.__class__.__name__ == "Tenant":
        return getattr(obj, "id", None)
    return ctx_tenant_id


def _on_before_flush(session: Session, _flush_context, _instances) -> None:
    # 1. Hard deletion is strictly prohibited across the entire application.
    if session.deleted:
        names = sorted({obj.__class__.__name__ for obj in session.deleted})
        raise ValueError(
            f"Data deletion is disabled ({', '.join(names)}). Records can only be hidden or archived, never deleted."
        )

    if session.info.get("_audit_hook_disabled"):
        return

    ctx = get_audit_context()
    pending_inserts: list[Any] = session.info.setdefault("_pending_auto_inserts", [])
    pending_updates: list[tuple[str, int, int | None, str, dict[str, Any], dict[str, Any]]] = (
        session.info.setdefault("_pending_auto_updates", [])
    )

    for obj in list(session.new):
        if isinstance(obj, AuditLog):
            continue
        tbl = getattr(obj, "__tablename__", "")
        if tbl in _AUTO_AUDIT_SKIP_TABLES:
            continue
        pending_inserts.append(obj)

    for obj in list(session.dirty):
        if isinstance(obj, AuditLog):
            # Also block in-session mutation of existing AuditLog rows!
            raise ValueError("AuditLog entries are immutable and cannot be modified.")
        tbl = getattr(obj, "__tablename__", "")
        if tbl in _AUTO_AUDIT_SKIP_TABLES:
            continue
        if not session.is_modified(obj, include_collections=False):
            continue
        old_vals, new_vals = _collect_object_diff(obj)
        if not new_vals:
            continue
        obj_id = getattr(obj, "id", None)
        if obj_id is None:
            continue
        action = "EDIT"
        if "is_hidden" in new_vals:
            action = "HIDE" if new_vals["is_hidden"] else "RESTORE"
        elif "is_revoked" in new_vals and new_vals["is_revoked"] is True:
            action = "REVOKE"
        elif "password_hash" in new_vals:
            action = "PASSWORD_CHANGE"
        pending_updates.append(
            (
                obj.__class__.__name__,
                int(obj_id),
                _infer_tenant_id(obj, ctx["tenant_id"]),
                action,
                old_vals,
                new_vals,
            )
        )


def _on_before_insert_audit_log(_mapper, connection, target: AuditLog) -> None:
    """Guarantee every AuditLog ORM insert gets a valid prev_hash and entry_hash before hitting DB."""
    ts = target.created_at or utcnow()
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    else:
        ts = ts.astimezone(timezone.utc)
    target.created_at = ts
    target.old_value = _json_safe(target.old_value) if target.old_value is not None else None
    target.new_value = _json_safe(target.new_value) if target.new_value is not None else None
    with _HASH_CHAIN_LOCK:
        # Read latest hash from DB for this tenant scope (or platform scope when None)
        tbl = AuditLog.__table__
        cond = tbl.c.tenant_id.is_(None) if target.tenant_id is None else (tbl.c.tenant_id == target.tenant_id)
        row = connection.execute(
            select(tbl.c.entry_hash).where(cond).order_by(tbl.c.id.desc()).limit(1)
        ).first()
        prev_hash = str(row[0]) if (row and row[0]) else GENESIS_HASH
        target.prev_hash = prev_hash
        target.entry_hash = compute_audit_hash(
            prev_hash=prev_hash,
            tenant_id=target.tenant_id,
            user_id=target.user_id,
            entity_type=target.entity_type,
            entity_id=target.entity_id,
            action=target.action,
            old_value=target.old_value,
            new_value=target.new_value,
            ip_address=target.ip_address,
            created_at=ts,
        )


def _on_after_flush(session: Session, _flush_context) -> None:
    if session.info.get("_audit_hook_disabled"):
        session.info.pop("_pending_auto_inserts", None)
        session.info.pop("_pending_auto_updates", None)
        session.info.pop("_explicit_audit_keys", None)
        return

    pending_inserts: list[Any] = session.info.pop("_pending_auto_inserts", [])
    pending_updates: list[tuple[str, int, int | None, str, dict[str, Any], dict[str, Any]]] = (
        session.info.pop("_pending_auto_updates", [])
    )
    explicit_keys: set[tuple[str, int]] = session.info.pop("_explicit_audit_keys", set())

    if not pending_inserts and not pending_updates:
        return

    ctx = get_audit_context()
    conn = session.connection()

    for obj in pending_inserts:
        entity_type = obj.__class__.__name__
        entity_id = getattr(obj, "id", None)
        if entity_id is None:
            continue
        eid = int(entity_id)
        if (entity_type, eid) in explicit_keys:
            continue
        _insert_chained_audit_row(
            session,
            conn,
            tenant_id=_infer_tenant_id(obj, ctx["tenant_id"]),
            user_id=ctx["user_id"],
            entity_type=entity_type,
            entity_id=eid,
            action="CREATE",
            old_value=None,
            new_value=_collect_insert_snapshot(obj),
            ip_address=ctx["ip_address"],
        )

    for entity_type, eid, tenant_id, action, old_vals, new_vals in pending_updates:
        if (entity_type, eid) in explicit_keys:
            continue
        _insert_chained_audit_row(
            session,
            conn,
            tenant_id=tenant_id,
            user_id=ctx["user_id"],
            entity_type=entity_type,
            entity_id=eid,
            action=action,
            old_value=old_vals,
            new_value=new_vals,
            ip_address=ctx["ip_address"],
        )


def _on_after_transaction_end(session: Session, _transaction) -> None:
    session.info.pop("_audit_chain_tip", None)
    session.info.pop("_pending_auto_inserts", None)
    session.info.pop("_pending_auto_updates", None)
    session.info.pop("_explicit_audit_keys", None)


_LISTENERS_INSTALLED = False


def install_audit_and_immutability_listeners() -> None:
    """Register global SQLAlchemy listeners enforcing no-delete, immutability, and full edit logging."""
    global _LISTENERS_INSTALLED
    if _LISTENERS_INSTALLED:
        return
    event.listen(Session, "before_flush", _on_before_flush)
    event.listen(Session, "after_flush", _on_after_flush)
    event.listen(Session, "after_transaction_end", _on_after_transaction_end)
    event.listen(AuditLog, "before_insert", _on_before_insert_audit_log)
    _LISTENERS_INSTALLED = True


def get_tenant_storage_usage_bytes(db: Session, tenant_id: int) -> int:
    """Return total stored document bytes across all portal services for the given tenant.

    Includes hidden documents because files are preserved on disk and never deleted.
    """
    task_total = db.scalar(
        select(func.coalesce(func.sum(TaskDocument.file_size_bytes), 0)).where(
            TaskDocument.tenant_id == tenant_id
        )
    )
    rpt_total = db.scalar(
        select(func.coalesce(func.sum(RptDocument.file_size_bytes), 0)).where(
            RptDocument.tenant_id == tenant_id
        )
    )
    return int(task_total or 0) + int(rpt_total or 0)
