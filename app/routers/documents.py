"""Tenant-isolated document vault upload, authenticated download, hide, and restore (never deleted)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import ComplianceTask, TaskDocument, Tenant, User, utcnow
from app.schemas import HideRecordRequest
from app.security import get_current_tenant_user, require_tenant_roles
from app.services.audit import record_audit_log
from app.services.intelligence import extract_pdf_hints
from app.services.storage import ALLOWED_DOC_TYPES, resolve_document_path, save_task_document_file, verify_file_checksum

router = APIRouter(prefix="/api", tags=["Document Evidence Vault"])


@router.post("/tasks/{task_id}/documents", status_code=status.HTTP_201_CREATED)
def upload_task_document(
    task_id: int,
    doc_type: str = Form("FILED_RETURN"),
    file: UploadFile = File(...),
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER", "EMPLOYEE")),
    db: Session = Depends(get_db),
):
    """Upload a compliance document to the tenant's isolated vault directory."""
    tid = user.tenant_id
    assert tid is not None
    dtype = doc_type.strip().upper()
    if dtype not in ALLOWED_DOC_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid doc_type '{dtype}'. Allowed: {', '.join(sorted(ALLOWED_DOC_TYPES))}",
        )

    task = db.scalar(select(ComplianceTask).where(ComplianceTask.id == task_id, ComplianceTask.tenant_id == tid))
    if not task:
        raise HTTPException(status_code=404, detail="Compliance task not found.")

    tenant = db.get(Tenant, tid)
    if not tenant:
        raise HTTPException(status_code=404, detail="Tenant not found.")

    rel_path, mime_type, size_bytes, checksum, raw_bytes = save_task_document_file(
        db, tenant=tenant, task=task, upload=file
    )
    hints = extract_pdf_hints(raw_bytes, file.filename or "document", expected_period=task.period_label)

    prev_ver = (
        db.scalar(
            select(func.coalesce(func.max(TaskDocument.version), 0)).where(
                TaskDocument.task_id == task.id,
                TaskDocument.doc_type == dtype,
            )
        )
        or 0
    )

    doc = TaskDocument(
        tenant_id=tid,
        task_id=task.id,
        doc_type=dtype,
        original_filename=file.filename or "document",
        storage_path=rel_path,
        mime_type=mime_type,
        file_size_bytes=size_bytes,
        version=int(prev_ver) + 1,
        checksum=checksum,
        uploaded_by=user.id,
    )
    db.add(doc)
    db.flush()
    record_audit_log(
        db,
        tenant_id=tid,
        user_id=user.id,
        entity_type="TaskDocument",
        entity_id=doc.id,
        action="UPLOAD",
        new_value={
            "task_id": task.id,
            "doc_type": dtype,
            "filename": doc.original_filename,
            "version": doc.version,
            "checksum": doc.checksum,
        },
    )
    db.commit()
    db.refresh(doc)
    return {
        "id": doc.id,
        "task_id": doc.task_id,
        "doc_type": doc.doc_type,
        "original_filename": doc.original_filename,
        "file_size_bytes": doc.file_size_bytes,
        "version": doc.version,
        "checksum": doc.checksum,
        "is_hidden": doc.is_hidden,
        "uploaded_at": doc.uploaded_at.isoformat(),
        "extracted_hints": hints,
    }


@router.get("/documents/{doc_id}/download")
def download_document(
    doc_id: int,
    inline: bool = Query(False),
    user: User = Depends(get_current_tenant_user),
    db: Session = Depends(get_db),
):
    """Serve a stored compliance document strictly if it belongs to the caller's tenant."""
    tid = user.tenant_id
    doc = db.scalar(select(TaskDocument).where(TaskDocument.id == doc_id, TaskDocument.tenant_id == tid))
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    if user.role == "AUDITOR":
        if doc.is_hidden:
            raise HTTPException(status_code=404, detail="Document not found.")
        task = db.get(ComplianceTask, doc.task_id)
        if not task or task.status != "COMPLETED":
            raise HTTPException(status_code=403, detail="Auditors can only download evidence for completed tasks.")

    file_path = resolve_document_path(doc.storage_path)
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Stored file is missing on disk.")
    if not verify_file_checksum(file_path, doc.checksum):
        raise HTTPException(status_code=500, detail="Document integrity verification failed (checksum mismatch).")

    disposition = "inline" if inline else "attachment"
    return FileResponse(
        path=str(file_path),
        media_type=doc.mime_type,
        filename=doc.original_filename,
        headers={"Content-Disposition": f'{disposition}; filename="{doc.original_filename}"'},
    )


def _hide_task_document(doc_id: int, reason: str | None, user: User, db: Session) -> TaskDocument:
    tid = user.tenant_id
    doc = db.scalar(select(TaskDocument).where(TaskDocument.id == doc_id, TaskDocument.tenant_id == tid))
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    task = db.get(ComplianceTask, doc.task_id)
    if task and task.status == "COMPLETED":
        raise HTTPException(status_code=400, detail="Cannot hide evidence from a Completed task.")

    if not doc.is_hidden:
        doc.is_hidden = True
        doc.hidden_at = utcnow()
        doc.hidden_by = user.id
        doc.hidden_reason = reason.strip() if reason else None
        record_audit_log(
            db,
            tenant_id=tid,
            user_id=user.id,
            entity_type="TaskDocument",
            entity_id=doc.id,
            action="HIDE",
            old_value={"is_hidden": False, "filename": doc.original_filename, "task_id": doc.task_id},
            new_value={"is_hidden": True, "reason": doc.hidden_reason, "preserved_on_disk": True},
        )
        db.commit()
        db.refresh(doc)
    return doc


@router.delete("/documents/{doc_id}")
def hide_document_via_delete(
    doc_id: int,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Hide a document instead of deleting it (file and database row are permanently preserved)."""
    doc = _hide_task_document(doc_id, None, user, db)
    return {
        "id": doc.id,
        "status": "hidden",
        "is_hidden": True,
        "deleted": False,
        "message": "Document hidden from active view. Original file and record are preserved for audit integrity.",
    }


@router.post("/documents/{doc_id}/hide")
def hide_document(
    doc_id: int,
    payload: HideRecordRequest | None = None,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Explicitly hide a document with an optional audit reason (never deleted)."""
    doc = _hide_task_document(doc_id, payload.reason if payload else None, user, db)
    return {"id": doc.id, "status": "hidden", "is_hidden": True, "deleted": False}


@router.post("/documents/{doc_id}/restore")
def restore_document(
    doc_id: int,
    user: User = Depends(require_tenant_roles("TENANT_ADMIN", "MANAGER")),
    db: Session = Depends(get_db),
):
    """Restore a previously hidden document back to active view."""
    tid = user.tenant_id
    doc = db.scalar(select(TaskDocument).where(TaskDocument.id == doc_id, TaskDocument.tenant_id == tid))
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    if doc.is_hidden:
        old_reason = doc.hidden_reason
        doc.is_hidden = False
        doc.hidden_at = None
        doc.hidden_by = None
        doc.hidden_reason = None
        record_audit_log(
            db,
            tenant_id=tid,
            user_id=user.id,
            entity_type="TaskDocument",
            entity_id=doc.id,
            action="RESTORE",
            old_value={"is_hidden": True, "hidden_reason": old_reason},
            new_value={"is_hidden": False, "filename": doc.original_filename},
        )
        db.commit()
    return {"id": doc.id, "status": "visible", "is_hidden": False}
