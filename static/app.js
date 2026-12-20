/* ComplianceFlow Multi-Tenant SaaS Frontend */

const TAB_TOKEN_KEY = "cf_tab_token";
const SHARED_TOKEN_KEY = "cf_token";
const LAST_SESSION_KEY = "cf_last_session";

function getTabToken() {
  return sessionStorage.getItem(TAB_TOKEN_KEY) || null;
}

function getSharedToken() {
  return localStorage.getItem(SHARED_TOKEN_KEY) || null;
}

function setActiveSession(token, user = null) {
  state.token = token;
  sessionStorage.setItem(TAB_TOKEN_KEY, token);
  localStorage.setItem(SHARED_TOKEN_KEY, token);
  if (user) {
    try {
      localStorage.setItem(
        LAST_SESSION_KEY,
        JSON.stringify({
          full_name: user.full_name,
          email: user.email,
          role: user.role,
          organization_name: user.organization_name,
        })
      );
    } catch { /* ignore storage quota */ }
  }
}

function clearTabSession(alsoClearSharedIfMatch = false) {
  const cur = state.token || getTabToken();
  sessionStorage.removeItem(TAB_TOKEN_KEY);
  if (alsoClearSharedIfMatch && cur && localStorage.getItem(SHARED_TOKEN_KEY) === cur) {
    localStorage.removeItem(SHARED_TOKEN_KEY);
    localStorage.removeItem(LAST_SESSION_KEY);
  }
  state.token = null;
}

function clearSharedSession() {
  localStorage.removeItem(SHARED_TOKEN_KEY);
  localStorage.removeItem(LAST_SESSION_KEY);
}

const state = {
  token: getTabToken(),
  user: null,
  view: "dashboard",
  theme: localStorage.getItem("cf_theme") || "system",
  compact: localStorage.getItem("cf_compact") === "1",
  tasks: [],
  kpis: {},
  analytics: null,
  tree: [],
  categories: [],
  library: [],
  users: [],
  selectedIds: new Set(),
  calDate: new Date(),
  filters: {
    group_id: "",
    company_id: "",
    branch_id: "",
    category_id: "",
    status: "",
    search: "",
  },
  activePreviewUrl: null,
};

function esc(val) {
  return String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function toast(msg, isError = false) {
  const el = document.createElement("div");
  el.className = `toast ${isError ? "toast-err" : "toast-ok"}`;
  el.textContent = msg;
  document.getElementById("toast-container").appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

/* ==================== THEME & BRANDING ==================== */
function applyTheme(mode) {
  state.theme = mode;
  localStorage.setItem("cf_theme", mode);
  const resolved =
    mode === "system"
      ? window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
        ? "dark"
        : "light"
      : mode;
  document.documentElement.setAttribute("data-theme", resolved);
  const labelMap = { system: "Theme: Auto", light: "Light Mode", dark: "Dark Mode" };
  const label = labelMap[mode] || "Theme";
  const btn1 = document.getElementById("theme-toggle-btn");
  const btn2 = document.getElementById("login-theme-btn");
  if (btn1) btn1.textContent = label;
  if (btn2) btn2.textContent = label;
}

function cycleTheme() {
  const order = ["system", "light", "dark"];
  const next = order[(order.indexOf(state.theme) + 1) % order.length];
  applyTheme(next);
  toast(`Switched to ${next.toUpperCase()} theme.`);
}

function applyTenantBranding(userObj) {
  const color = (userObj && userObj.brand_color) || "#4f46e5";
  document.documentElement.style.setProperty("--primary", color);
  const logoBox = document.getElementById("sidebar-logo-box");
  if (logoBox) {
    if (userObj && userObj.logo_data_url) {
      logoBox.innerHTML = `<img src="${esc(userObj.logo_data_url)}" alt="Logo" />`;
    } else {
      logoBox.textContent = (userObj && userObj.tenant_code ? userObj.tenant_code.slice(0, 2) : "CF").toUpperCase();
    }
  }
}

/* ==================== HTTP & AUTH HELPERS ==================== */
async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (state.token) headers["Authorization"] = `Bearer ${state.token}`;
  if (!(opts.body instanceof FormData) && opts.body && !headers["Content-Type"]) {
    headers["Content-Type"] = "application/json";
  }
  const res = await fetch(path, { ...opts, headers });
  if (res.status === 204) return null;
  const contentType = res.headers.get("content-type") || "";
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    if (contentType.includes("application/json")) {
      const data = await res.json();
      msg = data.detail || JSON.stringify(data);
    }
    throw new Error(msg);
  }
  if (contentType.includes("application/json")) return res.json();
  return res;
}

async function fetchAuthBlobUrl(path) {
  const res = await api(path);
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

async function downloadWithAuth(path, fallbackFilename) {
  const url = await fetchAuthBlobUrl(path);
  const a = document.createElement("a");
  a.href = url;
  a.download = fallbackFilename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

function openModal(title, htmlContent, wide = false) {
  const card = document.getElementById("modal-card");
  card.classList.toggle("wide", Boolean(wide));
  document.getElementById("modal-title").textContent = title;
  document.getElementById("modal-body").innerHTML = htmlContent;
  document.getElementById("modal-backdrop").classList.remove("hidden");
}

function closeModal() {
  if (state.activePreviewUrl) {
    URL.revokeObjectURL(state.activePreviewUrl);
    state.activePreviewUrl = null;
  }
  document.getElementById("modal-backdrop").classList.add("hidden");
  document.getElementById("modal-body").innerHTML = "";
}

function tierBadge(tier, label, status) {
  if (status === "COMPLETED") return `<span class="badge badge-green">COMPLETED</span>`;
  if (status === "NOT_APPLICABLE") return `<span class="badge badge-neutral">NOT APPLICABLE</span>`;
  const map = {
    STAT_OVERDUE: "badge-darkred",
    STAT_CRITICAL: "badge-red",
    MGMT_OVERDUE: "badge-amber",
    DUE_SOON: "badge-blue",
  };
  return `<span class="badge ${map[tier] || "badge-neutral"}">${esc(label || "ON TRACK")}</span>`;
}

function statusBadge(status) {
  const map = {
    COMPLETED: "badge-green",
    PENDING_REVIEW: "badge-indigo",
    IN_PROGRESS: "badge-blue",
    PENDING: "badge-amber",
    NOT_APPLICABLE: "badge-neutral",
  };
  return `<span class="badge ${map[status] || "badge-neutral"}">${esc(status)}</span>`;
}

function riskBadge(risk, reason) {
  const map = { HIGH: "badge-red", MEDIUM: "badge-amber", LOW: "badge-green" };
  return `<span class="badge ${map[risk] || "badge-neutral"}" title="${esc(reason || "")}">${esc(risk || "LOW")} RISK</span>`;
}

/* ==================== INVITE & OTP LOGIN ==================== */
function extractInviteToken(raw) {
  const val = (raw || "").trim();
  if (!val) return "";
  try {
    if (val.includes("invite=")) {
      const u = new URL(val, window.location.origin);
      return (u.searchParams.get("invite") || "").trim();
    }
  } catch { /* fallback */ }
  return val;
}

function switchAuthTab(tabName) {
  document.querySelectorAll("#auth-tabs .tab-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.authTab === tabName);
  });
  document.getElementById("login-form").classList.toggle("hidden", tabName !== "password");
  document.getElementById("otp-login-form").classList.toggle("hidden", tabName !== "otp");
  document.getElementById("reset-password-form")?.classList.toggle("hidden", tabName !== "reset");
  document.getElementById("invite-accept-form").classList.toggle("hidden", tabName !== "invite");
}

async function loadInvitationPreview(rawToken) {
  const token = extractInviteToken(rawToken);
  const box = document.getElementById("invite-details-box");
  const otpActions = document.getElementById("invite-otp-actions");
  if (!token) {
    box.classList.add("hidden");
    otpActions.classList.add("hidden");
    return;
  }
  document.getElementById("inv-token-input").value = token;
  try {
    const info = await api(`/api/auth/invitations/${encodeURIComponent(token)}`);
    box.innerHTML = `<b>${esc(info.organization_name)}</b> invited <b>${esc(info.email)}</b> as <b>${esc(info.employee_nature)}</b> (Role: <code>${esc(info.role)}</code>).`;
    box.classList.remove("hidden");
    otpActions.classList.remove("hidden");
    if (info.full_name && !document.getElementById("inv-full-name").value) {
      document.getElementById("inv-full-name").value = info.full_name;
    }
  } catch (err) {
    box.classList.add("hidden");
    otpActions.classList.add("hidden");
    toast(err.message, true);
  }
}

/* ==================== COMMAND PALETTE (Ctrl+K) ==================== */
function openCommandPalette() {
  if (!state.user) return;
  document.getElementById("cmdk-backdrop").classList.remove("hidden");
  const input = document.getElementById("cmdk-input");
  input.value = "";
  renderCmdkResults("");
  setTimeout(() => input.focus(), 20);
}

function closeCommandPalette() {
  document.getElementById("cmdk-backdrop").classList.add("hidden");
}

function renderCmdkResults(query) {
  const q = query.trim().toLowerCase();
  const isSA = state.user.role === "SUPER_ADMIN";
  const navItems = isSA
    ? [
        { type: "NAV", label: "Tenants & Onboarding", view: "sa-tenants" },
        { type: "NAV", label: "Global System Library", view: "sa-library" },
        { type: "NAV", label: "Automated Email Setup", view: "sa-email" },
        { type: "NAV", label: "Platform Email Logs", view: "logs" },
      ]
    : [
        { type: "NAV", label: "Dashboard & Tasks", view: "dashboard" },
        { type: "NAV", label: "Compliance Calendar", view: "calendar" },
        { type: "NAV", label: "Entity Hierarchy", view: "hierarchy" },
        { type: "NAV", label: "Compliance Library", view: "library" },
        { type: "NAV", label: "Team & RBAC", view: "team" },
        { type: "NAV", label: "Email & Audit Logs", view: "logs" },
        { type: "NAV", label: "Settings, Holidays & Audit Passes", view: "settings" },
      ];

  const entries = [];
  navItems.forEach((n) => {
    if (!q || n.label.toLowerCase().includes(q)) entries.push(n);
  });
  (state.tasks || []).forEach((t) => {
    const label = `${t.task_code} — ${t.compliance_code} (${t.branch_name})`;
    if (!q || label.toLowerCase().includes(q) || t.compliance_title.toLowerCase().includes(q)) {
      entries.push({ type: "TASK", label, taskId: t.id, meta: t.status });
    }
  });

  const container = document.getElementById("cmdk-results");
  container.innerHTML = entries.slice(0, 12).length
    ? entries
        .slice(0, 12)
        .map(
          (e, idx) => `<button type="button" class="cmdk-item" data-idx="${idx}">
            <span><b>[${e.type}]</b> ${esc(e.label)}</span>
            <span class="muted">${esc(e.meta || "Jump")}</span>
          </button>`
        )
        .join("")
    : `<div class="muted" style="padding:12px;">No matching commands or tasks.</div>`;

  container.querySelectorAll(".cmdk-item").forEach((btn) => {
    btn.onclick = async () => {
      const item = entries[Number(btn.dataset.idx)];
      closeCommandPalette();
      if (item.type === "NAV") {
        state.view = item.view;
        renderNav();
        await renderCurrentView();
      } else if (item.type === "TASK") {
        await openTaskDrawer(item.taskId);
      }
    };
  });
}

/* ==================== GUEST AUDITOR PORTAL ==================== */
async function renderGuestAuditPortal(token) {
  document.getElementById("login-view").classList.add("hidden");
  document.getElementById("app-shell").classList.add("hidden");
  const portal = document.getElementById("audit-portal-view");
  portal.classList.remove("hidden");
  try {
    const data = await api(`/api/audit-portal/${encodeURIComponent(token)}`);
    portal.innerHTML = `
      <div class="card between">
        <div>
          <h2 style="margin:0;">${esc(data.organization_name)} — External Audit Vault</h2>
          <p class="muted">Pass: <b>${esc(data.label)}</b> · Scope: ${esc(data.financial_year || "All Years")} · Expires ${esc(data.expires_at.slice(0, 10))}</p>
        </div>
        <button id="portal-theme-btn" class="btn btn-sm">Theme</button>
      </div>
      <div class="card table-wrap">
        <table>
          <thead><tr><th>Task Code</th><th>Compliance</th><th>Entity / Branch</th><th>Period</th><th>Filed Date</th><th>Ack No</th><th>Evidence</th></tr></thead>
          <tbody>
            ${
              data.tasks.length
                ? data.tasks
                    .map(
                      (t) => `<tr>
                        <td><b>${esc(t.task_code)}</b></td>
                        <td><b>${esc(t.compliance_code)}</b><div class="muted">${esc(t.compliance_title)}</div></td>
                        <td>${esc(t.company_name)} → ${esc(t.branch_name)}</td>
                        <td>${esc(t.period_label)}</td>
                        <td>${esc(t.filed_date || "-")}</td>
                        <td>${esc(t.acknowledgement_no || "-")}</td>
                        <td class="row-gap">${t.documents
                          .map(
                            (d) => `<a class="btn btn-sm" href="/api/audit-portal/${encodeURIComponent(token)}/documents/${d.id}/download" target="_blank">${esc(d.original_filename)}</a>`
                          )
                          .join("")}</td>
                      </tr>`
                    )
                    .join("")
                : `<tr><td colspan="7" class="muted" style="text-align:center;">No completed compliances in this audit scope.</td></tr>`
            }
          </tbody>
        </table>
      </div>
    `;
    document.getElementById("portal-theme-btn").onclick = cycleTheme;
  } catch (err) {
    portal.innerHTML = `<div class="card"><div class="notice-box notice-danger">${esc(err.message)}</div></div>`;
  }
}

/* ==================== BOOTSTRAP ==================== */
async function bootstrap() {
  applyTheme(state.theme);
  document.getElementById("modal-close").onclick = closeModal;
  document.getElementById("modal-backdrop").onclick = (e) => {
    if (e.target.id === "modal-backdrop") closeModal();
  };
  document.getElementById("logout-btn").onclick = logout;
  document.getElementById("login-form").onsubmit = handleLogin;
  document.getElementById("theme-toggle-btn").onclick = cycleTheme;
  document.getElementById("login-theme-btn").onclick = cycleTheme;
  const openStoreBtn = document.getElementById("login-open-store-btn");
  if (openStoreBtn) {
    openStoreBtn.onclick = async () => {
      window.history.pushState({}, "", "/store");
      await renderPublicStorefront();
    };
  }
  document.getElementById("cmdk-open-btn").onclick = openCommandPalette;
  document.getElementById("cmdk-backdrop").onclick = (e) => {
    if (e.target.id === "cmdk-backdrop") closeCommandPalette();
  };
  document.getElementById("cmdk-input").oninput = (e) => renderCmdkResults(e.target.value);

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      openCommandPalette();
    } else if (e.key === "Escape") {
      closeCommandPalette();
      closeModal();
    }
  });

  document.querySelectorAll("#auth-tabs .tab-btn").forEach((btn) => {
    btn.onclick = () => switchAuthTab(btn.dataset.authTab);
  });

  const forgotBtn = document.getElementById("link-forgot-password");
  if (forgotBtn) {
    forgotBtn.onclick = () => {
      const loginEmail = document.getElementById("login-email").value.trim();
      if (loginEmail) document.getElementById("reset-email").value = loginEmail;
      switchAuthTab("reset");
    };
  }

  const reqResetBtn = document.getElementById("btn-request-pw-reset");
  if (reqResetBtn) {
    reqResetBtn.onclick = async () => {
      const email = document.getElementById("reset-email").value.trim();
      if (!email) return toast("Enter your registered work email first.", true);
      try {
        const res = await api("/api/auth/password-reset/request", {
          method: "POST",
          body: JSON.stringify({ email }),
        });
        const notice = document.getElementById("reset-request-notice");
        notice.textContent = res.message || "If an active account exists, a reset link and code have been sent to your email.";
        notice.classList.remove("hidden");
        toast("Password reset email requested.");
      } catch (err) { toast(err.message, true); }
    };
  }

  const resetForm = document.getElementById("reset-password-form");
  if (resetForm) {
    resetForm.onsubmit = async (e) => {
      e.preventDefault();
      try {
        const res = await api("/api/auth/password-reset/confirm", {
          method: "POST",
          body: JSON.stringify({
            email: document.getElementById("reset-email").value.trim() || null,
            reset_token: document.getElementById("reset-token-input").value.trim() || null,
            otp_code: document.getElementById("reset-otp-code").value.trim() || null,
            new_password: document.getElementById("reset-new-password").value,
          }),
        });
        window.history.replaceState({}, "", "/");
        resetForm.reset();
        toast(res.message || "Password reset complete. Sign in with your new password.");
        switchAuthTab("password");
      } catch (err) { toast(err.message, true); }
    };
  }

  document.getElementById("btn-request-login-otp").onclick = async () => {
    const email = document.getElementById("otp-login-email").value.trim();
    if (!email) return toast("Enter your work email first.", true);
    try {
      const res = await api("/api/auth/otp/request", { method: "POST", body: JSON.stringify({ email }) });
      const prev = document.getElementById("otp-login-preview");
      prev.innerHTML = res.dev_otp
        ? `Local preview mode (SMTP not configured): your login OTP is <b>${esc(res.dev_otp)}</b>`
        : `OTP sent via email to <b>${esc(res.email)}</b>.`;
      prev.classList.remove("hidden");
      toast(`Login OTP sent (${res.delivery_status}).`);
    } catch (err) { toast(err.message, true); }
  };

  document.getElementById("otp-login-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const data = await api("/api/auth/otp/verify", {
        method: "POST",
        body: JSON.stringify({
          email: document.getElementById("otp-login-email").value,
          otp_code: document.getElementById("otp-login-code").value,
        }),
      });
      setActiveSession(data.access_token, data.user);
      state.user = data.user;
      await enterApp();
    } catch (err) { toast(err.message, true); }
  };

  document.getElementById("btn-lookup-invite").onclick = () => {
    loadInvitationPreview(document.getElementById("inv-token-input").value);
  };

  document.getElementById("btn-send-invite-otp").onclick = async () => {
    const token = extractInviteToken(document.getElementById("inv-token-input").value);
    if (!token) return toast("Load a valid invitation token first.", true);
    try {
      const res = await api("/api/auth/invitations/send-otp", {
        method: "POST",
        body: JSON.stringify({ invite_token: token }),
      });
      const prev = document.getElementById("invite-otp-preview");
      prev.innerHTML = res.dev_otp
        ? `Local preview mode (SMTP not configured): verification OTP for <b>${esc(res.email)}</b> is <b>${esc(res.dev_otp)}</b>`
        : `Verification OTP sent to <b>${esc(res.email)}</b>.`;
      prev.classList.remove("hidden");
      toast("Verification OTP sent to invited email.");
    } catch (err) { toast(err.message, true); }
  };

  document.getElementById("invite-accept-form").onsubmit = async (e) => {
    e.preventDefault();
    const token = extractInviteToken(document.getElementById("inv-token-input").value);
    const pw = document.getElementById("inv-password").value.trim();
    try {
      const data = await api("/api/auth/invitations/accept", {
        method: "POST",
        body: JSON.stringify({
          invite_token: token,
          otp_code: document.getElementById("inv-otp-code").value,
          full_name: document.getElementById("inv-full-name").value,
          password: pw || null,
        }),
      });
      window.history.replaceState({}, "", "/");
      setActiveSession(data.access_token, data.user);
      state.user = data.user;
      toast(`Welcome to ${data.user.organization_name}!`);
      await enterApp();
    } catch (err) { toast(err.message, true); }
  };

  const urlParams = new URLSearchParams(window.location.search);
  const urlAudit = urlParams.get("audit");
  if (urlAudit) {
    await renderGuestAuditPortal(urlAudit);
    return;
  }

  if (window.location.pathname === "/store" || urlParams.get("store") === "1") {
    await renderPublicStorefront();
    return;
  }

  const urlReset = urlParams.get("reset");
  if (urlReset) {
    clearTabSession(false);
    await showLogin();
    switchAuthTab("reset");
    const rInput = document.getElementById("reset-token-input");
    if (rInput) rInput.value = urlReset.trim();
    return;
  }

  const urlInvite = urlParams.get("invite");
  if (urlInvite) {
    clearTabSession(false);
    await showLogin();
    switchAuthTab("invite");
    await loadInvitationPreview(urlInvite);
    return;
  }

  if (urlParams.get("new_login") === "1") {
    clearTabSession(false);
    window.history.replaceState({}, "", "/");
    await showLogin();
    return;
  }

  await resolveTabSessionOrPrompt();
}

function promptContinueOrNewLogin(sharedUser) {
  return new Promise((resolve) => {
    const backdrop = document.createElement("div");
    backdrop.className = "modal-backdrop";
    backdrop.style.zIndex = "95";
    backdrop.innerHTML = `
      <div class="modal-card" style="max-width:460px;">
        <div class="modal-header">
          <h3>Active Session Detected</h3>
        </div>
        <div class="modal-body stack-md">
          <p class="muted" style="margin:0;">You are already signed in in another browser tab:</p>
          <div class="card" style="background:var(--surface-alt);padding:12px 14px;">
            <div style="font-weight:700;font-size:14px;">${esc(sharedUser.full_name || "User")}</div>
            <div class="muted" style="font-size:12px;">${esc(sharedUser.email || "")}</div>
            <div class="row-gap" style="margin-top:6px;">
              <span class="badge badge-indigo">${esc(sharedUser.role || "")}</span>
              <span class="badge badge-neutral">${esc(sharedUser.organization_name || "Workspace")}</span>
            </div>
          </div>
          <p style="margin:0;font-size:13px;">Do you want to start a <b>new login</b> in this tab, or continue with the existing session?</p>
          <div class="grid-2" style="gap:10px;">
            <button type="button" class="btn" id="cs-sess-continue">No, Continue Old</button>
            <button type="button" class="btn btn-primary" id="cs-sess-new">Yes, New Login</button>
          </div>
          <p class="muted" style="font-size:11px;margin:0;">Starting a new login keeps your other open tab logged in independently.</p>
        </div>
      </div>
    `;
    document.body.appendChild(backdrop);
    backdrop.querySelector("#cs-sess-continue").onclick = () => {
      backdrop.remove();
      resolve("continue");
    };
    backdrop.querySelector("#cs-sess-new").onclick = () => {
      backdrop.remove();
      resolve("new");
    };
  });
}

async function resolveTabSessionOrPrompt() {
  // 1. If this tab already has its own session (e.g. page refresh), keep it with no prompt.
  const tabTok = getTabToken();
  if (tabTok) {
    state.token = tabTok;
    try {
      state.user = await api("/api/auth/me");
      await enterApp();
      return;
    } catch {
      clearTabSession(true);
    }
  }

  // 2. Brand-new tab: check if another tab has a valid session in localStorage.
  const sharedTok = getSharedToken();
  if (sharedTok) {
    try {
      const res = await fetch("/api/auth/me", {
        headers: { Authorization: `Bearer ${sharedTok}` },
      });
      if (res.ok) {
        const sharedUser = await res.json();
        await showLogin();
        const choice = await promptContinueOrNewLogin(sharedUser);
        if (choice === "continue") {
          setActiveSession(sharedTok, sharedUser);
          state.user = sharedUser;
          await enterApp();
          return;
        }
        // "new": leave localStorage untouched so the old tab stays logged in.
        return;
      }
      clearSharedSession();
    } catch {
      clearSharedSession();
    }
  }

  await showLogin();
}

async function showLogin() {
  document.getElementById("app-shell").classList.add("hidden");
  document.getElementById("storefront-public-view")?.classList.add("hidden");
  document.getElementById("login-view").classList.remove("hidden");
  applyTenantBranding(null);
  try {
    const demo = await api("/api/auth/demo-accounts");
    if (demo.enabled && demo.accounts.length) {
      document.getElementById("demo-accounts-box").classList.remove("hidden");
      document.getElementById("demo-accounts-list").innerHTML = demo.accounts
        .map(
          (a) => `<button type="button" class="demo-btn" data-email="${esc(a.email)}" data-pw="${esc(demo.password)}">
            <b>${esc(a.label)}</b><span>${esc(a.email)} (${esc(a.role)})</span>
          </button>`
        )
        .join("");
      document.querySelectorAll(".demo-btn").forEach((btn) => {
        btn.onclick = () => {
          document.getElementById("login-email").value = btn.dataset.email;
          document.getElementById("login-password").value = btn.dataset.pw;
          document.getElementById("login-form").requestSubmit();
        };
      });
    }
  } catch { /* ignore */ }
}

async function handleLogin(e) {
  e.preventDefault();
  const email = document.getElementById("login-email").value;
  const password = document.getElementById("login-password").value;
  try {
    const data = await api("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    setActiveSession(data.access_token, data.user);
    state.user = data.user;
    await enterApp();
  } catch (err) { toast(err.message, true); }
}

function logout() {
  clearTabSession(true);
  state.user = null;
  state.selectedIds.clear();
  showLogin();
}

function renderMandatoryFirstPasswordGate() {
  document.getElementById("login-view").classList.add("hidden");
  document.getElementById("storefront-public-view")?.classList.add("hidden");
  document.getElementById("app-shell").classList.add("hidden");

  const existing = document.getElementById("first-pw-gate");
  if (existing) existing.remove();

  const overlay = document.createElement("div");
  overlay.id = "first-pw-gate";
  overlay.className = "login-wrapper";
  overlay.innerHTML = `
    <div class="login-card" style="max-width:480px;">
      <div class="brand-row">
        <div class="brand-logo">${esc((state.user.organization_name || "CF").slice(0, 2).toUpperCase())}</div>
        <div>
          <h1>Set Your Password</h1>
          <p class="muted">${esc(state.user.organization_name)} · ${esc(state.user.email)}</p>
        </div>
      </div>
      <div class="notice-box notice-info" style="margin-bottom:14px;">
        For your security, please replace your initial temporary password with a private password only you know before entering your workspace.
      </div>
      <form id="first-pw-form" class="stack-md">
        <div class="field">
          <label for="fpw-cur">Current / Temporary Password</label>
          <input id="fpw-cur" type="password" required autocomplete="current-password" placeholder="Enter temporary password" />
        </div>
        <div class="field">
          <label for="fpw-new">New Private Password</label>
          <input id="fpw-new" type="password" required minlength="8" autocomplete="new-password" placeholder="Min 8 chars, upper, lower, number & symbol" />
        </div>
        <div class="field">
          <label for="fpw-confirm">Confirm New Password</label>
          <input id="fpw-confirm" type="password" required minlength="8" autocomplete="new-password" placeholder="Re-enter new password" />
        </div>
        <button type="submit" class="btn btn-primary btn-full">Save Password &amp; Enter Workspace</button>
        <button type="button" id="fpw-logout" class="btn btn-sm btn-full">Sign Out</button>
      </form>
    </div>
  `;
  document.body.appendChild(overlay);

  document.getElementById("fpw-logout").onclick = () => {
    overlay.remove();
    logout();
  };

  document.getElementById("first-pw-form").onsubmit = async (e) => {
    e.preventDefault();
    const cur = document.getElementById("fpw-cur").value;
    const next = document.getElementById("fpw-new").value;
    const conf = document.getElementById("fpw-confirm").value;
    if (next !== conf) return toast("New password and confirmation do not match.", true);
    try {
      const res = await api("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ current_password: cur, new_password: next }),
      });
      state.user.must_change_password = false;
      if (res.access_token) {
        setActiveSession(res.access_token, state.user);
      }
      overlay.remove();
      toast("Your private password is set! Welcome to your workspace.");
      await enterApp();
    } catch (err) {
      toast(err.message, true);
    }
  };
}

async function enterApp() {
  if (state.user?.must_change_password) {
    renderMandatoryFirstPasswordGate();
    return;
  }
  document.getElementById("first-pw-gate")?.remove();
  document.getElementById("login-view").classList.add("hidden");
  document.getElementById("storefront-public-view")?.classList.add("hidden");
  document.getElementById("app-shell").classList.remove("hidden");
  applyTenantBranding(state.user);

  document.getElementById("sidebar-org").textContent = state.user.organization_name;
  document.getElementById("user-name").textContent = state.user.full_name;
  document.getElementById("user-role").textContent = state.user.role;
  document.getElementById("user-avatar").textContent = state.user.full_name.slice(0, 1).toUpperCase();

  state.view = state.user.role === "SUPER_ADMIN"
    ? "sa-tenants"
    : (hasService("COMPLIANCE_TRACKER") ? "dashboard" : (hasService("LISTED_RPT") ? "rpt-dashboard" : "my-services"));
  renderNav();
  await renderCurrentView();
}

function hasService(code) {
  return Array.isArray(state.user?.subscribed_services) && state.user.subscribed_services.includes(code);
}

function getCollapsedNavSections() {
  try {
    const raw = JSON.parse(localStorage.getItem("cf_nav_collapsed_v1") || "{}");
    return raw && typeof raw === "object" ? raw : {};
  } catch {
    return {};
  }
}

function saveCollapsedNavSections(map) {
  localStorage.setItem("cf_nav_collapsed_v1", JSON.stringify(map));
}

function renderNav(autoExpandActive = true) {
  const isSA = state.user.role === "SUPER_ADMIN";
  const sections = [];

  if (isSA) {
    sections.push({
      key: "sa-platform",
      label: "Platform Control",
      items: [
        { id: "sa-tenants", label: "Tenants & Subscriptions" },
        { id: "sa-services", label: "Portal Service Catalog" },
        { id: "sa-library", label: "Global System Library" },
        { id: "sa-email", label: "Automated Email Setup" },
        { id: "logs", label: "Platform Email Logs" },
      ],
    });
    sections.push({
      key: "sa-store",
      label: "Consultancy Store",
      items: [
        { id: "sa-store-admin", label: "Catalog & Orders Admin" },
        { id: "storefront", label: "Consultancy Storefront" },
      ],
    });
  } else {
    if (hasService("COMPLIANCE_TRACKER")) {
      sections.push({
        key: "compliance",
        label: "Compliance Tracker",
        items: [
          { id: "dashboard", label: "Dashboard & Tasks" },
          { id: "calendar", label: "Compliance Calendar" },
          { id: "hierarchy", label: "Entity Hierarchy" },
          { id: "library", label: "Compliance Library" },
        ],
      });
    }

    if (hasService("LISTED_RPT")) {
      sections.push({
        key: "listed-rpt",
        label: "Listed Co. RPT Tracker",
        items: [
          { id: "rpt-dashboard", label: "RPT Dashboard" },
          { id: "rpt-approvals", label: "Approvals & Hierarchy" },
          { id: "rpt-transactions", label: "Actual Transactions" },
          { id: "rpt-non-compliance", label: "Non-Compliance Tracker" },
          { id: "rpt-masters", label: "Party Tree & Masters" },
          { id: "rpt-disclosures", label: "Reg 23(9) Disclosures" },
        ],
      });
    }

    sections.push({
      key: "store",
      label: "Consultancy Store",
      items: [
        { id: "storefront", label: "Book Services (Store)" },
        { id: "store-my-orders", label: "My Bookings & Invoices" },
      ],
    });

    sections.push({
      key: "workspace",
      label: "Workspace",
      items: [
        { id: "my-services", label: "Services & Subscriptions" },
        { id: "team", label: "Team & RBAC" },
        { id: "logs", label: "Email & Audit Logs" },
        { id: "settings", label: "Settings, Holidays & Audit" },
      ],
    });
  }

  const collapsed = getCollapsedNavSections();
  const activeSection = sections.find((sec) => sec.items.some((i) => i.id === state.view));
  if (autoExpandActive && activeSection && collapsed[activeSection.key]) {
    collapsed[activeSection.key] = false;
    saveCollapsedNavSections(collapsed);
  }

  const allCollapsed = sections.every((sec) => !!collapsed[sec.key]);
  let html = sections.length > 1
    ? `<div class="nav-controls-row"><button type="button" class="nav-toggle-all" id="nav-toggle-all-btn">${allCollapsed ? "Expand all" : "Collapse all"}</button></div>`
    : "";

  html += sections
    .map((sec) => {
      const isCollapsed = !!collapsed[sec.key];
      const hasActive = sec.items.some((i) => i.id === state.view);
      const itemsHtml = sec.items
        .map((i) => `<button type="button" class="nav-item ${state.view === i.id ? "active" : ""}" data-view="${i.id}">${esc(i.label)}</button>`)
        .join("");
      return `
        <div class="nav-section ${isCollapsed ? "collapsed" : ""} ${hasActive ? "has-active" : ""}" data-section="${esc(sec.key)}">
          <button type="button" class="nav-section-toggle" data-section-toggle="${esc(sec.key)}" aria-expanded="${!isCollapsed}">
            <span>${esc(sec.label)}</span>
            <span class="nav-section-meta">
              ${isCollapsed ? `<span class="nav-section-count">${sec.items.length}</span>` : ""}
              <span class="nav-section-chevron" aria-hidden="true">▾</span>
            </span>
          </button>
          <div class="nav-section-items">${itemsHtml}</div>
        </div>
      `;
    })
    .join("");

  document.getElementById("sidebar-nav").innerHTML = html;

  const toggleAllBtn = document.getElementById("nav-toggle-all-btn");
  if (toggleAllBtn) {
    toggleAllBtn.onclick = () => {
      const next = {};
      const shouldCollapse = !sections.every((sec) => !!collapsed[sec.key]);
      sections.forEach((sec) => {
        next[sec.key] = shouldCollapse;
      });
      saveCollapsedNavSections(next);
      renderNav(false);
    };
  }

  document.querySelectorAll(".nav-section-toggle").forEach((btn) => {
    btn.onclick = () => {
      const key = btn.dataset.sectionToggle;
      const cur = getCollapsedNavSections();
      cur[key] = !cur[key];
      saveCollapsedNavSections(cur);
      renderNav(false);
    };
  });

  document.querySelectorAll(".nav-item").forEach((btn) => {
    btn.onclick = async () => {
      state.view = btn.dataset.view;
      renderNav(true);
      await renderCurrentView();
    };
  });
}

async function renderCurrentView() {
  if (state.view === "dashboard") return renderDashboard();
  if (state.view === "calendar") return renderCalendar();
  if (state.view === "hierarchy") return renderHierarchy();
  if (state.view === "library") return renderLibrary();
  if (state.view === "team") return renderTeam();
  if (state.view === "logs") return renderLogs();
  if (state.view === "settings") return renderSettings();
  if (state.view === "my-services") return renderMyServices();
  if (state.view === "rpt-dashboard") return renderRptDashboard();
  if (state.view === "rpt-approvals") return renderRptApprovals();
  if (state.view === "rpt-transactions") return renderRptTransactions();
  if (state.view === "rpt-non-compliance") return renderRptNonCompliances();
  if (state.view === "rpt-masters") return renderRptMasters();
  if (state.view === "rpt-disclosures") return renderRptDisclosures();
  if (state.view === "sa-tenants") return renderSuperAdminTenants();
  if (state.view === "sa-services") return renderSuperAdminServices();
  if (state.view === "sa-library") return renderSuperAdminLibrary();
  if (state.view === "sa-email") return renderSuperAdminEmail();
  if (state.view === "storefront") return renderStorefrontView();
  if (state.view === "store-my-orders") return renderMyConsultancyOrders();
  if (state.view === "sa-store-admin") return renderConsultancyAdmin();
}

function buildFilterQuery() {
  const p = new URLSearchParams();
  Object.entries(state.filters).forEach(([k, v]) => {
    if (v) p.set(k, v);
  });
  return p.toString() ? `?${p.toString()}` : "";
}

async function loadTenantContextData() {
  const [tree, cats, lib, users] = await Promise.all([
    api("/api/hierarchy/tree"),
    api("/api/compliances/categories"),
    api("/api/compliances/library"),
    api("/api/users"),
  ]);
  state.tree = tree;
  state.categories = cats;
  state.library = lib;
  state.users = users;
}

function flattenBranches() {
  const out = [];
  for (const g of state.tree) {
    for (const c of g.companies) {
      for (const b of c.branches) {
        out.push({ ...b, company_name: c.name, group_name: g.name, group_id: g.id });
      }
    }
  }
  return out;
}

/* ==================== DASHBOARD & EXECUTIVE ANALYTICS ==================== */
async function renderDashboard() {
  document.getElementById("page-title").textContent = "Compliance Dashboard";
  document.getElementById("page-subtitle").textContent =
    state.user.role === "AUDITOR"
      ? "Read-only Audit Vault: inspect completed compliances and download filed evidence."
      : "Dual due dates, predictive slippage risk, checklists, and completion-gated evidence.";

  const canManage = ["TENANT_ADMIN", "MANAGER"].includes(state.user.role);
  document.getElementById("topbar-actions").innerHTML = `
    <button id="btn-density" class="btn btn-sm">${state.compact ? "Comfortable Rows" : "Compact Rows"}</button>
    <button id="btn-export-xlsx" class="btn btn-sm">Excel</button>
    <button id="btn-export-csv" class="btn btn-sm">CSV</button>
    <button id="btn-export-zip" class="btn btn-sm">Evidence ZIP</button>
    ${canManage ? `<button id="btn-import-tasks" class="btn btn-sm">Import CSV/XLSX</button>` : ""}
    ${canManage ? `<button id="btn-run-reminders" class="btn btn-sm">Run Reminders</button>` : ""}
    ${canManage ? `<button id="btn-onboard-wiz" class="btn btn-sm">Onboarding Wizard</button>` : ""}
    ${canManage ? `<button id="btn-new-task" class="btn btn-primary btn-sm">+ New Task</button>` : ""}
  `;

  await loadTenantContextData();
  const q = buildFilterQuery();
  const [kpis, tasks, analytics] = await Promise.all([
    api(`/api/tasks/kpis${q}`),
    api(`/api/tasks${q}`),
    api("/api/analytics/executive"),
  ]);
  state.kpis = kpis;
  state.tasks = tasks;
  state.analytics = analytics;

  const companies = state.tree.flatMap((g) => g.companies);
  const branches = flattenBranches();
  const selectedCount = state.selectedIds.size;

  const branchBarsHtml = (analytics.branches || [])
    .slice(0, 5)
    .map(
      (b) => `<div class="bar-row">
        <div class="between" style="font-size:12px;">
          <span><b>${esc(b.branch_name)}</b> <span class="muted">(${esc(b.company_name)})</span></span>
          <span>${b.completion_pct}% closed (${b.completed}/${b.total}) ${b.overdue ? `· <b style="color:var(--danger);">${b.overdue} overdue</b>` : ""}</span>
        </div>
        <div class="bar-track"><div class="bar-fill" style="width:${b.completion_pct}%;"></div></div>
      </div>`
    )
    .join("");

  const catBarsHtml = (analytics.categories || [])
    .slice(0, 5)
    .map((c) => {
      const pct = c.total ? Math.round((c.completed / c.total) * 100) : 0;
      return `<div class="bar-row">
        <div class="between" style="font-size:12px;">
          <span><b>${esc(c.category)}</b></span>
          <span>${c.completed}/${c.total} completed · ${c.open} open</span>
        </div>
        <div class="bar-track"><div class="bar-fill" style="width:${pct}%;background:var(--success);"></div></div>
      </div>`;
    })
    .join("");

  document.getElementById("view-container").innerHTML = `
    <div class="copilot-bar">
      <span class="badge badge-indigo">COPILOT</span>
      <input id="copilot-input" type="text" placeholder='Ask e.g. "overdue tax in Howrah", "pending review", or "recommend compliances for Maharashtra plant"' />
      <button id="copilot-btn" class="btn btn-primary btn-sm">Ask</button>
    </div>
    <div id="copilot-reply" class="notice-box notice-info hidden"></div>

    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">Total Open</div><div class="kpi-val">${kpis.total_open}</div></div>
      <div class="kpi-card" style="border-left-color:#2563eb;"><div class="kpi-label">Due Soon</div><div class="kpi-val">${kpis.due_soon}</div></div>
      <div class="kpi-card" style="border-left-color:#d97706;"><div class="kpi-label">Mgmt Overdue</div><div class="kpi-val">${kpis.mgmt_overdue}</div></div>
      <div class="kpi-card" style="border-left-color:#dc2626;"><div class="kpi-label">Stat Critical</div><div class="kpi-val">${kpis.stat_critical}</div></div>
      <div class="kpi-card" style="border-left-color:#7f1d1d;"><div class="kpi-label">Stat Overdue</div><div class="kpi-val">${kpis.stat_overdue}</div></div>
      <div class="kpi-card" style="border-left-color:#059669;"><div class="kpi-label">Completed</div><div class="kpi-val">${kpis.completed}</div></div>
    </div>

    <div class="analytics-grid">
      <div class="card">
        <div class="between" style="margin-bottom:10px;">
          <b>Branch Compliance Scorecard</b>
          <span class="row-gap">
            <span class="badge badge-red">${analytics.risk_summary.HIGH} High Risk</span>
            <span class="badge badge-amber">${analytics.risk_summary.MEDIUM} Med Risk</span>
          </span>
        </div>
        ${branchBarsHtml || `<p class="muted">No branch tasks yet.</p>`}
      </div>
      <div class="card">
        <div class="between" style="margin-bottom:10px;">
          <b>Category Health &amp; Workload</b>
          <span class="muted">${analytics.workload.length} active team member(s)</span>
        </div>
        ${catBarsHtml || `<p class="muted">No category data yet.</p>`}
        ${
          analytics.workload_suggestions.length
            ? `<div class="notice-box notice-warn" style="margin-top:8px;"><b>Workload Advisor:</b> ${esc(analytics.workload_suggestions[0])}</div>`
            : ""
        }
      </div>
    </div>

    <div class="card">
      <div class="filter-bar">
        <div class="field"><label>Group</label>
          <select id="f-group"><option value="">All Groups</option>${state.tree.map((g) => `<option value="${g.id}" ${state.filters.group_id == g.id ? "selected" : ""}>${esc(g.name)}</option>`).join("")}</select>
        </div>
        <div class="field"><label>Company</label>
          <select id="f-company"><option value="">All Companies</option>${companies.map((c) => `<option value="${c.id}" ${state.filters.company_id == c.id ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select>
        </div>
        <div class="field"><label>Branch</label>
          <select id="f-branch"><option value="">All Branches</option>${branches.map((b) => `<option value="${b.id}" ${state.filters.branch_id == b.id ? "selected" : ""}>${esc(b.name)}</option>`).join("")}</select>
        </div>
        <div class="field"><label>Category</label>
          <select id="f-cat"><option value="">All Categories</option>${state.categories.map((c) => `<option value="${c.id}" ${state.filters.category_id == c.id ? "selected" : ""}>${esc(c.name)}</option>`).join("")}</select>
        </div>
        <div class="field"><label>Status</label>
          <select id="f-status"><option value="">All Statuses</option>
            ${["PENDING", "IN_PROGRESS", "PENDING_REVIEW", "COMPLETED", "NOT_APPLICABLE"]
              .map((s) => `<option value="${s}" ${state.filters.status === s ? "selected" : ""}>${s}</option>`).join("")}
          </select>
        </div>
        <div class="field"><label>Search</label>
          <input id="f-search" type="text" value="${esc(state.filters.search)}" placeholder="Code, title, branch..." />
        </div>
        <button id="f-apply" class="btn btn-primary btn-sm">Apply</button>
        <button id="f-clear" class="btn btn-sm">Reset</button>
      </div>
    </div>

    ${
      canManage && selectedCount > 0
        ? `<div class="bulk-bar">
            <span><b>${selectedCount}</b> task(s) selected</span>
            <div class="row-gap">
              <button id="bulk-inprog" class="btn btn-sm">Set In Progress</button>
              <button id="bulk-review" class="btn btn-sm">Send to Review</button>
              <button id="bulk-snooze" class="btn btn-sm">Snooze +3d</button>
              <button id="bulk-clear-sel" class="btn btn-sm">Clear Selection</button>
            </div>
          </div>`
        : ""
    }

    <div class="card table-wrap ${state.compact ? "table-compact" : ""}">
      <table>
        <thead>
          <tr>
            ${canManage ? `<th><input type="checkbox" id="chk-all" /></th>` : ""}
            <th>Code</th><th>Compliance</th><th>Entity / Branch</th><th>Period</th>
            <th>Mgmt Due</th><th>Stat Due</th><th>Extended Due</th><th>Priority &amp; Risk</th><th>Status</th><th>Team</th><th>Docs</th>
          </tr>
        </thead>
        <tbody>
          ${
            tasks.length
              ? tasks
                  .map((t) => {
                    const doneSteps = (t.checklist_items || []).filter((i) => i.done).length;
                    const totalSteps = (t.checklist_items || []).length;
                    return `<tr class="clickable" data-task-id="${t.id}">
                      ${canManage ? `<td class="chk-cell"><input type="checkbox" class="row-chk" data-id="${t.id}" ${state.selectedIds.has(t.id) ? "checked" : ""} /></td>` : ""}
                      <td><b>${esc(t.task_code)}</b><div class="muted">v${t.version || 1}</div></td>
                      <td>
                        <b>${esc(t.compliance_code)}</b>
                        <span class="badge ${t.is_system ? "badge-indigo" : "badge-neutral"}">${t.is_system ? "SYS" : "CUSTOM"}</span>
                        <div class="muted">${esc(t.compliance_title)} · ${esc(t.category_name)}</div>
                        ${totalSteps ? `<div class="muted">Checklist: ${doneSteps}/${totalSteps}</div>` : ""}
                      </td>
                      <td>${esc(t.company_name)}<div class="muted">${esc(t.branch_name)}</div></td>
                      <td>${esc(t.period_label)}</td>
                      <td>${esc(t.management_due_date)}</td>
                      <td><b>${esc(t.statutory_due_date)}</b></td>
                      <td>${t.extended_due_date ? `<span class="badge badge-amber" title="${esc(t.extension_circular_ref || "Govt Extended Due Date")}">${esc(t.extended_due_date)}</span>` : `<span class="muted">—</span>`}</td>
                      <td>
                        ${tierBadge(t.escalation_tier, t.escalation_label, t.status)}
                        <div style="margin-top:4px;">${riskBadge(t.slippage_risk, t.risk_reason)}</div>
                      </td>
                      <td>
                        ${statusBadge(t.status)}
                        ${t.last_rejection_reason ? `<div class="muted" style="color:var(--danger);">Returned</div>` : ""}
                      </td>
                      <td>
                        <div class="muted">M: ${esc(t.makers.map((m) => m.full_name).join(", ") || "-")}</div>
                        <div class="muted">C: ${esc(t.checkers.map((c) => c.full_name).join(", ") || "-")}</div>
                      </td>
                      <td><span class="badge badge-neutral">${t.documents.length}</span></td>
                    </tr>`;
                  })
                  .join("")
              : `<tr><td colspan="${canManage ? 11 : 10}" class="muted" style="text-align:center;padding:24px;">No compliance tasks match the current filters.</td></tr>`
          }
        </tbody>
      </table>
    </div>
  `;

  // Copilot binding
  const runCopilot = async () => {
    const qText = document.getElementById("copilot-input").value.trim();
    if (!qText) return;
    try {
      const res = await api("/api/analytics/copilot", { method: "POST", body: JSON.stringify({ query: qText }) });
      const box = document.getElementById("copilot-reply");
      box.classList.remove("hidden");
      if (res.intent === "RECOMMEND_COMPLIANCES") {
        box.innerHTML = `<b>${esc(res.answer)}</b><div class="row-gap" style="margin-top:6px;">${res.recommended_compliances
          .map((c) => `<span class="badge badge-indigo">${esc(c.compliance_code)} (${esc(c.frequency)})</span>`)
          .join("")}</div>`;
      } else {
        box.textContent = res.answer;
        if (Object.keys(res.recommended_filters).length) {
          state.filters = { ...state.filters, ...res.recommended_filters };
          await renderDashboard();
          const newBox = document.getElementById("copilot-reply");
          if (newBox) { newBox.textContent = res.answer; newBox.classList.remove("hidden"); }
        }
      }
    } catch (err) { toast(err.message, true); }
  };
  document.getElementById("copilot-btn").onclick = runCopilot;
  document.getElementById("copilot-input").onkeydown = (e) => { if (e.key === "Enter") runCopilot(); };

  document.getElementById("btn-density").onclick = () => {
    state.compact = !state.compact;
    localStorage.setItem("cf_compact", state.compact ? "1" : "0");
    renderDashboard();
  };

  document.getElementById("f-apply").onclick = () => {
    state.filters.group_id = document.getElementById("f-group").value;
    state.filters.company_id = document.getElementById("f-company").value;
    state.filters.branch_id = document.getElementById("f-branch").value;
    state.filters.category_id = document.getElementById("f-cat").value;
    state.filters.status = document.getElementById("f-status").value;
    state.filters.search = document.getElementById("f-search").value;
    renderDashboard();
  };
  document.getElementById("f-clear").onclick = () => {
    state.filters = { group_id: "", company_id: "", branch_id: "", category_id: "", status: "", search: "" };
    renderDashboard();
  };

  document.getElementById("btn-export-xlsx").onclick = () => downloadWithAuth(`/api/reports/export/excel${q}`, "compliance_report.xlsx");
  document.getElementById("btn-export-csv").onclick = () => downloadWithAuth(`/api/reports/export/csv${q}`, "compliance_report.csv");
  document.getElementById("btn-export-zip").onclick = () => downloadWithAuth(`/api/reports/export/evidence-zip${q}`, "compliance_evidence_vault.zip");

  if (canManage) {
    document.getElementById("btn-run-reminders").onclick = async () => {
      try {
        const res = await api("/api/reports/reminders/run", { method: "POST", body: JSON.stringify({}) });
        toast(`Reminder digest run complete: ${res.emails_sent} email(s) sent across ${res.tasks_matched} task(s).`);
      } catch (err) { toast(err.message, true); }
    };
    document.getElementById("btn-new-task").onclick = openCreateTaskModal;
    document.getElementById("btn-onboard-wiz").onclick = openOnboardingWizardModal;
    document.getElementById("btn-import-tasks").onclick = openImportTasksModal;

    const chkAll = document.getElementById("chk-all");
    if (chkAll) {
      chkAll.onchange = () => {
        if (chkAll.checked) tasks.forEach((t) => state.selectedIds.add(t.id));
        else state.selectedIds.clear();
        renderDashboard();
      };
    }
    document.querySelectorAll(".row-chk").forEach((chk) => {
      chk.onclick = (e) => e.stopPropagation();
      chk.onchange = () => {
        const id = Number(chk.dataset.id);
        if (chk.checked) state.selectedIds.add(id);
        else state.selectedIds.delete(id);
        renderDashboard();
      };
    });

    const runBulk = async (payload) => {
      try {
        const res = await api("/api/tasks/bulk-action", {
          method: "POST",
          body: JSON.stringify({ task_ids: Array.from(state.selectedIds), ...payload }),
        });
        state.selectedIds.clear();
        toast(`Updated ${res.updated_count} task(s).`);
        renderDashboard();
      } catch (err) { toast(err.message, true); }
    };
    const bInprog = document.getElementById("bulk-inprog");
    const bReview = document.getElementById("bulk-review");
    const bSnooze = document.getElementById("bulk-snooze");
    const bClr = document.getElementById("bulk-clear-sel");
    if (bInprog) bInprog.onclick = () => runBulk({ action: "STATUS", status: "IN_PROGRESS" });
    if (bReview) bReview.onclick = () => runBulk({ action: "STATUS", status: "PENDING_REVIEW" });
    if (bSnooze) {
      const d = new Date(Date.now() + 3 * 86400000).toISOString().slice(0, 10);
      bSnooze.onclick = () => runBulk({ action: "SNOOZE", snooze_until: d });
    }
    if (bClr) bClr.onclick = () => { state.selectedIds.clear(); renderDashboard(); };
  }

  document.querySelectorAll("tr[data-task-id]").forEach((row) => {
    row.onclick = (e) => {
      if (e.target.closest(".chk-cell")) return;
      openTaskDrawer(Number(row.dataset.taskId));
    };
  });
}

/* ==================== SPLIT-PANE TASK DRAWER ==================== */
async function openTaskDrawer(taskId, lastHints = null) {
  const [t] = await Promise.all([
    api(`/api/tasks/${taskId}`),
    state.users.length ? Promise.resolve(state.users) : api("/api/users").then((u) => (state.users = u)),
  ]);
  const isAuditor = state.user.role === "AUDITOR";
  const canEditDates = ["TENANT_ADMIN", "MANAGER"].includes(state.user.role);
  const canEditProgress = !isAuditor;
  const isAssignedChecker = t.checkers.some((c) => c.id === state.user.id);
  const canReject = t.status === "PENDING_REVIEW" && (canEditDates || isAssignedChecker);

  const makerIds = new Set(t.makers.map((m) => m.id));
  const checkerIds = new Set(t.checkers.map((c) => c.id));
  const ccIds = new Set(t.escalation_cc.map((e) => e.id));
  const assignableUsers = state.users.filter((u) => u.is_active && u.role !== "AUDITOR");
  const buildAssignOpts = (selectedSet) =>
    assignableUsers
      .map(
        (u) =>
          `<option value="${u.id}" ${selectedSet.has(u.id) ? "selected" : ""}>${esc(u.full_name)} (${esc(u.employee_nature || u.role)})</option>`
      )
      .join("");

  const checklistHtml = (t.checklist_items || []).length
    ? `<div class="stack-sm">
        <label style="font-size:12px;font-weight:600;color:var(--muted);">Compliance Checklist</label>
        ${t.checklist_items
          .map(
            (item, idx) => `<label class="checklist-item">
              <input type="checkbox" class="t-chk-item" data-idx="${idx}" ${item.done ? "checked" : ""} ${!canEditProgress ? "disabled" : ""} />
              <span>${esc(item.label)}</span>
            </label>`
          )
          .join("")}
      </div>`
    : "";

  const docRows = t.documents.length
    ? t.documents
        .map(
          (d) => `<div class="between" style="padding:8px;border:1px solid var(--border);border-radius:8px;">
            <div>
              <b>${esc(d.original_filename)}</b> <span class="badge badge-indigo">${esc(d.doc_type)} v${d.version}</span>
              <div class="muted">${(d.file_size_bytes / 1024).toFixed(1)} KB · ${esc(d.uploaded_at.slice(0, 10))}</div>
            </div>
            <div class="row-gap">
              <button type="button" class="btn btn-sm doc-prev" data-doc-id="${d.id}" data-mime="${esc(d.mime_type)}" data-fn="${esc(d.original_filename)}">Preview</button>
              <button type="button" class="btn btn-sm doc-dl" data-doc-id="${d.id}" data-fn="${esc(d.original_filename)}">Download</button>
              ${canEditDates && t.status !== "COMPLETED" ? `<button type="button" class="btn btn-sm btn-warning doc-del" data-doc-id="${d.id}" title="Hide from active view (file is preserved permanently)">Hide</button>` : ""}
            </div>
          </div>`
        )
        .join("")
    : `<div class="muted">No evidence documents uploaded yet.</div>`;

  const hintsBanner = lastHints && (lastHints.acknowledgement_no || lastHints.filed_date || (lastHints.warnings || []).length)
    ? `<div class="notice-box notice-info">
        <b>Smart PDF Extraction:</b>
        ${lastHints.acknowledgement_no ? `Ack No: <code>${esc(lastHints.acknowledgement_no)}</code> ` : ""}
        ${lastHints.filed_date ? `Filed Date: <code>${esc(lastHints.filed_date)}</code> ` : ""}
        ${(lastHints.warnings || []).map((w) => `<div style="color:var(--warning);margin-top:4px;">⚠ ${esc(w)}</div>`).join("")}
      </div>`
    : "";

  openModal(
    `${t.task_code} (v${t.version || 1}) — ${t.compliance_code}`,
    `<div class="split-drawer">
      <div class="stack-md">
        <div class="between">
          <div>
            <b>${esc(t.compliance_title)}</b>
            <div class="muted">${esc(t.group_name)} → ${esc(t.company_name)} → ${esc(t.branch_name)} (${esc(t.period_label)})</div>
          </div>
          <div class="row-gap">${tierBadge(t.escalation_tier, t.escalation_label, t.status)} ${statusBadge(t.status)} ${riskBadge(t.slippage_risk, t.risk_reason)}</div>
        </div>

        ${t.last_rejection_reason ? `<div class="notice-box notice-danger"><b>Returned by Checker:</b> ${esc(t.last_rejection_reason)}</div>` : ""}
        ${hintsBanner}

        <form id="task-edit-form" class="stack-md">
          <div class="grid-3">
            <div class="field"><label>Status</label>
              <select id="t-status" ${!canEditProgress ? "disabled" : ""}>
                ${["PENDING", "IN_PROGRESS", "PENDING_REVIEW", "COMPLETED", "NOT_APPLICABLE"]
                  .filter((s) => s !== "NOT_APPLICABLE" || canEditDates || t.status === "NOT_APPLICABLE")
                  .map((s) => `<option value="${s}" ${t.status === s ? "selected" : ""}>${s}</option>`)
                  .join("")}
              </select>
            </div>
            <div class="field"><label>Filed Date</label>
              <input id="t-filed-date" type="date" value="${esc((lastHints && lastHints.filed_date && !t.filed_date) ? lastHints.filed_date : (t.filed_date || ""))}" ${!canEditProgress ? "disabled" : ""} />
            </div>
            <div class="field"><label>Acknowledgement / ARN No</label>
              <input id="t-ack" type="text" value="${esc((lastHints && lastHints.acknowledgement_no && !t.acknowledgement_no) ? lastHints.acknowledgement_no : (t.acknowledgement_no || ""))}" placeholder="ARN / Challan No" ${!canEditProgress ? "disabled" : ""} />
            </div>
          </div>

          <div class="grid-3">
            <div class="field"><label>1. Management Due Date</label>
              <input id="t-mgmt-due" type="date" value="${esc(t.management_due_date)}" ${!canEditDates ? "disabled" : ""} />
            </div>
            <div class="field"><label>2. Statutory Due Date (Original)</label>
              <input id="t-stat-due" type="date" value="${esc(t.statutory_due_date)}" ${!canEditDates ? "disabled" : ""} />
            </div>
            <div class="field"><label>3. Extended Due Date (if any)</label>
              <input id="t-ext-due" type="date" value="${esc(t.extended_due_date || "")}" ${!canEditDates ? "disabled" : ""} />
            </div>
          </div>
          <div class="grid-2">
            <div class="field"><label>Extension Circular / Notification Ref</label>
              <input id="t-ext-ref" type="text" value="${esc(t.extension_circular_ref || "")}" placeholder="e.g. MCA Circular No. 05/2026" ${!canEditDates ? "disabled" : ""} />
            </div>
            <div class="field"><label>Snooze Until</label>
              <input id="t-snooze" type="date" value="${esc(t.snooze_until || "")}" ${!canEditDates ? "disabled" : ""} />
            </div>
          </div>

          ${checklistHtml}

          <div class="field"><label>Notes</label>
            <textarea id="t-notes" rows="2" ${!canEditProgress ? "disabled" : ""}>${esc(t.notes || "")}</textarea>
          </div>

          ${
            canEditDates
              ? `<div class="grid-3">
                  <div class="field"><label>Makers</label><select id="t-makers" multiple size="3">${buildAssignOpts(makerIds)}</select></div>
                  <div class="field"><label>Checkers</label><select id="t-checkers" multiple size="3">${buildAssignOpts(checkerIds)}</select></div>
                  <div class="field"><label>Escalation CC</label><select id="t-cc" multiple size="3">${buildAssignOpts(ccIds)}</select></div>
                </div>`
              : `<div class="notice-box notice-info">
                  <b>Assigned Team:</b> M: ${esc(t.makers.map((m) => m.full_name).join(", ") || "-")} · C: ${esc(t.checkers.map((c) => c.full_name).join(", ") || "-")} · CC: ${esc(t.escalation_cc.map((e) => e.full_name).join(", ") || "-")}
                </div>`
          }

          ${
            canEditProgress
              ? `<div class="between">
                  ${canReject ? `<button type="button" id="btn-reject-task" class="btn btn-warning btn-sm">Reject &amp; Return to Maker</button>` : `<span class="muted">Completion requires Filed Date, ARN &amp; Filed Doc.</span>`}
                  <button type="submit" class="btn btn-primary">Save Changes</button>
                </div>`
              : ""
          }
        </form>

        <div style="border-top:1px solid var(--border);padding-top:14px;" class="stack-sm">
          <div class="between"><b>Evidence Vault</b><span class="muted">Reminders sent: ${t.reminder_count}</span></div>
          ${docRows}
          ${
            canEditProgress
              ? `<form id="doc-upload-form" class="row-gap" style="margin-top:8px;">
                  <select id="doc-type" style="padding:7px;border:1px solid var(--border);border-radius:8px;background:var(--input-bg);color:var(--text);">
                    <option value="FILED_RETURN">FILED_RETURN</option>
                    <option value="CHALLAN">CHALLAN</option>
                    <option value="RECEIPT">RECEIPT</option>
                    <option value="WORKING_SHEET">WORKING_SHEET</option>
                  </select>
                  <input id="doc-file" type="file" required />
                  <button type="submit" class="btn btn-success btn-sm">Upload Evidence</button>
                </form>`
              : ""
          }
        </div>
      </div>

      <div class="preview-pane" id="drawer-preview-pane">
        <div class="between">
          <b>Inline Evidence Preview</b>
          <span class="muted" id="preview-fn">Select a document</span>
        </div>
        <div id="preview-content" class="muted" style="flex:1;display:flex;align-items:center;justify-content:center;text-align:center;">
          Click "Preview" on any uploaded PDF or image to inspect it side-by-side without downloading.
        </div>
      </div>
    </div>`,
    true
  );

  const loadPreview = async (docId, mime, fn) => {
    try {
      if (state.activePreviewUrl) URL.revokeObjectURL(state.activePreviewUrl);
      const blobUrl = await fetchAuthBlobUrl(`/api/documents/${docId}/download?inline=1`);
      state.activePreviewUrl = blobUrl;
      document.getElementById("preview-fn").textContent = fn;
      const box = document.getElementById("preview-content");
      if (mime.startsWith("image/")) {
        box.innerHTML = `<img src="${blobUrl}" alt="${esc(fn)}" style="max-width:100%;max-height:420px;border-radius:6px;" />`;
      } else if (mime.includes("pdf") || fn.toLowerCase().endsWith(".pdf")) {
        box.innerHTML = `<iframe class="preview-frame" src="${blobUrl}"></iframe>`;
      } else {
        box.innerHTML = `<div>Inline preview is supported for PDF &amp; images. Use Download for <b>${esc(fn)}</b>.</div>`;
      }
    } catch (err) { toast(err.message, true); }
  };

  document.querySelectorAll(".doc-prev").forEach((btn) => {
    btn.onclick = () => loadPreview(btn.dataset.docId, btn.dataset.mime, btn.dataset.fn);
  });
  if (t.documents.length) {
    const first = t.documents[0];
    if (first.mime_type.includes("pdf") || first.mime_type.startsWith("image/") || first.original_filename.toLowerCase().endsWith(".pdf")) {
      loadPreview(first.id, first.mime_type, first.original_filename);
    }
  }

  document.querySelectorAll(".doc-dl").forEach((btn) => {
    btn.onclick = () => downloadWithAuth(`/api/documents/${btn.dataset.docId}/download`, btn.dataset.fn);
  });
  document.querySelectorAll(".doc-del").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await api(`/api/documents/${btn.dataset.docId}`, { method: "DELETE" });
        toast("Document hidden from active view (preserved permanently for audit integrity).");
        await openTaskDrawer(taskId);
        await renderDashboard();
      } catch (err) { toast(err.message, true); }
    };
  });

  if (canReject) {
    document.getElementById("btn-reject-task").onclick = async () => {
      const reason = window.prompt("Enter rejection reason for the Maker:");
      if (!reason || reason.trim().length < 3) return;
      try {
        await api(`/api/tasks/${taskId}/reject`, { method: "POST", body: JSON.stringify({ reason }) });
        toast("Task returned to Maker with notification.");
        await openTaskDrawer(taskId);
        await renderDashboard();
      } catch (err) { toast(err.message, true); }
    };
  }

  if (canEditProgress) {
    document.getElementById("task-edit-form").onsubmit = async (e) => {
      e.preventDefault();
      const checklist_items = (t.checklist_items || []).map((item, idx) => {
        const cb = document.querySelector(`.t-chk-item[data-idx="${idx}"]`);
        return { label: item.label, done: cb ? cb.checked : Boolean(item.done) };
      });
      const body = {
        status: document.getElementById("t-status").value,
        filed_date: document.getElementById("t-filed-date").value || null,
        acknowledgement_no: document.getElementById("t-ack").value || null,
        notes: document.getElementById("t-notes").value,
        checklist_items,
        expected_version: t.version,
      };
      if (canEditDates) {
        body.management_due_date = document.getElementById("t-mgmt-due").value;
        body.statutory_due_date = document.getElementById("t-stat-due").value;
        const extDue = document.getElementById("t-ext-due").value;
        const extRef = document.getElementById("t-ext-ref").value.trim();
        if (extDue) {
          body.extended_due_date = extDue;
          body.extension_circular_ref = extRef || null;
        } else {
          body.clear_extended_due = true;
        }
        const sz = document.getElementById("t-snooze").value;
        if (sz) body.snooze_until = sz;
        else body.clear_snooze = true;
        const selAssign = (id, role) =>
          Array.from(document.getElementById(id).selectedOptions).map((o) => ({
            user_id: Number(o.value),
            assignment_role: role,
          }));
        body.assignments = [
          ...selAssign("t-makers", "MAKER"),
          ...selAssign("t-checkers", "CHECKER"),
          ...selAssign("t-cc", "ESCALATION_CC"),
        ];
      }
      try {
        await api(`/api/tasks/${taskId}`, { method: "PATCH", body: JSON.stringify(body) });
        toast("Task updated.");
        await openTaskDrawer(taskId);
        await renderDashboard();
      } catch (err) { toast(err.message, true); }
    };

    document.getElementById("doc-upload-form").onsubmit = async (e) => {
      e.preventDefault();
      const f = document.getElementById("doc-file").files[0];
      if (!f) return;
      const fd = new FormData();
      fd.append("doc_type", document.getElementById("doc-type").value);
      fd.append("file", f);
      try {
        const res = await api(`/api/tasks/${taskId}/documents`, { method: "POST", body: fd });
        toast("Document uploaded to tenant vault.");
        await openTaskDrawer(taskId, res.extracted_hints || null);
        await renderDashboard();
      } catch (err) { toast(err.message, true); }
    };
  }
}

function openImportTasksModal() {
  openModal(
    "Bulk Import Tasks (CSV / Excel)",
    `<form id="imp-form" class="stack-md">
      <p class="muted">Columns: <code>Group, Company, Branch, Compliance_Code, Period, Statutory_Due_Date, Management_Due_Date, Maker_Email</code> (dates as YYYY-MM-DD).</p>
      <input id="imp-file" type="file" accept=".csv,.xlsx" required />
      <button type="submit" class="btn btn-primary">Import Tasks</button>
    </form>`
  );
  document.getElementById("imp-form").onsubmit = async (e) => {
    e.preventDefault();
    const f = document.getElementById("imp-file").files[0];
    if (!f) return;
    const fd = new FormData();
    fd.append("file", f);
    try {
      const res = await api("/api/tasks/import", { method: "POST", body: fd });
      closeModal();
      toast(`Imported ${res.created_count} task(s)${res.skipped.length ? ` (${res.skipped.length} skipped)` : ""}.`);
      await renderDashboard();
    } catch (err) { toast(err.message, true); }
  };
}

function openCreateTaskModal() {
  const branches = flattenBranches();
  const userOpts = state.users.filter((u) => u.is_active && u.role !== "AUDITOR").map((u) => `<option value="${u.id}">${esc(u.full_name)} (${esc(u.employee_nature || u.role)})</option>`).join("");
  openModal(
    "Create Compliance Task",
    `<form id="create-task-form" class="stack-md">
      <div class="grid-2">
        <div class="field"><label>Compliance Event</label>
          <select id="nt-comp" required>${state.library.map((c) => `<option value="${c.id}">${esc(c.compliance_code)} — ${esc(c.title)}</option>`).join("")}</select>
        </div>
        <div class="field"><label>Branch</label>
          <select id="nt-branch" required>${branches.map((b) => `<option value="${b.id}">${esc(b.company_name)} → ${esc(b.name)}</option>`).join("")}</select>
        </div>
      </div>
      <div class="grid-2">
        <div class="field"><label>Period Label</label><input id="nt-period" required placeholder="e.g. FY25-26 / Dec-2026" /></div>
        <div class="field"><label>Extension Circular Ref (Optional)</label><input id="nt-ext-ref" placeholder="e.g. CBDT Circular 07/2026" /></div>
      </div>
      <div class="grid-3">
        <div class="field"><label>1. Management Due Date</label><input id="nt-mgmt" type="date" required /></div>
        <div class="field"><label>2. Statutory Due Date</label><input id="nt-stat" type="date" required /></div>
        <div class="field"><label>3. Extended Due Date (if any)</label><input id="nt-ext" type="date" /></div>
      </div>
      <div class="grid-3">
        <div class="field"><label>Makers</label><select id="nt-makers" multiple size="3">${userOpts}</select></div>
        <div class="field"><label>Checkers</label><select id="nt-checkers" multiple size="3">${userOpts}</select></div>
        <div class="field"><label>Escalation CC</label><select id="nt-cc" multiple size="3">${userOpts}</select></div>
      </div>
      <button type="submit" class="btn btn-primary">Create Task</button>
    </form>`
  );

  document.getElementById("create-task-form").onsubmit = async (e) => {
    e.preventDefault();
    const sel = (id, role) => Array.from(document.getElementById(id).selectedOptions).map((o) => ({ user_id: Number(o.value), assignment_role: role }));
    const assignments = [...sel("nt-makers", "MAKER"), ...sel("nt-checkers", "CHECKER"), ...sel("nt-cc", "ESCALATION_CC")];
    try {
      await api("/api/tasks", {
        method: "POST",
        body: JSON.stringify({
          compliance_id: Number(document.getElementById("nt-comp").value),
          branch_id: Number(document.getElementById("nt-branch").value),
          period_label: document.getElementById("nt-period").value,
          management_due_date: document.getElementById("nt-mgmt").value,
          statutory_due_date: document.getElementById("nt-stat").value,
          extended_due_date: document.getElementById("nt-ext").value || null,
          extension_circular_ref: document.getElementById("nt-ext-ref").value.trim() || null,
          assignments,
        }),
      });
      closeModal();
      toast("Compliance task created.");
      await renderDashboard();
    } catch (err) { toast(err.message, true); }
  };
}

function openOnboardingWizardModal() {
  const sysComps = state.library.filter((c) => c.is_system);
  const userOpts = state.users.filter((u) => u.is_active && u.role !== "AUDITOR").map((u) => `<option value="${u.id}">${esc(u.full_name)} (${esc(u.employee_nature || u.role)})</option>`).join("");
  openModal(
    "Guided Onboarding Wizard",
    `<form id="wiz-form" class="stack-md">
      <div class="grid-3">
        <div class="field"><label>Group Name</label><input id="w-grp" required placeholder="e.g. Apex Group" /></div>
        <div class="field"><label>Company Name</label><input id="w-comp" required placeholder="e.g. Apex Textiles Ltd" /></div>
        <div class="field"><label>Branch Name</label><input id="w-br" required placeholder="e.g. Surat Unit" /></div>
      </div>
      <div class="field"><label>Select System Compliances to Auto-Schedule (12 Months)</label>
        <div class="grid-2">${sysComps.map((c) => `<label style="font-weight:400;"><input type="checkbox" class="w-chk" value="${c.id}" checked /> <b>${esc(c.compliance_code)}</b> (${esc(c.frequency)})</label>`).join("")}</div>
      </div>
      <div class="grid-3">
        <div class="field"><label>Default Makers</label><select id="w-makers" multiple size="3">${userOpts}</select></div>
        <div class="field"><label>Default Checkers</label><select id="w-checkers" multiple size="3">${userOpts}</select></div>
        <div class="field"><label>Escalation CC</label><select id="w-cc" multiple size="3">${userOpts}</select></div>
      </div>
      <button type="submit" class="btn btn-primary">Provision Hierarchy &amp; Generate 12-Month Tasks</button>
    </form>`
  );
  document.getElementById("wiz-form").onsubmit = async (e) => {
    e.preventDefault();
    const selIds = (id) => Array.from(document.getElementById(id).selectedOptions).map((o) => Number(o.value));
    const compIds = Array.from(document.querySelectorAll(".w-chk:checked")).map((c) => Number(c.value));
    try {
      const res = await api("/api/hierarchy/onboarding-wizard", {
        method: "POST",
        body: JSON.stringify({
          group_name: document.getElementById("w-grp").value,
          company_name: document.getElementById("w-comp").value,
          branch_name: document.getElementById("w-br").value,
          compliance_ids: compIds,
          generate_months: 12,
          maker_user_ids: selIds("w-makers"),
          checker_user_ids: selIds("w-checkers"),
          escalation_user_ids: selIds("w-cc"),
        }),
      });
      closeModal();
      toast(`Provisioned branch & generated ${res.tasks_created} tasks!`);
      await renderDashboard();
    } catch (err) { toast(err.message, true); }
  };
}

/* ==================== COMPLIANCE CALENDAR ==================== */
async function renderCalendar() {
  document.getElementById("page-title").textContent = "Compliance Calendar";
  document.getElementById("page-subtitle").textContent = "Color-coded statutory due dates across your branches.";
  document.getElementById("topbar-actions").innerHTML = `
    <button id="cal-prev" class="btn btn-sm">&larr; Prev</button>
    <button id="cal-today" class="btn btn-sm">Current Month</button>
    <button id="cal-next" class="btn btn-sm">Next &rarr;</button>
  `;

  const tasks = await api("/api/tasks");
  const y = state.calDate.getFullYear();
  const m = state.calDate.getMonth();
  const firstDay = new Date(y, m, 1).getDay();
  const daysInMonth = new Date(y, m + 1, 0).getDate();
  const monthTitle = state.calDate.toLocaleDateString("en-US", { month: "long", year: "numeric" });

  const byDate = {};
  tasks.forEach((t) => {
    byDate[t.statutory_due_date] = byDate[t.statutory_due_date] || [];
    byDate[t.statutory_due_date].push(t);
  });

  let cells = "";
  for (let i = 0; i < firstDay; i++) cells += `<div class="cal-cell empty"></div>`;
  for (let d = 1; d <= daysInMonth; d++) {
    const iso = `${y}-${String(m + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
    const list = byDate[iso] || [];
    cells += `<div class="cal-cell">
      <div class="cal-day">${d}</div>
      ${list
        .map(
          (t) => `<div class="cal-chip" style="background:${esc(t.escalation_color)};" data-tid="${t.id}" title="${esc(t.compliance_title)}">
            ${esc(t.compliance_code)} · ${esc(t.branch_name)}
          </div>`
        )
        .join("")}
    </div>`;
  }

  document.getElementById("view-container").innerHTML = `
    <div class="card">
      <h3 style="margin-top:0;">${esc(monthTitle)}</h3>
      <div class="cal-grid">
        ${["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].map((d) => `<div class="cal-head">${d}</div>`).join("")}
        ${cells}
      </div>
    </div>
  `;

  document.getElementById("cal-prev").onclick = () => { state.calDate = new Date(y, m - 1, 1); renderCalendar(); };
  document.getElementById("cal-today").onclick = () => { state.calDate = new Date(); renderCalendar(); };
  document.getElementById("cal-next").onclick = () => { state.calDate = new Date(y, m + 1, 1); renderCalendar(); };
  document.querySelectorAll(".cal-chip").forEach((c) => {
    c.onclick = () => openTaskDrawer(Number(c.dataset.tid));
  });
}

/* ==================== ENTITY HIERARCHY ==================== */
async function renderHierarchy() {
  document.getElementById("page-title").textContent = "Entity Hierarchy";
  document.getElementById("page-subtitle").textContent = "Group Company → Legal Company → Operating Branches.";
  const canManage = ["TENANT_ADMIN", "MANAGER"].includes(state.user.role);
  document.getElementById("topbar-actions").innerHTML = canManage
    ? `<button id="h-add-group" class="btn btn-sm">+ Group</button>
       <button id="h-add-comp" class="btn btn-sm">+ Company</button>
       <button id="h-add-branch" class="btn btn-primary btn-sm">+ Branch</button>`
    : "";

  state.tree = await api("/api/hierarchy/tree");
  document.getElementById("view-container").innerHTML = `
    <div class="card">
      ${
        state.tree.length
          ? state.tree
              .map(
                (g) => `<div class="tree-group">
                  <b>${esc(g.name)}</b> <span class="muted">${esc(g.pan_or_tax_id || "")}</span>
                  ${g.companies
                    .map(
                      (c) => `<div class="tree-company">
                        <b>${esc(c.name)}</b> <span class="muted">${esc(c.cin_or_reg_no || "")} · ${esc(c.industry || "")}</span>
                        <div>${c.branches.map((b) => `<span class="branch-pill">${esc(b.name)} (${esc(b.city || b.state || "Active")})</span>`).join("")}</div>
                      </div>`
                    )
                    .join("")}
                </div>`
              )
              .join("")
          : `<p class="muted">No entities created yet.</p>`
      }
    </div>
  `;

  if (!canManage) return;
  document.getElementById("h-add-group").onclick = () => {
    openModal("New Group", `<form id="fg" class="stack-md">
      <div class="field"><label>Group Name</label><input id="gn" required /></div>
      <div class="field"><label>PAN / Tax ID</label><input id="gp" /></div>
      <button class="btn btn-primary">Create Group</button></form>`);
    document.getElementById("fg").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/hierarchy/groups", { method: "POST", body: JSON.stringify({ name: document.getElementById("gn").value, pan_or_tax_id: document.getElementById("gp").value || null }) });
        closeModal(); toast("Group created."); renderHierarchy();
      } catch (err) { toast(err.message, true); }
    };
  };
  document.getElementById("h-add-comp").onclick = () => {
    openModal("New Company", `<form id="fc" class="stack-md">
      <div class="field"><label>Parent Group</label><select id="cg">${state.tree.map((g) => `<option value="${g.id}">${esc(g.name)}</option>`).join("")}</select></div>
      <div class="field"><label>Company Name</label><input id="cn" required /></div>
      <div class="grid-2"><div class="field"><label>CIN / Reg No</label><input id="ccin" /></div><div class="field"><label>Industry</label><input id="cind" /></div></div>
      <button class="btn btn-primary">Create Company</button></form>`);
    document.getElementById("fc").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/hierarchy/companies", { method: "POST", body: JSON.stringify({ group_id: Number(document.getElementById("cg").value), name: document.getElementById("cn").value, cin_or_reg_no: document.getElementById("ccin").value || null, industry: document.getElementById("cind").value || null }) });
        closeModal(); toast("Company created."); renderHierarchy();
      } catch (err) { toast(err.message, true); }
    };
  };
  document.getElementById("h-add-branch").onclick = () => {
    const comps = state.tree.flatMap((g) => g.companies);
    openModal("New Branch", `<form id="fb" class="stack-md">
      <div class="field"><label>Parent Company</label><select id="bc">${comps.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select></div>
      <div class="field"><label>Branch Name</label><input id="bn" required /></div>
      <div class="grid-2"><div class="field"><label>State</label><input id="bs" /></div><div class="field"><label>City</label><input id="bci" /></div></div>
      <button class="btn btn-primary">Create Branch</button></form>`);
    document.getElementById("fb").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/hierarchy/branches", { method: "POST", body: JSON.stringify({ company_id: Number(document.getElementById("bc").value), name: document.getElementById("bn").value, state: document.getElementById("bs").value || null, city: document.getElementById("bci").value || null }) });
        closeModal(); toast("Branch created."); renderHierarchy();
      } catch (err) { toast(err.message, true); }
    };
  };
}

/* ==================== COMPLIANCE LIBRARY ==================== */
async function renderLibrary() {
  document.getElementById("page-title").textContent = "Compliance Library & Subscriptions";
  document.getElementById("page-subtitle").textContent = "Subscribe to Global System Events or create private Custom Tenant Events with checklists.";
  const canManage = ["TENANT_ADMIN", "MANAGER"].includes(state.user.role);
  document.getElementById("topbar-actions").innerHTML = canManage
    ? `<button id="lib-custom" class="btn btn-primary btn-sm">+ Create Custom Event</button>`
    : "";

  await loadTenantContextData();
  const subs = await api("/api/compliances/subscriptions");
  const branches = flattenBranches();
  const userOpts = state.users.filter((u) => u.is_active && u.role !== "AUDITOR").map((u) => `<option value="${u.id}">${esc(u.full_name)} (${esc(u.employee_nature || u.role)})</option>`).join("");

  document.getElementById("view-container").innerHTML = `
    <div class="card table-wrap">
      <h3 style="margin-top:0;">System &amp; Custom Compliance Templates</h3>
      <table>
        <thead><tr><th>Code</th><th>Title</th><th>Origin</th><th>Category</th><th>Frequency</th><th>1. Mgmt Due</th><th>2. Stat Due</th><th>3. Extended Due</th><th>Action</th></tr></thead>
        <tbody>
          ${state.library
            .map(
              (c) => `<tr>
                <td><b>${esc(c.compliance_code)}</b></td>
                <td>${esc(c.title)}<div class="muted">${esc(c.governing_act || c.jurisdiction || "")}</div></td>
                <td><span class="badge ${c.is_system ? "badge-indigo" : "badge-amber"}">${c.is_system ? "SYSTEM" : "TENANT CUSTOM"}</span></td>
                <td>${esc(c.category_name)}</td>
                <td>${esc(c.frequency)}<div class="muted">Buffer: ${c.default_buffer_days}d</div></td>
                <td>${esc(c.management_due_date || "—")}</td>
                <td><b>${esc(c.statutory_due_date || "—")}</b></td>
                <td>${c.extended_due_date ? `<span class="badge badge-amber" title="${esc(c.extension_circular_ref || "")}">${esc(c.extended_due_date)}</span>${c.extension_circular_ref ? `<div class="muted" style="font-size:11px;max-width:200px;">${esc(c.extension_circular_ref)}</div>` : ""}` : (c.extension_circular_ref ? `<span class="muted" style="font-size:11px;">${esc(c.extension_circular_ref)}</span>` : `<span class="muted">—</span>`)}</td>
                <td>${canManage ? `<button class="btn btn-sm sub-btn" data-cid="${c.id}" data-code="${esc(c.compliance_code)}">Subscribe &amp; Generate</button>` : "-"}</td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    </div>

    <div class="card table-wrap">
      <h3 style="margin-top:0;">Active Branch Subscriptions (${subs.length})</h3>
      <table>
        <thead><tr><th>Compliance</th><th>Company / Branch</th><th>Frequency</th><th>Buffer</th></tr></thead>
        <tbody>
          ${subs.map((s) => `<tr><td><b>${esc(s.compliance_code)}</b> — ${esc(s.compliance_title)}</td><td>${esc(s.company_name)} → ${esc(s.branch_name)}</td><td>${esc(s.frequency)}</td><td>${s.effective_buffer_days}d</td></tr>`).join("")}
        </tbody>
      </table>
    </div>
  `;

  if (!canManage) return;
  document.getElementById("lib-custom").onclick = () => {
    openModal("Create Private Custom Compliance", `<form id="cc-form" class="stack-md">
      <div class="grid-2">
        <div class="field"><label>Custom Code</label><input id="cc-code" required placeholder="CUSTOM-FIRE-DRILL" /></div>
        <div class="field"><label>Category</label><select id="cc-cat">${state.categories.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select></div>
      </div>
      <div class="field"><label>Title</label><input id="cc-title" required placeholder="Quarterly Fire Safety Drill" /></div>
      <div class="grid-3">
        <div class="field"><label>Frequency</label><select id="cc-freq"><option>MONTHLY</option><option>QUARTERLY</option><option>HALF_YEARLY</option><option>ANNUAL</option><option>ONE_TIME</option><option>EVENT_BASED</option></select></div>
        <div class="field"><label>Buffer Days</label><input id="cc-buf" type="number" value="5" min="0" max="60" /></div>
        <div class="field"><label>Rule Day of Month</label><input id="cc-day" type="number" value="25" min="1" max="31" /></div>
      </div>
      <div class="field"><label>Checklist Steps (One per line)</label><textarea id="cc-steps" rows="3" placeholder="Conduct drill&#10;Sign attendance sheet&#10;Upload safety report"></textarea></div>
      <button class="btn btn-primary">Save Private Compliance</button></form>`);
    document.getElementById("cc-form").onsubmit = async (e) => {
      e.preventDefault();
      const steps = document.getElementById("cc-steps").value.split("\n").map((s) => s.trim()).filter(Boolean);
      try {
        await api("/api/compliances/custom", {
          method: "POST",
          body: JSON.stringify({
            compliance_code: document.getElementById("cc-code").value,
            title: document.getElementById("cc-title").value,
            category_id: Number(document.getElementById("cc-cat").value),
            frequency: document.getElementById("cc-freq").value,
            default_buffer_days: Number(document.getElementById("cc-buf").value),
            due_date_rule: { type: "DAY_OF_NEXT_MONTH", day: Number(document.getElementById("cc-day").value) },
            checklist_template: steps,
          }),
        });
        closeModal(); toast("Custom compliance created."); renderLibrary();
      } catch (err) { toast(err.message, true); }
    };
  };

  document.querySelectorAll(".sub-btn").forEach((btn) => {
    btn.onclick = () => {
      openModal(`Subscribe Branch: ${btn.dataset.code}`, `<form id="sub-form" class="stack-md">
        <div class="grid-2">
          <div class="field"><label>Target Branch</label><select id="sb-br">${branches.map((b) => `<option value="${b.id}">${esc(b.company_name)} → ${esc(b.name)}</option>`).join("")}</select></div>
          <div class="field"><label>Generate Months Ahead</label><input id="sb-mo" type="number" value="12" min="1" max="24" /></div>
        </div>
        <div class="grid-3">
          <div class="field"><label>Makers</label><select id="sb-m" multiple size="3">${userOpts}</select></div>
          <div class="field"><label>Checkers</label><select id="sb-c" multiple size="3">${userOpts}</select></div>
          <div class="field"><label>Escalation CC</label><select id="sb-e" multiple size="3">${userOpts}</select></div>
        </div>
        <button class="btn btn-primary">Subscribe &amp; Auto-Generate Tasks</button></form>`);
      document.getElementById("sub-form").onsubmit = async (e) => {
        e.preventDefault();
        const sel = (id) => Array.from(document.getElementById(id).selectedOptions).map((o) => Number(o.value));
        try {
          const res = await api("/api/compliances/subscribe", {
            method: "POST",
            body: JSON.stringify({
              compliance_id: Number(btn.dataset.cid),
              branch_id: Number(document.getElementById("sb-br").value),
              generate_months: Number(document.getElementById("sb-mo").value),
              maker_user_ids: sel("sb-m"),
              checker_user_ids: sel("sb-c"),
              escalation_user_ids: sel("sb-e"),
            }),
          });
          closeModal(); toast(`Subscribed! ${res.tasks_generated} task(s) auto-generated.`); renderLibrary();
        } catch (err) { toast(err.message, true); }
      };
    };
  });
}

/* ==================== TEAM & RBAC ==================== */
async function renderTeam() {
  document.getElementById("page-title").textContent = "Team & Access Control";
  document.getElementById("page-subtitle").textContent = "Invite employees via email + OTP, manage employee natures, and control workspace access.";
  const isAdmin = state.user.role === "TENANT_ADMIN";
  const canViewInvites = ["TENANT_ADMIN", "MANAGER"].includes(state.user.role);
  document.getElementById("topbar-actions").innerHTML = isAdmin
    ? `<button id="btn-invite-email" class="btn btn-primary btn-sm">+ Invite Employee (Email + OTP)</button>
       <button id="btn-invite-user" class="btn btn-sm">+ Direct Create User</button>`
    : "";

  const [users, invitations] = await Promise.all([
    api("/api/users"),
    canViewInvites ? api("/api/users/invitations") : Promise.resolve([]),
  ]);
  state.users = users;

  document.getElementById("view-container").innerHTML = `
    <div class="card table-wrap">
      <h3 style="margin-top:0;">Workspace Members (${users.length})</h3>
      <table>
        <thead><tr><th>Name</th><th>Email</th><th>Nature of Employee</th><th>Access Role</th><th>Status</th>${isAdmin ? "<th>Security</th>" : ""}</tr></thead>
        <tbody>
          ${users
            .map(
              (u) => `<tr>
                <td><b>${esc(u.full_name)}</b></td>
                <td>${esc(u.email)}</td>
                <td><span class="badge badge-neutral">${esc(u.employee_nature || u.role)}</span></td>
                <td><span class="badge badge-indigo">${esc(u.role)}</span></td>
                <td>${u.is_active ? '<span class="badge badge-green">ACTIVE</span>' : '<span class="badge badge-red">DISABLED</span>'}</td>
                ${isAdmin ? `<td>${u.is_active ? `<button class="btn btn-sm send-pw-reset" data-id="${u.id}" data-email="${esc(u.email)}">Send Reset Email</button>` : "-"}</td>` : ""}
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    </div>
    ${
      canViewInvites
        ? `<div class="card table-wrap">
            <h3 style="margin-top:0;">Employee Email Invitations (${invitations.length})</h3>
            <table>
              <thead><tr><th>Invited Email</th><th>Nature</th><th>Role</th><th>Status</th><th>Expires</th><th>Actions</th></tr></thead>
              <tbody>
                ${
                  invitations.length
                    ? invitations
                        .map(
                          (inv) => `<tr>
                            <td><b>${esc(inv.email)}</b>${inv.full_name ? `<div class="muted">${esc(inv.full_name)}</div>` : ""}</td>
                            <td>${esc(inv.employee_nature)}</td>
                            <td><span class="badge badge-indigo">${esc(inv.role)}</span></td>
                            <td><span class="badge ${inv.status === "ACCEPTED" ? "badge-green" : inv.status === "PENDING" ? "badge-amber" : "badge-neutral"}">${esc(inv.status)}</span></td>
                            <td class="muted">${esc(inv.expires_at.slice(0, 10))}</td>
                            <td class="row-gap">
                              ${
                                inv.status === "PENDING"
                                  ? `<button class="btn btn-sm copy-inv" data-link="${esc(inv.invite_link)}">Copy Link</button>
                                     ${
                                       isAdmin
                                         ? `<button class="btn btn-sm resend-inv" data-id="${inv.id}">Resend</button>
                                            <button class="btn btn-sm btn-danger revoke-inv" data-id="${inv.id}">Revoke</button>`
                                         : ""
                                     }`
                                  : `<span class="muted">${inv.accepted_at ? `Joined ${esc(inv.accepted_at.slice(0, 10))}` : "-"}</span>`
                              }
                            </td>
                          </tr>`
                        )
                        .join("")
                    : `<tr><td colspan="6" class="muted" style="text-align:center;">No invitations sent yet.</td></tr>`
                }
              </tbody>
            </table>
          </div>`
        : ""
    }
  `;

  document.querySelectorAll(".copy-inv").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await navigator.clipboard.writeText(btn.dataset.link);
        toast("Invitation link copied to clipboard.");
      } catch {
        openModal("Invitation Link", `<div class="stack-sm"><p class="muted">Copy and share this link:</p><input type="text" readonly value="${esc(btn.dataset.link)}" onclick="this.select()" /></div>`);
      }
    };
  });

  if (!isAdmin) return;
  document.querySelectorAll(".send-pw-reset").forEach((btn) => {
    btn.onclick = async () => {
      try {
        const res = await api(`/api/users/${btn.dataset.id}/send-password-reset`, { method: "POST" });
        toast(`Email-only reset link sent to ${res.email}.`);
      } catch (err) { toast(err.message, true); }
    };
  });
  document.querySelectorAll(".resend-inv").forEach((btn) => {
    btn.onclick = async () => {
      try {
        const res = await api(`/api/users/invitations/${btn.dataset.id}/resend`, { method: "POST" });
        toast(`Invitation resent to ${res.email} (${res.delivery_status}).`);
        renderTeam();
      } catch (err) { toast(err.message, true); }
    };
  });
  document.querySelectorAll(".revoke-inv").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await api(`/api/users/invitations/${btn.dataset.id}`, { method: "DELETE" });
        toast("Invitation revoked.");
        renderTeam();
      } catch (err) { toast(err.message, true); }
    };
  });

  document.getElementById("btn-invite-email").onclick = () => {
    openModal(
      "Invite Employee by Email (OTP Verification)",
      `<form id="inv-email-form" class="stack-md">
        <p class="muted">The employee receives an invitation link, verifies their email via OTP, and joins your workspace.</p>
        <div class="field"><label>Employee Email ID</label><input id="ie-email" type="email" required placeholder="employee@company.com" /></div>
        <div class="grid-2">
          <div class="field"><label>Nature of Employee</label>
            <select id="ie-nature">
              <option value="Executive">Executive</option>
              <option value="Guest Executive">Guest Executive</option>
              <option value="Manager">Manager</option>
              <option value="Admin">Admin</option>
              <option value="Guest">Guest (Read-Only Auditor)</option>
              <option value="Auditor">Auditor</option>
              <option value="CUSTOM">Custom Nature...</option>
            </select>
          </div>
          <div class="field"><label>Workspace Access Role</label>
            <select id="ie-role">
              <option value="EMPLOYEE">EMPLOYEE</option>
              <option value="MANAGER">MANAGER</option>
              <option value="TENANT_ADMIN">TENANT_ADMIN</option>
              <option value="AUDITOR">AUDITOR</option>
            </select>
          </div>
        </div>
        <div id="ie-custom-wrap" class="field hidden"><label>Custom Employee Nature</label><input id="ie-custom-nature" type="text" /></div>
        <div class="field"><label>Full Name (Optional)</label><input id="ie-name" type="text" /></div>
        <button class="btn btn-primary">Send Email Invitation</button>
      </form>`
    );

    const natureSel = document.getElementById("ie-nature");
    const roleSel = document.getElementById("ie-role");
    const customWrap = document.getElementById("ie-custom-wrap");
    const roleMap = { Admin: "TENANT_ADMIN", Manager: "MANAGER", Executive: "EMPLOYEE", "Guest Executive": "EMPLOYEE", Guest: "AUDITOR", Auditor: "AUDITOR" };
    natureSel.onchange = () => {
      const val = natureSel.value;
      customWrap.classList.toggle("hidden", val !== "CUSTOM");
      if (roleMap[val]) roleSel.value = roleMap[val];
      else if (val === "CUSTOM") roleSel.value = "EMPLOYEE";
    };

    document.getElementById("inv-email-form").onsubmit = async (e) => {
      e.preventDefault();
      const natureVal = natureSel.value === "CUSTOM" ? document.getElementById("ie-custom-nature").value.trim() || "Executive" : natureSel.value;
      try {
        const res = await api("/api/users/invitations", {
          method: "POST",
          body: JSON.stringify({
            email: document.getElementById("ie-email").value,
            employee_nature: natureVal,
            role: roleSel.value,
            full_name: document.getElementById("ie-name").value || null,
          }),
        });
        closeModal();
        toast(`Invitation sent to ${res.email} (${res.delivery_status}).`);
        renderTeam();
      } catch (err) { toast(err.message, true); }
    };
  };

  document.getElementById("btn-invite-user").onclick = () => {
    openModal("Direct Create Workspace User", `<form id="u-form" class="stack-md">
      <div class="field"><label>Full Name</label><input id="un" required /></div>
      <div class="field"><label>Email</label><input id="ue" type="email" required /></div>
      <div class="grid-3">
        <div class="field"><label>Temporary Password</label><input id="up" type="password" value="Password@123" required /></div>
        <div class="field"><label>Nature</label><input id="unat" value="Executive" /></div>
        <div class="field"><label>Role</label><select id="ur"><option>EMPLOYEE</option><option>MANAGER</option><option>TENANT_ADMIN</option><option>AUDITOR</option></select></div>
      </div>
      <button class="btn btn-primary">Create User</button></form>`);
    document.getElementById("u-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/users", {
          method: "POST",
          body: JSON.stringify({
            full_name: document.getElementById("un").value,
            email: document.getElementById("ue").value,
            password: document.getElementById("up").value,
            employee_nature: document.getElementById("unat").value,
            role: document.getElementById("ur").value,
          }),
        });
        closeModal(); toast("User added to workspace."); renderTeam();
      } catch (err) { toast(err.message, true); }
    };
  };
}

/* ==================== SETTINGS, HOLIDAYS & AUDITOR PASSES ==================== */
async function renderSettings() {
  document.getElementById("page-title").textContent = "Workspace Customization, Holidays & Audit Passes";
  document.getElementById("page-subtitle").textContent = "White-label branding, custom escalation thresholds, holiday calendar, webhooks, and time-boxed audit links.";
  document.getElementById("topbar-actions").innerHTML = "";

  const isAdmin = state.user.role === "TENANT_ADMIN";
  const canManage = ["TENANT_ADMIN", "MANAGER"].includes(state.user.role);

  const showHiddenHols = !!state.showHiddenHolidays;
  const [cfg, holidays, passes, tree] = await Promise.all([
    api("/api/settings"),
    api(`/api/settings/holidays?include_hidden=${showHiddenHols ? "true" : "false"}`),
    canManage ? api("/api/audit-passes") : Promise.resolve([]),
    api("/api/hierarchy/tree"),
  ]);
  const companies = tree.flatMap((g) => g.companies);

  document.getElementById("view-container").innerHTML = `
    <div class="card stack-md">
      <h3 style="margin:0;">White-Label Branding, Escalation Rules &amp; Webhook</h3>
      <form id="ws-settings-form" class="stack-md">
        <div class="grid-3">
          <div class="field"><label>Organization Name</label><input id="ws-org" value="${esc(cfg.organization_name)}" ${!isAdmin ? "disabled" : ""} /></div>
          <div class="field"><label>Timezone</label>
            <select id="ws-tz" ${!isAdmin ? "disabled" : ""}>
              ${["Asia/Kolkata", "UTC", "America/New_York", "Europe/London", "Asia/Singapore"].map((tz) => `<option value="${tz}" ${cfg.timezone === tz ? "selected" : ""}>${tz}</option>`).join("")}
            </select>
          </div>
          <div class="field"><label>Brand Accent Color</label><input id="ws-color" type="color" value="${esc(cfg.brand_color)}" ${!isAdmin ? "disabled" : ""} /></div>
        </div>
        <div class="grid-3">
          <div class="field"><label>Due Soon Window (Days before Mgmt)</label><input id="ws-soon" type="number" min="1" max="30" value="${cfg.due_soon_days}" ${!isAdmin ? "disabled" : ""} /></div>
          <div class="field"><label>Stat Critical Window (Days before Stat)</label><input id="ws-crit" type="number" min="0" max="14" value="${cfg.stat_critical_days}" ${!isAdmin ? "disabled" : ""} /></div>
          <div class="field"><label>Slack / Teams Webhook URL</label><input id="ws-hook" type="url" value="${esc(cfg.webhook_url || "")}" placeholder="https://hooks.slack.com/..." ${!isAdmin ? "disabled" : ""} /></div>
        </div>
        <div class="grid-2">
          <div class="field"><label>Custom Email Footer</label><input id="ws-footer" value="${esc(cfg.email_footer_text || "")}" placeholder="Confidential Compliance Notice..." ${!isAdmin ? "disabled" : ""} /></div>
          <div class="field"><label>Upload Brand Logo (PNG/JPG)</label><input id="ws-logo" type="file" accept="image/*" ${!isAdmin ? "disabled" : ""} /></div>
        </div>
        <label style="font-size:13px;"><input id="ws-sat" type="checkbox" ${cfg.skip_saturdays ? "checked" : ""} ${!isAdmin ? "disabled" : ""} /> Shift management due dates off Saturdays too (in addition to Sundays &amp; Holidays)</label>
        ${
          isAdmin
            ? `<div class="between">
                <button type="button" id="ws-test-hook" class="btn btn-sm">Test Webhook</button>
                <button type="submit" class="btn btn-primary">Save Workspace Settings</button>
              </div>`
            : `<p class="muted">Only Tenant Admins can modify workspace settings.</p>`
        }
      </form>
    </div>

    <div class="card stack-md">
      <div class="between"><h3 style="margin:0;">Holiday Calendar (${holidays.length})</h3>
        <div class="row-gap">
          <label class="muted" style="font-size:12px;"><input id="toggle-hidden-hols" type="checkbox" ${showHiddenHols ? "checked" : ""} /> Show Hidden</label>
          ${canManage ? `<button id="btn-add-holiday" class="btn btn-sm btn-primary">+ Add Holiday</button>` : ""}
        </div>
      </div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Date</th><th>Holiday</th><th>Scope / State</th><th>Action</th></tr></thead>
          <tbody>
            ${holidays
              .map(
                (h) => `<tr style="${h.is_hidden ? "opacity:0.6;" : ""}">
                  <td><b>${esc(h.holiday_date)}</b></td>
                  <td>${esc(h.name)} ${h.is_hidden ? `<span class="badge badge-neutral">HIDDEN</span>` : ""}</td>
                  <td><span class="badge ${h.is_global ? "badge-indigo" : "badge-amber"}">${h.is_global ? "NATIONAL" : "TENANT"}</span> ${esc(h.state || "All States")}</td>
                  <td>${!h.is_global && canManage ? (h.is_hidden ? `<button class="btn btn-sm res-hol" data-id="${h.id}">Restore</button>` : `<button class="btn btn-sm btn-warning del-hol" data-id="${h.id}">Hide</button>`) : "-"}</td>
                </tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>

    ${
      canManage
        ? `<div class="card stack-md">
            <div class="between"><h3 style="margin:0;">Time-Boxed External Auditor Passes (${passes.length})</h3>
              <button id="btn-add-pass" class="btn btn-sm btn-primary">+ Generate Auditor Link</button>
            </div>
            <div class="table-wrap">
              <table>
                <thead><tr><th>Label</th><th>Scope</th><th>Expires</th><th>Status</th><th>Actions</th></tr></thead>
                <tbody>
                  ${
                    passes.length
                      ? passes
                          .map(
                            (p) => `<tr>
                              <td><b>${esc(p.label)}</b></td>
                              <td>${p.company_id ? `Company #${p.company_id}` : "All Companies"} · ${esc(p.financial_year || "All FY")}</td>
                              <td>${esc(p.expires_at.slice(0, 10))}</td>
                              <td><span class="badge ${p.is_revoked || p.is_expired ? "badge-red" : "badge-green"}">${p.is_revoked ? "REVOKED" : p.is_expired ? "EXPIRED" : "ACTIVE"}</span></td>
                              <td class="row-gap">
                                <button class="btn btn-sm copy-pass" data-url="${esc(p.portal_url)}">Copy Link</button>
                                ${!p.is_revoked ? `<button class="btn btn-sm btn-danger rev-pass" data-id="${p.id}">Revoke</button>` : ""}
                              </td>
                            </tr>`
                          )
                          .join("")
                      : `<tr><td colspan="5" class="muted" style="text-align:center;">No external auditor passes created yet.</td></tr>`
                  }
                </tbody>
              </table>
            </div>
          </div>`
        : ""
    }

    <div class="card stack-md">
      <h3 style="margin:0;">Account Security — Change Password</h3>
      <p class="muted" style="margin:0;font-size:12px;">Password must be 8–72 characters with uppercase, lowercase, number, and special character. Updating your password signs out all other active sessions. Forgotten passwords can only be reset via email.</p>
      <form id="pw-change-form" class="row-gap">
        <input id="pw-cur" type="password" required placeholder="Current Password" style="padding:8px;border:1px solid var(--border);border-radius:8px;background:var(--input-bg);color:var(--text);" />
        <input id="pw-new" type="password" required minlength="8" maxlength="72" placeholder="New Strong Password (8+ chars)" style="padding:8px;border:1px solid var(--border);border-radius:8px;background:var(--input-bg);color:var(--text);" />
        <button type="submit" class="btn btn-sm btn-primary">Update Password</button>
      </form>
    </div>
  `;

  const holToggle = document.getElementById("toggle-hidden-hols");
  if (holToggle) {
    holToggle.onchange = (e) => {
      state.showHiddenHolidays = e.target.checked;
      renderSettings();
    };
  }

  document.getElementById("pw-change-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const res = await api("/api/auth/change-password", {
        method: "POST",
        body: JSON.stringify({ current_password: document.getElementById("pw-cur").value, new_password: document.getElementById("pw-new").value }),
      });
      if (res.access_token) {
        setActiveSession(res.access_token, state.user);
      }
      toast("Password updated. All other sessions have been signed out.");
      document.getElementById("pw-change-form").reset();
    } catch (err) { toast(err.message, true); }
  };

  if (isAdmin) {
    let logoDataUrl = null;
    document.getElementById("ws-logo").onchange = (e) => {
      const f = e.target.files[0];
      if (!f) return;
      const reader = new FileReader();
      reader.onload = () => { logoDataUrl = reader.result; };
      reader.readAsDataURL(f);
    };
    document.getElementById("ws-settings-form").onsubmit = async (e) => {
      e.preventDefault();
      const body = {
        organization_name: document.getElementById("ws-org").value,
        timezone: document.getElementById("ws-tz").value,
        brand_color: document.getElementById("ws-color").value,
        due_soon_days: Number(document.getElementById("ws-soon").value),
        stat_critical_days: Number(document.getElementById("ws-crit").value),
        webhook_url: document.getElementById("ws-hook").value,
        email_footer_text: document.getElementById("ws-footer").value,
        skip_saturdays: document.getElementById("ws-sat").checked,
      };
      if (logoDataUrl) body.logo_data_url = logoDataUrl;
      try {
        const updated = await api("/api/settings", { method: "PATCH", body: JSON.stringify(body) });
        state.user.brand_color = updated.brand_color;
        state.user.logo_data_url = updated.logo_data_url;
        state.user.organization_name = updated.organization_name;
        applyTenantBranding(state.user);
        document.getElementById("sidebar-org").textContent = updated.organization_name;
        toast("Workspace settings saved.");
      } catch (err) { toast(err.message, true); }
    };
    document.getElementById("ws-test-hook").onclick = async () => {
      try {
        const res = await api("/api/settings/webhook-test", { method: "POST" });
        toast(res.delivered ? "Test webhook delivered!" : "Webhook failed to deliver (check URL).", !res.delivered);
      } catch (err) { toast(err.message, true); }
    };
  }

  if (canManage) {
    document.getElementById("btn-add-holiday").onclick = () => {
      openModal("Add Workspace Holiday", `<form id="hol-form" class="stack-md">
        <div class="grid-2"><div class="field"><label>Date</label><input id="hd-date" type="date" required /></div><div class="field"><label>State (Blank = All)</label><input id="hd-state" placeholder="e.g. West Bengal" /></div></div>
        <div class="field"><label>Holiday Name</label><input id="hd-name" required placeholder="e.g. Durga Puja" /></div>
        <button class="btn btn-primary">Save Holiday</button></form>`);
      document.getElementById("hol-form").onsubmit = async (e) => {
        e.preventDefault();
        try {
          await api("/api/settings/holidays", { method: "POST", body: JSON.stringify({ holiday_date: document.getElementById("hd-date").value, state: document.getElementById("hd-state").value || null, name: document.getElementById("hd-name").value }) });
          closeModal(); toast("Holiday added."); renderSettings();
        } catch (err) { toast(err.message, true); }
      };
    };
    document.querySelectorAll(".del-hol").forEach((b) => {
      b.onclick = async () => {
        try { await api(`/api/settings/holidays/${b.dataset.id}`, { method: "DELETE" }); toast("Holiday hidden (preserved in audit history)."); renderSettings(); }
        catch (err) { toast(err.message, true); }
      };
    });
    document.querySelectorAll(".res-hol").forEach((b) => {
      b.onclick = async () => {
        try { await api(`/api/settings/holidays/${b.dataset.id}/restore`, { method: "POST" }); toast("Holiday restored."); renderSettings(); }
        catch (err) { toast(err.message, true); }
      };
    });

    document.getElementById("btn-add-pass").onclick = () => {
      openModal("Create Time-Boxed Auditor Pass", `<form id="ap-form" class="stack-md">
        <div class="field"><label>Auditor / Engagement Label</label><input id="ap-lbl" required placeholder="Statutory Audit FY26-27 (Deloitte)" /></div>
        <div class="grid-3">
          <div class="field"><label>Company Scope</label><select id="ap-comp"><option value="">All Companies</option>${companies.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select></div>
          <div class="field"><label>Financial Year (Optional)</label><input id="ap-fy" placeholder="e.g. FY26-27" /></div>
          <div class="field"><label>Valid Days</label><input id="ap-days" type="number" value="7" min="1" max="90" /></div>
        </div>
        <button class="btn btn-primary">Generate Audit Pass</button></form>`);
      document.getElementById("ap-form").onsubmit = async (e) => {
        e.preventDefault();
        const cid = document.getElementById("ap-comp").value;
        try {
          await api("/api/audit-passes", {
            method: "POST",
            body: JSON.stringify({
              label: document.getElementById("ap-lbl").value,
              company_id: cid ? Number(cid) : null,
              financial_year: document.getElementById("ap-fy").value || null,
              valid_days: Number(document.getElementById("ap-days").value),
            }),
          });
          closeModal(); toast("Time-boxed auditor pass generated."); renderSettings();
        } catch (err) { toast(err.message, true); }
      };
    };
    document.querySelectorAll(".copy-pass").forEach((b) => {
      b.onclick = async () => {
        try { await navigator.clipboard.writeText(b.dataset.url); toast("Auditor portal link copied."); }
        catch { openModal("Auditor Portal Link", `<input type="text" readonly value="${esc(b.dataset.url)}" onclick="this.select()" style="width:100%;" />`); }
      };
    });
    document.querySelectorAll(".rev-pass").forEach((b) => {
      b.onclick = async () => {
        try { await api(`/api/audit-passes/${b.dataset.id}`, { method: "DELETE" }); toast("Auditor pass revoked."); renderSettings(); }
        catch (err) { toast(err.message, true); }
      };
    });
  }
}

/* ==================== EMAIL & AUDIT LOGS ==================== */
async function renderLogs() {
  document.getElementById("page-title").textContent = "Email & Audit Logs";
  document.getElementById("page-subtitle").textContent = "Inspect automated escalation digests and immutable audit history.";
  const canRun = ["SUPER_ADMIN", "TENANT_ADMIN", "MANAGER"].includes(state.user.role);
  document.getElementById("topbar-actions").innerHTML = canRun
    ? `<button id="log-run-rem" class="btn btn-primary btn-sm">Trigger Reminder Run Now</button>`
    : "";

  const isSA = state.user.role === "SUPER_ADMIN";
  const [emailLogs, auditLogs] = await Promise.all([
    api("/api/reports/email-logs"),
    api(isSA ? "/api/super-admin/audit-logs" : "/api/reports/audit-logs"),
  ]);

  document.getElementById("view-container").innerHTML = `
    <div class="card table-wrap">
      <div class="between" style="margin-bottom:10px;">
        <h3 style="margin:0;">Immutable Tamper-Evident Edit &amp; Audit Trail (${auditLogs.length})</h3>
        <button id="btn-verify-audit" class="btn btn-sm btn-primary">Verify Hash Chain Integrity</button>
      </div>
      <div id="audit-verify-banner" class="notice-box hidden" style="margin-bottom:10px;"></div>
      <table>
        <thead><tr><th>Time</th><th>Actor / IP</th><th>Entity</th><th>Action</th><th>Before → After</th><th>Chain Hash</th></tr></thead>
        <tbody>
          ${
            auditLogs.length
              ? auditLogs
                  .map(
                    (a) => `<tr>
                      <td>${esc(a.created_at.slice(0, 19).replace("T", " "))}</td>
                      <td><b>${esc(a.actor_name)}</b><div class="muted" style="font-size:11px;">${esc(a.ip_address || "-")}</div></td>
                      <td>${esc(a.entity_type)} #${a.entity_id}</td>
                      <td><span class="badge ${a.action === "HIDE" ? "badge-amber" : a.action.includes("PASSWORD") ? "badge-red" : "badge-indigo"}">${esc(a.action)}</span></td>
                      <td class="muted" style="font-size:11.5px;max-width:340px;word-break:break-word;">${a.old_value ? `<div><b>Old:</b> ${esc(JSON.stringify(a.old_value))}</div>` : ""}<div><b>New:</b> ${esc(JSON.stringify(a.new_value || {}))}</div></td>
                      <td><code title="${esc(a.entry_hash || "")}" style="font-size:11px;">${esc((a.entry_hash || "").slice(0, 10))}…</code></td>
                    </tr>`
                  )
                  .join("")
              : `<tr><td colspan="6" class="muted" style="text-align:center;">No audit entries recorded yet.</td></tr>`
          }
        </tbody>
      </table>
    </div>
    <div class="card table-wrap">
      <h3 style="margin-top:0;">Escalation &amp; Security Email Delivery Logs (${emailLogs.length})</h3>
      <table>
        <thead><tr><th>Sent At</th><th>To / CC</th><th>Tasks</th><th>Tier</th><th>Status</th><th>Preview</th></tr></thead>
        <tbody>
          ${
            emailLogs.length
              ? emailLogs
                  .map(
                    (l, idx) => `<tr>
                      <td>${esc(l.sent_at.slice(0, 19).replace("T", " "))}</td>
                      <td><b>${esc(l.recipient_email)}</b><div class="muted">CC: ${esc(l.cc_emails || "-")}</div></td>
                      <td>${esc(l.task_ids)}</td>
                      <td><span class="badge badge-indigo">${esc(l.escalation_tier)}</span></td>
                      <td><span class="badge ${l.delivery_status === "SENT" ? "badge-green" : "badge-red"}">${esc(l.delivery_status)}</span></td>
                      <td><button class="btn btn-sm preview-email" data-idx="${idx}">View HTML</button></td>
                    </tr>`
                  )
                  .join("")
              : `<tr><td colspan="6" class="muted" style="text-align:center;">No emails dispatched yet.</td></tr>`
          }
        </tbody>
      </table>
    </div>
  `;

  document.getElementById("btn-verify-audit").onclick = async () => {
    const banner = document.getElementById("audit-verify-banner");
    try {
      const res = await api(isSA ? "/api/super-admin/audit-logs/verify" : "/api/reports/audit-logs/verify");
      banner.classList.remove("hidden", "notice-info", "notice-danger");
      banner.classList.add(res.intact ? "notice-info" : "notice-danger");
      banner.innerHTML = res.intact
        ? `<b>Integrity Verified:</b> All ${res.total_checked} audit log entries are intact and untampered. Latest SHA-256 hash: <code>${esc(res.latest_hash.slice(0, 16))}…</code>`
        : `<b>Integrity Warning:</b> ${res.broken_count} tampering issue(s) detected across ${res.total_checked} entries!`;
      toast(res.intact ? "Audit hash chain verified intact." : "Audit tampering detected!", !res.intact);
    } catch (err) { toast(err.message, true); }
  };

  if (canRun) {
    document.getElementById("log-run-rem").onclick = async () => {
      try {
        const res = await api("/api/reports/reminders/run", { method: "POST", body: JSON.stringify({}) });
        toast(`Dispatched ${res.emails_sent} digest email(s).`);
        renderLogs();
      } catch (err) { toast(err.message, true); }
    };
  }
  document.querySelectorAll(".preview-email").forEach((btn) => {
    btn.onclick = () => {
      const log = emailLogs[Number(btn.dataset.idx)];
      openModal(log.subject, log.body_preview || "<p>No preview available.</p>");
    };
  });
}

/* ==================== SUPER ADMIN PORTAL ==================== */
async function renderSuperAdminTenants() {
  document.getElementById("page-title").textContent = "SaaS Tenant Control Plane";
  document.getElementById("page-subtitle").textContent = "Onboard client organizations, manage plan quotas, and monitor isolation.";
  document.getElementById("topbar-actions").innerHTML = `<button id="sa-new-tenant" class="btn btn-primary btn-sm">+ Onboard Tenant</button>`;

  const [overview, tenants] = await Promise.all([
    api("/api/super-admin/overview"),
    api("/api/super-admin/tenants"),
  ]);

  document.getElementById("view-container").innerHTML = `
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">Total Tenants</div><div class="kpi-val">${overview.total_tenants}</div></div>
      <div class="kpi-card" style="border-left-color:#059669;"><div class="kpi-label">Active Tenants</div><div class="kpi-val">${overview.active_tenants}</div></div>
      <div class="kpi-card"><div class="kpi-label">Platform Users</div><div class="kpi-val">${overview.total_users}</div></div>
      <div class="kpi-card" style="border-left-color:#2563eb;"><div class="kpi-label">System Events</div><div class="kpi-val">${overview.system_compliances}</div></div>
      <div class="kpi-card"><div class="kpi-label">Total Tasks</div><div class="kpi-val">${overview.total_tasks}</div></div>
    </div>

    <div class="card table-wrap">
      <table>
        <thead><tr><th>Code</th><th>Organization</th><th>Plan</th><th>Subscribed Services</th><th>Users</th><th>Storage</th><th>Tasks</th><th>Status</th><th>Action</th></tr></thead>
        <tbody>
          ${tenants
            .map(
              (t) => `<tr>
                <td><b>${esc(t.tenant_code)}</b></td>
                <td><b>${esc(t.organization_name)}</b><div class="muted">${esc(t.subdomain)}.complianceflow.io</div></td>
                <td><span class="badge badge-indigo">${esc(t.plan_tier)}</span></td>
                <td><div class="row-gap">${(t.subscribed_services || []).map((s) => `<span class="badge badge-blue">${esc(s)}</span>`).join("") || `<span class="muted">None</span>`}</div></td>
                <td>${t.user_count} / ${t.max_users}</td>
                <td>${t.storage_used_mb} / ${t.max_storage_mb} MB</td>
                <td>${t.task_count}</td>
                <td>
                  <span class="badge ${t.status === "ACTIVE" ? "badge-green" : "badge-red"}">${esc(t.status)}</span>
                  ${t.admin_must_change_password ? `<div style="margin-top:4px;"><span class="badge badge-amber" title="Admin has not yet set their own password">Setup Pending</span></div>` : ""}
                </td>
                <td>
                  <div class="row-gap">
                    <button class="btn btn-sm manage-tenant-services" data-id="${t.id}" data-name="${esc(t.organization_name)}">Services</button>
                    <button class="btn btn-sm send-tenant-reset" data-id="${t.id}" data-email="${esc(t.admin_email || "")}" title="Send 24-hour password setup / reset email to tenant admin">Send Reset</button>
                    <button class="btn btn-sm toggle-tenant" data-id="${t.id}" data-st="${t.status}">${t.status === "ACTIVE" ? "Suspend" : "Activate"}</button>
                  </div>
                </td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    </div>
  `;

  document.getElementById("sa-new-tenant").onclick = () => {
    openModal("Onboard New Client Tenant", `<form id="nt-form" class="stack-md">
      <div class="grid-2"><div class="field"><label>Tenant Code</label><input id="tn-code" required placeholder="ACME" /></div><div class="field"><label>Subdomain</label><input id="tn-sub" required placeholder="acme" /></div></div>
      <div class="field"><label>Organization Name</label><input id="tn-org" required placeholder="Acme Corp Pvt Ltd" /></div>
      <div class="grid-3"><div class="field"><label>Plan</label><select id="tn-plan"><option>STANDARD</option><option>ENTERPRISE</option><option>TRIAL</option></select></div><div class="field"><label>Max Users</label><input id="tn-mu" type="number" value="25" /></div><div class="field"><label>Max Storage (MB)</label><input id="tn-ms" type="number" value="1024" /></div></div>
      <div class="grid-2"><div class="field"><label>Admin Name</label><input id="tn-an" required placeholder="e.g. Rajesh Kumar" /></div><div class="field"><label>Admin Email</label><input id="tn-ae" type="email" required placeholder="admin@client.com" /></div></div>
      <div class="card" style="background:var(--surface-alt);padding:12px;">
        <b style="font-size:12.5px;">First-Time Admin Password Control</b>
        <div class="stack-sm" style="margin-top:8px;">
          <label class="checklist-item" style="cursor:pointer;">
            <input type="radio" name="tn-pw-mode" value="email_link" checked />
            <span><b>Send email setup link (Recommended)</b> — Tenant sets their own password; Super Admin never sees it.</span>
          </label>
          <label class="checklist-item" style="cursor:pointer;">
            <input type="radio" name="tn-pw-mode" value="temp_pw" />
            <span><b>Set temporary password</b> — Tenant can replace it immediately on first login.</span>
          </label>
        </div>
        <div id="tn-temp-pw-wrap" class="stack-sm hidden" style="margin-top:10px;">
          <div class="field"><label>Temporary Admin Password</label><input id="tn-ap" type="password" minlength="8" autocomplete="new-password" placeholder="Min 8 chars, upper, lower, number & symbol" /></div>
          <label class="row-gap" style="font-size:12px;"><input id="tn-force-reset" type="checkbox" checked /> Force password change on first login</label>
          <label class="row-gap" style="font-size:12px;"><input id="tn-send-email" type="checkbox" checked /> Also email a 24-hour password reset link</label>
        </div>
      </div>
      <button class="btn btn-primary">Onboard Tenant</button></form>`);

    const syncPwMode = () => {
      const mode = document.querySelector('input[name="tn-pw-mode"]:checked')?.value;
      const wrap = document.getElementById("tn-temp-pw-wrap");
      const inp = document.getElementById("tn-ap");
      const isTemp = mode === "temp_pw";
      wrap.classList.toggle("hidden", !isTemp);
      inp.required = isTemp;
      if (!isTemp) inp.value = "";
    };
    document.querySelectorAll('input[name="tn-pw-mode"]').forEach((r) => { r.onchange = syncPwMode; });
    syncPwMode();

    document.getElementById("nt-form").onsubmit = async (e) => {
      e.preventDefault();
      const mode = document.querySelector('input[name="tn-pw-mode"]:checked')?.value;
      const isTemp = mode === "temp_pw";
      const body = {
        tenant_code: document.getElementById("tn-code").value,
        subdomain: document.getElementById("tn-sub").value,
        organization_name: document.getElementById("tn-org").value,
        plan_tier: document.getElementById("tn-plan").value,
        max_users: Number(document.getElementById("tn-mu").value),
        max_storage_mb: Number(document.getElementById("tn-ms").value),
        admin_full_name: document.getElementById("tn-an").value,
        admin_email: document.getElementById("tn-ae").value,
        admin_password: isTemp ? document.getElementById("tn-ap").value : null,
        send_password_setup_email: isTemp ? document.getElementById("tn-send-email").checked : true,
        force_password_reset_on_first_login: isTemp ? document.getElementById("tn-force-reset").checked : true,
      };
      try {
        const res = await api("/api/super-admin/tenants", { method: "POST", body: JSON.stringify(body) });
        closeModal();
        const extra = res.password_setup_email_sent
          ? ` Password setup link sent to ${res.admin_email} (${res.password_setup_delivery_status || "queued"}).`
          : " Admin will be required to change password on first login.";
        toast(`Tenant onboarded!${extra}`);
        renderSuperAdminTenants();
      } catch (err) { toast(err.message, true); }
    };
  };

  document.querySelectorAll(".manage-tenant-services").forEach((btn) => {
    btn.onclick = () => openTenantServicesModal(Number(btn.dataset.id), btn.dataset.name);
  });

  document.querySelectorAll(".send-tenant-reset").forEach((btn) => {
    btn.onclick = async () => {
      try {
        const res = await api(`/api/super-admin/tenants/${btn.dataset.id}/send-admin-reset`, { method: "POST" });
        toast(`Setup/reset link sent to ${res.admin_email} (${res.delivery_status}).`);
      } catch (err) { toast(err.message, true); }
    };
  });

  document.querySelectorAll(".toggle-tenant").forEach((btn) => {
    btn.onclick = async () => {
      const nextStatus = btn.dataset.st === "ACTIVE" ? "SUSPENDED" : "ACTIVE";
      try {
        await api(`/api/super-admin/tenants/${btn.dataset.id}`, { method: "PATCH", body: JSON.stringify({ status: nextStatus }) });
        toast(`Tenant status updated to ${nextStatus}.`);
        renderSuperAdminTenants();
      } catch (err) { toast(err.message, true); }
    };
  });
}

async function renderSuperAdminLibrary() {
  document.getElementById("page-title").textContent = "Global System Compliance Library";
  document.getElementById("page-subtitle").textContent = "Current Indian Govt master (2026-27) showing 1. Management Due, 2. Statutory Due & 3. Extended Due Date.";
  document.getElementById("topbar-actions").innerHTML = `
    <button id="sa-sync-govt" class="btn btn-sm">Sync Govt Master Dates</button>
    <button id="sa-new-sys" class="btn btn-primary btn-sm">+ Add System Event</button>
  `;

  const [cats, sysComps] = await Promise.all([api("/api/compliances/categories"), api("/api/super-admin/system-compliances")]);
  document.getElementById("view-container").innerHTML = `
    <div class="card table-wrap">
      <table>
        <thead><tr><th>Code</th><th>Title</th><th>Category</th><th>Freq</th><th>1. Mgmt Due</th><th>2. Stat Due</th><th>3. Extended Due</th><th>Action</th></tr></thead>
        <tbody>
          ${sysComps
            .map(
              (c) => `<tr>
                <td><b>${esc(c.compliance_code)}</b></td>
                <td>${esc(c.title)}<div class="muted">${esc(c.governing_act || "")}</div></td>
                <td>${esc(c.category_name)}</td>
                <td>${esc(c.frequency)}<div class="muted">Buf: ${c.default_buffer_days}d</div></td>
                <td>${esc(c.management_due_date || "—")}</td>
                <td><b>${esc(c.statutory_due_date || "—")}</b></td>
                <td>${c.extended_due_date ? `<span class="badge badge-amber" title="${esc(c.extension_circular_ref || "")}">${esc(c.extended_due_date)}</span>${c.extension_circular_ref ? `<div class="muted" style="font-size:11px;max-width:220px;">${esc(c.extension_circular_ref)}</div>` : ""}` : (c.extension_circular_ref ? `<span class="muted" style="font-size:11px;">${esc(c.extension_circular_ref)}</span>` : `<span class="muted">—</span>`)}</td>
                <td><button class="btn btn-sm push-ext" data-cid="${c.id}" data-code="${esc(c.compliance_code)}">Push Extension</button></td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    </div>
  `;

  document.getElementById("sa-sync-govt").onclick = async () => {
    try {
      const res = await api("/api/super-admin/system-compliances/sync-govt", { method: "POST" });
      toast(`Synced ${res.total_system_compliances} govt compliance templates.`);
      renderSuperAdminLibrary();
    } catch (err) { toast(err.message, true); }
  };

  document.getElementById("sa-new-sys").onclick = () => {
    openModal("New Global System Compliance", `<form id="sc-form" class="stack-md">
      <div class="grid-2"><div class="field"><label>Code</label><input id="sc-code" required placeholder="GST-GSTR9" /></div><div class="field"><label>Category</label><select id="sc-cat">${cats.map((c) => `<option value="${c.id}">${esc(c.name)}</option>`).join("")}</select></div></div>
      <div class="field"><label>Title</label><input id="sc-title" required /></div>
      <div class="grid-3"><div class="field"><label>Frequency</label><select id="sc-freq"><option>MONTHLY</option><option>QUARTERLY</option><option>HALF_YEARLY</option><option>ANNUAL</option></select></div><div class="field"><label>Buffer Days</label><input id="sc-buf" type="number" value="5" /></div><div class="field"><label>Due Day</label><input id="sc-day" type="number" value="20" /></div></div>
      <div class="grid-2"><div class="field"><label>Extended Due Date (Optional)</label><input id="sc-ext" type="date" /></div><div class="field"><label>Extension Circular Ref</label><input id="sc-ext-ref" placeholder="e.g. MCA Circular 05/2026" /></div></div>
      <div class="field"><label>Governing Act</label><input id="sc-act" /></div>
      <button class="btn btn-primary">Add to Global Library</button></form>`);
    document.getElementById("sc-form").onsubmit = async (e) => {
      e.preventDefault();
      try {
        await api("/api/super-admin/system-compliances", {
          method: "POST",
          body: JSON.stringify({
            compliance_code: document.getElementById("sc-code").value,
            title: document.getElementById("sc-title").value,
            category_id: Number(document.getElementById("sc-cat").value),
            frequency: document.getElementById("sc-freq").value,
            default_buffer_days: Number(document.getElementById("sc-buf").value),
            extended_due_date: document.getElementById("sc-ext").value || null,
            extension_circular_ref: document.getElementById("sc-ext-ref").value.trim() || null,
            governing_act: document.getElementById("sc-act").value || null,
            due_date_rule: { type: "DAY_OF_NEXT_MONTH", day: Number(document.getElementById("sc-day").value) },
          }),
        });
        closeModal(); toast("System event added."); renderSuperAdminLibrary();
      } catch (err) { toast(err.message, true); }
    };
  };

  document.querySelectorAll(".push-ext").forEach((btn) => {
    btn.onclick = () => {
      openModal(`Push Govt Extended Due Date: ${btn.dataset.code}`, `<form id="ext-form" class="stack-md">
        <p class="muted">Sets the <b>3rd date (Extended Due Date)</b> on open non-overridden tenant tasks while <b>preserving the original Statutory Due Date</b>.</p>
        <div class="grid-2"><div class="field"><label>Extend By (Days)</label><input id="ext-days" type="number" value="10" /></div><div class="field"><label>Or Set Exact Extended Date</label><input id="ext-date" type="date" /></div></div>
        <div class="field"><label>Govt Circular / Notification Reference</label><input id="ext-ref" placeholder="e.g. CBDT Circular No. 08/2026 dt. 20-Dec-2026" /></div>
        <button class="btn btn-primary">Push Extended Date to Tenants</button></form>`);
      document.getElementById("ext-form").onsubmit = async (e) => {
        e.preventDefault();
        const exact = document.getElementById("ext-date").value || null;
        try {
          const res = await api("/api/super-admin/push-date-extension", {
            method: "POST",
            body: JSON.stringify({
              compliance_id: Number(btn.dataset.cid),
              extended_due_date: exact,
              extension_circular_ref: document.getElementById("ext-ref").value.trim() || null,
              extend_days: exact ? null : Number(document.getElementById("ext-days").value),
              adjust_management_due: true,
            }),
          });
          closeModal(); toast(`Extended due date pushed to ${res.tasks_updated} tenant task(s).`); renderSuperAdminLibrary();
        } catch (err) { toast(err.message, true); }
      };
    };
  });
}

async function renderSuperAdminEmail() {
  document.getElementById("page-title").textContent = "Automated Email Setup (SMTP)";
  document.getElementById("page-subtitle").textContent = "Configure the sender email account used for automated compliance digests, employee invitations, and OTP verification.";
  document.getElementById("topbar-actions").innerHTML = `<button id="sa-run-all-reminders" class="btn btn-sm">Run Reminder Digest Now</button>`;

  const cfg = await api("/api/super-admin/email-settings");
  const statusBanner = cfg.smtp_configured
    ? `<div class="notice-box notice-ok"><b>Live SMTP Active:</b> Automated emails are floating via <code>${esc(cfg.smtp_host)}:${cfg.smtp_port}</code> from <b>${esc(cfg.from_name)} &lt;${esc(cfg.from_email)}&gt;</b>.</div>`
    : `<div class="notice-box notice-warn"><b>Local Preview Mode:</b> No live SMTP host is active yet. Add your sender email and SMTP host below to send real automated emails.</div>`;

  document.getElementById("view-container").innerHTML = `
    ${statusBanner}
    <div class="card stack-md">
      <div class="between">
        <h3 style="margin:0;">Sender &amp; SMTP Server Configuration</h3>
        <div class="row-gap">
          <button type="button" class="btn btn-sm smtp-preset" data-host="smtp.gmail.com" data-port="587" data-tls="1" data-ssl="0">Gmail Preset</button>
          <button type="button" class="btn btn-sm smtp-preset" data-host="smtp.office365.com" data-port="587" data-tls="1" data-ssl="0">Microsoft 365</button>
          <button type="button" class="btn btn-sm smtp-preset" data-host="smtp.zoho.com" data-port="587" data-tls="1" data-ssl="0">Zoho Mail</button>
        </div>
      </div>

      <form id="sa-email-form" class="stack-md">
        <div class="grid-3">
          <div class="field"><label>Automated Sender Email ID</label><input id="em-from" type="email" required value="${esc(cfg.from_email)}" /></div>
          <div class="field"><label>Sender Display Name</label><input id="em-name" type="text" required value="${esc(cfg.from_name)}" /></div>
          <div class="field"><label>Reply-To Email (Optional)</label><input id="em-reply" type="email" value="${esc(cfg.reply_to_email || "")}" /></div>
        </div>
        <div class="grid-3">
          <div class="field"><label>SMTP Host</label><input id="em-host" type="text" value="${esc(cfg.smtp_host)}" /></div>
          <div class="field"><label>SMTP Port</label><input id="em-port" type="number" min="1" max="65535" value="${cfg.smtp_port}" /></div>
          <div class="field"><label>App Base URL</label><input id="em-url" type="text" required value="${esc(cfg.app_base_url)}" /></div>
        </div>
        <div class="grid-2">
          <div class="field"><label>SMTP Username</label><input id="em-user" type="text" value="${esc(cfg.smtp_user)}" autocomplete="off" /></div>
          <div class="field"><label>SMTP Password ${cfg.has_password ? '<span class="badge badge-green">Saved</span>' : ""}</label><input id="em-pass" type="password" placeholder="${cfg.has_password ? "Leave blank to keep existing" : "Enter SMTP password"}" autocomplete="new-password" /></div>
        </div>
        <div class="row-gap">
          <label style="font-size:13px;"><input id="em-enabled" type="checkbox" ${cfg.is_enabled ? "checked" : ""} /> Enable Live Automated Email Floating</label>
          <label style="font-size:13px;"><input id="em-tls" type="checkbox" ${cfg.smtp_use_tls ? "checked" : ""} /> Use STARTTLS (Port 587)</label>
          <label style="font-size:13px;"><input id="em-ssl" type="checkbox" ${cfg.smtp_use_ssl ? "checked" : ""} /> Use SSL/TLS (Port 465)</label>
          ${cfg.has_password ? `<label style="font-size:13px;"><input id="em-clear-pw" type="checkbox" /> Clear Saved Password</label>` : ""}
        </div>
        <div class="between"><span class="muted">Source: ${esc(cfg.source)}</span><button type="submit" class="btn btn-primary">Save Email Settings</button></div>
      </form>
    </div>

    <div class="card stack-md">
      <h3 style="margin:0;">Test Automated Email Floating</h3>
      <form id="sa-test-email-form" class="row-gap">
        <input id="em-test-to" type="email" required placeholder="recipient@company.com" style="flex:1;min-width:240px;padding:8px 10px;border:1px solid var(--border);border-radius:8px;background:var(--input-bg);color:var(--text);" />
        <button type="submit" class="btn btn-success">Send Test Email</button>
      </form>
      <div id="sa-test-result" class="hidden"></div>
    </div>
  `;

  document.querySelectorAll(".smtp-preset").forEach((btn) => {
    btn.onclick = () => {
      document.getElementById("em-host").value = btn.dataset.host;
      document.getElementById("em-port").value = btn.dataset.port;
      document.getElementById("em-tls").checked = btn.dataset.tls === "1";
      document.getElementById("em-ssl").checked = btn.dataset.ssl === "1";
      toast(`Applied ${btn.textContent.trim()} SMTP settings.`);
    };
  });
  document.getElementById("sa-email-form").onsubmit = async (e) => {
    e.preventDefault();
    const clearPwEl = document.getElementById("em-clear-pw");
    try {
      await api("/api/super-admin/email-settings", {
        method: "PUT",
        body: JSON.stringify({
          from_email: document.getElementById("em-from").value,
          from_name: document.getElementById("em-name").value,
          reply_to_email: document.getElementById("em-reply").value || null,
          smtp_host: document.getElementById("em-host").value,
          smtp_port: Number(document.getElementById("em-port").value),
          smtp_user: document.getElementById("em-user").value,
          smtp_password: document.getElementById("em-pass").value || null,
          clear_password: clearPwEl ? clearPwEl.checked : false,
          smtp_use_tls: document.getElementById("em-tls").checked,
          smtp_use_ssl: document.getElementById("em-ssl").checked,
          app_base_url: document.getElementById("em-url").value,
          is_enabled: document.getElementById("em-enabled").checked,
        }),
      });
      toast("Automated email configuration saved.");
      renderSuperAdminEmail();
    } catch (err) { toast(err.message, true); }
  };
  document.getElementById("sa-test-email-form").onsubmit = async (e) => {
    e.preventDefault();
    const box = document.getElementById("sa-test-result");
    try {
      const res = await api("/api/super-admin/email-settings/test", { method: "POST", body: JSON.stringify({ to_email: document.getElementById("em-test-to").value }) });
      box.className = `notice-box ${res.delivery_status === "SENT" ? "notice-ok" : "notice-warn"}`;
      box.innerHTML = res.delivery_status === "SENT"
        ? `<b>${esc(res.delivery_status)}</b> to <b>${esc(res.to_email)}</b>`
        : `<b>${esc(res.delivery_status)}:</b> ${esc(res.error_message || "SMTP error")}`;
      toast(`Test email status: ${res.delivery_status}`, res.delivery_status !== "SENT");
    } catch (err) { toast(err.message, true); }
  };
  document.getElementById("sa-run-all-reminders").onclick = async () => {
    try {
      const res = await api("/api/reports/reminders/run", { method: "POST", body: JSON.stringify({}) });
      toast(`Reminder digest run complete: ${res.emails_sent} sent, ${res.emails_failed} failed.`);
    } catch (err) { toast(err.message, true); }
  };
}

bootstrap();
