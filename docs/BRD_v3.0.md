# Business Requirements Document (BRD v3.0)
**Project:** Multi-Tenant Compliance Management SaaS Platform (`ComplianceFlow SaaS`)

## Implemented Capabilities
1. **Multi-Tenant SaaS Control Plane**: Super Admin onboarding (`tenants`), plan quotas (`max_users`, `max_storage_mb`), workspace suspension, Global System Compliance Library (`is_system = TRUE`), and Global Statutory Date Extensions (skipping manually overridden tasks `is_date_overridden = TRUE`).
2. **Tenant Onboarding & Entity Hierarchy**: Guided Onboarding Wizard + CRUD for `Group → Company → Branch` and team RBAC (`TENANT_ADMIN`, `MANAGER`, `EMPLOYEE`, `AUDITOR`).
3. **System Events vs. Private Custom Events**: Tenants subscribe to global system events or create isolated custom events (`is_system = FALSE`), auto-generating monthly/quarterly/half-yearly/annual tasks with dual due dates (`management_due_date <= statutory_due_date`).
4. **Multi-Employee Workflow & Evidence Vault**: `MAKER`, `CHECKER`, and `ESCALATION_CC` assignments; tenant-isolated document vault (`/{tenant_id}/{company_id}/{branch_id}/{fy}/{task_code}/`); Completion Gate requiring `filed_date`, `acknowledgement_no`, and uploaded `FILED_RETURN` / `CHALLAN` / `RECEIPT`.
5. **Automated Escalation Engine**: Consolidated tenant-scoped HTML email digests across `DUE_SOON`, `MGMT_OVERDUE`, `STAT_CRITICAL` (twice daily), and `STAT_OVERDUE` tiers, stopping automatically on `COMPLETED` / `NOT_APPLICABLE` or `snooze_until`.
6. **Reporting & Audit**: KPI summary, monthly Compliance Calendar, Excel/CSV/Evidence ZIP exports, `email_logs`, and `audit_logs`.
