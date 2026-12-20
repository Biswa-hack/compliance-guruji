# ComplianceFlow SaaS — User Acceptance Testing (UAT) Script

**Client Organization:** Tega Industries Limited  
**Public Reference Details:** NSE: `TEGA` | BSE: `543413` | ISIN: `INE011K01018` | HQ: Kolkata, West Bengal  
**Indian Plants Covered:** Kolkata HQ (WB), Samali Plant (WB), Kalyani Plant (WB), Dahej Plant (Gujarat)  
**Platform Version:** ComplianceFlow SaaS v3.0 (Compliance Tracker + Listed Co. RPT Tracker + Consultancy Store)  
**Document Date:** 20 December 2026 | **Reference Cycle:** FY 2025-26 Annual Filings & FY 2026-27 Periodic Filings  

> **Note on Test Data:** All email addresses, PANs, turnover numbers, related-party balances, invoices, and user names below are **synthetic UAT sample data** created purely for acceptance testing. Do not enter live production credentials or confidential financial figures during UAT.

---

## 1. Environment & Access

| Item | Value |
|---|---|
| Main Portal URL | `http://127.0.0.1:8000` (or deployed UAT URL) |
| Public Consultancy Storefront | `http://127.0.0.1:8000/store` |
| API / Swagger Docs | `http://127.0.0.1:8000/docs` |
| Platform Super Admin | `superadmin@complianceflow.io` / `Password@123` (UAT only) |
| Comparison Tenant (for isolation check) | `admin@apexgroup.in` / `Password@123` |

### UAT Test Accounts to Provision for Tega Industries Limited

| Role | Name (Sample) | Email (Sample) | Purpose in UAT |
|---|---|---|---|
| `TENANT_ADMIN` | Company Secretary & Compliance Lead | `cs.uat@tegaindustries.example` | Tenant ownership, hierarchy, RPT & settings |
| `MANAGER` | Plant Finance Head (Dahej / WB) | `manager.uat@tegaindustries.example` | Due dates, approvals, assignments, checker |
| `EMPLOYEE` (`MAKER`) | Tax & Statutory Executive | `maker.uat@tegaindustries.example` | Upload challans/returns, update checklist |
| `EMPLOYEE` (`CHECKER`) | Senior Accounts Reviewer | `checker.uat@tegaindustries.example` | Review, reject, or finalize filings |
| `AUDITOR` | External Statutory Auditor | `auditor.uat@tegaindustries.example` | Read-only inspection & audit ZIP download |

---

## 2. Pre-UAT Checklist

- [ ] Server started via `./start.sh` (or `uvicorn app.main:app --host 127.0.0.1 --port 8000`).
- [ ] `GET /health` returns `{"status": "ok"}`.
- [ ] Global System Compliance Library contains **24** synced 2026-27 Indian Govt templates.
- [ ] SMTP is configured for live email testing **OR** note that local preview mode writes masked logs to **Platform Email Logs**.
- [ ] Two sample PDF files ready on tester desktop (e.g., `gstr3b_ack.pdf`, `aoc4_srn.pdf`).

---

## 3. Master UAT Sample Data (Tega Industries Limited)

| Field | UAT Value |
|---|---|
| Tenant Code | `TEGA` |
| Organization Name | `Tega Industries Limited` |
| Subdomain | `tega` (`tega.complianceflow.io`) |
| Plan Tier / Quotas | `ENTERPRISE` / Max Users: `100` / Max Storage: `5120 MB` |
| Subscribed Portal Services | `COMPLIANCE_TRACKER` + `LISTED_RPT` |
| Group Company | `Tega Global Group` |
| Legal Company 1 (Listed) | `Tega Industries Limited` (CIN: `L25199WB1976PLC030532` — *verify in UAT*, Country: `India`) |
| Branches / Plants | `Kolkata HQ` (WB), `Samali Plant` (WB), `Kalyani Plant` (WB), `Dahej Plant` (Gujarat) |
| Listed RPT Profile *(Sample)* | Exchanges: `NSE, BSE` \| Scrip: `TEGA` \| ISIN: `INE011K01018` \| FY: `FY2026-27` \| Consolidated Turnover: `₹1,650 Cr` (10% materiality = `₹165 Cr`; 5% brand royalty = `₹82.5 Cr`; SEBI cap = `₹1,000 Cr`) |

---

## 4. Test Execution Matrix

Mark **Result** as `PASS`, `FAIL`, or `BLOCKED` and attach screenshot/evidence ID where relevant.

### Module A — Tenant Onboarding & First-Time Password Control

| ID | Test Scenario | Steps | Expected Result | Result | Remarks |
|---|---|---|---|---|---|
| `UAT-A01` | Passwordless Tenant Onboarding (Default) | 1. Sign in as Super Admin → **Platform Control → Tenants & Subscriptions**.<br>2. Click **+ Onboard Tenant**.<br>3. Enter `TEGA`, `tega`, `Tega Industries Limited`, `ENTERPRISE`, Admin Email `cs.uat@tegaindustries.example`.<br>4. Keep **Send email setup link (Recommended)** selected (no password entered).<br>5. Submit. | Tenant created with **`Setup Pending`** badge. No password is entered or known by Super Admin. API response contains no reset token/OTP. 24-hour setup email sent (redacted `••••••` in **Platform Email Logs**). | ☐ PASS<br>☐ FAIL | |
| `UAT-A02` | Resend Setup/Reset Link | In Tenants table, click **Send Reset** on `TEGA`. | Toast confirms 24-hour setup/reset link sent to `cs.uat@tegaindustries.example`. | ☐ PASS<br>☐ FAIL | |
| `UAT-A03` | Tenant Sets Own Password via Email Link | Click emailed `/?reset=<token>` link (or enter email + 6-digit OTP on Reset Password tab). Set a strong password (e.g. `TegaAdmin@2026!`). Sign in. | Password reset succeeds; `must_change_password` clears; **`Setup Pending`** badge disappears in Super Admin Tenants list; tenant logs straight into workspace. | ☐ PASS<br>☐ FAIL | |
| `UAT-A04` | Temporary Password Forced First-Login Gate | Create a second test tenant `TEGA-TMP` using **Set temporary password** with **Force password change on first login** checked. Log in with temp password. | App blocks workspace/sidebar and displays mandatory **Set Your Password** screen. Rejects reusing temp password. Allows entering workspace only after saving a new strong password. | ☐ PASS<br>☐ FAIL | |
| `UAT-A05` | Enable Listed Co. RPT Module | As Super Admin, click **Services** on `TEGA` → enable **`LISTED_RPT`**. | On next refresh/login by `cs.uat@tegaindustries.example`, **Listed Co. RPT Tracker** section appears in left sidebar. | ☐ PASS<br>☐ FAIL | |

---

### Module B — Multi-Tab Login & Collapsible Left Sidebar

| ID | Test Scenario | Steps | Expected Result | Result | Remarks |
|---|---|---|---|---|---|
| `UAT-B01` | Collapsible Module Headers | Click **Compliance Tracker**, **Listed Co. RPT Tracker**, **Consultancy Store**, and **Workspace** headers in left sidebar. Test **Collapse all / Expand all**. Refresh page. | Each section collapses/expands smoothly, shows chevron rotation + item count badge when collapsed, and remembers state after refresh. | ☐ PASS<br>☐ FAIL | |
| `UAT-B02` | Independent Multi-Tab Login | 1. Keep Tab 1 signed in as `superadmin@complianceflow.io`.<br>2. Open a new browser tab to `/`.<br>3. When **Active Session Detected** modal appears, click **Yes, New Login** and sign in as `cs.uat@tegaindustries.example`.<br>4. Refresh both tabs. | Tab 1 stays signed in as **Super Admin**; Tab 2 stays signed in as **Tega Tenant Admin**. Signing out of Tab 2 does **not** log out Tab 1. | ☐ PASS<br>☐ FAIL | |
| `UAT-B03` | Continue Old Session Option | Open a third tab to `/` → click **No, Continue Old**. | Third tab opens directly into the existing active session without re-entering credentials. | ☐ PASS<br>☐ FAIL | |
| `UAT-B04` | New Tab Login Shortcut | Click **New Tab Login** in the sidebar footer. | Opens `/?new_login=1` straight to login screen without disturbing current tab. | ☐ PASS<br>☐ FAIL | |

---

### Module C — Entity Hierarchy & Team RBAC

| ID | Test Scenario | Steps | Expected Result | Result | Remarks |
|---|---|---|---|---|---|
| `UAT-C01` | Create Group, Listed Company & 4 Plants | Sign in as `cs.uat@tegaindustries.example` → **Entity Hierarchy** → create `Tega Global Group` → `Tega Industries Limited` → add branches: `Kolkata HQ` (WB), `Samali Plant` (WB), `Kalyani Plant` (WB), `Dahej Plant` (Gujarat). | Full tree renders cleanly with state tags (`West Bengal` and `Gujarat`). | ☐ PASS<br>☐ FAIL | |
| `UAT-C02` | Invite Team via Email OTP | Go to **Team & RBAC** → invite Manager, Maker, Checker, and Auditor emails with respective roles. Accept one invite via **Accept Invite** tab + OTP. | User is created inside `TEGA` tenant only; OTP verification enforced; user count increments against quota. | ☐ PASS<br>☐ FAIL | |
| `UAT-C03` | Holiday Calendar (WB vs Gujarat) | Go to **Settings, Holidays & Audit** → add a WB-specific holiday and a Gujarat-specific holiday. | Holidays saved and used when shifting management due dates off holidays/weekends for each plant's state. | ☐ PASS<br>☐ FAIL | |

---

### Module D — 2026–27 Govt Compliance Master & 3-Date Tracking

| ID | Test Scenario | Steps | Expected Result | Result | Remarks |
|---|---|---|---|---|---|
| `UAT-D01` | Verify 24 Govt Templates & 3 Dates | Open **Platform Control → Global System Library** (Super Admin) and **Compliance Library** (Tega Admin). Inspect columns **`1. Mgmt Due`**, **`2. Stat Due`**, **`3. Extended Due`**. | All 24 templates display with accurate 2026–27 dates:<br>• `ROC-AOC4`: Stat `2026-10-30` → Ext **`2026-12-31`** *(MCA Circular 05/2026)*<br>• `ROC-MGT7`: Stat `2026-11-29` → Ext **`2027-01-31`** *(MCA Circular 05/2026)*<br>• `CMA-CRA4`: Stat `2026-10-30` → Ext **`2026-12-31`** *(MCA Circular 06/2026)*<br>• `TAX-AUDIT-44AB`: Stat `2026-09-30` → Ext **`2026-10-21`** *(CBDT Circular 07/2026)*<br>• `ITR-AUDIT`: Stat `2026-10-31` → Ext **`2026-11-21`** *(CBDT Circular 07/2026)*<br>• `RBI-FLA`: Stat `2026-07-15` → Ext **`2026-07-31`**<br>• `ROC-DIR3KYC`: 3-year cycle **`2028-06-30`**<br>• `GST-GSTR9`: `2026-12-31` | ☐ PASS<br>☐ FAIL | |
| `UAT-D02` | Sync Govt Master Dates Button | As Super Admin, click **Sync Govt Master Dates**. | Returns success toast with `24` templates synced; idempotent (no duplicate rows created). | ☐ PASS<br>☐ FAIL | |
| `UAT-D03` | Subscribe Plants & Verify 3-Date Task Generation | As Tega Admin, subscribe:<br>• `Kolkata HQ` → `ROC-AOC4`, `ROC-MGT7`, `CMA-CRA4`, `TDS-24Q`, `TDS-26Q`, `ADV-TAX`<br>• `Samali Plant` & `Kalyani Plant` → `GST-GSTR1`, `GST-GSTR3B`, `PF-ECR`, `ESIC-MONTHLY`<br>• `Dahej Plant` → `GST-GSTR1`, `GST-GSTR3B`, `TDS-CHALLAN`, `FACTORY-RENEWAL`<br>Generate **12 months**. | Tasks auto-generate without duplicates. Verify:<br>• `TDS-CHALLAN` shows `7th` for Apr–Feb and **`30 Apr`** for March deductions.<br>• `ADV-TAX` shows `15 Jun / 15 Sep / 15 Dec / 15 Mar`.<br>• `ROC-AOC4` preserves `statutory_due_date = 2026-10-30`, sets `extended_due_date = 2026-12-31`, and computes `management_due_date` 15 days prior. | ☐ PASS<br>☐ FAIL | |
| `UAT-D04` | Push Global Govt Extension (Preserving Statutory Date) | 1. Override one `GST-GSTR3B` task's date manually in Tega.<br>2. As Super Admin, click **Push Extension** on `GST-GSTR3B` → set `+7 days` and Circular Ref `CBIC Notification UAT-01/2026`. | Open **non-overridden** tasks receive `extended_due_date` + circular ref + adjusted `management_due_date`, while **`statutory_due_date` stays untouched**. Manually overridden task is skipped. | ☐ PASS<br>☐ FAIL | |

---

### Module E — Maker-Checker Workflow, Evidence Vault & Escalations

| ID | Test Scenario | Steps | Expected Result | Result | Remarks |
|---|---|---|---|---|---|
| `UAT-E01` | Completion Gate Enforcement | Log in as `MAKER` → open a `PENDING` `GST-GSTR3B` task → try changing status to `COMPLETED` without uploading a filed return or entering ARN. | Blocked with clear **Completion Gate** error requiring Filed Date, Acknowledgement No, and Filed Return/Challan/Receipt upload. | ☐ PASS<br>☐ FAIL | |
| `UAT-E02` | Checklist, Upload, Preview & Submit for Review | Complete checklist steps → upload `gstr3b_ack.pdf` as `FILED_RETURN` → click **Preview** → enter Filed Date & ARN → change status to `PENDING_REVIEW`. | PDF renders inline side-by-side in drawer; smart PDF extraction hints populate; task moves to `PENDING_REVIEW`. | ☐ PASS<br>☐ FAIL | |
| `UAT-E03` | Checker Rejection & Re-submission | Log in as `CHECKER` → click **Reject & Return to Maker** with reason `"GSTR-2B mismatch of ₹12,450"`. | Rejection banner displays on task for Maker; status returns; Checker then re-reviews and marks `COMPLETED`. | ☐ PASS<br>☐ FAIL | |
| `UAT-E04` | Employee Cannot Edit Dates | As `EMPLOYEE`, try editing `Management`, `Statutory`, or `Extended Due Date`. | Inputs are disabled in UI; direct API `PATCH` returns `403 Forbidden`. | ☐ PASS<br>☐ FAIL | |
| `UAT-E05` | Reminder Digest & Stop Rule | Run reminder digest (**Email & Audit Logs** / Super Admin trigger). Verify completed task is excluded while open overdue/due-soon tasks appear with **Mgmt Due**, **Stat Due**, and **Extended Due** columns. | Digest includes 3 date columns for open tasks; completed task receives zero further reminders. | ☐ PASS<br>☐ FAIL | |

---

### Module F — Listed Company RPT Tracker (SEBI LODR Reg 23 / Sec 188)

| ID | Test Scenario | Steps | Expected Result | Result | Remarks |
|---|---|---|---|---|---|
| `UAT-F01` | Configure Listed Entity Profile | Open **Listed Co. RPT Tracker → Party Tree & Masters** → set `Tega Industries Limited` as Listed (`NSE, BSE`, `TEGA`, `INE011K01018`), Consolidated Turnover `₹1,650 Cr`, Materiality `10%`, Brand Royalty `5%`. | Thresholds auto-compute (`₹165 Cr` material RPT, `₹82.5 Cr` royalty, capped at `₹1,000 Cr` SEBI limit). | ☐ PASS<br>☐ FAIL | |
| `UAT-F02` | Build Related Party Tree | Add sample related parties:<br>• `Tega Holding Pte Ltd (Sample)` (`HOLDING`)<br>• `Tega Engineering India Pvt Ltd (Sample)` (`SUBSIDIARY`)<br>• `Tega Global WOS Ltd (Sample)` (`WHOLLY_OWNED_SUBSIDIARY`, WOS-exempt)<br>• `Key Managerial Personnel (Sample)` (`KMP`) | Hierarchical ownership tree renders with governing standard badges (`SEBI LODR`, `Sec 188`, `Ind AS 24`). | ☐ PASS<br>☐ FAIL | |
| `UAT-F03` | Approval Workflow & Omnibus Limit | Create an Omnibus approval for `Purchase of Goods` (`₹50 Cr` limit) → route through approval hierarchy to `ACTIVE`. | Status transitions cleanly with resolution reference captured. | ☐ PASS<br>☐ FAIL | |
| `UAT-F04` | Actual Transaction & Breach Alert | Record an actual transaction within limit, then record one exceeding approved limit (e.g. `₹55 Cr` cumulative against `₹50 Cr`). | Dashboard utilization bar crosses 100% and **Non-Compliance Tracker** flags the breach automatically for Audit Committee remediation. | ☐ PASS<br>☐ FAIL | |
| `UAT-F05` | Reg 23(9) Half-Yearly Disclosure | Open **Reg 23(9) Disclosures** → generate/save `H1 FY2026-27` filing record. | Disclosure summary consolidates actual transactions cleanly for NSE/BSE filing. | ☐ PASS<br>☐ FAIL | |

---

### Module G — Exports, Auditor Portal & Security

| ID | Test Scenario | Steps | Expected Result | Result | Remarks |
|---|---|---|---|---|---|
| `UAT-G01` | Excel / CSV Export (3 Dates) | From **Dashboard & Tasks**, download Excel (`.xlsx`) and CSV exports. | File contains **`Management Due Date`**, **`Statutory Due Date`**, AND **`Extended Due Date`** columns. | ☐ PASS<br>☐ FAIL | |
| `UAT-G02` | Guest External Auditor Portal | Generate a time-limited Auditor Pass in **Settings, Holidays & Audit** → open `/?audit=<token>` in an incognito window. | External auditor views read-only tasks & evidence vault and downloads Evidence ZIP without needing a user license. | ☐ PASS<br>☐ FAIL | |
| `UAT-G03` | Auditor Read-Only Enforcement | Log in as `auditor.uat@tegaindustries.example` → attempt to create/edit a task or upload evidence. | Blocked (`403 Forbidden`); read-only viewing and exports work. | ☐ PASS<br>☐ FAIL | |
| `UAT-G04` | Audit Hash Chain & Soft-Hide | Hide a document in the Evidence Vault (verify preserved in audit history, not deleted). Verify audit chain integrity as Super Admin. | Hard delete is blocked by DB trigger; audit log hash chain reports **VALID / INTACT**. | ☐ PASS<br>☐ FAIL | |
| `UAT-G05` | Strict Cross-Tenant Isolation | Sign in as `admin@apexgroup.in` in a separate tab → try searching Tega tasks or accessing a Tega task/doc ID via URL/API. | Zero Tega data visible; API returns `404` / `403`. | ☐ PASS<br>☐ FAIL | |

---

### Module H — Consultancy Services E-Commerce Portal

| ID | Test Scenario | Steps | Expected Result | Result | Remarks |
|---|---|---|---|---|---|
| `UAT-H01` | Public Storefront Browse & Filter | Open `/store` without logging in → filter **CA & CMA Advisory**, **Software & Tech**, and **Joint FinTech Suites** → search `Cost Audit` and `Tally`. | Store loads cleanly with all categories, package counts, turnaround days, and offers (`WELCOME10`, `STARTUP15`, `COMBO2500`). | ☐ PASS<br>☐ FAIL | |
| `UAT-H02` | Cart, Coupon & GST Split (WB vs GJ) | Add `Cost Audit & CAS-4` + `Tally/Zoho API Integration` → apply `STARTUP15` → switch Place of Supply between **West Bengal** (same state as seller) and **Gujarat** (Dahej plant). | **West Bengal** shows **CGST + SGST**; **Gujarat** shows **IGST**; typing customer info in checkout does not reset when switching state. | ☐ PASS<br>☐ FAIL | |
| `UAT-H03` | Checkout, Invoice & Order Tracking | Place order via **Tax Invoice / Bank Transfer** → open **View / Print Tax Invoice** → verify wrong email on **Track Booking** is rejected (`404`) and correct email displays live stepper + timeline. | Unique ref `CS-2026-xxxx` generated; printable GST-ready invoice shows SAC codes & GST breakup; tracking protects customer privacy. | ☐ PASS<br>☐ FAIL | |
| `UAT-H04` | Super Admin Fulfillment | As Super Admin → **Consultancy Store → Catalog & Orders Admin** → update order to `IN_PROGRESS`, assign partner, add Meet link + internal note + client-visible update → open Invoice link. | Invoice opens properly in new tab; client sees meeting link & client-visible update, while internal note stays hidden. | ☐ PASS<br>☐ FAIL | |

---

## 5. Defect Log Template

| Defect ID | UAT Case ID | Severity (`Critical`/`High`/`Medium`/`Low`) | Description | Steps to Reproduce | Owner | Status |
|---|---|---|---|---|---|---|
| `DEF-001` | | | | | | Open |
| `DEF-002` | | | | | | Open |
| `DEF-003` | | | | | | Open |

---

## 6. UAT Exit Criteria & Sign-Off

**Exit Criteria:**
- 100% of `Critical` and `High` test cases (Modules A, D, E, F, G) marked `PASS`.
- Zero open `Critical` security, tenant-isolation, or data-integrity defects.
- Official statutory/extended dates reviewed and confirmed by Tega Industries' Company Secretary & Tax Lead.

| Role | Name | Signature | Date | Decision |
|---|---|---|---|---|
| Company Secretary / Compliance Head | | | | ☐ Approve ☐ Conditional ☐ Reject |
| CFO / Head of Finance & Costing | | | | ☐ Approve ☐ Conditional ☐ Reject |
| Plant HR / EHS Lead (Samali / Kalyani / Dahej) | | | | ☐ Approve ☐ Conditional ☐ Reject |
| IT / Security Lead | | | | ☐ Approve ☐ Conditional ☐ Reject |
| Vendor QA / Implementation Partner | | | | ☐ Approve ☐ Conditional ☐ Reject |
