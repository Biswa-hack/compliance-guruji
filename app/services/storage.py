"""Self-hosted document evidence vault with tenant-isolated paths and quota checks."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Branch, Company, ComplianceTask, Tenant
from app.services.audit import get_tenant_storage_usage_bytes

ALLOWED_EXTENSIONS = {".pdf", ".xlsx", ".xls", ".csv", ".jpg", ".jpeg", ".png", ".docx"}
ALLOWED_DOC_TYPES = {"WORKING_SHEET", "FILED_RETURN", "CHALLAN", "RECEIPT"}


def _sanitize_segment(value: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())
    return cleaned or "unknown"


def _financial_year_folder(task: ComplianceTask) -> str:
    d = task.statutory_due_date
    fy_start = d.year if d.month >= 4 else d.year - 1
    return f"FY{str(fy_start)[-2:]}-{str(fy_start + 1)[-2:]}"


def save_task_document_file(
    db: Session,
    *,
    tenant: Tenant,
    task: ComplianceTask,
    upload: UploadFile,
    storage_root: Path | None = None,
) -> tuple[str, str, int, str]:
    """Validate and persist an uploaded file into the tenant's isolated vault directory.

    Returns (relative_storage_path, mime_type, file_size_bytes, sha256_checksum).
    """
    filename = Path(upload.filename or "document.bin").name
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    raw_bytes = upload.file.read()
    size_bytes = len(raw_bytes)
    if size_bytes == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")

    max_bytes = settings.max_upload_mb * 1024 * 1024
    if size_bytes > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File exceeds maximum allowed size of {settings.max_upload_mb} MB.",
        )

    used_bytes = get_tenant_storage_usage_bytes(db, tenant.id)
    quota_bytes = tenant.max_storage_mb * 1024 * 1024
    if used_bytes + size_bytes > quota_bytes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Tenant storage quota ({tenant.max_storage_mb} MB) exceeded. "
                "Please upgrade your plan or free up space."
            ),
        )

    branch = db.get(Branch, task.branch_id)
    company_id = branch.company_id if branch else 0
    _ = db.get(Company, company_id) if company_id else None

    fy_folder = _financial_year_folder(task)
    rel_dir = Path(
        str(tenant.id),
        str(company_id),
        str(task.branch_id),
        fy_folder,
        _sanitize_segment(task.task_code),
    )
    unique_name = f"{uuid4().hex[:12]}_{_sanitize_segment(filename)}"
    rel_path = (rel_dir / unique_name).as_posix()

    root = (storage_root or settings.storage_root).resolve()
    full_path = (root / rel_path).resolve()
    if root not in full_path.parents:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid storage path.")

    full_path.parent.mkdir(parents=True, exist_ok=True)
    full_path.write_bytes(raw_bytes)

    checksum = hashlib.sha256(raw_bytes).hexdigest()
    mime_type = upload.content_type or "application/octet-stream"
    return rel_path, mime_type, size_bytes, checksum, raw_bytes


def verify_file_checksum(file_path: Path, expected_checksum: str | None) -> bool:
    """Verify SHA-256 integrity of a stored file before serving it."""
    if not expected_checksum or not file_path.exists():
        return False
    actual = hashlib.sha256(file_path.read_bytes()).hexdigest()
    return actual == expected_checksum


def resolve_document_path(storage_path: str, storage_root: Path | None = None) -> Path:
    """Resolve a stored relative path safely inside the storage root."""
    root = (storage_root or settings.storage_root).resolve()
    full_path = (root / storage_path).resolve()
    if root not in full_path.parents:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid document storage path.")
    return full_path


def save_rpt_document_file(
    db: Session,
    *,
    tenant: Tenant,
    entity_type: str,
    entity_id: int,
    upload: UploadFile,
    storage_root: Path | None = None,
) -> tuple[str, str, int, str]:
    """Validate and persist an uploaded RPT evidence file inside the tenant vault."""
    filename = Path(upload.filename or "document.bin").name
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    raw_bytes = upload.file.read()
    size_bytes = len(raw_bytes)
    if size_bytes == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty.")

    max_bytes = settings.max_upload_mb * 1024 * 1024
    if size_bytes > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File exceeds maximum allowed size of {settings.max_upload_mb} MB.",
        )

    used_bytes = get_tenant_storage_usage_bytes(db, tenant.id)
    quota_bytes = tenant.max_storage_mb * 1024 * 1024
    if used_bytes + size_bytes > quota_bytes:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Tenant storage quota ({tenant.max_storage_mb} MB) exceeded.",
        )

    rel_dir = Path(str(tenant.id), "rpt", _sanitize_segment(entity_type.lower()), str(entity_id))
    unique_name = f"{uuid4().hex[:12]}_{_sanitize_segment(filename)}"
    rel_path = (rel_dir / unique_name).as_posix()

    root = (storage_root or settings.storage_root).resolve()
    full_path = (root / rel_path).resolve()
    if root not in full_path.parents:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid storage path.")

    full_path.parent.mkdir(parents=True, exist_ok=True)
    full_path.write_bytes(raw_bytes)

    checksum = hashlib.sha256(raw_bytes).hexdigest()
    mime_type = upload.content_type or "application/octet-stream"
    return rel_path, mime_type, size_bytes, checksum
