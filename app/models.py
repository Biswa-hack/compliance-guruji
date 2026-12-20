"""SQLAlchemy ORM models implementing BRD v3.0 Multi-Tenant Compliance SaaS schema."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class Tenant(Base):
    """Client organization onboarded to the SaaS platform."""

    __tablename__ = "tenants"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    organization_name: Mapped[str] = mapped_column(String(200), nullable=False)
    subdomain: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    plan_tier: Mapped[str] = mapped_column(String(40), default="STANDARD", nullable=False)
    max_users: Mapped[int] = mapped_column(Integer, default=25, nullable=False)
    max_storage_mb: Mapped[int] = mapped_column(Integer, default=1024, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", nullable=False)
    brand_color: Mapped[str] = mapped_column(String(20), default="#4f46e5", nullable=False)
    logo_data_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    email_footer_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    due_soon_days: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    stat_critical_days: Mapped[int] = mapped_column(Integer, default=2, nullable=False)
    skip_saturdays: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    webhook_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class User(Base):
    """Platform or tenant user with RBAC role."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    full_name: Mapped[str] = mapped_column(String(150), nullable=False)
    email: Mapped[str] = mapped_column(String(200), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(30), default="EMPLOYEE", nullable=False)
    employee_nature: Mapped[str | None] = mapped_column(String(80), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    token_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    password_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class UserInvitation(Base):
    """Pending or accepted employee invitation sent by a Tenant Admin."""

    __tablename__ = "user_invitations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    full_name: Mapped[str | None] = mapped_column(String(150), nullable=True)
    role: Mapped[str] = mapped_column(String(30), default="EMPLOYEE", nullable=False)
    employee_nature: Mapped[str] = mapped_column(String(80), default="Executive", nullable=False)
    invite_token: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False, index=True)
    invited_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class OtpCode(Base):
    """Time-limited one-time passcode for email-verified invitation onboarding and login."""

    __tablename__ = "otp_codes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    email: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    purpose: Mapped[str] = mapped_column(String(30), nullable=False, index=True)
    code_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    invitation_id: Mapped[int | None] = mapped_column(ForeignKey("user_invitations.id", ondelete="CASCADE"), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PasswordResetToken(Base):
    """Time-limited single-use email-only password reset token and OTP (stored hashed)."""

    __tablename__ = "password_reset_tokens"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(128), unique=True, nullable=False, index=True)
    otp_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    requested_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class PlatformEmailConfig(Base):
    """Platform-wide SMTP & sender configuration managed by the SaaS Super Admin."""

    __tablename__ = "platform_email_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    smtp_host: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    smtp_port: Mapped[int] = mapped_column(Integer, default=587, nullable=False)
    smtp_user: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    smtp_password: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    smtp_use_tls: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    smtp_use_ssl: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    from_email: Mapped[str] = mapped_column(String(255), default="compliance@complianceflow.local", nullable=False)
    from_name: Mapped[str] = mapped_column(String(255), default="ComplianceFlow Alerts", nullable=False)
    reply_to_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    app_base_url: Mapped[str] = mapped_column(String(255), default="http://localhost:8000", nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class Group(Base):
    """Top-level corporate holding group inside a tenant."""

    __tablename__ = "groups"
    __table_args__ = (UniqueConstraint("tenant_id", "name", name="uq_groups_tenant_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    pan_or_tax_id: Mapped[str | None] = mapped_column(String(60), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    companies: Mapped[list[Company]] = relationship(back_populates="group", cascade="all, delete-orphan")


class Company(Base):
    """Legal entity under a corporate group."""

    __tablename__ = "companies"
    __table_args__ = (UniqueConstraint("tenant_id", "group_id", "name", name="uq_companies_tenant_group_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    cin_or_reg_no: Mapped[str | None] = mapped_column(String(80), nullable=True)
    industry: Mapped[str | None] = mapped_column(String(120), nullable=True)
    country: Mapped[str] = mapped_column(String(80), default="India", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    group: Mapped[Group] = relationship(back_populates="companies")
    branches: Mapped[list[Branch]] = relationship(back_populates="company", cascade="all, delete-orphan")


class Branch(Base):
    """Operating plant, office, or branch under a legal company."""

    __tablename__ = "branches"
    __table_args__ = (UniqueConstraint("tenant_id", "company_id", "name", name="uq_branches_tenant_company_name"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    state: Mapped[str | None] = mapped_column(String(100), nullable=True)
    city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    company: Mapped[Company] = relationship(back_populates="branches")


class ComplianceCategory(Base):
    """Compliance nature/category (global or tenant-specific)."""

    __tablename__ = "compliance_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Compliance(Base):
    """Master compliance definition (either global system event or private tenant custom event)."""

    __tablename__ = "compliances"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    is_system: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    compliance_code: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    category_id: Mapped[int] = mapped_column(ForeignKey("compliance_categories.id"), nullable=False, index=True)
    jurisdiction: Mapped[str | None] = mapped_column(String(120), nullable=True)
    frequency: Mapped[str] = mapped_column(String(30), nullable=False)
    due_date_rule: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    default_buffer_days: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    extended_due_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    extension_circular_ref: Mapped[str | None] = mapped_column(String(250), nullable=True)
    governing_act: Mapped[str | None] = mapped_column(String(200), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    checklist_template: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class TenantComplianceSubscription(Base):
    """Links a tenant branch to a system or custom compliance with optional buffer override."""

    __tablename__ = "tenant_compliance_subscriptions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "compliance_id", "branch_id", name="uq_sub_tenant_comp_branch"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    compliance_id: Mapped[int] = mapped_column(ForeignKey("compliances.id", ondelete="CASCADE"), nullable=False, index=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id", ondelete="CASCADE"), nullable=False, index=True)
    custom_buffer_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ComplianceTask(Base):
    """Concrete compliance filing/action instance for a branch and reporting period."""

    __tablename__ = "compliance_tasks"
    __table_args__ = (
        UniqueConstraint("tenant_id", "task_code", name="uq_tasks_tenant_code"),
        Index("ix_tasks_tenant_status_dates", "tenant_id", "status", "statutory_due_date", "management_due_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    task_code: Mapped[str] = mapped_column(String(40), nullable=False)
    compliance_id: Mapped[int] = mapped_column(ForeignKey("compliances.id", ondelete="RESTRICT"), nullable=False, index=True)
    branch_id: Mapped[int] = mapped_column(ForeignKey("branches.id", ondelete="CASCADE"), nullable=False, index=True)
    period_label: Mapped[str] = mapped_column(String(60), nullable=False)
    statutory_due_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    extended_due_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    extension_circular_ref: Mapped[str | None] = mapped_column(String(250), nullable=True)
    management_due_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(30), default="PENDING", nullable=False, index=True)
    filed_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    acknowledgement_no: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reminders_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    snooze_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    last_reminded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reminder_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_date_overridden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    checklist_items: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    last_rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)

    assignments: Mapped[list[TaskAssignment]] = relationship(back_populates="task", cascade="all, delete-orphan")
    documents: Mapped[list[TaskDocument]] = relationship(back_populates="task", cascade="all, delete-orphan")


class TaskAssignment(Base):
    """Multi-employee assignment mapping users to tasks in MAKER/CHECKER/ESCALATION_CC roles."""

    __tablename__ = "task_assignments"
    __table_args__ = (
        UniqueConstraint("task_id", "user_id", "assignment_role", name="uq_task_user_role"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("compliance_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    assignment_role: Mapped[str] = mapped_column(String(30), nullable=False)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hidden_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    hidden_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    task: Mapped[ComplianceTask] = relationship(back_populates="assignments")


class TaskDocument(Base):
    """Self-hosted document evidence linked to a compliance task."""

    __tablename__ = "task_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("compliance_tasks.id", ondelete="CASCADE"), nullable=False, index=True)
    doc_type: Mapped[str] = mapped_column(String(40), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hidden_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    hidden_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    task: Mapped[ComplianceTask] = relationship(back_populates="documents")


class EmailLog(Base):
    """Audit log of consolidated escalation digests and completion notifications."""

    __tablename__ = "email_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    recipient_email: Mapped[str] = mapped_column(String(200), nullable=False)
    cc_emails: Mapped[str] = mapped_column(Text, default="", nullable=False)
    task_ids: Mapped[str] = mapped_column(Text, default="", nullable=False)
    escalation_tier: Mapped[str] = mapped_column(String(40), nullable=False)
    subject: Mapped[str] = mapped_column(String(300), nullable=False)
    body_preview: Mapped[str] = mapped_column(Text, default="", nullable=False)
    delivery_status: Mapped[str] = mapped_column(String(20), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AuditLog(Base):
    """Immutable audit log capturing key mutations per tenant."""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    entity_type: Mapped[str] = mapped_column(String(60), nullable=False)
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False)
    action: Mapped[str] = mapped_column(String(60), nullable=False)
    old_value: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    new_value: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)
    prev_hash: Mapped[str] = mapped_column(String(64), default="0" * 64, nullable=False)
    entry_hash: Mapped[str] = mapped_column(String(64), default="", nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class Holiday(Base):
    """Global or tenant/state-specific holiday for due-date adjustment."""

    __tablename__ = "holidays"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    country: Mapped[str] = mapped_column(String(80), default="India", nullable=False)
    state: Mapped[str | None] = mapped_column(String(100), nullable=True)
    holiday_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hidden_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    hidden_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AuditorPass(Base):
    """Time-boxed read-only external auditor link scoped to a company and financial year."""

    __tablename__ = "auditor_passes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    token: Mapped[str] = mapped_column(String(96), unique=True, nullable=False, index=True)
    label: Mapped[str] = mapped_column(String(150), nullable=False)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=True)
    financial_year: Mapped[str | None] = mapped_column(String(20), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


# =============================================================================
# Platform Service Catalog & Tenant Subscriptions (Modular Portal Architecture)
# =============================================================================


class PlatformService(Base):
    """Master catalog of portal services/modules that tenants can subscribe to."""

    __tablename__ = "platform_services"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    service_code: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    short_name: Mapped[str] = mapped_column(String(60), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    category: Mapped[str] = mapped_column(String(60), default="Compliance", nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="ACTIVE", nullable=False)  # ACTIVE | BETA | COMING_SOON
    is_default_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class TenantService(Base):
    """Per-tenant subscription entitlement for a portal service/module."""

    __tablename__ = "tenant_services"
    __table_args__ = (
        UniqueConstraint("tenant_id", "service_code", name="uq_tenant_service_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    service_code: Mapped[str] = mapped_column(
        ForeignKey("platform_services.service_code", ondelete="CASCADE"), nullable=False, index=True
    )
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    plan_tier: Mapped[str] = mapped_column(String(40), default="STANDARD", nullable=False)
    valid_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    subscribed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


# =============================================================================
# Listed Company Related Party Transaction (RPT) Service
# (SEBI LODR Reg 23 / Companies Act 2013 Sec 188 & 177 / Ind AS 24)
# =============================================================================


class RptEntityProfile(Base):
    """Listed entity configuration and materiality threshold settings for a Company."""

    __tablename__ = "rpt_entity_profiles"
    __table_args__ = (
        UniqueConstraint("tenant_id", "company_id", name="uq_rpt_profile_tenant_company"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    is_listed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    stock_exchanges: Mapped[str | None] = mapped_column(String(120), nullable=True)  # e.g. "NSE, BSE"
    scrip_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    isin: Mapped[str | None] = mapped_column(String(30), nullable=True)
    financial_year: Mapped[str] = mapped_column(String(20), default="FY2026-27", nullable=False)
    consolidated_turnover_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    standalone_turnover_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    net_worth_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    sebi_cap_inr: Mapped[float] = mapped_column(Float, default=10000000000.0, nullable=False)  # ₹1,000 Cr
    materiality_pct: Mapped[float] = mapped_column(Float, default=10.0, nullable=False)  # 10%
    brand_royalty_pct: Mapped[float] = mapped_column(Float, default=5.0, nullable=False)  # 5% per Reg 23(1A)
    custom_threshold_inr: Mapped[float | None] = mapped_column(Float, nullable=True)  # Optional stricter policy cap
    omnibus_unforeseen_cap_inr: Mapped[float] = mapped_column(Float, default=10000000.0, nullable=False)  # ₹1 Cr
    audit_committee_members: Mapped[str | None] = mapped_column(Text, nullable=True)
    company_secretary_email: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class RptCategory(Base):
    """Master RPT transaction nature/category (global defaults + tenant custom)."""

    __tablename__ = "rpt_categories"
    __table_args__ = (
        UniqueConstraint("tenant_id", "code", name="uq_rpt_cat_tenant_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=True, index=True)
    code: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    section_188_applicable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_brand_royalty: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_loan_or_guarantee: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    requires_valuation_report: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    default_arms_length_method: Mapped[str | None] = mapped_column(String(100), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class RelatedParty(Base):
    """Related party master with self-referential ownership/relationship hierarchy."""

    __tablename__ = "rpt_related_parties"
    __table_args__ = (
        UniqueConstraint("tenant_id", "party_code", name="uq_rpt_party_tenant_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    party_code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(220), nullable=False)
    parent_party_id: Mapped[int | None] = mapped_column(
        ForeignKey("rpt_related_parties.id", ondelete="SET NULL"), nullable=True, index=True
    )
    linked_company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    relationship_category: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    governing_standard: Mapped[str] = mapped_column(String(60), default="ALL", nullable=False)
    pan_tax_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    cin_or_llpin: Mapped[str | None] = mapped_column(String(60), nullable=True)
    ownership_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    country: Mapped[str] = mapped_column(String(80), default="India", nullable=False)
    is_wholly_owned_exempt: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    effective_from: Mapped[date | None] = mapped_column(Date, nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class RptApprovalLevel(Base):
    """Configurable multi-level approval hierarchy matrix per tenant (and optionally company)."""

    __tablename__ = "rpt_approval_levels"
    __table_args__ = (
        UniqueConstraint("tenant_id", "level_code", name="uq_rpt_approval_level_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    company_id: Mapped[int | None] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=True, index=True)
    level_order: Mapped[int] = mapped_column(Integer, nullable=False)
    level_code: Mapped[str] = mapped_column(String(50), nullable=False)
    level_name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    required_role: Mapped[str] = mapped_column(String(30), default="MANAGER", nullable=False)
    default_approver_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    applies_when: Mapped[str] = mapped_column(String(40), default="ALWAYS", nullable=False)
    # ALWAYS | NON_OCB_OR_NON_AL | MATERIAL_OR_ROYALTY | VALUE_ABOVE_THRESHOLD
    min_value_inr: Mapped[float | None] = mapped_column(Float, nullable=True)
    requires_resolution_ref: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_independent_only: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hidden_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    hidden_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class RptApproval(Base):
    """Prior / Omnibus / Specific / Ratification / Modification RPT Approval Register."""

    __tablename__ = "rpt_approvals"
    __table_args__ = (
        UniqueConstraint("tenant_id", "approval_code", name="uq_rpt_approval_tenant_code"),
        Index("ix_rpt_approvals_tenant_status_fy", "tenant_id", "status", "financial_year"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    approval_code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    branch_id: Mapped[int | None] = mapped_column(ForeignKey("branches.id", ondelete="SET NULL"), nullable=True)
    related_party_id: Mapped[int] = mapped_column(ForeignKey("rpt_related_parties.id", ondelete="RESTRICT"), nullable=False, index=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("rpt_categories.id", ondelete="RESTRICT"), nullable=False, index=True)
    parent_approval_id: Mapped[int | None] = mapped_column(ForeignKey("rpt_approvals.id", ondelete="SET NULL"), nullable=True)
    financial_year: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    approval_type: Mapped[str] = mapped_column(String(30), default="OMNIBUS", nullable=False)  # OMNIBUS | SPECIFIC | RATIFICATION | MODIFICATION
    transaction_direction: Mapped[str] = mapped_column(String(30), default="EXPENSE", nullable=False)
    nature_description: Mapped[str] = mapped_column(Text, nullable=False)
    approved_limit_inr: Mapped[float] = mapped_column(Float, nullable=False)
    per_transaction_limit_inr: Mapped[float | None] = mapped_column(Float, nullable=True)
    is_ordinary_course: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_arms_length: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    arms_length_basis: Mapped[str | None] = mapped_column(String(120), nullable=True)
    pricing_justification: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_material: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_material_modification: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_wos_exempt: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    threshold_snapshot_inr: Mapped[float | None] = mapped_column(Float, nullable=True)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date] = mapped_column(Date, nullable=False)
    audit_committee_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    ac_resolution_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    board_approval_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    board_resolution_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    shareholder_approval_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    shareholder_resolution_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="DRAFT", nullable=False, index=True)
    # DRAFT | PENDING_APPROVAL | APPROVED | ACTIVE | REJECTED | EXPIRED | SUPERSEDED | CLOSED
    current_level_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class RptApprovalStep(Base):
    """Workflow approval step generated from RptApprovalLevel hierarchy for an RptApproval."""

    __tablename__ = "rpt_approval_steps"
    __table_args__ = (
        UniqueConstraint("approval_id", "level_code", name="uq_rpt_step_approval_level"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    approval_id: Mapped[int] = mapped_column(ForeignKey("rpt_approvals.id", ondelete="CASCADE"), nullable=False, index=True)
    level_order: Mapped[int] = mapped_column(Integer, nullable=False)
    level_code: Mapped[str] = mapped_column(String(50), nullable=False)
    level_name: Mapped[str] = mapped_column(String(120), nullable=False)
    required_role: Mapped[str] = mapped_column(String(30), default="MANAGER", nullable=False)
    assigned_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    requires_resolution_ref: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(20), default="PENDING", nullable=False)  # PENDING | APPROVED | REJECTED | SKIPPED
    resolution_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    meeting_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    comments: Mapped[str | None] = mapped_column(Text, nullable=True)
    acted_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    acted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hidden_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    hidden_reason: Mapped[str | None] = mapped_column(Text, nullable=True)


class RptActualTransaction(Base):
    """Actual executed related party transaction mapped to an approval (or flagged unapproved)."""

    __tablename__ = "rpt_actual_transactions"
    __table_args__ = (
        UniqueConstraint("tenant_id", "transaction_code", name="uq_rpt_txn_tenant_code"),
        Index("ix_rpt_txns_tenant_fy_date", "tenant_id", "financial_year", "transaction_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    transaction_code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    branch_id: Mapped[int | None] = mapped_column(ForeignKey("branches.id", ondelete="SET NULL"), nullable=True)
    related_party_id: Mapped[int] = mapped_column(ForeignKey("rpt_related_parties.id", ondelete="RESTRICT"), nullable=False, index=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("rpt_categories.id", ondelete="RESTRICT"), nullable=False, index=True)
    approval_id: Mapped[int | None] = mapped_column(ForeignKey("rpt_approvals.id", ondelete="SET NULL"), nullable=True, index=True)
    financial_year: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    period_half: Mapped[str] = mapped_column(String(10), nullable=False)  # H1 | H2
    transaction_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)
    voucher_or_invoice_no: Mapped[str | None] = mapped_column(String(120), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    transaction_amount_inr: Mapped[float] = mapped_column(Float, nullable=False)
    tax_amount_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    outstanding_balance_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    is_ordinary_course: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_arms_length: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    interest_rate_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    tenure_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    security_details: Mapped[str | None] = mapped_column(Text, nullable=True)
    compliance_status: Mapped[str] = mapped_column(String(20), default="COMPLIANT", nullable=False, index=True)
    # COMPLIANT | WARNING | NON_COMPLIANT
    compliance_remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    verification_status: Mapped[str] = mapped_column(String(20), default="RECORDED", nullable=False)  # RECORDED | VERIFIED | FLAGGED
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class RptNonCompliance(Base):
    """Automated and manual RPT non-compliance / breach / exception tracker."""

    __tablename__ = "rpt_non_compliances"
    __table_args__ = (
        UniqueConstraint("tenant_id", "nc_code", name="uq_rpt_nc_tenant_code"),
        Index("ix_rpt_nc_tenant_status_sev", "tenant_id", "status", "severity"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    nc_code: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    related_party_id: Mapped[int | None] = mapped_column(ForeignKey("rpt_related_parties.id", ondelete="SET NULL"), nullable=True)
    approval_id: Mapped[int | None] = mapped_column(ForeignKey("rpt_approvals.id", ondelete="SET NULL"), nullable=True, index=True)
    transaction_id: Mapped[int | None] = mapped_column(ForeignKey("rpt_actual_transactions.id", ondelete="SET NULL"), nullable=True, index=True)
    issue_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(20), default="HIGH", nullable=False)  # CRITICAL | HIGH | MEDIUM | LOW
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    regulatory_reference: Mapped[str | None] = mapped_column(String(160), nullable=True)
    excess_amount_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    auto_detected: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    dedupe_key: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    detected_date: Mapped[date] = mapped_column(Date, nullable=False)
    target_remediation_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="OPEN", nullable=False, index=True)
    # OPEN | UNDER_REVIEW | RATIFICATION_IN_PROGRESS | WAIVED_BY_AC | CLOSED
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    root_cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    remediation_plan: Mapped[str | None] = mapped_column(Text, nullable=True)
    ac_note_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    closure_remarks: Mapped[str | None] = mapped_column(Text, nullable=True)
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class RptDisclosure(Base):
    """Half-yearly SEBI LODR Reg 23(9) stock exchange disclosure filing tracker."""

    __tablename__ = "rpt_disclosures"
    __table_args__ = (
        UniqueConstraint("tenant_id", "company_id", "financial_year", "period_half", name="uq_rpt_disc_period"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    company_id: Mapped[int] = mapped_column(ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    financial_year: Mapped[str] = mapped_column(String(20), nullable=False)
    period_half: Mapped[str] = mapped_column(String(10), nullable=False)  # H1 | H2
    due_date: Mapped[date] = mapped_column(Date, nullable=False)
    filed_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    exchange_ref_no: Mapped[str | None] = mapped_column(String(120), nullable=True)
    exchanges: Mapped[str | None] = mapped_column(String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="DRAFT", nullable=False)  # DRAFT | PREPARED | AC_NOTED | FILED
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class RptDocument(Base):
    """Evidence documents linked to RPT approvals, actual transactions, or non-compliances."""

    __tablename__ = "rpt_documents"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_id: Mapped[int] = mapped_column(ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(30), nullable=False, index=True)  # APPROVAL | TRANSACTION | NON_COMPLIANCE | DISCLOSURE
    entity_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    doc_type: Mapped[str] = mapped_column(String(40), nullable=False)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(500), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


# =============================================================================
# Consultancy Services E-Commerce Portal (CA, CMA, Software Engineering & Joint)
# =============================================================================


class ConsultancySettings(Base):
    """Singleton storefront configuration for seller details, branding, GST & invoices."""

    __tablename__ = "consultancy_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    store_name: Mapped[str] = mapped_column(String(180), default="Apex Advisory & Tech Studio", nullable=False)
    tagline: Mapped[str] = mapped_column(
        String(300),
        default="Chartered Accountancy, Cost Advisory & Custom Software Engineering — Under One Roof",
        nullable=False,
    )
    partners_summary: Mapped[str] = mapped_column(
        String(300),
        default="Founded by a qualified CA & CMA Partner and a Senior Software Engineer",
        nullable=False,
    )
    support_email: Mapped[str] = mapped_column(String(200), default="hello@complianceflow.io", nullable=False)
    support_phone: Mapped[str] = mapped_column(String(40), default="+91 98765 43210", nullable=False)
    seller_legal_name: Mapped[str] = mapped_column(String(200), default="ComplianceFlow Advisory & Tech LLP", nullable=False)
    seller_gstin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    seller_state: Mapped[str] = mapped_column(String(80), default="West Bengal", nullable=False)
    seller_address: Mapped[str] = mapped_column(Text, default="Kolkata, West Bengal, India", nullable=False)
    bank_details: Mapped[str] = mapped_column(
        Text,
        default="UPI: advisory@upi | Bank Transfer details shared on official invoice confirmation.",
        nullable=False,
    )
    invoice_terms: Mapped[str] = mapped_column(
        Text,
        default="50% advance on engagement kick-off for fixed-scope projects. Taxes as applicable under GST.",
        nullable=False,
    )
    time_slots: Mapped[list[str]] = mapped_column(
        JSON,
        default=lambda: ["10:00 AM - 11:00 AM", "11:30 AM - 12:30 PM", "02:30 PM - 03:30 PM", "04:00 PM - 05:00 PM", "06:00 PM - 07:00 PM"],
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class ConsultancyCategory(Base):
    """Extensible service catalog category spanning CA/CMA, Software, or Joint practices."""

    __tablename__ = "consultancy_categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    practice_area: Mapped[str] = mapped_column(String(30), default="CA_CMA", nullable=False)  # CA_CMA | SOFTWARE | JOINT
    icon: Mapped[str] = mapped_column(String(16), default="💼", nullable=False)
    color: Mapped[str] = mapped_column(String(20), default="#4f46e5", nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hidden_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    hidden_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ConsultancyService(Base):
    """Bookable consultancy service SKU with optional tiered packages and checklists."""

    __tablename__ = "consultancy_services"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sku: Mapped[str] = mapped_column(String(50), unique=True, nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(140), unique=True, nullable=False, index=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("consultancy_categories.id", ondelete="RESTRICT"), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(180), nullable=False)
    tagline: Mapped[str] = mapped_column(String(260), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    practice_area: Mapped[str] = mapped_column(String(30), default="CA_CMA", nullable=False, index=True)  # CA_CMA | SOFTWARE | JOINT
    lead_partner: Mapped[str] = mapped_column(String(120), default="CA & CMA Partner", nullable=False)
    billing_model: Mapped[str] = mapped_column(String(30), default="FIXED", nullable=False)  # FIXED | MONTHLY_RETAINER | HOURLY | CUSTOM_QUOTE
    base_price_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    mrp_price_inr: Mapped[float | None] = mapped_column(Float, nullable=True)
    gst_rate_pct: Mapped[float] = mapped_column(Float, default=18.0, nullable=False)
    sac_code: Mapped[str] = mapped_column(String(20), default="998231", nullable=False)
    turnaround_days: Mapped[int] = mapped_column(Integer, default=7, nullable=False)
    deliverables: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    required_docs: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    highlights: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    tiers: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, nullable=False)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list, nullable=False)
    has_discovery_call: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_featured: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_popular: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hidden_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    hidden_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    rating_avg: Mapped[float] = mapped_column(Float, default=4.9, nullable=False)
    bookings_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class ConsultancyCoupon(Base):
    """Promotional discount coupon usable in storefront checkout."""

    __tablename__ = "consultancy_coupons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(220), nullable=False)
    discount_type: Mapped[str] = mapped_column(String(20), default="PERCENT", nullable=False)  # PERCENT | FLAT
    discount_value: Mapped[float] = mapped_column(Float, nullable=False)
    min_order_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    max_discount_inr: Mapped[float | None] = mapped_column(Float, nullable=True)
    usage_limit: Mapped[int | None] = mapped_column(Integer, nullable=True)
    used_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    hidden_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    hidden_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    hidden_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class ConsultancyOrder(Base):
    """Customer consultancy booking / e-commerce order (public guest or tenant user)."""

    __tablename__ = "consultancy_orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_ref: Mapped[str] = mapped_column(String(40), unique=True, nullable=False, index=True)
    tenant_id: Mapped[int | None] = mapped_column(ForeignKey("tenants.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(160), nullable=False)
    customer_email: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    customer_phone: Mapped[str] = mapped_column(String(40), nullable=False)
    company_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    gstin: Mapped[str | None] = mapped_column(String(20), nullable=True)
    billing_state: Mapped[str] = mapped_column(String(80), default="West Bengal", nullable=False)
    billing_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    preferred_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    preferred_slot: Mapped[str | None] = mapped_column(String(80), nullable=True)
    project_brief: Mapped[str | None] = mapped_column(Text, nullable=True)
    subtotal_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    discount_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    coupon_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    taxable_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    cgst_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    sgst_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    igst_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    total_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    payment_method: Mapped[str] = mapped_column(String(30), default="INVOICE_BANK", nullable=False)
    payment_status: Mapped[str] = mapped_column(String(30), default="UNPAID", nullable=False)
    payment_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    order_status: Mapped[str] = mapped_column(String(30), default="PENDING_CONFIRMATION", nullable=False, index=True)
    assigned_partner: Mapped[str | None] = mapped_column(String(120), nullable=True)
    meeting_link: Mapped[str | None] = mapped_column(String(400), nullable=True)
    scheduled_at: Mapped[str | None] = mapped_column(String(120), nullable=True)
    internal_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    client_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class ConsultancyOrderItem(Base):
    """Line item captured at checkout time (snapshot of price, tier, GST & SAC)."""

    __tablename__ = "consultancy_order_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("consultancy_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    service_id: Mapped[int | None] = mapped_column(ForeignKey("consultancy_services.id", ondelete="SET NULL"), nullable=True)
    service_sku: Mapped[str] = mapped_column(String(50), nullable=False)
    service_title: Mapped[str] = mapped_column(String(180), nullable=False)
    practice_area: Mapped[str] = mapped_column(String(30), default="CA_CMA", nullable=False)
    sac_code: Mapped[str] = mapped_column(String(20), default="998231", nullable=False)
    tier_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tier_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    billing_model: Mapped[str] = mapped_column(String(30), default="FIXED", nullable=False)
    unit_price_inr: Mapped[float] = mapped_column(Float, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    line_total_inr: Mapped[float] = mapped_column(Float, nullable=False)
    gst_rate_pct: Mapped[float] = mapped_column(Float, default=18.0, nullable=False)
    gst_amount_inr: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)


class ConsultancyOrderEvent(Base):
    """Status timeline and progress updates for a consultancy order."""

    __tablename__ = "consultancy_order_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("consultancy_orders.id", ondelete="CASCADE"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    is_client_visible: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by_name: Mapped[str] = mapped_column(String(160), default="System", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
