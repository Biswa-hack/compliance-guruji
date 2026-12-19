/* ComplianceFlow Portal — Service Subscriptions & Listed Company RPT Tracker Module */

const rptState = {
  masterTab: "parties",
  parties: [],
  categories: [],
  profiles: [],
  levels: [],
  approvals: [],
  users: [],
};

function fmtInr(val) {
  const n = Number(val || 0);
  return "₹" + n.toLocaleString("en-IN", { maximumFractionDigits: 2 });
}

function fmtCr(val) {
  const n = Number(val || 0);
  if (Math.abs(n) >= 1e7) return `₹${(n / 1e7).toFixed(2)} Cr`;
  if (Math.abs(n) >= 1e5) return `₹${(n / 1e5).toFixed(2)} L`;
  return fmtInr(n);
}

function sevBadge(sev) {
  const map = {
    CRITICAL: "badge-darkred",
    HIGH: "badge-red",
    MEDIUM: "badge-amber",
    LOW: "badge-blue",
  };
  return `<span class="badge ${map[sev] || "badge-neutral"}">${esc(sev)}</span>`;
}

function rptStatusBadge(st) {
  const map = {
    ACTIVE: "badge-green",
    APPROVED: "badge-green",
    COMPLIANT: "badge-green",
    FILED: "badge-green",
    CLOSED: "badge-green",
    WAIVED_BY_AC: "badge-indigo",
    PENDING_APPROVAL: "badge-amber",
    WARNING: "badge-amber",
    UNDER_REVIEW: "badge-amber",
    RATIFICATION_IN_PROGRESS: "badge-orange",
    PREPARED: "badge-blue",
    AC_NOTED: "badge-indigo",
    DRAFT: "badge-neutral",
    REJECTED: "badge-red",
    NON_COMPLIANT: "badge-darkred",
    OPEN: "badge-red",
    EXPIRED: "badge-red",
  };
  return `<span class="badge ${map[st] || "badge-neutral"}">${esc((st || "").replace(/_/g, " "))}</span>`;
}

function canRptEdit() {
  return state.user && state.user.role !== "AUDITOR";
}

function canRptManage() {
  return state.user && (state.user.role === "MANAGER" || state.user.role === "TENANT_ADMIN");
}

async function loadRptMasters() {
  const [profiles, categories, parties, levels, users] = await Promise.all([
    api("/api/rpt/profiles"),
    api("/api/rpt/categories"),
    api("/api/rpt/parties"),
    api("/api/rpt/approval-levels"),
    api("/api/users"),
  ]);
  rptState.profiles = profiles;
  rptState.categories = categories;
  rptState.parties = parties;
  rptState.levels = levels;
  rptState.users = users;
}

/* ==================== TENANT: MY SERVICES & SUBSCRIPTIONS ==================== */
async function renderMyServices() {
  document.getElementById("page-title").textContent = "Services & Subscriptions";
  document.getElementById("page-subtitle").textContent = "Modules enabled for your organization and upcoming portal automation services.";
  document.getElementById("topbar-actions").innerHTML = "";

  const services = await api("/api/services/my-subscriptions");
  document.getElementById("view-container").innerHTML = `
    <div class="service-grid">
      ${services
        .map((s) => {
          const isSoon = s.catalog_status === "COMING_SOON";
          const cls = s.is_active ? "active-svc" : (isSoon ? "soon-svc" : "unsub-svc");
          const badge = s.is_active
            ? `<span class="badge badge-green">SUBSCRIBED &bull; ACTIVE</span>`
            : isSoon
            ? `<span class="badge badge-neutral">COMING SOON</span>`
            : `<span class="badge badge-amber">NOT SUBSCRIBED</span>`;
          return `<div class="service-card ${cls}">
            <div class="between">
              <span class="badge badge-indigo">${esc(s.category)}</span>
              ${badge}
            </div>
            <div>
              <h3 style="margin:4px 0 6px;font-size:16px;">${esc(s.name)}</h3>
              <p class="muted">${esc(s.description || "")}</p>
            </div>
            <div class="row-gap" style="margin-top:auto;">
              ${s.plan_tier ? `<span class="muted">Plan: <b>${esc(s.plan_tier)}</b></span>` : ""}
              ${s.valid_until ? `<span class="muted">Valid till: <b>${esc(s.valid_until)}</b></span>` : ""}
              ${s.is_active && s.service_code === "LISTED_RPT" ? `<button class="btn btn-primary btn-sm" onclick="state.view='rpt-dashboard';renderNav();renderCurrentView();">Open RPT Tracker</button>` : ""}
              ${s.is_active && s.service_code === "COMPLIANCE_TRACKER" ? `<button class="btn btn-primary btn-sm" onclick="state.view='dashboard';renderNav();renderCurrentView();">Open Compliance</button>` : ""}
            </div>
          </div>`;
        })
        .join("")}
    </div>
    <div class="card">
      <h4 style="margin:0 0 6px;">Modular SaaS Architecture</h4>
      <p class="muted">Your workspace unlocks only the services you subscribe to. Future modules such as <b>GST Return Automation</b> and <b>TDS Return Automation</b> can be activated anytime by the SaaS administrator without creating a new account.</p>
    </div>
  `;
}

/* ==================== SUPER ADMIN: PORTAL SERVICE CATALOG ==================== */
async function renderSuperAdminServices() {
  document.getElementById("page-title").textContent = "Portal Service Catalog";
  document.getElementById("page-subtitle").textContent = "Manage modular portal services that tenants can subscribe to (GST Automation, TDS Automation, RPT, etc.).";
  document.getElementById("topbar-actions").innerHTML = `<button id="btn-new-svc" class="btn btn-primary btn-sm">+ Register New Service</button>`;

  const services = await api("/api/super-admin/services");
  document.getElementById("view-container").innerHTML = `
    <div class="service-grid">
      ${services
        .map((s) => `
        <div class="service-card ${s.status === "ACTIVE" ? "active-svc" : "soon-svc"}">
          <div class="between">
            <span class="badge badge-indigo">${esc(s.service_code)}</span>
            <span class="badge ${s.status === "ACTIVE" ? "badge-green" : "badge-neutral"}">${esc(s.status)}</span>
          </div>
          <div>
            <h3 style="margin:4px 0 6px;font-size:16px;">${esc(s.name)}</h3>
            <p class="muted">${esc(s.description || "")}</p>
          </div>
          <div class="between" style="margin-top:auto;">
            <span class="muted">${esc(s.category)}</span>
            <span class="badge badge-blue">${s.subscribed_tenant_count} Tenant(s)</span>
          </div>
        </div>`)
        .join("")}
    </div>
  `;

  document.getElementById("btn-new-svc").onclick = () => {
    openModal("Register Portal Service Module", `<form id="svc-form" class="stack-md">
      <div class="grid-2">
        <div class="field"><label>Service Code</label><input id="sv-code" required placeholder="e.g. ROC_FILING" /></div>
        <div class="field"><label>Short Name</label><input id="sv-short" required placeholder="ROC Automation" /></div>
      </div>
      <div class="field"><label>Service Name</label><input id="sv-name" required placeholder="MCA / ROC Annual Filing Automation" /></div>
      <div class="grid-3">
        <div class="field"><label>Category</label><input id="sv-cat" value="Tax Automation" /></div>
        <div class="field"><label>Status</label><select id="sv-status"><option>COMING_SOON</option><option>BETA</option><option>ACTIVE</option></select></div>
        <div class="field"><label>Sort Order</label><input id="sv-order" type="number" value="10" /></div>
      </div>
      <div class="field"><label>Description</label><textarea id="sv-desc" rows="2"></textarea></div>
      <button class="btn btn-primary">Save Service Module</button>
    </form>`);
    document.getElementById("svc-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/super-admin/services", {
          method: "POST",
          body: JSON.stringify({
            service_code: document.getElementById("sv-code").value,
            short_name: document.getElementById("sv-short").value,
            name: document.getElementById("sv-name").value,
            category: document.getElementById("sv-cat").value,
            status: document.getElementById("sv-status").value,
            sort_order: Number(document.getElementById("sv-order").value),
            description: document.getElementById("sv-desc").value,
          }),
        });
        closeModal();
        toast("Service module registered.");
        renderSuperAdminServices();
      } catch (err) { toast(err.message, true); }
    };
  };
}

async function openTenantServicesModal(tenantId, orgName) {
  const services = await api(`/api/super-admin/tenants/${tenantId}/services`);
  openModal(`Manage Services — ${orgName}`, `
    <div class="stack-md">
      <p class="muted">Enable or disable portal modules for this tenant. Unsubscribed modules are hidden from the UI and blocked on the API.</p>
      <table>
        <thead><tr><th>Service</th><th>Category</th><th>Catalog Status</th><th>Subscription</th><th>Action</th></tr></thead>
        <tbody>
          ${services
            .map((s) => `<tr>
              <td><b>${esc(s.name)}</b><div class="muted">${esc(s.service_code)}</div></td>
              <td>${esc(s.category)}</td>
              <td><span class="badge ${s.catalog_status === "ACTIVE" ? "badge-green" : "badge-neutral"}">${esc(s.catalog_status)}</span></td>
              <td>${s.is_active ? `<span class="badge badge-green">ENABLED</span>` : `<span class="badge badge-neutral">DISABLED</span>`}</td>
              <td>
                ${s.catalog_status === "COMING_SOON"
                  ? `<span class="muted">Upcoming</span>`
                  : `<button class="btn btn-sm ${s.is_active ? "btn-danger" : "btn-success"} toggle-tsvc" data-code="${esc(s.service_code)}" data-next="${s.is_active ? "0" : "1"}">${s.is_active ? "Disable" : "Enable"}</button>`
                }
              </td>
            </tr>`)
            .join("")}
        </tbody>
      </table>
    </div>
  `);
  document.querySelectorAll(".toggle-tsvc").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await api(`/api/super-admin/tenants/${tenantId}/services/${btn.dataset.code}`, {
          method: "PUT",
          body: JSON.stringify({ is_enabled: btn.dataset.next === "1", plan_tier: "STANDARD" }),
        });
        toast(`Updated ${btn.dataset.code} subscription.`);
        openTenantServicesModal(tenantId, orgName);
        if (state.view === "sa-tenants") renderSuperAdminTenants();
      } catch (err) { toast(err.message, true); }
    };
  });
}

/* ==================== RPT DASHBOARD ==================== */
async function renderRptDashboard() {
  document.getElementById("page-title").textContent = "Listed Company RPT Dashboard";
  document.getElementById("page-subtitle").textContent = "SEBI LODR Reg 23 / Companies Act Sec 188 / Ind AS 24 — Approvals, Actuals & Non-Compliance Monitor.";
  document.getElementById("topbar-actions").innerHTML = `
    ${canRptManage() ? `<button id="rpt-run-scan" class="btn btn-danger btn-sm">Run Compliance Scan</button>` : ""}
    <button id="rpt-export-239" class="btn btn-sm">Export Reg 23(9) Excel</button>
    ${canRptEdit() ? `<button id="rpt-quick-txn" class="btn btn-primary btn-sm">+ Record Actual</button>` : ""}
  `;

  const [ov] = await Promise.all([api("/api/rpt/overview"), loadRptMasters()]);

  document.getElementById("view-container").innerHTML = `
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">Active Approvals</div><div class="kpi-val">${ov.active_approvals}</div><div class="muted">${ov.pending_approvals} pending workflow</div></div>
      <div class="kpi-card" style="border-left-color:#2563eb;"><div class="kpi-label">Approved Limit</div><div class="kpi-val">${fmtCr(ov.total_approved_limit_inr)}</div><div class="muted">${ov.material_approvals} material RPT(s)</div></div>
      <div class="kpi-card" style="border-left-color:#059669;"><div class="kpi-label">Actual Recorded</div><div class="kpi-val">${fmtCr(ov.total_actual_value_inr)}</div><div class="muted">${ov.total_transactions} transactions</div></div>
      <div class="kpi-card" style="border-left-color:#d97706;"><div class="kpi-label">Unapproved Txns</div><div class="kpi-val">${ov.unapproved_transactions}</div><div class="muted">${ov.non_compliant_transactions} non-compliant</div></div>
      <div class="kpi-card" style="border-left-color:#dc2626;"><div class="kpi-label">Open Exceptions</div><div class="kpi-val">${ov.open_non_compliances}</div><div class="muted">${ov.critical_non_compliances} critical</div></div>
      <div class="kpi-card" style="border-left-color:#7f1d1d;"><div class="kpi-label">Exposure Amount</div><div class="kpi-val">${fmtCr(ov.total_exposure_inr)}</div><div class="muted">${ov.total_related_parties} active parties</div></div>
    </div>

    <div class="grid-2">
      <div class="card stack-md">
        <div class="between">
          <h3 style="margin:0;font-size:15px;">Omnibus &amp; Limit Utilization Alerts (&ge;75%)</h3>
          <button class="btn btn-sm" onclick="state.view='rpt-approvals';renderNav();renderCurrentView();">View Approvals</button>
        </div>
        ${ov.utilization_alerts.length === 0
          ? `<p class="muted">All active RPT approvals are well within their approved limits (&lt;75% utilized).</p>`
          : ov.utilization_alerts.map((a) => `
            <div class="stack-sm">
              <div class="between">
                <span><b>${esc(a.approval_code)}</b> &bull; ${esc(a.related_party_name)}</span>
                <span class="badge ${a.is_breached ? "badge-darkred" : (a.utilization_pct >= 80 ? "badge-amber" : "badge-blue")}">${a.utilization_pct}%</span>
              </div>
              <div class="progress-track">
                <div class="progress-fill" style="width:${Math.min(a.utilization_pct, 100)}%;background:${a.is_breached ? "#dc2626" : (a.utilization_pct >= 80 ? "#d97706" : "#2563eb")};"></div>
              </div>
              <div class="muted">${fmtCr(a.utilized_amount_inr)} utilized of ${fmtCr(a.approved_limit_inr)} (${esc(a.company_name)})</div>
            </div>`).join("")}
      </div>

      <div class="card stack-md">
        <div class="between">
          <h3 style="margin:0;font-size:15px;">Regulatory Guardrails Active</h3>
          <button class="btn btn-sm" onclick="state.view='rpt-masters';rptState.masterTab='profiles';renderNav();renderCurrentView();">Configure Entity</button>
        </div>
        <div class="notice-box notice-info">
          <b>SEBI LODR Reg 23(1) Materiality:</b> Lower of ₹1,000 Cr or 10% of annual consolidated turnover (auto-evaluated on every approval).
        </div>
        <div class="notice-box notice-warn">
          <b>Brand / Royalty Reg 23(1A):</b> Stricter 5% of annual consolidated turnover threshold triggers Shareholders' approval.
        </div>
        <div class="notice-box notice-ok">
          <b>Approval Hierarchy:</b> Business Unit &rarr; Finance/CFO &rarr; Audit Committee (IDs) &rarr; Board (Sec 188) &rarr; Shareholders (Material RPT).
        </div>
      </div>
    </div>
  `;

  document.getElementById("rpt-export-239").onclick = () => downloadWithAuth("/api/rpt/exports/reg23-9.xlsx", "SEBI_Reg_23_9_RPT_Disclosure.xlsx");
  const scanBtn = document.getElementById("rpt-run-scan");
  if (scanBtn) {
    scanBtn.onclick = async () => {
      try {
        const res = await api("/api/rpt/non-compliances/scan", { method: "POST" });
        toast(`Scan complete: ${res.transactions_scanned} txns checked, ${res.new_non_compliances} new exception(s) logged.`);
        renderRptDashboard();
      } catch (err) { toast(err.message, true); }
    };
  }
  const qtBtn = document.getElementById("rpt-quick-txn");
  if (qtBtn) qtBtn.onclick = () => openRecordTxnModal(() => renderRptDashboard());
}

/* ==================== RPT APPROVALS & HIERARCHY WORKFLOW ==================== */
async function renderRptApprovals() {
  document.getElementById("page-title").textContent = "RPT Approvals & Workflow Hierarchy";
  document.getElementById("page-subtitle").textContent = "Prior, Omnibus, Specific & Ratification approvals with multi-level Audit Committee / Board / Shareholder hierarchy.";
  document.getElementById("topbar-actions").innerHTML = canRptEdit()
    ? `<button id="btn-new-rpt-app" class="btn btn-primary btn-sm">+ New RPT Approval</button>`
    : "";

  await loadRptMasters();
  const approvals = await api("/api/rpt/approvals");
  rptState.approvals = approvals;

  document.getElementById("view-container").innerHTML = `
    <div class="card table-wrap">
      <table>
        <thead>
          <tr><th>Code</th><th>Listed Entity / Party</th><th>Category &amp; Type</th><th>Limit / Utilized</th><th>Validity</th><th>Tags</th><th>Workflow Status</th><th>Action</th></tr>
        </thead>
        <tbody>
          ${approvals.length === 0 ? `<tr><td colspan="8" class="muted">No RPT approvals recorded yet.</td></tr>` : approvals.map((a) => `
            <tr class="clickable" data-app-id="${a.id}">
              <td><b>${esc(a.approval_code)}</b><div class="muted">${esc(a.financial_year)}</div></td>
              <td><b>${esc(a.related_party_name)}</b><div class="muted">${esc(a.company_name)}</div></td>
              <td>${esc(a.category_name)}<div class="muted">${esc(a.approval_type)} &bull; ${esc(a.transaction_direction)}</div></td>
              <td>
                <div class="amt">${fmtCr(a.utilized_amount_inr)} / ${fmtCr(a.approved_limit_inr)}</div>
                <div class="progress-track" style="margin-top:4px;"><div class="progress-fill" style="width:${Math.min(a.utilization_pct, 100)}%;background:${a.utilization_pct > 100 ? "#dc2626" : (a.utilization_pct >= 80 ? "#d97706" : "#059669")};"></div></div>
                <div class="muted">${a.utilization_pct}% utilized</div>
              </td>
              <td>${esc(a.valid_from)}<div class="muted">to ${esc(a.valid_to)}</div></td>
              <td>
                <div class="row-gap">
                  ${a.is_material ? `<span class="badge badge-darkred">MATERIAL</span>` : ""}
                  ${a.is_wos_exempt ? `<span class="badge badge-indigo">WOS EXEMPT</span>` : ""}
                  ${(!a.is_ordinary_course || !a.is_arms_length) ? `<span class="badge badge-orange">SEC 188</span>` : ""}
                </div>
              </td>
              <td>${rptStatusBadge(a.status)}</td>
              <td><button class="btn btn-sm open-app-btn" data-id="${a.id}">Details</button></td>
            </tr>`).join("")}
        </tbody>
      </table>
    </div>
  `;

  document.querySelectorAll(".open-app-btn").forEach((b) => {
    b.onclick = (e) => { e.stopPropagation(); openRptApprovalModal(Number(b.dataset.id)); };
  });
  document.querySelectorAll("tr[data-app-id]").forEach((tr) => {
    tr.onclick = () => openRptApprovalModal(Number(tr.dataset.appId));
  });
  const newBtn = document.getElementById("btn-new-rpt-app");
  if (newBtn) newBtn.onclick = openCreateRptApprovalModal;
}

function openCreateRptApprovalModal() {
  const today = new Date().toISOString().slice(0, 10);
  const compOpts = rptState.profiles.map((c) => `<option value="${c.company_id}">${esc(c.company_name)}</option>`).join("");
  const partyOpts = rptState.parties.filter((p) => p.is_active).map((p) => `<option value="${p.id}">${esc(p.name)} (${esc(p.relationship_category)})</option>`).join("");
  const catOpts = rptState.categories.filter((c) => c.is_active).map((c) => `<option value="${c.id}">${esc(c.name)}${c.is_brand_royalty ? " [5% Rule]" : ""}</option>`).join("");

  openModal("Create RPT Approval Request", `<form id="ra-form" class="stack-md">
    <div class="grid-2">
      <div class="field"><label>Listed Company / Entity</label><select id="ra-comp" required>${compOpts}</select></div>
      <div class="field"><label>Related Party</label><select id="ra-party" required>${partyOpts}</select></div>
    </div>
    <div class="grid-3">
      <div class="field"><label>RPT Category</label><select id="ra-cat" required>${catOpts}</select></div>
      <div class="field"><label>Approval Type</label><select id="ra-type"><option>OMNIBUS</option><option>SPECIFIC</option><option>RATIFICATION</option><option>MODIFICATION</option></select></div>
      <div class="field"><label>Direction</label><select id="ra-dir"><option>EXPENSE</option><option>INCOME</option><option>BALANCE_SHEET_ASSET</option><option>BALANCE_SHEET_LIABILITY</option><option>GUARANTEE</option></select></div>
    </div>
    <div class="grid-3">
      <div class="field"><label>Approved Limit (INR)</label><input id="ra-limit" type="number" step="0.01" required placeholder="e.g. 50000000" /></div>
      <div class="field"><label>Per-Txn Limit (INR, optional)</label><input id="ra-per" type="number" step="0.01" placeholder="Omnibus cap" /></div>
      <div class="field"><label>Financial Year</label><input id="ra-fy" value="FY2026-27" required /></div>
    </div>
    <div class="grid-2">
      <div class="field"><label>Valid From</label><input id="ra-from" type="date" value="${today}" required /></div>
      <div class="field"><label>Valid To (max 1 yr for Omnibus)</label><input id="ra-to" type="date" value="2027-03-31" required /></div>
    </div>
    <div class="row-gap">
      <label class="row-gap"><input id="ra-ocb" type="checkbox" checked /> Ordinary Course of Business</label>
      <label class="row-gap"><input id="ra-al" type="checkbox" checked /> Arm's Length Basis</label>
      <label class="row-gap"><input id="ra-sub" type="checkbox" checked /> Submit into Approval Hierarchy Immediately</label>
    </div>
    <div class="field"><label>Arm's Length Basis / Methodology</label><input id="ra-basis" placeholder="e.g. CUP / Independent Valuation / TNMM" /></div>
    <div class="field"><label>Nature &amp; Justification</label><textarea id="ra-desc" rows="2" required placeholder="Describe goods/services, commercial rationale, pricing terms"></textarea></div>
    <button class="btn btn-primary">Create RPT Approval</button>
  </form>`);

  document.getElementById("ra-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const perVal = document.getElementById("ra-per").value;
      await api("/api/rpt/approvals", {
        method: "POST",
        body: JSON.stringify({
          company_id: Number(document.getElementById("ra-comp").value),
          related_party_id: Number(document.getElementById("ra-party").value),
          category_id: Number(document.getElementById("ra-cat").value),
          approval_type: document.getElementById("ra-type").value,
          transaction_direction: document.getElementById("ra-dir").value,
          approved_limit_inr: Number(document.getElementById("ra-limit").value),
          per_transaction_limit_inr: perVal ? Number(perVal) : null,
          financial_year: document.getElementById("ra-fy").value,
          valid_from: document.getElementById("ra-from").value,
          valid_to: document.getElementById("ra-to").value,
          is_ordinary_course: document.getElementById("ra-ocb").checked,
          is_arms_length: document.getElementById("ra-al").checked,
          submit_immediately: document.getElementById("ra-sub").checked,
          arms_length_basis: document.getElementById("ra-basis").value || null,
          nature_description: document.getElementById("ra-desc").value,
        }),
      });
      closeModal();
      toast("RPT Approval created.");
      renderRptApprovals();
    } catch (err) { toast(err.message, true); }
  };
}

async function openRptApprovalModal(approvalId) {
  const [a, docs] = await Promise.all([
    api(`/api/rpt/approvals/${approvalId}`),
    api(`/api/rpt/documents?entity_type=APPROVAL&entity_id=${approvalId}`),
  ]);
  const nextPending = (a.steps || []).find((s) => s.status === "PENDING");

  openModal(`${a.approval_code} — ${a.related_party_name}`, `
    <div class="stack-md">
      <div class="between">
        <div class="row-gap">
          ${rptStatusBadge(a.status)}
          <span class="badge badge-indigo">${esc(a.approval_type)}</span>
          ${a.is_material ? `<span class="badge badge-darkred">MATERIAL RPT</span>` : ""}
          ${a.is_wos_exempt ? `<span class="badge badge-blue">WOS EXEMPT</span>` : ""}
        </div>
        <span class="muted">Threshold: <b>${fmtCr(a.threshold_snapshot_inr)}</b></span>
      </div>

      <div class="grid-3">
        <div class="card" style="padding:10px;"><div class="kpi-label">Approved Limit</div><div class="amt" style="font-size:16px;">${fmtInr(a.approved_limit_inr)}</div></div>
        <div class="card" style="padding:10px;"><div class="kpi-label">Utilized</div><div class="amt" style="font-size:16px;">${fmtInr(a.utilized_amount_inr)} (${a.utilization_pct}%)</div></div>
        <div class="card" style="padding:10px;"><div class="kpi-label">Available Balance</div><div class="amt" style="font-size:16px;">${fmtInr(a.balance_amount_inr)}</div></div>
      </div>

      <div class="muted"><b>Company:</b> ${esc(a.company_name)} &bull; <b>Category:</b> ${esc(a.category_name)} &bull; <b>Validity:</b> ${esc(a.valid_from)} to ${esc(a.valid_to)}</div>
      <div class="muted"><b>Nature:</b> ${esc(a.nature_description)}</div>
      <div class="muted"><b>OCB:</b> ${a.is_ordinary_course ? "Yes" : "No"} &bull; <b>Arm's Length:</b> ${a.is_arms_length ? "Yes" : "No"} (${esc(a.arms_length_basis || "—")})</div>
      <div class="muted"><b>AC Res:</b> ${esc(a.ac_resolution_ref || "—")} &bull; <b>Board Res:</b> ${esc(a.board_resolution_ref || "—")} &bull; <b>Shareholder Res:</b> ${esc(a.shareholder_resolution_ref || "—")}</div>

      ${a.status === "DRAFT" && canRptEdit() ? `<button id="btn-submit-app" class="btn btn-primary btn-sm">Submit into Approval Hierarchy</button>` : ""}

      <div class="card" style="padding:12px;">
        <h4 style="margin:0 0 8px;">Approval Hierarchy Steps</h4>
        ${(a.steps || []).length === 0 ? `<p class="muted">No workflow steps generated yet. Click Submit to route through hierarchy.</p>` : `
          <div class="step-chain" style="margin-bottom:10px;">
            ${a.steps.map((s) => `<span class="step-pill ${s.status.toLowerCase()}">${s.level_order}. ${esc(s.level_name)}: ${esc(s.status)}${s.resolution_ref ? ` (${esc(s.resolution_ref)})` : ""}</span>`).join(" &rarr; ")}
          </div>
          ${nextPending && canRptEdit() ? `
            <form id="step-act-form" class="stack-sm" style="border-top:1px solid var(--border);padding-top:10px;">
              <div><b>Pending Step:</b> ${esc(nextPending.level_name)} <span class="badge badge-neutral">Role: ${esc(nextPending.required_role)}+</span></div>
              <div class="grid-2">
                <div class="field"><label>Resolution Ref ${nextPending.requires_resolution_ref ? "(Required)" : "(Optional)"}</label><input id="st-ref" ${nextPending.requires_resolution_ref ? "required" : ""} placeholder="e.g. AC/2026-27/RES-12" /></div>
                <div class="field"><label>Meeting Date</label><input id="st-date" type="date" value="${new Date().toISOString().slice(0, 10)}" /></div>
              </div>
              <div class="field"><label>Comments</label><input id="st-cmt" placeholder="Independent Director / CFO remarks" /></div>
              <div class="row-gap">
                <button type="button" id="st-approve" class="btn btn-success btn-sm">Approve Step</button>
                <button type="button" id="st-reject" class="btn btn-danger btn-sm">Reject</button>
              </div>
            </form>` : ""}
        `}
      </div>

      <div class="card" style="padding:12px;">
        <h4 style="margin:0 0 8px;">Evidence Vault (${docs.length})</h4>
        <div class="stack-sm">
          ${docs.map((d) => `<div class="between"><span><span class="badge badge-neutral">${esc(d.doc_type)}</span> ${esc(d.original_filename)}</span><button class="btn btn-sm rpt-dl-doc" data-id="${d.id}" data-name="${esc(d.original_filename)}">Download</button></div>`).join("") || `<span class="muted">No supporting documents uploaded.</span>`}
          ${canRptEdit() ? `<form id="rpt-doc-form" class="row-gap" style="margin-top:8px;">
            <select id="rd-type" style="padding:6px;border-radius:6px;border:1px solid var(--border);">
              <option>AC_RESOLUTION</option><option>BOARD_MINUTES</option><option>SHAREHOLDER_RESOLUTION</option>
              <option>VALUATION_REPORT</option><option>ARMS_LENGTH_MEMO</option><option>CONTRACT</option><option>SUPPORTING</option>
            </select>
            <input id="rd-file" type="file" required />
            <button class="btn btn-sm btn-primary">Upload</button>
          </form>` : ""}
        </div>
      </div>
    </div>
  `);

  const subBtn = document.getElementById("btn-submit-app");
  if (subBtn) subBtn.onclick = async () => {
    try { await api(`/api/rpt/approvals/${a.id}/submit`, { method: "POST" }); toast("Submitted into approval hierarchy."); openRptApprovalModal(a.id); renderRptApprovals(); }
    catch (err) { toast(err.message, true); }
  };

  const act = async (action) => {
    try {
      await api(`/api/rpt/approvals/${a.id}/steps/${nextPending.id}/act`, {
        method: "POST",
        body: JSON.stringify({
          action,
          resolution_ref: document.getElementById("st-ref").value || null,
          meeting_date: document.getElementById("st-date").value || null,
          comments: document.getElementById("st-cmt").value || null,
        }),
      });
      toast(`Step ${action.toLowerCase()}d.`);
      openRptApprovalModal(a.id);
      renderRptApprovals();
    } catch (err) { toast(err.message, true); }
  };
  const apBtn = document.getElementById("st-approve");
  if (apBtn) apBtn.onclick = () => act("APPROVE");
  const rjBtn = document.getElementById("st-reject");
  if (rjBtn) rjBtn.onclick = () => act("REJECT");

  document.querySelectorAll(".rpt-dl-doc").forEach((b) => {
    b.onclick = () => downloadWithAuth(`/api/rpt/documents/${b.dataset.id}/download`, b.dataset.name);
  });

  const df = document.getElementById("rpt-doc-form");
  if (df) df.onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData();
    fd.append("entity_type", "APPROVAL");
    fd.append("entity_id", String(a.id));
    fd.append("doc_type", document.getElementById("rd-type").value);
    fd.append("file", document.getElementById("rd-file").files[0]);
    try {
      const res = await fetch("/api/rpt/documents", { method: "POST", headers: { Authorization: `Bearer ${state.token}` }, body: fd });
      if (!res.ok) throw new Error((await res.json()).detail || "Upload failed");
      toast("Evidence document uploaded.");
      openRptApprovalModal(a.id);
    } catch (err) { toast(err.message, true); }
  };
}

/* ==================== RPT ACTUAL TRANSACTIONS ==================== */
async function renderRptTransactions() {
  document.getElementById("page-title").textContent = "Actual RPT Transaction Register";
  document.getElementById("page-subtitle").textContent = "Record executed transactions against approvals. Breaches and unapproved entries are auto-flagged.";
  document.getElementById("topbar-actions").innerHTML = `
    <button id="btn-exp-csv" class="btn btn-sm">Export CSV</button>
    <button id="btn-exp-xlsx" class="btn btn-sm">Export Reg 23(9) Excel</button>
    ${canRptManage() ? `<button id="btn-imp-csv" class="btn btn-sm">Bulk CSV Import</button>` : ""}
    ${canRptEdit() ? `<button id="btn-new-txn" class="btn btn-primary btn-sm">+ Record Actual</button>` : ""}
  `;

  await loadRptMasters();
  rptState.approvals = await api("/api/rpt/approvals");
  const txns = await api("/api/rpt/transactions");

  document.getElementById("view-container").innerHTML = `
    <div class="card table-wrap">
      <table>
        <thead><tr><th>Txn Code / Date</th><th>Listed Entity / Party</th><th>Category / Voucher</th><th>Approval Link</th><th>Amount (INR)</th><th>Period</th><th>Compliance</th><th>Action</th></tr></thead>
        <tbody>
          ${txns.length === 0 ? `<tr><td colspan="8" class="muted">No actual transactions recorded yet.</td></tr>` : txns.map((t) => `
            <tr>
              <td><b>${esc(t.transaction_code)}</b><div class="muted">${esc(t.transaction_date)}</div></td>
              <td><b>${esc(t.related_party_name)}</b><div class="muted">${esc(t.company_name)}</div></td>
              <td>${esc(t.category_name)}<div class="muted">${esc(t.voucher_or_invoice_no || "—")}</div></td>
              <td>${t.approval_code ? `<span class="badge badge-indigo">${esc(t.approval_code)}</span>` : `<span class="badge badge-darkred">UNAPPROVED</span>`}</td>
              <td class="amt">${fmtCr(t.transaction_amount_inr)}<div class="muted">Out: ${fmtCr(t.outstanding_balance_inr)}</div></td>
              <td>${esc(t.financial_year)}<div class="muted">${esc(t.period_half)}</div></td>
              <td>${rptStatusBadge(t.compliance_status)}<div class="muted" style="max-width:210px;">${esc(t.compliance_remarks || "")}</div></td>
              <td>${canRptManage() && t.verification_status !== "VERIFIED" ? `<button class="btn btn-sm verify-txn" data-id="${t.id}">Verify</button>` : `<span class="badge badge-green">${esc(t.verification_status)}</span>`}</td>
            </tr>`).join("")}
        </tbody>
      </table>
    </div>
  `;

  document.getElementById("btn-exp-csv").onclick = () => downloadWithAuth("/api/rpt/exports/reg23-9.csv", "SEBI_Reg_23_9_RPT_Disclosure.csv");
  document.getElementById("btn-exp-xlsx").onclick = () => downloadWithAuth("/api/rpt/exports/reg23-9.xlsx", "SEBI_Reg_23_9_RPT_Disclosure.xlsx");
  const newBtn = document.getElementById("btn-new-txn");
  if (newBtn) newBtn.onclick = () => openRecordTxnModal(() => renderRptTransactions());
  const impBtn = document.getElementById("btn-imp-csv");
  if (impBtn) impBtn.onclick = openCsvImportModal;
  document.querySelectorAll(".verify-txn").forEach((b) => {
    b.onclick = async () => {
      try {
        await api(`/api/rpt/transactions/${b.dataset.id}`, { method: "PATCH", body: JSON.stringify({ verification_status: "VERIFIED" }) });
        toast("Transaction verified.");
        renderRptTransactions();
      } catch (err) { toast(err.message, true); }
    };
  });
}

async function openRecordTxnModal(onDone) {
  if (rptState.approvals.length === 0) rptState.approvals = await api("/api/rpt/approvals");
  const compOpts = rptState.profiles.map((c) => `<option value="${c.company_id}">${esc(c.company_name)}</option>`).join("");
  const partyOpts = rptState.parties.filter((p) => p.is_active).map((p) => `<option value="${p.id}">${esc(p.name)}</option>`).join("");
  const catOpts = rptState.categories.filter((c) => c.is_active).map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("");
  const appOpts = `<option value="">— No Prior Approval (Will Flag Non-Compliance) —</option>` + rptState.approvals
    .filter((a) => ["APPROVED", "ACTIVE"].includes(a.status))
    .map((a) => `<option value="${a.id}">${esc(a.approval_code)} — ${esc(a.related_party_name)} (Bal: ${fmtCr(a.balance_amount_inr)})</option>`)
    .join("");

  openModal("Record Actual RPT Transaction", `<form id="rt-form" class="stack-md">
    <div class="grid-2">
      <div class="field"><label>Listed Company</label><select id="rt-comp" required>${compOpts}</select></div>
      <div class="field"><label>Related Party</label><select id="rt-party" required>${partyOpts}</select></div>
    </div>
    <div class="grid-2">
      <div class="field"><label>Category</label><select id="rt-cat" required>${catOpts}</select></div>
      <div class="field"><label>Linked Approval</label><select id="rt-app">${appOpts}</select></div>
    </div>
    <div class="grid-3">
      <div class="field"><label>Transaction Date</label><input id="rt-date" type="date" value="${new Date().toISOString().slice(0, 10)}" required /></div>
      <div class="field"><label>Amount (INR)</label><input id="rt-amt" type="number" step="0.01" required /></div>
      <div class="field"><label>Outstanding Balance (INR)</label><input id="rt-out" type="number" step="0.01" value="0" /></div>
    </div>
    <div class="grid-2">
      <div class="field"><label>Invoice / Voucher No</label><input id="rt-vno" placeholder="INV-2026-001" /></div>
      <div class="field"><label>Tax / GST (INR)</label><input id="rt-tax" type="number" step="0.01" value="0" /></div>
    </div>
    <div class="row-gap">
      <label class="row-gap"><input id="rt-ocb" type="checkbox" checked /> Ordinary Course of Business</label>
      <label class="row-gap"><input id="rt-al" type="checkbox" checked /> Arm's Length Basis</label>
    </div>
    <div class="field"><label>Description</label><textarea id="rt-desc" rows="2" required></textarea></div>
    <button class="btn btn-primary">Record Transaction &amp; Check Compliance</button>
  </form>`);

  document.getElementById("rt-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const appId = document.getElementById("rt-app").value;
      const res = await api("/api/rpt/transactions", {
        method: "POST",
        body: JSON.stringify({
          company_id: Number(document.getElementById("rt-comp").value),
          related_party_id: Number(document.getElementById("rt-party").value),
          category_id: Number(document.getElementById("rt-cat").value),
          approval_id: appId ? Number(appId) : null,
          transaction_date: document.getElementById("rt-date").value,
          transaction_amount_inr: Number(document.getElementById("rt-amt").value),
          tax_amount_inr: Number(document.getElementById("rt-tax").value || 0),
          outstanding_balance_inr: Number(document.getElementById("rt-out").value || 0),
          voucher_or_invoice_no: document.getElementById("rt-vno").value || null,
          is_ordinary_course: document.getElementById("rt-ocb").checked,
          is_arms_length: document.getElementById("rt-al").checked,
          description: document.getElementById("rt-desc").value,
        }),
      });
      closeModal();
      const isBad = res.compliance_status !== "COMPLIANT";
      toast(`Recorded ${res.transaction_code}: ${res.compliance_status}${isBad ? " — Exception logged!" : ""}`, isBad);
      if (onDone) onDone();
    } catch (err) { toast(err.message, true); }
  };
}

function openCsvImportModal() {
  openModal("Bulk CSV Import — Actual RPT Transactions", `<form id="csv-form" class="stack-md">
    <div class="notice-box notice-info">
      Required columns: <code>company_name, party_code, category_code, transaction_date, amount_inr, description</code><br/>
      Optional: <code>approval_code, voucher_no, tax_inr, outstanding_inr, is_ordinary_course, is_arms_length</code>
    </div>
    <input id="csv-file" type="file" accept=".csv" required />
    <button class="btn btn-primary">Import &amp; Run Compliance Check</button>
  </form>`);
  document.getElementById("csv-form").onsubmit = async (e) => {
    e.preventDefault();
    const fd = new FormData();
    fd.append("file", document.getElementById("csv-file").files[0]);
    try {
      const res = await fetch("/api/rpt/transactions/import-csv", { method: "POST", headers: { Authorization: `Bearer ${state.token}` }, body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Import failed");
      closeModal();
      toast(`Imported ${data.imported} row(s), ${data.flagged} flagged, ${data.errors.length} error(s).`, data.errors.length > 0);
      renderRptTransactions();
    } catch (err) { toast(err.message, true); }
  };
}

/* ==================== NON-COMPLIANCE & EXCEPTION TRACKER ==================== */
async function renderRptNonCompliances() {
  document.getElementById("page-title").textContent = "RPT Non-Compliance Tracker";
  document.getElementById("page-subtitle").textContent = "Automated detection of unapproved RPTs, limit breaches, missing Board/Shareholder approvals & overdue Reg 23(9) disclosures.";
  document.getElementById("topbar-actions").innerHTML = `
    <button id="nc-export" class="btn btn-sm">Export Excel</button>
    ${canRptManage() ? `<button id="nc-scan" class="btn btn-danger btn-sm">Run Compliance Scan</button>` : ""}
    ${canRptManage() ? `<button id="nc-add" class="btn btn-primary btn-sm">+ Log Observation</button>` : ""}
  `;

  await loadRptMasters();
  const items = await api("/api/rpt/non-compliances");

  document.getElementById("view-container").innerHTML = `
    <div class="card table-wrap">
      <table>
        <thead><tr><th>NC Code / Date</th><th>Severity</th><th>Issue &amp; Regulation</th><th>Entity / Party</th><th>Exposure</th><th>Status</th><th>Action</th></tr></thead>
        <tbody>
          ${items.length === 0 ? `<tr><td colspan="7" class="muted">No non-compliances detected!</td></tr>` : items.map((n) => `
            <tr>
              <td><b>${esc(n.nc_code)}</b><div class="muted">${esc(n.detected_date)} ${n.auto_detected ? "&bull; AUTO" : "&bull; MANUAL"}</div></td>
              <td>${sevBadge(n.severity)}</td>
              <td><b>${esc(n.title)}</b><div class="muted">${esc(n.regulatory_reference || "")}</div><div class="muted" style="max-width:300px;">${esc(n.description)}</div></td>
              <td>${esc(n.company_name)}<div class="muted">${esc(n.related_party_name || "—")}</div></td>
              <td class="amt">${fmtCr(n.excess_amount_inr)}</td>
              <td>${rptStatusBadge(n.status)}<div class="muted">${esc(n.ac_note_ref || "")}</div></td>
              <td>${canRptManage() ? `<button class="btn btn-sm edit-nc" data-id="${n.id}">Remediate</button>` : ""}</td>
            </tr>`).join("")}
        </tbody>
      </table>
    </div>
  `;

  document.getElementById("nc-export").onclick = () => downloadWithAuth("/api/rpt/exports/non-compliances.xlsx", "RPT_Non_Compliance_Tracker.xlsx");
  const scanBtn = document.getElementById("nc-scan");
  if (scanBtn) scanBtn.onclick = async () => {
    try {
      const res = await api("/api/rpt/non-compliances/scan", { method: "POST" });
      toast(`Scan finished: ${res.new_non_compliances} new exception(s), ${res.total_open_non_compliances} open.`);
      renderRptNonCompliances();
    } catch (err) { toast(err.message, true); }
  };
  const addBtn = document.getElementById("nc-add");
  if (addBtn) addBtn.onclick = () => {
    const compOpts = rptState.profiles.map((c) => `<option value="${c.company_id}">${esc(c.company_name)}</option>`).join("");
    openModal("Log Manual Non-Compliance Observation", `<form id="nc-new-form" class="stack-md">
      <div class="grid-2">
        <div class="field"><label>Company</label><select id="ncn-comp">${compOpts}</select></div>
        <div class="field"><label>Severity</label><select id="ncn-sev"><option>CRITICAL</option><option>HIGH</option><option>MEDIUM</option><option>LOW</option></select></div>
      </div>
      <div class="field"><label>Title</label><input id="ncn-title" required /></div>
      <div class="grid-2">
        <div class="field"><label>Regulatory Reference</label><input id="ncn-ref" value="SEBI LODR Reg 23" /></div>
        <div class="field"><label>Exposure (INR)</label><input id="ncn-exp" type="number" step="0.01" value="0" /></div>
      </div>
      <div class="field"><label>Description</label><textarea id="ncn-desc" rows="2" required></textarea></div>
      <button class="btn btn-primary">Create Observation</button>
    </form>`);
    document.getElementById("nc-new-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/rpt/non-compliances", {
          method: "POST",
          body: JSON.stringify({
            company_id: Number(document.getElementById("ncn-comp").value),
            severity: document.getElementById("ncn-sev").value,
            title: document.getElementById("ncn-title").value,
            regulatory_reference: document.getElementById("ncn-ref").value,
            excess_amount_inr: Number(document.getElementById("ncn-exp").value || 0),
            description: document.getElementById("ncn-desc").value,
          }),
        });
        closeModal();
        toast("Observation logged.");
        renderRptNonCompliances();
      } catch (err) { toast(err.message, true); }
    };
  };

  document.querySelectorAll(".edit-nc").forEach((b) => {
    b.onclick = () => {
      const n = items.find((x) => x.id === Number(b.dataset.id));
      openModal(`Remediate ${n.nc_code}`, `<form id="nc-upd-form" class="stack-md">
        <div class="muted"><b>${esc(n.title)}</b> (${esc(n.regulatory_reference || "")})</div>
        <div class="grid-2">
          <div class="field"><label>Status</label><select id="ncu-st">
            ${["OPEN", "UNDER_REVIEW", "RATIFICATION_IN_PROGRESS", "WAIVED_BY_AC", "CLOSED"].map((s) => `<option ${n.status === s ? "selected" : ""}>${s}</option>`).join("")}
          </select></div>
          <div class="field"><label>AC Note / Ratification Ref</label><input id="ncu-ac" value="${esc(n.ac_note_ref || "")}" placeholder="e.g. AC/RATIF/2026-09" /></div>
        </div>
        <div class="field"><label>Root Cause</label><textarea id="ncu-rc" rows="2">${esc(n.root_cause || "")}</textarea></div>
        <div class="field"><label>Remediation Plan</label><textarea id="ncu-rp" rows="2">${esc(n.remediation_plan || "")}</textarea></div>
        <div class="field"><label>Closure Remarks</label><textarea id="ncu-cr" rows="2">${esc(n.closure_remarks || "")}</textarea></div>
        <button class="btn btn-primary">Save Remediation Update</button>
      </form>`);
      document.getElementById("nc-upd-form").onsubmit = async (e) => {
        e.preventDefault();
        try {
          await api(`/api/rpt/non-compliances/${n.id}`, {
            method: "PATCH",
            body: JSON.stringify({
              status: document.getElementById("ncu-st").value,
              ac_note_ref: document.getElementById("ncu-ac").value || null,
              root_cause: document.getElementById("ncu-rc").value || null,
              remediation_plan: document.getElementById("ncu-rp").value || null,
              closure_remarks: document.getElementById("ncu-cr").value || null,
            }),
          });
          closeModal();
          toast("Non-compliance updated.");
          renderRptNonCompliances();
        } catch (err) { toast(err.message, true); }
      };
    };
  });
}

/* ==================== PARTY TREE, PROFILES, APPROVAL MATRIX & CATEGORIES ==================== */
function _renderPartyTreeHtml(nodes, depth = 0) {
  return nodes.map((n) => `
    <div class="rpt-tree-node ${depth === 1 ? "sub" : (depth >= 2 ? "leaf" : "")}">
      <div class="between">
        <div>
          <b>${esc(n.name)}</b> <span class="badge badge-neutral">${esc(n.party_code)}</span>
          <span class="badge badge-indigo">${esc(n.relationship_category)}</span>
          ${n.ownership_pct !== null ? `<span class="badge badge-blue">${n.ownership_pct}% held</span>` : ""}
          ${n.is_wholly_owned_exempt ? `<span class="badge badge-green">WOS EXEMPT</span>` : ""}
          <div class="muted">PAN: ${esc(n.pan_tax_id || "—")} &bull; Std: ${esc(n.governing_standard)} &bull; Country: ${esc(n.country)}</div>
        </div>
      </div>
      ${n.children && n.children.length ? _renderPartyTreeHtml(n.children, depth + 1) : ""}
    </div>`).join("");
}

async function renderRptMasters() {
  document.getElementById("page-title").textContent = "RPT Party Tree & Masters";
  document.getElementById("page-subtitle").textContent = "Maintain Related Party ownership hierarchy, listed entity thresholds, approval hierarchy matrix & categories.";
  document.getElementById("topbar-actions").innerHTML = "";

  await loadRptMasters();
  const tree = await api("/api/rpt/parties/tree");
  const tab = rptState.masterTab;

  let bodyHtml = "";
  if (tab === "parties") {
    bodyHtml = `
      <div class="between">
        <h3 style="margin:0;font-size:15px;">Related Party Ownership &amp; Relationship Hierarchy</h3>
        ${canRptManage() ? `<button id="btn-add-party" class="btn btn-primary btn-sm">+ Add Related Party</button>` : ""}
      </div>
      <div>${tree.length === 0 ? `<p class="muted">No related parties configured yet.</p>` : _renderPartyTreeHtml(tree)}</div>
    `;
  } else if (tab === "profiles") {
    bodyHtml = `
      <h3 style="margin:0;font-size:15px;">Listed Entity Profiles &amp; SEBI Materiality Thresholds</h3>
      <div class="table-wrap"><table>
        <thead><tr><th>Company</th><th>Listed / Exchanges</th><th>Consol. Turnover</th><th>General Threshold</th><th>Brand / Royalty (5%)</th><th>Action</th></tr></thead>
        <tbody>${rptState.profiles.map((p) => `<tr>
          <td><b>${esc(p.company_name)}</b><div class="muted">${esc(p.group_name)} &bull; ${esc(p.cin_or_reg_no || "")}</div></td>
          <td>${p.is_listed ? `<span class="badge badge-green">LISTED</span> ${esc(p.stock_exchanges || "")}` : `<span class="badge badge-neutral">UNLISTED</span>`}<div class="muted">${esc(p.scrip_code || "")} ${esc(p.isin || "")}</div></td>
          <td class="amt">${fmtCr(p.consolidated_turnover_inr)}</td>
          <td class="amt">${fmtCr(p.computed_thresholds.general_threshold_inr)}</td>
          <td class="amt">${fmtCr(p.computed_thresholds.royalty_threshold_inr)}</td>
          <td>${canRptManage() ? `<button class="btn btn-sm edit-prof" data-id="${p.company_id}">Configure</button>` : ""}</td>
        </tr>`).join("")}</tbody>
      </table></div>`;
  } else if (tab === "matrix") {
    bodyHtml = `
      <div class="between">
        <h3 style="margin:0;font-size:15px;">Approval Hierarchy Matrix</h3>
        ${canRptManage() ? `<button id="btn-add-lvl" class="btn btn-primary btn-sm">+ Add / Update Level</button>` : ""}
      </div>
      <div class="table-wrap"><table>
        <thead><tr><th>Order</th><th>Level</th><th>Applies When</th><th>Role Required</th><th>Resolution Ref?</th><th>ID Only?</th></tr></thead>
        <tbody>${rptState.levels.map((l) => `<tr>
          <td><b>${l.level_order}</b></td>
          <td><b>${esc(l.level_name)}</b><div class="muted">${esc(l.level_code)} &bull; ${esc(l.description || "")}</div></td>
          <td><span class="badge badge-indigo">${esc(l.applies_when)}</span></td>
          <td><span class="badge badge-blue">${esc(l.required_role)}</span></td>
          <td>${l.requires_resolution_ref ? "Yes" : "No"}</td>
          <td>${l.is_independent_only ? "Yes (Independent)" : "No"}</td>
        </tr>`).join("")}</tbody>
      </table></div>`;
  } else {
    bodyHtml = `
      <div class="between">
        <h3 style="margin:0;font-size:15px;">RPT Transaction Categories</h3>
        ${canRptManage() ? `<button id="btn-add-cat" class="btn btn-primary btn-sm">+ Add Custom Category</button>` : ""}
      </div>
      <div class="table-wrap"><table>
        <thead><tr><th>Code</th><th>Name</th><th>Sec 188</th><th>5% Royalty Rule</th><th>Default Arm's Length Method</th><th>Scope</th></tr></thead>
        <tbody>${rptState.categories.map((c) => `<tr>
          <td><b>${esc(c.code)}</b></td>
          <td>${esc(c.name)}</td>
          <td>${c.section_188_applicable ? "Yes" : "No"}</td>
          <td>${c.is_brand_royalty ? `<span class="badge badge-amber">YES</span>` : "No"}</td>
          <td>${esc(c.default_arms_length_method || "—")}</td>
          <td><span class="badge ${c.is_system ? "badge-indigo" : "badge-green"}">${c.is_system ? "GLOBAL" : "CUSTOM"}</span></td>
        </tr>`).join("")}</tbody>
      </table></div>`;
  }

  document.getElementById("view-container").innerHTML = `
    <div class="subtab-bar">
      <button class="subtab-btn ${tab === "parties" ? "active" : ""}" data-tab="parties">Related Party Hierarchy Tree</button>
      <button class="subtab-btn ${tab === "profiles" ? "active" : ""}" data-tab="profiles">Listed Entity Profiles</button>
      <button class="subtab-btn ${tab === "matrix" ? "active" : ""}" data-tab="matrix">Approval Hierarchy Matrix</button>
      <button class="subtab-btn ${tab === "categories" ? "active" : ""}" data-tab="categories">RPT Categories</button>
    </div>
    <div class="card stack-md">${bodyHtml}</div>
  `;

  document.querySelectorAll(".subtab-btn").forEach((b) => {
    b.onclick = () => { rptState.masterTab = b.dataset.tab; renderRptMasters(); };
  });

  const addParty = document.getElementById("btn-add-party");
  if (addParty) addParty.onclick = () => {
    const parentOpts = `<option value="">— Root / Ultimate Entity —</option>` + rptState.parties.map((p) => `<option value="${p.id}">${esc(p.name)} (${esc(p.party_code)})</option>`).join("");
    openModal("Add Related Party", `<form id="rp-form" class="stack-md">
      <div class="grid-2">
        <div class="field"><label>Party Code</label><input id="rp-code" required placeholder="RP-SUB-02" /></div>
        <div class="field"><label>Name</label><input id="rp-name" required /></div>
      </div>
      <div class="grid-2">
        <div class="field"><label>Parent Entity (Hierarchy)</label><select id="rp-parent">${parentOpts}</select></div>
        <div class="field"><label>Relationship Category</label><select id="rp-cat">
          <option>HOLDING</option><option>SUBSIDIARY</option><option>WHOLLY_OWNED_SUBSIDIARY</option>
          <option>ASSOCIATE</option><option>JOINT_VENTURE</option><option>PROMOTER</option>
          <option>PROMOTER_GROUP</option><option>KMP</option><option>RELATIVE_OF_KMP</option>
          <option>ENTITY_UNDER_SIGNIFICANT_INFLUENCE</option><option>OTHER_RELATED_PARTY</option>
        </select></div>
      </div>
      <div class="grid-3">
        <div class="field"><label>PAN / Tax ID</label><input id="rp-pan" /></div>
        <div class="field"><label>Ownership %</label><input id="rp-own" type="number" step="0.01" /></div>
        <div class="field"><label>Country</label><input id="rp-ctry" value="India" /></div>
      </div>
      <label class="row-gap"><input id="rp-wos" type="checkbox" /> Wholly-Owned Subsidiary Exempt (SEBI Reg 23(5)(b))</label>
      <button class="btn btn-primary">Save Related Party</button>
    </form>`);
    document.getElementById("rp-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const pid = document.getElementById("rp-parent").value;
        const own = document.getElementById("rp-own").value;
        await api("/api/rpt/parties", {
          method: "POST",
          body: JSON.stringify({
            party_code: document.getElementById("rp-code").value,
            name: document.getElementById("rp-name").value,
            parent_party_id: pid ? Number(pid) : null,
            relationship_category: document.getElementById("rp-cat").value,
            pan_tax_id: document.getElementById("rp-pan").value || null,
            ownership_pct: own ? Number(own) : null,
            country: document.getElementById("rp-ctry").value,
            is_wholly_owned_exempt: document.getElementById("rp-wos").checked,
          }),
        });
        closeModal(); toast("Related party added."); renderRptMasters();
      } catch (err) { toast(err.message, true); }
    };
  };

  document.querySelectorAll(".edit-prof").forEach((b) => {
    b.onclick = () => {
      const p = rptState.profiles.find((x) => x.company_id === Number(b.dataset.id));
      openModal(`Configure Listed Entity — ${p.company_name}`, `<form id="pf-form" class="stack-md">
        <div class="grid-3">
          <div class="field"><label>Exchanges</label><input id="pf-ex" value="${esc(p.stock_exchanges || "NSE, BSE")}" /></div>
          <div class="field"><label>Scrip Code</label><input id="pf-sc" value="${esc(p.scrip_code || "")}" /></div>
          <div class="field"><label>ISIN</label><input id="pf-isin" value="${esc(p.isin || "")}" /></div>
        </div>
        <div class="grid-2">
          <div class="field"><label>Annual Consolidated Turnover (INR)</label><input id="pf-turn" type="number" step="0.01" value="${p.consolidated_turnover_inr || 0}" required /></div>
          <div class="field"><label>Net Worth (INR)</label><input id="pf-nw" type="number" step="0.01" value="${p.net_worth_inr || 0}" /></div>
        </div>
        <div class="grid-3">
          <div class="field"><label>SEBI Cap (INR)</label><input id="pf-cap" type="number" value="${p.sebi_cap_inr || 10000000000}" /></div>
          <div class="field"><label>Materiality %</label><input id="pf-pct" type="number" step="0.1" value="${p.materiality_pct || 10}" /></div>
          <div class="field"><label>Brand/Royalty %</label><input id="pf-roy" type="number" step="0.1" value="${p.brand_royalty_pct || 5}" /></div>
        </div>
        <label class="row-gap"><input id="pf-listed" type="checkbox" ${p.is_listed ? "checked" : ""} /> Listed Company</label>
        <button class="btn btn-primary">Save Entity Profile</button>
      </form>`);
      document.getElementById("pf-form").onsubmit = async (e) => {
        e.preventDefault();
        try {
          await api("/api/rpt/profiles", {
            method: "PUT",
            body: JSON.stringify({
              company_id: p.company_id,
              is_listed: document.getElementById("pf-listed").checked,
              stock_exchanges: document.getElementById("pf-ex").value,
              scrip_code: document.getElementById("pf-sc").value || null,
              isin: document.getElementById("pf-isin").value || null,
              consolidated_turnover_inr: Number(document.getElementById("pf-turn").value || 0),
              net_worth_inr: Number(document.getElementById("pf-nw").value || 0),
              sebi_cap_inr: Number(document.getElementById("pf-cap").value || 10000000000),
              materiality_pct: Number(document.getElementById("pf-pct").value || 10),
              brand_royalty_pct: Number(document.getElementById("pf-roy").value || 5),
            }),
          });
          closeModal(); toast("Entity profile & materiality thresholds saved."); renderRptMasters();
        } catch (err) { toast(err.message, true); }
      };
    };
  });

  const addLvl = document.getElementById("btn-add-lvl");
  if (addLvl) addLvl.onclick = () => {
    openModal("Add / Update Approval Hierarchy Level", `<form id="lv-form" class="stack-md">
      <div class="grid-3">
        <div class="field"><label>Order</label><input id="lv-ord" type="number" value="6" required /></div>
        <div class="field"><label>Level Code</label><input id="lv-code" required placeholder="LEGAL_HEAD" /></div>
        <div class="field"><label>Min Role</label><select id="lv-role"><option>EMPLOYEE</option><option>MANAGER</option><option>TENANT_ADMIN</option></select></div>
      </div>
      <div class="field"><label>Level Name</label><input id="lv-name" required placeholder="General Counsel / Legal Review" /></div>
      <div class="grid-2">
        <div class="field"><label>Applies When</label><select id="lv-when"><option>ALWAYS</option><option>NON_OCB_OR_NON_AL</option><option>MATERIAL_OR_ROYALTY</option><option>VALUE_ABOVE_THRESHOLD</option></select></div>
        <div class="field"><label>Min Value (INR, optional)</label><input id="lv-min" type="number" step="0.01" /></div>
      </div>
      <div class="row-gap">
        <label class="row-gap"><input id="lv-res" type="checkbox" /> Requires Resolution Ref</label>
        <label class="row-gap"><input id="lv-id" type="checkbox" /> Independent Directors Only</label>
      </div>
      <button class="btn btn-primary">Save Level</button>
    </form>`);
    document.getElementById("lv-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        const mv = document.getElementById("lv-min").value;
        await api("/api/rpt/approval-levels", {
          method: "POST",
          body: JSON.stringify({
            level_order: Number(document.getElementById("lv-ord").value),
            level_code: document.getElementById("lv-code").value,
            level_name: document.getElementById("lv-name").value,
            required_role: document.getElementById("lv-role").value,
            applies_when: document.getElementById("lv-when").value,
            min_value_inr: mv ? Number(mv) : null,
            requires_resolution_ref: document.getElementById("lv-res").checked,
            is_independent_only: document.getElementById("lv-id").checked,
          }),
        });
        closeModal(); toast("Approval hierarchy level saved."); renderRptMasters();
      } catch (err) { toast(err.message, true); }
    };
  };

  const addCat = document.getElementById("btn-add-cat");
  if (addCat) addCat.onclick = () => {
    openModal("Add Custom RPT Category", `<form id="rc-form" class="stack-md">
      <div class="grid-2">
        <div class="field"><label>Code</label><input id="rc-code" required placeholder="IT_LICENSE" /></div>
        <div class="field"><label>Name</label><input id="rc-name" required placeholder="Software / IP Licensing" /></div>
      </div>
      <div class="field"><label>Default Arm's Length Method</label><input id="rc-meth" placeholder="CUP / Market Benchmark" /></div>
      <div class="row-gap">
        <label class="row-gap"><input id="rc-188" type="checkbox" checked /> Sec 188 Applicable</label>
        <label class="row-gap"><input id="rc-roy" type="checkbox" /> 5% Brand/Royalty Rule</label>
      </div>
      <button class="btn btn-primary">Save Category</button>
    </form>`);
    document.getElementById("rc-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/rpt/categories", {
          method: "POST",
          body: JSON.stringify({
            code: document.getElementById("rc-code").value,
            name: document.getElementById("rc-name").value,
            default_arms_length_method: document.getElementById("rc-meth").value || null,
            section_188_applicable: document.getElementById("rc-188").checked,
            is_brand_royalty: document.getElementById("rc-roy").checked,
          }),
        });
        closeModal(); toast("Category added."); renderRptMasters();
      } catch (err) { toast(err.message, true); }
    };
  };
}

/* ==================== HALF-YEARLY SEBI REG 23(9) DISCLOSURES ==================== */
async function renderRptDisclosures() {
  document.getElementById("page-title").textContent = "SEBI Reg 23(9) Half-Yearly Disclosures";
  document.getElementById("page-subtitle").textContent = "Track NSE/BSE stock exchange RPT disclosure filings for H1 (Apr–Sep) and H2 (Oct–Mar) and export ready formats.";
  document.getElementById("topbar-actions").innerHTML = `
    <button id="d-exp-xlsx" class="btn btn-sm">Download Reg 23(9) Excel</button>
    ${canRptManage() ? `<button id="d-add" class="btn btn-primary btn-sm">+ Update Filing Period</button>` : ""}
  `;

  await loadRptMasters();
  const discs = await api("/api/rpt/disclosures");
  document.getElementById("view-container").innerHTML = `
    <div class="card table-wrap">
      <table>
        <thead><tr><th>Listed Entity</th><th>Period</th><th>Txns / Value</th><th>Due Date</th><th>Filed Date / Ref</th><th>Status</th><th>Export</th></tr></thead>
        <tbody>
          ${discs.map((d) => `<tr>
            <td><b>${esc(d.company_name)}</b><div class="muted">${esc(d.exchanges || "")}</div></td>
            <td><b>${esc(d.financial_year)}</b> &bull; ${esc(d.period_half)}</td>
            <td class="amt">${fmtCr(d.total_value_inr)}<div class="muted">${d.transaction_count} txn(s)</div></td>
            <td>${esc(d.due_date)}</td>
            <td>${esc(d.filed_date || "—")}<div class="muted">${esc(d.exchange_ref_no || "")}</div></td>
            <td>${rptStatusBadge(d.status)}</td>
            <td><button class="btn btn-sm d-dl-period" data-cid="${d.company_id}" data-fy="${esc(d.financial_year)}" data-half="${esc(d.period_half)}">XLSX</button></td>
          </tr>`).join("")}
        </tbody>
      </table>
    </div>
  `;

  document.getElementById("d-exp-xlsx").onclick = () => downloadWithAuth("/api/rpt/exports/reg23-9.xlsx", "SEBI_Reg_23_9_RPT_Disclosure.xlsx");
  document.querySelectorAll(".d-dl-period").forEach((b) => {
    b.onclick = () => downloadWithAuth(
      `/api/rpt/exports/reg23-9.xlsx?company_id=${b.dataset.cid}&financial_year=${encodeURIComponent(b.dataset.fy)}&period_half=${encodeURIComponent(b.dataset.half)}`,
      `Reg23_9_${b.dataset.fy}_${b.dataset.half}.xlsx`
    );
  });
  const addBtn = document.getElementById("d-add");
  if (addBtn) addBtn.onclick = () => {
    const compOpts = rptState.profiles.map((c) => `<option value="${c.company_id}">${esc(c.company_name)}</option>`).join("");
    openModal("Update Half-Yearly Disclosure Filing", `<form id="df-form" class="stack-md">
      <div class="grid-3">
        <div class="field"><label>Company</label><select id="df-comp">${compOpts}</select></div>
        <div class="field"><label>Financial Year</label><input id="df-fy" value="FY2026-27" required /></div>
        <div class="field"><label>Half-Year</label><select id="df-half"><option>H1</option><option>H2</option></select></div>
      </div>
      <div class="grid-2">
        <div class="field"><label>Status</label><select id="df-st"><option>DRAFT</option><option>PREPARED</option><option>AC_NOTED</option><option>FILED</option></select></div>
        <div class="field"><label>Filed Date</label><input id="df-fdate" type="date" /></div>
      </div>
      <div class="grid-2">
        <div class="field"><label>Stock Exchanges</label><input id="df-ex" value="NSE, BSE" /></div>
        <div class="field"><label>Acknowledgement / Ref No</label><input id="df-ref" placeholder="NSE/RPT/2026/..." /></div>
      </div>
      <button class="btn btn-primary">Save Disclosure Status</button>
    </form>`);
    document.getElementById("df-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/rpt/disclosures", {
          method: "PUT",
          body: JSON.stringify({
            company_id: Number(document.getElementById("df-comp").value),
            financial_year: document.getElementById("df-fy").value,
            period_half: document.getElementById("df-half").value,
            status: document.getElementById("df-st").value,
            filed_date: document.getElementById("df-fdate").value || null,
            exchanges: document.getElementById("df-ex").value,
            exchange_ref_no: document.getElementById("df-ref").value || null,
          }),
        });
        closeModal(); toast("Disclosure updated."); renderRptDisclosures();
      } catch (err) { toast(err.message, true); }
    };
  };
}
