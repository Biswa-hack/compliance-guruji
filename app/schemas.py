"""Pydantic request and response schemas."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    email: str
    password: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: dict[str, Any]


class TenantCreate(BaseModel):
    tenant_code: str = Field(..., min_length=2, max_length=40)
    organization_name: str = Field(..., min_length=2, max_length=200)
    subdomain: str = Field(..., min_length=2, max_length=80)
    plan_tier: str = "STANDARD"
    max_users: int = Field(25, ge=1, le=5000)
    max_storage_mb: int = Field(1024, ge=10, le=1048576)
    timezone: str = "Asia/Kolkata"
    status: str = "ACTIVE"
    admin_full_name: str = Field(..., min_length=2, max_length=150)
    admin_email: str
    admin_password: str | None = Field(None, min_length=8, max_length=72)
    send_password_setup_email: bool = True
    force_password_reset_on_first_login: bool = True


class TenantUpdate(BaseModel):
    organization_name: str | None = None
    plan_tier: str | None = None
    max_users: int | None = Field(None, ge=1, le=5000)
    max_storage_mb: int | None = Field(None, ge=10, le=1048576)
    timezone: str | None = None
    status: str | None = None


class UserCreate(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=150)
    email: str
    password: str = Field(..., min_length=8, max_length=72)
    role: str = "EMPLOYEE"
    employee_nature: str | None = None


class UserUpdate(BaseModel):
    full_name: str | None = None
    role: str | None = None
    employee_nature: str | None = None
    is_active: bool | None = None


class UserInvitationCreate(BaseModel):
    email: str
    employee_nature: str = Field("Executive", min_length=2, max_length=80)
    role: str | None = None
    full_name: str | None = None


class InviteSendOtpRequest(BaseModel):
    invite_token: str


class InviteAcceptRequest(BaseModel):
    invite_token: str
    otp_code: str = Field(..., min_length=4, max_length=10)
    full_name: str = Field(..., min_length=2, max_length=150)
    password: str | None = Field(None, min_length=8, max_length=72)


class OtpLoginRequest(BaseModel):
    email: str


class OtpLoginVerify(BaseModel):
    email: str
    otp_code: str = Field(..., min_length=4, max_length=10)


class PlatformEmailSettingsUpdate(BaseModel):
    from_email: str = Field(..., min_length=3, max_length=255)
    from_name: str = Field("ComplianceFlow Alerts", min_length=1, max_length=255)
    reply_to_email: str | None = None
    smtp_host: str = ""
    smtp_port: int = Field(587, ge=1, le=65535)
    smtp_user: str = ""
    smtp_password: str | None = None
    clear_password: bool = False
    smtp_use_tls: bool = True
    smtp_use_ssl: bool = False
    app_base_url: str = Field("http://localhost:8000", min_length=4, max_length=255)
    is_enabled: bool = True


class TestEmailRequest(BaseModel):
    to_email: str


class GroupCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=200)
    pan_or_tax_id: str | None = None


class CompanyCreate(BaseModel):
    group_id: int
    name: str = Field(..., min_length=2, max_length=200)
    cin_or_reg_no: str | None = None
    industry: str | None = None
    country: str = "India"


class BranchCreate(BaseModel):
    company_id: int
    name: str = Field(..., min_length=2, max_length=200)
    state: str | None = None
    city: str | None = None
    address: str | None = None


class ComplianceCreate(BaseModel):
    compliance_code: str = Field(..., min_length=2, max_length=60)
    title: str = Field(..., min_length=2, max_length=250)
    category_id: int
    jurisdiction: str | None = None
    frequency: str
    due_date_rule: dict[str, Any] = Field(default_factory=dict)
    default_buffer_days: int = Field(5, ge=0, le=60)
    extended_due_date: date | None = None
    extension_circular_ref: str | None = None
    governing_act: str | None = None
    description: str | None = None
    checklist_template: list[str] = Field(default_factory=list)


class ComplianceUpdate(BaseModel):
    title: str | None = None
    category_id: int | None = None
    jurisdiction: str | None = None
    frequency: str | None = None
    due_date_rule: dict[str, Any] | None = None
    default_buffer_days: int | None = Field(None, ge=0, le=60)
    extended_due_date: date | None = None
    extension_circular_ref: str | None = None
    clear_extension: bool = False
    governing_act: str | None = None
    description: str | None = None
    checklist_template: list[str] | None = None
    is_active: bool | None = None


class GlobalDateExtensionRequest(BaseModel):
    compliance_id: int
    from_date: date | None = None
    extended_due_date: date | None = None
    new_statutory_due_date: date | None = None  # backward-compatible alias for extended_due_date
    extension_circular_ref: str | None = None
    extend_days: int | None = Field(None, ge=-30, le=180)
    adjust_management_due: bool = True


class SubscriptionCreate(BaseModel):
    compliance_id: int
    branch_id: int
    custom_buffer_days: int | None = Field(None, ge=0, le=60)
    generate_months: int = Field(12, ge=0, le=24)
    start_date: date | None = None
    maker_user_ids: list[int] = Field(default_factory=list)
    checker_user_ids: list[int] = Field(default_factory=list)
    escalation_user_ids: list[int] = Field(default_factory=list)


class OnboardingWizardRequest(BaseModel):
    group_name: str
    pan_or_tax_id: str | None = None
    company_name: str
    cin_or_reg_no: str | None = None
    industry: str | None = None
    branch_name: str
    branch_state: str | None = None
    branch_city: str | None = None
    compliance_ids: list[int] = Field(default_factory=list)
    generate_months: int = Field(12, ge=1, le=24)
    maker_user_ids: list[int] = Field(default_factory=list)
    checker_user_ids: list[int] = Field(default_factory=list)
    escalation_user_ids: list[int] = Field(default_factory=list)


class AssignmentInput(BaseModel):
    user_id: int
    assignment_role: str


class TaskCreate(BaseModel):
    compliance_id: int
    branch_id: int
    period_label: str = Field(..., min_length=2, max_length=60)
    statutory_due_date: date
    extended_due_date: date | None = None
    extension_circular_ref: str | None = None
    management_due_date: date
    allow_mgmt_after_stat: bool = False
    notes: str | None = None
    assignments: list[AssignmentInput] = Field(default_factory=list)


class TaskUpdate(BaseModel):
    status: str | None = None
    statutory_due_date: date | None = None
    extended_due_date: date | None = None
    extension_circular_ref: str | None = None
    clear_extended_due: bool = False
    management_due_date: date | None = None
    allow_mgmt_after_stat: bool = False
    filed_date: date | None = None
    acknowledgement_no: str | None = None
    reminders_enabled: bool | None = None
    snooze_until: date | None = None
    clear_snooze: bool = False
    notes: str | None = None
    checklist_items: list[dict[str, Any]] | None = None
    expected_version: int | None = None
    assignments: list[AssignmentInput] | None = None


class TaskRejectRequest(BaseModel):
    reason: str = Field(..., min_length=3, max_length=1000)


class BulkTaskActionRequest(BaseModel):
    task_ids: list[int] = Field(..., min_length=1)
    action: str  # STATUS | SNOOZE | CLEAR_SNOOZE | ASSIGN
    status: str | None = None
    snooze_until: date | None = None
    assignments: list[AssignmentInput] | None = None


class TenantSettingsUpdate(BaseModel):
    organization_name: str | None = Field(None, min_length=2, max_length=200)
    timezone: str | None = Field(None, min_length=2, max_length=64)
    brand_color: str | None = Field(None, pattern=r"^#[0-9A-Fa-f]{6}$")
    logo_data_url: str | None = None
    email_footer_text: str | None = None
    due_soon_days: int | None = Field(None, ge=1, le=30)
    stat_critical_days: int | None = Field(None, ge=0, le=14)
    skip_saturdays: bool | None = None
    webhook_url: str | None = None


class HolidayCreate(BaseModel):
    holiday_date: date
    name: str = Field(..., min_length=2, max_length=150)
    state: str | None = None
    country: str = "India"


class AuditorPassCreate(BaseModel):
    label: str = Field(..., min_length=2, max_length=150)
    company_id: int | None = None
    financial_year: str | None = None
    valid_days: int = Field(7, ge=1, le=90)


class CopilotQueryRequest(BaseModel):
    query: str = Field(..., min_length=2, max_length=500)


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=8, max_length=72)


class PasswordResetRequest(BaseModel):
    email: str


class PasswordResetConfirmRequest(BaseModel):
    email: str | None = None
    reset_token: str | None = None
    otp_code: str | None = None
    new_password: str = Field(..., min_length=8, max_length=72)


class HideRecordRequest(BaseModel):
    reason: str | None = Field(None, max_length=500)


class ReminderRunRequest(BaseModel):
    run_date: date | None = None
    period_slot: str = "MORNING"


# =============================================================================
# Platform Service Entitlements Schemas
# =============================================================================


class TenantServiceToggleRequest(BaseModel):
    is_enabled: bool
    plan_tier: str = "STANDARD"
    valid_from: date | None = None
    valid_until: date | None = None
    notes: str | None = None


class PlatformServiceCreate(BaseModel):
    service_code: str = Field(..., min_length=2, max_length=50)
    name: str = Field(..., min_length=2, max_length=160)
    short_name: str = Field(..., min_length=2, max_length=60)
    description: str | None = None
    category: str = "Compliance"
    status: str = "COMING_SOON"  # ACTIVE | BETA | COMING_SOON
    is_default_enabled: bool = False
    sort_order: int = 10


# =============================================================================
# Listed Company RPT Tracker Schemas
# =============================================================================


class RptEntityProfileUpsert(BaseModel):
    company_id: int
    is_listed: bool = True
    stock_exchanges: str | None = "NSE, BSE"
    scrip_code: str | None = None
    isin: str | None = None
    financial_year: str = "FY2026-27"
    consolidated_turnover_inr: float = Field(0.0, ge=0)
    standalone_turnover_inr: float = Field(0.0, ge=0)
    net_worth_inr: float = Field(0.0, ge=0)
    sebi_cap_inr: float = Field(10_000_000_000.0, gt=0)
    materiality_pct: float = Field(10.0, gt=0, le=100)
    brand_royalty_pct: float = Field(5.0, gt=0, le=100)
    custom_threshold_inr: float | None = Field(None, ge=0)
    omnibus_unforeseen_cap_inr: float = Field(10_000_000.0, gt=0)
    audit_committee_members: str | None = None
    company_secretary_email: str | None = None


class RptCategoryCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=60)
    name: str = Field(..., min_length=2, max_length=160)
    description: str | None = None
    section_188_applicable: bool = True
    is_brand_royalty: bool = False
    is_loan_or_guarantee: bool = False
    requires_valuation_report: bool = False
    default_arms_length_method: str | None = None


class RelatedPartyCreate(BaseModel):
    party_code: str = Field(..., min_length=2, max_length=50)
    name: str = Field(..., min_length=2, max_length=220)
    parent_party_id: int | None = None
    linked_company_id: int | None = None
    relationship_category: str
    governing_standard: str = "ALL"
    pan_tax_id: str | None = None
    cin_or_llpin: str | None = None
    ownership_pct: float | None = Field(None, ge=0, le=100)
    country: str = "India"
    is_wholly_owned_exempt: bool = False
    effective_from: date | None = None
    effective_to: date | None = None
    notes: str | None = None


class RelatedPartyUpdate(BaseModel):
    name: str | None = None
    parent_party_id: int | None = None
    linked_company_id: int | None = None
    relationship_category: str | None = None
    governing_standard: str | None = None
    pan_tax_id: str | None = None
    cin_or_llpin: str | None = None
    ownership_pct: float | None = Field(None, ge=0, le=100)
    country: str | None = None
    is_wholly_owned_exempt: bool | None = None
    effective_from: date | None = None
    effective_to: date | None = None
    is_active: bool | None = None
    notes: str | None = None


class RptApprovalLevelUpsert(BaseModel):
    level_order: int = Field(..., ge=1, le=20)
    level_code: str = Field(..., min_length=2, max_length=50)
    level_name: str = Field(..., min_length=2, max_length=120)
    description: str | None = None
    required_role: str = "MANAGER"
    default_approver_user_id: int | None = None
    applies_when: str = "ALWAYS"
    min_value_inr: float | None = Field(None, ge=0)
    requires_resolution_ref: bool = False
    is_independent_only: bool = False
    is_active: bool = True
    company_id: int | None = None


class RptApprovalCreate(BaseModel):
    company_id: int
    branch_id: int | None = None
    related_party_id: int
    category_id: int
    parent_approval_id: int | None = None
    financial_year: str = "FY2026-27"
    approval_type: str = "OMNIBUS"
    transaction_direction: str = "EXPENSE"
    nature_description: str = Field(..., min_length=3)
    approved_limit_inr: float = Field(..., gt=0)
    per_transaction_limit_inr: float | None = Field(None, gt=0)
    is_ordinary_course: bool = True
    is_arms_length: bool = True
    arms_length_basis: str | None = None
    pricing_justification: str | None = None
    is_material_modification: bool = False
    valid_from: date
    valid_to: date
    submit_immediately: bool = False
    notes: str | None = None


class RptApprovalUpdate(BaseModel):
    nature_description: str | None = None
    approved_limit_inr: float | None = Field(None, gt=0)
    per_transaction_limit_inr: float | None = Field(None, gt=0)
    is_ordinary_course: bool | None = None
    is_arms_length: bool | None = None
    arms_length_basis: str | None = None
    pricing_justification: str | None = None
    valid_from: date | None = None
    valid_to: date | None = None
    audit_committee_date: date | None = None
    ac_resolution_ref: str | None = None
    board_approval_date: date | None = None
    board_resolution_ref: str | None = None
    shareholder_approval_date: date | None = None
    shareholder_resolution_ref: str | None = None
    status: str | None = None
    notes: str | None = None


class RptApprovalStepAction(BaseModel):
    action: str  # APPROVE | REJECT
    resolution_ref: str | None = None
    meeting_date: date | None = None
    comments: str | None = None


class RptActualTransactionCreate(BaseModel):
    company_id: int
    branch_id: int | None = None
    related_party_id: int
    category_id: int
    approval_id: int | None = None
    transaction_date: date
    voucher_or_invoice_no: str | None = None
    description: str = Field(..., min_length=2)
    transaction_amount_inr: float = Field(..., gt=0)
    tax_amount_inr: float = Field(0.0, ge=0)
    outstanding_balance_inr: float = Field(0.0, ge=0)
    is_ordinary_course: bool = True
    is_arms_length: bool = True
    interest_rate_pct: float | None = Field(None, ge=0, le=100)
    tenure_months: int | None = Field(None, ge=0)
    security_details: str | None = None
    notes: str | None = None


class RptActualTransactionUpdate(BaseModel):
    approval_id: int | None = None
    unlink_approval: bool = False
    voucher_or_invoice_no: str | None = None
    description: str | None = None
    transaction_amount_inr: float | None = Field(None, gt=0)
    tax_amount_inr: float | None = Field(None, ge=0)
    outstanding_balance_inr: float | None = Field(None, ge=0)
    is_ordinary_course: bool | None = None
    is_arms_length: bool | None = None
    verification_status: str | None = None
    notes: str | None = None


class RptNonComplianceCreate(BaseModel):
    company_id: int
    related_party_id: int | None = None
    approval_id: int | None = None
    transaction_id: int | None = None
    issue_type: str = "MANUAL_OBSERVATION"
    severity: str = "HIGH"
    title: str = Field(..., min_length=3, max_length=250)
    description: str = Field(..., min_length=3)
    regulatory_reference: str | None = None
    excess_amount_inr: float = Field(0.0, ge=0)
    target_remediation_date: date | None = None
    owner_user_id: int | None = None
    root_cause: str | None = None
    remediation_plan: str | None = None


class RptNonComplianceUpdate(BaseModel):
    severity: str | None = None
    status: str | None = None
    owner_user_id: int | None = None
    target_remediation_date: date | None = None
    root_cause: str | None = None
    remediation_plan: str | None = None
    ac_note_ref: str | None = None
    closure_remarks: str | None = None


class RptDisclosureUpsert(BaseModel):
    company_id: int
    financial_year: str
    period_half: str  # H1 | H2
    due_date: date | None = None
    filed_date: date | None = None
    exchange_ref_no: str | None = None
    exchanges: str | None = None
    status: str = "DRAFT"
    notes: str | None = None


# =============================================================================
# Consultancy Services E-Commerce Portal Schemas
# =============================================================================


class ServiceTierInput(BaseModel):
    code: str = Field(..., min_length=1, max_length=40)
    name: str = Field(..., min_length=2, max_length=80)
    price_inr: float = Field(..., ge=0)
    mrp_price_inr: float | None = Field(None, ge=0)
    turnaround_days: int = Field(7, ge=1, le=365)
    features: list[str] = Field(default_factory=list)


class ConsultancyCategoryCreate(BaseModel):
    slug: str = Field(..., min_length=2, max_length=80)
    name: str = Field(..., min_length=2, max_length=120)
    description: str | None = None
    practice_area: str = "CA_CMA"  # CA_CMA | SOFTWARE | JOINT
    icon: str = "💼"
    color: str = "#4f46e5"
    sort_order: int = 10
    is_active: bool = True


class ConsultancyCategoryUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=120)
    description: str | None = None
    practice_area: str | None = None
    icon: str | None = None
    color: str | None = None
    sort_order: int | None = None
    is_active: bool | None = None


class ConsultancyServiceCreate(BaseModel):
    sku: str = Field(..., min_length=2, max_length=50)
    slug: str | None = None
    category_id: int
    title: str = Field(..., min_length=2, max_length=180)
    tagline: str = Field(..., min_length=2, max_length=260)
    description: str = Field(..., min_length=5)
    practice_area: str = "CA_CMA"  # CA_CMA | SOFTWARE | JOINT
    lead_partner: str = "CA & CMA Partner"
    billing_model: str = "FIXED"  # FIXED | MONTHLY_RETAINER | HOURLY | CUSTOM_QUOTE
    base_price_inr: float = Field(0.0, ge=0)
    mrp_price_inr: float | None = Field(None, ge=0)
    gst_rate_pct: float = Field(18.0, ge=0, le=28)
    sac_code: str = Field("998231", min_length=2, max_length=20)
    turnaround_days: int = Field(7, ge=1, le=365)
    deliverables: list[str] = Field(default_factory=list)
    required_docs: list[str] = Field(default_factory=list)
    highlights: list[str] = Field(default_factory=list)
    tiers: list[ServiceTierInput] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    has_discovery_call: bool = True
    is_featured: bool = False
    is_popular: bool = False
    is_active: bool = True
    sort_order: int = 10


class ConsultancyServiceUpdate(BaseModel):
    category_id: int | None = None
    title: str | None = Field(None, min_length=2, max_length=180)
    tagline: str | None = None
    description: str | None = None
    practice_area: str | None = None
    lead_partner: str | None = None
    billing_model: str | None = None
    base_price_inr: float | None = Field(None, ge=0)
    mrp_price_inr: float | None = Field(None, ge=0)
    gst_rate_pct: float | None = Field(None, ge=0, le=28)
    sac_code: str | None = None
    turnaround_days: int | None = Field(None, ge=1, le=365)
    deliverables: list[str] | None = None
    required_docs: list[str] | None = None
    highlights: list[str] | None = None
    tiers: list[ServiceTierInput] | None = None
    tags: list[str] | None = None
    has_discovery_call: bool | None = None
    is_featured: bool | None = None
    is_popular: bool | None = None
    is_active: bool | None = None
    sort_order: int | None = None


class ConsultancyCouponCreate(BaseModel):
    code: str = Field(..., min_length=2, max_length=40)
    description: str = Field(..., min_length=2, max_length=220)
    discount_type: str = "PERCENT"  # PERCENT | FLAT
    discount_value: float = Field(..., gt=0)
    min_order_inr: float = Field(0.0, ge=0)
    max_discount_inr: float | None = Field(None, ge=0)
    usage_limit: int | None = Field(None, ge=1)
    valid_until: date | None = None
    is_active: bool = True


class ConsultancyCouponUpdate(BaseModel):
    description: str | None = None
    discount_type: str | None = None
    discount_value: float | None = Field(None, gt=0)
    min_order_inr: float | None = Field(None, ge=0)
    max_discount_inr: float | None = Field(None, ge=0)
    usage_limit: int | None = Field(None, ge=1)
    valid_until: date | None = None
    is_active: bool | None = None


class CartLineInput(BaseModel):
    service_id: int
    tier_code: str | None = None
    quantity: int = Field(1, ge=1, le=50)


class CartQuoteRequest(BaseModel):
    items: list[CartLineInput] = Field(..., min_length=1)
    coupon_code: str | None = None
    billing_state: str = "West Bengal"


class ConsultancyOrderCreate(BaseModel):
    items: list[CartLineInput] = Field(..., min_length=1)
    coupon_code: str | None = None
    customer_name: str = Field(..., min_length=2, max_length=160)
    customer_email: str = Field(..., min_length=4, max_length=200)
    customer_phone: str = Field(..., min_length=7, max_length=40)
    company_name: str | None = Field(None, max_length=200)
    gstin: str | None = Field(None, max_length=20)
    billing_state: str = Field("West Bengal", min_length=2, max_length=80)
    billing_address: str | None = None
    preferred_date: date | None = None
    preferred_slot: str | None = Field(None, max_length=80)
    project_brief: str | None = None
    payment_method: str = "INVOICE_BANK"  # ONLINE_DEMO | INVOICE_BANK | DISCOVERY_FREE
    payment_ref: str | None = Field(None, max_length=120)


class ConsultancyOrderAdminUpdate(BaseModel):
    order_status: str | None = None
    payment_status: str | None = None
    payment_ref: str | None = None
    assigned_partner: str | None = None
    meeting_link: str | None = None
    scheduled_at: str | None = None
    internal_notes: str | None = None
    client_notes: str | None = None
    event_note: str | None = None
    event_client_visible: bool = True


class ConsultancyOrderEventCreate(BaseModel):
    status: str | None = None
    note: str = Field(..., min_length=2, max_length=1500)
    is_client_visible: bool = True


class ConsultancySettingsUpdate(BaseModel):
    store_name: str | None = Field(None, min_length=2, max_length=180)
    tagline: str | None = None
    partners_summary: str | None = None
    support_email: str | None = None
    support_phone: str | None = None
    seller_legal_name: str | None = None
    seller_gstin: str | None = None
    seller_state: str | None = None
    seller_address: str | None = None
    bank_details: str | None = None
    invoice_terms: str | None = None
    time_slots: list[str] | None = None
