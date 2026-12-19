# ComplianceFlow SaaS — Multi-Tenant Compliance Management Platform

Self-hosted, multi-tenant Compliance Management SaaS implementing **BRD v3.0**:
- **Multi-Tenant Isolation**: Strict `tenant_id` scoping extracted exclusively from signed JWTs + PostgreSQL Row-Level Security (`db/rls_policies.sql`).
- **SaaS Super Admin Portal**: Tenant onboarding, plan/user/storage quotas, workspace suspension, Global System Compliance Library, and one-click Global Statutory Date Extensions.
- **Entity Hierarchy**: `Group Company → Legal Company → Branch` inside each tenant + Guided Onboarding Wizard.
- **System Library + Custom Events**: Tenants subscribe to centrally maintained statutory events (GST, PF, ESIC, TDS, ROC, Factory License) or create private custom tenant events, with 12-month task auto-generation.
- **Dual Due Dates & Multi-Employee Assignments**: Statutory vs. Management due dates (`management <= statutory`), `MAKER`, `CHECKER`, and `ESCALATION_CC` roles.
- **Evidence Vault & Completion Gate**: Tenant-prefixed file storage, storage quota tracking, authenticated downloads, and mandatory Filed Date + Acknowledgement No + Filed Return/Challan upload before marking `COMPLETED`.
- **Automated Daily Escalation Engine**: `APScheduler` morning & afternoon jobs sending tenant-scoped consolidated HTML digests (`DUE_SOON`, `MGMT_OVERDUE`, `STAT_CRITICAL`, `STAT_OVERDUE`), Maker-to-Checker handoff on `PENDING_REVIEW`, `snooze_until`, `email_logs`, and automatic stop on completion.
- **Reports & Audit**: KPI cards, Calendar view, Excel (`.xlsx`), CSV, and Audit-Ready Evidence ZIP exports, plus immutable `audit_logs`.
- **Modular Portal Service Subscriptions**: Tenants only access the services they subscribe to (`PlatformService` & `TenantService` entitlements, Super Admin toggle panel, API gating via `require_tenant_service`). Upcoming modules like **GST Return Automation** and **TDS Return Automation** are registered in the catalog ready for activation.
- **Listed Company RPT Tracker (`LISTED_RPT`)**: SEBI LODR Reg 23 / Companies Act 2013 Sec 177 & 188 / Ind AS 24 service featuring:
  - Listed entity profiles & auto-computed materiality thresholds (lower of ₹1,000 Cr or 10% annual consolidated turnover; 5% for Brand/Royalty under Reg 23(1A)).
  - Hierarchical Related Party Master (`Ultimate Holding → Holding → Subsidiary → Step-Down / Associate / KMP`).
  - Configurable multi-level Approval Hierarchy Matrix (`Business Unit → Finance/CFO → Audit Committee → Board → Shareholders`) with mandatory resolution references.
  - Prior / Omnibus / Specific / Ratification approval register with live utilization & balance tracking (plus 1-year Omnibus rule validation).
  - Actual Transaction Register with bulk CSV import & instant automated breach checking.
  - Automated Non-Compliance & Exception Tracker (unapproved RPTs, limit breaches, per-txn cap breaches, missing Board/Shareholder approvals, >80% utilization warnings, overdue Reg 23(9) disclosures) with remediation workflow & Excel export.
  - Half-yearly SEBI Reg 23(9) stock exchange disclosure tracker & Excel/CSV exports + Evidence Vault.

## Quick Start (Local)

```powershell
# 1. Activate virtual environment (or create one and install requirements.txt)
.\.venv\Scripts\Activate.ps1

# 2. Run the server (auto-initializes SQLite DB and seeds demo tenants)
uvicorn app.main:app --reload --port 8000
```

Open `http://localhost:8000` (API docs at `http://localhost:8000/docs`).

## Production Self-Hosting (Docker Compose + PostgreSQL 16)

```bash
cp .env.example .env
# Edit SECRET_KEY, SMTP settings, and Postgres/MinIO passwords
docker compose up -d --build
# Apply PostgreSQL RLS policies after initial startup:
docker compose exec -T postgres psql -U compliance -d compliance_saas < db/rls_policies.sql
```

## Running Tests

```powershell
.\.venv\Scripts\pytest.exe -v
```
