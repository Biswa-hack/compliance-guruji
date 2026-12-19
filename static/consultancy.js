/* Consultancy Services E-Commerce Portal (Public Storefront, In-App Store & Admin Console) */

const csState = {
  catalog: null,
  filters: {
    practice_area: "ALL",
    category: "",
    billing_model: "",
    search: "",
    sort: "popular",
  },
  cart: (() => {
    try {
      const saved = JSON.parse(localStorage.getItem("cs_cart_v1") || "[]");
      return Array.isArray(saved) ? saved : [];
    } catch {
      return [];
    }
  })(),
  couponCode: localStorage.getItem("cs_coupon_v1") || "",
  billingState: localStorage.getItem("cs_billing_state_v1") || "West Bengal",
  quote: null,
  adminTab: "overview",
  adminCache: { overview: null, orders: [], services: [], categories: [], coupons: [], settings: null },
  publicMode: false,
};

function csSaveCart() {
  localStorage.setItem("cs_cart_v1", JSON.stringify(csState.cart));
  localStorage.setItem("cs_coupon_v1", csState.couponCode || "");
  localStorage.setItem("cs_billing_state_v1", csState.billingState || "West Bengal");
  csUpdateCartBadges();
}

function csCartCount() {
  return csState.cart.reduce((sum, item) => sum + (Number(item.quantity) || 1), 0);
}

function csInr(val) {
  const n = Number(val || 0);
  if (n === 0) return "FREE";
  return `₹${n.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`;
}

function csInrExact(val) {
  const n = Number(val || 0);
  return `₹${n.toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function csPracticeBadge(area) {
  if (area === "SOFTWARE") return `<span class="badge cs-badge-sw">Software &amp; Tech</span>`;
  if (area === "JOINT") return `<span class="badge cs-badge-jt">Joint CA/CMA + Tech</span>`;
  return `<span class="badge cs-badge-ca">CA &amp; CMA</span>`;
}

function csBillingLabel(model) {
  const map = {
    FIXED: "Fixed Project",
    MONTHLY_RETAINER: "/ month",
    HOURLY: "/ hour",
    CUSTOM_QUOTE: "Custom Quote",
  };
  return map[model] || model;
}

function csOrderStatusBadge(st) {
  const map = {
    PENDING_CONFIRMATION: "badge-amber",
    CONFIRMED: "badge-blue",
    IN_PROGRESS: "badge-indigo",
    AWAITING_DOCS: "badge-red",
    COMPLETED: "badge-green",
    CANCELLED: "badge-neutral",
  };
  return `<span class="badge ${map[st] || "badge-neutral"}">${esc((st || "").replace(/_/g, " "))}</span>`;
}

function csPayStatusBadge(st) {
  const map = {
    PAID: "badge-green",
    PARTIAL: "badge-blue",
    INVOICE_REQUESTED: "badge-amber",
    UNPAID: "badge-red",
    REFUNDED: "badge-neutral",
  };
  return `<span class="badge ${map[st] || "badge-neutral"}">${esc((st || "").replace(/_/g, " "))}</span>`;
}

function csUpdateCartBadges() {
  const count = csCartCount();
  document.querySelectorAll(".cs-cart-count-val").forEach((el) => {
    el.textContent = String(count);
  });
}

async function csFetchCatalog() {
  const p = new URLSearchParams();
  if (csState.filters.practice_area && csState.filters.practice_area !== "ALL") {
    p.set("practice_area", csState.filters.practice_area);
  }
  if (csState.filters.category) p.set("category", csState.filters.category);
  if (csState.filters.billing_model) p.set("billing_model", csState.filters.billing_model);
  if (csState.filters.search.trim()) p.set("search", csState.filters.search.trim());
  if (csState.filters.sort) p.set("sort", csState.filters.sort);
  const qs = p.toString() ? `?${p.toString()}` : "";
  csState.catalog = await api(`/api/consultancy/catalog${qs}`);
  if (csState.catalog?.settings?.seller_state && !localStorage.getItem("cs_billing_state_v1")) {
    csState.billingState = csState.catalog.settings.seller_state;
  }
  return csState.catalog;
}

function csAddToCart(svc, tierCode = null, qty = 1, openDrawer = false) {
  let chosenTier = null;
  if (Array.isArray(svc.tiers) && svc.tiers.length > 0) {
    if (tierCode) {
      chosenTier = svc.tiers.find((t) => String(t.code).toUpperCase() === String(tierCode).toUpperCase());
    }
    if (!chosenTier) chosenTier = svc.tiers[0];
  }
  const code = chosenTier ? String(chosenTier.code).toUpperCase() : "";
  const existing = csState.cart.find((c) => c.service_id === svc.id && (c.tier_code || "") === code);
  if (existing) {
    existing.quantity = Math.min(50, existing.quantity + qty);
  } else {
    csState.cart.push({
      service_id: svc.id,
      tier_code: code || null,
      tier_name: chosenTier ? chosenTier.name : null,
      title: svc.title,
      practice_area: svc.practice_area,
      billing_model: svc.billing_model,
      unit_price_inr: chosenTier ? Number(chosenTier.price_inr) : Number(svc.base_price_inr),
      quantity: Math.max(1, qty),
    });
  }
  csSaveCart();
  toast(`Added "${svc.title}"${chosenTier ? ` (${chosenTier.name})` : ""} to cart.`);
  if (openDrawer) csOpenCartDrawer();
}

/* ==================== PUBLIC STANDALONE STOREFRONT (/store) ==================== */
async function renderPublicStorefront() {
  csState.publicMode = true;
  document.getElementById("login-view").classList.add("hidden");
  document.getElementById("app-shell").classList.add("hidden");
  document.getElementById("audit-portal-view").classList.add("hidden");
  const root = document.getElementById("storefront-public-view");
  root.classList.remove("hidden");

  root.innerHTML = `
    <div class="cs-public-shell">
      <header class="cs-public-nav">
        <div class="cs-public-brand" id="cs-pub-brand">
          <div class="brand-logo sm" style="background:linear-gradient(135deg,#4f46e5,#0d9488)">CS</div>
          <div>
            <div style="font-weight:800;font-size:15px;" id="cs-pub-store-name">Consultancy Store</div>
            <div class="muted" style="font-size:11px;">CA · CMA · Software Engineering</div>
          </div>
        </div>
        <div class="row-gap">
          <button type="button" class="btn btn-sm" id="cs-pub-track-btn">Track Booking</button>
          <button type="button" class="btn btn-sm" id="cs-pub-theme-btn">Theme</button>
          <button type="button" class="btn btn-sm" id="cs-pub-cart-btn">Cart (<span class="cs-cart-count-val">${csCartCount()}</span>)</button>
          <button type="button" class="btn btn-primary btn-sm" id="cs-pub-signin-btn">${state.token ? "Back to Workspace" : "Sign In"}</button>
        </div>
      </header>
      <div class="cs-public-body" id="cs-public-content">
        <div class="card muted">Loading consultancy catalog...</div>
      </div>
    </div>
  `;

  document.getElementById("cs-pub-theme-btn").onclick = cycleTheme;
  document.getElementById("cs-pub-track-btn").onclick = csOpenTrackOrderModal;
  document.getElementById("cs-pub-cart-btn").onclick = csOpenCartDrawer;
  document.getElementById("cs-pub-signin-btn").onclick = async () => {
    window.history.pushState({}, "", "/");
    root.classList.add("hidden");
    csState.publicMode = false;
    if (state.token && state.user) {
      await enterApp();
    } else if (typeof resolveTabSessionOrPrompt === "function") {
      await resolveTabSessionOrPrompt();
    } else {
      await showLogin();
    }
  };
  document.getElementById("cs-pub-brand").onclick = async () => {
    csState.filters = { practice_area: "ALL", category: "", billing_model: "", search: "", sort: "popular" };
    await csRenderStoreBody(document.getElementById("cs-public-content"), true);
  };

  await csRenderStoreBody(document.getElementById("cs-public-content"), true);
}

/* ==================== IN-APP STOREFRONT VIEW ==================== */
async function renderStorefrontView() {
  csState.publicMode = false;
  document.getElementById("page-title").textContent = "Consultancy Services Store";
  document.getElementById("page-subtitle").textContent = "Book CA, CMA, tax, audit, and custom software engineering services from our founding partners.";
  document.getElementById("topbar-actions").innerHTML = `
    <button type="button" class="btn btn-sm" id="cs-top-share-btn" title="Open Public Store URL">Public Storefront</button>
    <button type="button" class="btn btn-sm" id="cs-top-track-btn">Track Booking</button>
    <button type="button" class="btn btn-primary btn-sm" id="cs-top-cart-btn">Cart (<span class="cs-cart-count-val">${csCartCount()}</span>)</button>
  `;
  document.getElementById("cs-top-track-btn").onclick = csOpenTrackOrderModal;
  document.getElementById("cs-top-cart-btn").onclick = csOpenCartDrawer;
  document.getElementById("cs-top-share-btn").onclick = async () => {
    window.history.pushState({}, "", "/store");
    await renderPublicStorefront();
  };

  await csRenderStoreBody(document.getElementById("view-container"), false);
}

/* ==================== SHARED STORE BODY ==================== */
async function csRenderStoreBody(container, isPublic) {
  let data;
  try {
    data = await csFetchCatalog();
  } catch (err) {
    container.innerHTML = `<div class="card"><div class="notice-box notice-danger">${esc(err.message)}</div></div>`;
    return;
  }

  const pubNameEl = document.getElementById("cs-pub-store-name");
  if (pubNameEl) pubNameEl.textContent = data.settings.store_name;

  const counts = data.practice_counts || { ALL: 0, CA_CMA: 0, SOFTWARE: 0, JOINT: 0 };
  const catsForPractice =
    csState.filters.practice_area === "ALL"
      ? data.categories
      : data.categories.filter((c) => c.practice_area === csState.filters.practice_area);

  const cardsHtml = data.services.length
    ? data.services
        .map((s) => {
          const mrp = s.mrp_price_inr && s.mrp_price_inr > s.base_price_inr ? s.mrp_price_inr : null;
          const pctOff = mrp ? Math.round(((mrp - s.base_price_inr) / mrp) * 100) : 0;
          const tierCount = Array.isArray(s.tiers) ? s.tiers.length : 0;
          return `
            <article class="cs-card">
              <div class="cs-card-accent" style="background:${esc(s.category_color || "#4f46e5")}"></div>
              <div class="cs-card-head">
                <div class="row-gap" style="gap:6px;">
                  ${csPracticeBadge(s.practice_area)}
                  ${s.is_popular ? `<span class="badge badge-amber">Popular</span>` : s.is_featured ? `<span class="badge badge-indigo">Featured</span>` : ""}
                </div>
                <span class="muted" style="font-size:11px;font-weight:700;">${esc(s.category_icon || "💼")} ${esc(s.category_name || "")}</span>
              </div>
              <h3 class="cs-card-title">${esc(s.title)}</h3>
              <p class="cs-card-tagline">${esc(s.tagline)}</p>
              <div class="cs-highlights">
                ${(s.highlights || []).slice(0, 3).map((h) => `<span class="cs-hl-chip">✓ ${esc(h)}</span>`).join("")}
              </div>
              <div class="cs-meta-row">
                <span>⏱ ~${s.turnaround_days} day${s.turnaround_days === 1 ? "" : "s"}</span>
                <span>⭐ ${s.rating_avg.toFixed(1)} · ${s.bookings_count} booked</span>
              </div>
              <div class="cs-price-row">
                <span class="cs-price">${csInr(s.base_price_inr)}</span>
                <span class="cs-billing-label">${esc(s.base_price_inr === 0 ? "Consultation" : csBillingLabel(s.billing_model))}</span>
                ${mrp ? `<span class="cs-mrp">${csInr(mrp)}</span>` : ""}
                ${pctOff > 0 ? `<span class="cs-off">${pctOff}% OFF</span>` : ""}
                ${tierCount > 1 ? `<span class="muted" style="margin-left:auto;font-size:11px;">${tierCount} plans</span>` : ""}
              </div>
              <div class="cs-card-actions">
                <button type="button" class="btn btn-sm" data-cs-detail="${s.id}">View Details</button>
                <button type="button" class="btn btn-primary btn-sm" data-cs-add="${s.id}">${s.base_price_inr === 0 ? "Book Free Call" : "+ Add to Cart"}</button>
              </div>
            </article>
          `;
        })
        .join("")
    : `<div class="card" style="grid-column:1/-1;text-align:center;padding:40px;">
        <h3>No matching services found</h3>
        <p class="muted" style="margin:6px 0 14px;">Try clearing your filters or book a free 30-min discovery call to request a custom scope.</p>
        <button type="button" class="btn btn-primary btn-sm" id="cs-clear-filters-btn">Show All Services</button>
      </div>`;

  const couponsHtml = (data.coupons || []).length
    ? `
      <div class="cs-coupon-strip">
        <b>Active Offers:</b>
        ${data.coupons
          .map(
            (c) => `<button type="button" class="cs-coupon-pill" data-cs-coupon="${esc(c.code)}" title="${esc(c.description)}">🏷 ${esc(c.code)} — ${c.discount_type === "PERCENT" ? `${c.discount_value}% OFF` : `₹${c.discount_value} OFF`}</button>`
          )
          .join("")}
        <span class="muted" style="margin-left:auto;">Click a code to apply at checkout</span>
      </div>
    `
    : "";

  container.innerHTML = `
    <section class="cs-hero">
      <div>
        <span class="cs-hero-eyebrow">One Portal · Finance + Costing + Engineering</span>
        <h1>${esc(data.settings.store_name)}</h1>
        <p>${esc(data.settings.tagline)}</p>
        <form class="cs-hero-search" id="cs-search-form">
          <input id="cs-search-input" type="text" placeholder="Search GST, audit, cost sheet, virtual CFO, web app, Tally API, AI OCR..." value="${esc(csState.filters.search)}" />
          <button type="submit" class="btn btn-primary btn-sm">Search</button>
        </form>
        <div class="cs-trust-row">
          <span>✓ Qualified CA &amp; CMA Partner</span>
          <span>✓ Senior Software Engineer</span>
          <span>✓ Transparent Fixed &amp; Retainer Pricing</span>
          <span>✓ GST-Ready Tax Invoice</span>
        </div>
      </div>
      <div class="cs-partner-panel">
        <div class="cs-partner-row">
          <div class="cs-partner-icon">📊</div>
          <div><b>CA &amp; CMA Practice</b><div style="color:#cbd5e1;">Audit, Costing, CAS-4, Virtual CFO, GST, TDS &amp; ROC</div></div>
        </div>
        <div class="cs-partner-row">
          <div class="cs-partner-icon">💻</div>
          <div><b>Software Engineering</b><div style="color:#cbd5e1;">SaaS/Web Apps, Mobile, Tally/ERP APIs, AI &amp; Cloud</div></div>
        </div>
        <div class="cs-partner-row">
          <div class="cs-partner-icon">🚀</div>
          <div><b>Joint Transformation</b><div style="color:#cbd5e1;">Finance controls + custom automation built together</div></div>
        </div>
        <button type="button" class="btn btn-sm" style="background:#fff;color:#1e1b4b;border:none;margin-top:4px;" id="cs-hero-discovery-btn">Book Free 30-Min Discovery Call →</button>
      </div>
    </section>

    ${couponsHtml}

    <div class="between">
      <div class="cs-practice-tabs">
        ${[
          ["ALL", "All Services", counts.ALL],
          ["CA_CMA", "CA & CMA Advisory", counts.CA_CMA],
          ["SOFTWARE", "Software & Tech", counts.SOFTWARE],
          ["JOINT", "Joint FinTech Suites", counts.JOINT],
        ]
          .map(
            ([val, lbl, cnt]) => `
            <button type="button" class="cs-practice-btn ${csState.filters.practice_area === val ? "active" : ""}" data-cs-practice="${val}">
              ${esc(lbl)} <span class="cs-count-pill">${cnt || 0}</span>
            </button>
          `
          )
          .join("")}
      </div>
      <div class="row-gap">
        <select id="cs-billing-filter" class="btn btn-sm" style="font-weight:500;">
          <option value="">All Pricing Types</option>
          <option value="FIXED" ${csState.filters.billing_model === "FIXED" ? "selected" : ""}>Fixed Project</option>
          <option value="MONTHLY_RETAINER" ${csState.filters.billing_model === "MONTHLY_RETAINER" ? "selected" : ""}>Monthly Retainer</option>
          <option value="HOURLY" ${csState.filters.billing_model === "HOURLY" ? "selected" : ""}>Hourly Advisory</option>
        </select>
        <select id="cs-sort-select" class="btn btn-sm" style="font-weight:500;">
          <option value="popular" ${csState.filters.sort === "popular" ? "selected" : ""}>Sort: Featured &amp; Popular</option>
          <option value="price_asc" ${csState.filters.sort === "price_asc" ? "selected" : ""}>Price: Low to High</option>
          <option value="price_desc" ${csState.filters.sort === "price_desc" ? "selected" : ""}>Price: High to Low</option>
          <option value="newest" ${csState.filters.sort === "newest" ? "selected" : ""}>Newest Added</option>
          <option value="title" ${csState.filters.sort === "title" ? "selected" : ""}>Name (A–Z)</option>
        </select>
      </div>
    </div>

    <div class="cs-cat-strip">
      <button type="button" class="cs-cat-chip ${!csState.filters.category ? "active" : ""}" data-cs-cat="">All Categories</button>
      ${catsForPractice
        .map(
          (c) => `<button type="button" class="cs-cat-chip ${csState.filters.category === c.slug ? "active" : ""}" data-cs-cat="${esc(c.slug)}">${esc(c.icon)} ${esc(c.name)} <span class="muted">(${c.service_count})</span></button>`
        )
        .join("")}
    </div>

    <section class="cs-grid">${cardsHtml}</section>

    <button type="button" class="cs-floating-cart" id="cs-float-cart-btn">
      🛒 Cart <span class="cs-cart-badge cs-cart-count-val">${csCartCount()}</span>
    </button>
  `;

  document.getElementById("cs-search-form").onsubmit = async (e) => {
    e.preventDefault();
    csState.filters.search = document.getElementById("cs-search-input").value;
    await csRenderStoreBody(container, isPublic);
  };
  document.getElementById("cs-billing-filter").onchange = async (e) => {
    csState.filters.billing_model = e.target.value;
    await csRenderStoreBody(container, isPublic);
  };
  document.getElementById("cs-sort-select").onchange = async (e) => {
    csState.filters.sort = e.target.value;
    await csRenderStoreBody(container, isPublic);
  };
  document.getElementById("cs-float-cart-btn").onclick = csOpenCartDrawer;
  const clearBtn = document.getElementById("cs-clear-filters-btn");
  if (clearBtn) {
    clearBtn.onclick = async () => {
      csState.filters = { practice_area: "ALL", category: "", billing_model: "", search: "", sort: "popular" };
      await csRenderStoreBody(container, isPublic);
    };
  }
  document.getElementById("cs-hero-discovery-btn").onclick = async () => {
    const disc = data.services.find((s) => s.slug === "free-discovery-consultation");
    if (disc) {
      csOpenServiceDetail(disc.id);
    } else {
      try {
        const res = await api("/api/consultancy/services/free-discovery-consultation");
        csOpenServiceDetail(res.service.id);
      } catch (err) {
        toast(err.message, true);
      }
    }
  };

  container.querySelectorAll("[data-cs-practice]").forEach((btn) => {
    btn.onclick = async () => {
      csState.filters.practice_area = btn.dataset.csPractice;
      csState.filters.category = "";
      await csRenderStoreBody(container, isPublic);
    };
  });
  container.querySelectorAll("[data-cs-cat]").forEach((btn) => {
    btn.onclick = async () => {
      csState.filters.category = btn.dataset.csCat;
      await csRenderStoreBody(container, isPublic);
    };
  });
  container.querySelectorAll("[data-cs-coupon]").forEach((btn) => {
    btn.onclick = () => {
      csState.couponCode = btn.dataset.csCoupon;
      csSaveCart();
      toast(`Promo code ${btn.dataset.csCoupon} saved! It will apply in your cart.`);
    };
  });
  container.querySelectorAll("[data-cs-detail]").forEach((btn) => {
    btn.onclick = () => csOpenServiceDetail(Number(btn.dataset.csDetail));
  });
  container.querySelectorAll("[data-cs-add]").forEach((btn) => {
    btn.onclick = () => {
      const svc = data.services.find((x) => x.id === Number(btn.dataset.csAdd));
      if (svc) csAddToCart(svc, null, 1, svc.base_price_inr === 0);
    };
  });
}

/* ==================== SERVICE DETAIL MODAL ==================== */
async function csOpenServiceDetail(serviceId) {
  let payload;
  try {
    payload = await api(`/api/consultancy/services/${serviceId}`);
  } catch (err) {
    return toast(err.message, true);
  }
  const s = payload.service;
  const tiers = Array.isArray(s.tiers) && s.tiers.length ? s.tiers : [];
  let selectedTier = tiers[0] || null;
  let qty = 1;

  const renderInner = () => {
    const unitPrice = selectedTier ? Number(selectedTier.price_inr) : Number(s.base_price_inr);
    const mrp = selectedTier ? Number(selectedTier.mrp_price_inr || 0) : Number(s.mrp_price_inr || 0);
    const days = selectedTier ? Number(selectedTier.turnaround_days || s.turnaround_days) : s.turnaround_days;
    const total = unitPrice * qty;

    openModal(
      s.title,
      `
        <div class="stack-md">
          <div class="between">
            <div class="row-gap">
              ${csPracticeBadge(s.practice_area)}
              <span class="badge badge-neutral">${esc(s.category_icon)} ${esc(s.category_name || "")}</span>
              <span class="badge badge-neutral">SAC ${esc(s.sac_code)} · GST ${s.gst_rate_pct}%</span>
            </div>
            <span class="muted">Lead: <b>${esc(s.lead_partner)}</b></span>
          </div>

          <p style="margin:0;color:var(--muted);font-size:14px;">${esc(s.description)}</p>

          ${
            tiers.length
              ? `
              <div>
                <h4 style="margin:0 0 8px;">Choose Your Package</h4>
                <div class="cs-tier-grid">
                  ${tiers
                    .map(
                      (t) => `
                      <button type="button" class="cs-tier-card ${selectedTier && selectedTier.code === t.code ? "selected" : ""}" data-tier-pick="${esc(t.code)}">
                        <div class="between">
                          <b>${esc(t.name)}</b>
                          <span class="muted" style="font-size:11px;">~${t.turnaround_days || s.turnaround_days}d</span>
                        </div>
                        <div style="font-size:19px;font-weight:800;margin-top:4px;color:var(--primary);">${csInr(t.price_inr)}</div>
                        ${t.mrp_price_inr && t.mrp_price_inr > t.price_inr ? `<div class="cs-mrp">${csInr(t.mrp_price_inr)}</div>` : ""}
                        <ul>${(t.features || []).map((f) => `<li>${esc(f)}</li>`).join("")}</ul>
                      </button>
                    `
                    )
                    .join("")}
                </div>
              </div>
            `
              : ""
          }

          <div class="grid-2">
            <div class="card" style="background:var(--surface-alt);">
              <h4 style="margin:0 0 8px;">What You Get (Deliverables)</h4>
              <ul style="margin:0;padding-left:18px;font-size:13px;" class="stack-sm">
                ${(s.deliverables || []).map((d) => `<li>${esc(d)}</li>`).join("")}
              </ul>
            </div>
            <div class="card" style="background:var(--surface-alt);">
              <h4 style="margin:0 0 8px;">Inputs / Documents Needed</h4>
              <ul style="margin:0;padding-left:18px;font-size:13px;" class="stack-sm">
                ${(s.required_docs || []).map((d) => `<li>${esc(d)}</li>`).join("")}
              </ul>
            </div>
          </div>

          <div class="card" style="background:var(--surface-alt);border-color:var(--primary);">
            <div class="between">
              <div>
                <div style="font-size:24px;font-weight:800;">${csInr(total)} <span class="muted" style="font-size:12px;font-weight:500;">${unitPrice > 0 ? `+ ${s.gst_rate_pct}% GST · ${csBillingLabel(s.billing_model)}` : "No charge"}</span></div>
                <div class="muted" style="font-size:12px;">${mrp > unitPrice ? `MRP ${csInr(mrp * qty)} · ` : ""}Estimated turnaround: ~${days} day${days === 1 ? "" : "s"} · SKU: <code>${esc(s.sku)}</code></div>
              </div>
              <div class="row-gap">
                <div class="cs-qty-stepper">
                  <button type="button" id="cs-det-minus">−</button>
                  <span>${qty}</span>
                  <button type="button" id="cs-det-plus">+</button>
                </div>
                <button type="button" class="btn" id="cs-det-add">Add to Cart</button>
                <button type="button" class="btn btn-primary" id="cs-det-buy">Book Now</button>
              </div>
            </div>
          </div>

          ${
            (payload.related || []).length
              ? `
              <div>
                <h4 style="margin:0 0 8px;">Frequently Paired Services</h4>
                <div class="grid-3">
                  ${payload.related
                    .map(
                      (r) => `
                      <div class="card" style="padding:12px;cursor:pointer;" data-cs-rel="${r.id}">
                        <div class="muted" style="font-size:11px;">${esc(r.category_name || "")}</div>
                        <div style="font-weight:700;font-size:13px;margin:4px 0;">${esc(r.title)}</div>
                        <div style="font-weight:800;color:var(--primary);">${csInr(r.base_price_inr)}</div>
                      </div>
                    `
                    )
                    .join("")}
                </div>
              </div>
            `
              : ""
          }
        </div>
      `,
      true
    );

    const body = document.getElementById("modal-body");
    body.querySelectorAll("[data-tier-pick]").forEach((btn) => {
      btn.onclick = () => {
        selectedTier = tiers.find((t) => String(t.code) === btn.dataset.tierPick) || selectedTier;
        renderInner();
      };
    });
    document.getElementById("cs-det-minus").onclick = () => {
      qty = Math.max(1, qty - 1);
      renderInner();
    };
    document.getElementById("cs-det-plus").onclick = () => {
      qty = Math.min(50, qty + 1);
      renderInner();
    };
    document.getElementById("cs-det-add").onclick = () => {
      csAddToCart(s, selectedTier ? selectedTier.code : null, qty, false);
      closeModal();
    };
    document.getElementById("cs-det-buy").onclick = () => {
      csAddToCart(s, selectedTier ? selectedTier.code : null, qty, false);
      closeModal();
      csOpenCheckoutModal();
    };
    body.querySelectorAll("[data-cs-rel]").forEach((el) => {
      el.onclick = () => csOpenServiceDetail(Number(el.dataset.csRel));
    });
  };

  renderInner();
}

/* ==================== CART SLIDE-OVER DRAWER ==================== */
function csCloseCartDrawer() {
  const existing = document.getElementById("cs-cart-drawer-root");
  if (existing) existing.remove();
}

async function csRefreshQuote() {
  if (!csState.cart.length) {
    csState.quote = null;
    return null;
  }
  const quote = await api("/api/consultancy/cart/quote", {
    method: "POST",
    body: JSON.stringify({
      items: csState.cart.map((c) => ({
        service_id: c.service_id,
        tier_code: c.tier_code || null,
        quantity: c.quantity,
      })),
      coupon_code: csState.couponCode || null,
      billing_state: csState.billingState || "West Bengal",
    }),
  });
  csState.quote = quote;
  return quote;
}

async function csOpenCartDrawer() {
  csCloseCartDrawer();
  const statesList =
    csState.catalog?.settings?.indian_states || ["West Bengal", "Maharashtra", "Delhi", "Karnataka", "Tamil Nadu", "Gujarat", "Telangana", "Uttar Pradesh"];

  const root = document.createElement("div");
  root.id = "cs-cart-drawer-root";
  root.className = "cs-drawer-backdrop";
  root.innerHTML = `
    <div class="cs-drawer">
      <div class="cs-drawer-head">
        <div>
          <h3 style="margin:0;">Your Service Cart (<span class="cs-cart-count-val">${csCartCount()}</span>)</h3>
          <div class="muted" style="font-size:11px;">Mix CA, CMA &amp; Software services in one booking</div>
        </div>
        <button type="button" class="btn btn-icon" id="cs-drawer-close">&times;</button>
      </div>
      <div class="cs-drawer-body" id="cs-drawer-body"></div>
      <div class="cs-drawer-foot" id="cs-drawer-foot"></div>
    </div>
  `;
  document.body.appendChild(root);
  root.onclick = (e) => {
    if (e.target === root) csCloseCartDrawer();
  };
  document.getElementById("cs-drawer-close").onclick = csCloseCartDrawer;

  const paintDrawer = async () => {
    const body = document.getElementById("cs-drawer-body");
    const foot = document.getElementById("cs-drawer-foot");
    if (!body || !foot) return;

    if (!csState.cart.length) {
      body.innerHTML = `<div class="card" style="text-align:center;padding:30px;">
        <div style="font-size:32px;margin-bottom:8px;">🛒</div>
        <b>Your cart is empty</b>
        <p class="muted" style="margin:6px 0 0;">Browse CA, CMA, or Software Engineering services and add packages to book together.</p>
      </div>`;
      foot.innerHTML = `<button type="button" class="btn btn-primary btn-full" id="cs-empty-close">Continue Browsing</button>`;
      document.getElementById("cs-empty-close").onclick = csCloseCartDrawer;
      return;
    }

    let q;
    try {
      q = await csRefreshQuote();
    } catch (err) {
      body.innerHTML = `<div class="notice-box notice-danger">${esc(err.message)}</div>`;
      return;
    }

    body.innerHTML = q.items
      .map(
        (it, idx) => `
        <div class="cs-cart-item">
          <div class="between" style="align-items:flex-start;">
            <div>
              <div style="font-weight:700;font-size:13px;">${esc(it.service_title)}</div>
              <div class="muted" style="font-size:11px;">${it.tier_name ? `${esc(it.tier_name)} · ` : ""}SAC ${esc(it.sac_code)} · GST ${it.gst_rate_pct}%</div>
            </div>
            <button type="button" class="btn btn-sm" style="padding:2px 7px;" data-cs-rm="${idx}" title="Remove">&times;</button>
          </div>
          <div class="between">
            <div class="cs-qty-stepper">
              <button type="button" data-cs-dec="${idx}">−</button>
              <span>${it.quantity}</span>
              <button type="button" data-cs-inc="${idx}">+</button>
            </div>
            <div style="font-weight:800;">${csInrExact(it.line_total_inr)}</div>
          </div>
        </div>
      `
      )
      .join("");

    foot.innerHTML = `
      <div class="field">
        <label>Promo Coupon Code</label>
        <div class="row-gap">
          <input id="cs-cart-coupon" type="text" placeholder="e.g. WELCOME10" value="${esc(csState.couponCode)}" style="flex:1;text-transform:uppercase;" />
          <button type="button" class="btn btn-sm" id="cs-apply-coupon-btn">Apply</button>
        </div>
        ${q.coupon_error ? `<small style="color:var(--danger);">${esc(q.coupon_error)}</small>` : q.coupon_code ? `<small style="color:var(--success);">✓ Applied ${esc(q.coupon_code)} — ${esc(q.coupon_description || "")}</small>` : ""}
      </div>
      <div class="field">
        <label>Place of Supply (for GST calculation)</label>
        <select id="cs-cart-state">
          ${statesList.map((st) => `<option value="${esc(st)}" ${csState.billingState === st ? "selected" : ""}>${esc(st)}</option>`).join("")}
        </select>
      </div>
      <div class="stack-sm">
        <div class="cs-summary-line"><span>Subtotal</span><span>${csInrExact(q.subtotal_inr)}</span></div>
        ${q.discount_inr > 0 ? `<div class="cs-summary-line" style="color:var(--success);"><span>Discount (${esc(q.coupon_code)})</span><span>−${csInrExact(q.discount_inr)}</span></div>` : ""}
        ${
          q.is_intra_state
            ? `<div class="cs-summary-line"><span>CGST (Intra-state)</span><span>${csInrExact(q.cgst_inr)}</span></div>
               <div class="cs-summary-line"><span>SGST (Intra-state)</span><span>${csInrExact(q.sgst_inr)}</span></div>`
            : `<div class="cs-summary-line"><span>IGST (Inter-state)</span><span>${csInrExact(q.igst_inr)}</span></div>`
        }
        <div class="cs-summary-total"><span>Total Payable</span><span>${csInrExact(q.total_inr)}</span></div>
      </div>
      <button type="button" class="btn btn-primary btn-full" id="cs-proceed-checkout-btn">Proceed to Checkout →</button>
    `;

    body.querySelectorAll("[data-cs-rm]").forEach((btn) => {
      btn.onclick = () => {
        csState.cart.splice(Number(btn.dataset.csRm), 1);
        csSaveCart();
        paintDrawer();
      };
    });
    body.querySelectorAll("[data-cs-dec]").forEach((btn) => {
      btn.onclick = () => {
        const i = Number(btn.dataset.csDec);
        csState.cart[i].quantity = Math.max(1, csState.cart[i].quantity - 1);
        csSaveCart();
        paintDrawer();
      };
    });
    body.querySelectorAll("[data-cs-inc]").forEach((btn) => {
      btn.onclick = () => {
        const i = Number(btn.dataset.csInc);
        csState.cart[i].quantity = Math.min(50, csState.cart[i].quantity + 1);
        csSaveCart();
        paintDrawer();
      };
    });
    document.getElementById("cs-apply-coupon-btn").onclick = () => {
      csState.couponCode = document.getElementById("cs-cart-coupon").value.trim().toUpperCase();
      csSaveCart();
      paintDrawer();
    };
    document.getElementById("cs-cart-state").onchange = (e) => {
      csState.billingState = e.target.value;
      csSaveCart();
      paintDrawer();
    };
    document.getElementById("cs-proceed-checkout-btn").onclick = () => {
      csCloseCartDrawer();
      csOpenCheckoutModal();
    };
  };

  await paintDrawer();
}

/* ==================== CHECKOUT MODAL ==================== */
async function csOpenCheckoutModal() {
  if (!csState.cart.length) return toast("Add at least one service to checkout.", true);
  let q;
  try {
    q = await csRefreshQuote();
  } catch (err) {
    return toast(err.message, true);
  }
  const cfg = csState.catalog?.settings || {};
  const statesList = cfg.indian_states || ["West Bengal", "Maharashtra", "Delhi", "Karnataka", "Tamil Nadu", "Gujarat"];
  const slots = cfg.time_slots || ["10:00 AM - 11:00 AM", "02:30 PM - 03:30 PM", "04:00 PM - 05:00 PM"];
  const isFree = q.total_inr === 0;
  const userName = state.user?.full_name || "";
  const userEmail = state.user?.email || "";
  const orgName = state.user?.organization_name && state.user.role !== "SUPER_ADMIN" ? state.user.organization_name : "";
  const tomorrow = new Date(Date.now() + 86400000).toISOString().slice(0, 10);

  openModal(
    "Complete Your Consultancy Booking",
    `
      <form id="cs-checkout-form" class="split-drawer">
        <div class="stack-md">
          <div class="grid-2">
            <div class="field"><label>Full Name *</label><input id="ck-name" required value="${esc(userName)}" placeholder="Your name" /></div>
            <div class="field"><label>Email Address *</label><input id="ck-email" type="email" required value="${esc(userEmail)}" placeholder="you@company.com" /></div>
          </div>
          <div class="grid-2">
            <div class="field"><label>Phone / WhatsApp *</label><input id="ck-phone" required placeholder="+91 98XXXXXXXX" /></div>
            <div class="field"><label>Company / Firm Name</label><input id="ck-company" value="${esc(orgName)}" placeholder="Optional" /></div>
          </div>
          <div class="grid-2">
            <div class="field"><label>Place of Supply (State) *</label>
              <select id="ck-state">${statesList.map((st) => `<option value="${esc(st)}" ${csState.billingState === st ? "selected" : ""}>${esc(st)}</option>`).join("")}</select>
            </div>
            <div class="field"><label>GSTIN (for Tax Invoice ITC)</label><input id="ck-gstin" placeholder="Optional 15-char GSTIN" maxlength="20" style="text-transform:uppercase;" /></div>
          </div>
          <div class="field"><label>Billing Address</label><input id="ck-address" placeholder="Street, City, PIN" /></div>
          <div class="grid-2">
            <div class="field"><label>Preferred Kick-off / Call Date</label><input id="ck-date" type="date" value="${tomorrow}" /></div>
            <div class="field"><label>Preferred Time Slot</label>
              <select id="ck-slot">${slots.map((sl) => `<option value="${esc(sl)}">${esc(sl)}</option>`).join("")}</select>
            </div>
          </div>
          <div class="field"><label>Project Brief / Specific Requirements</label><textarea id="ck-brief" rows="3" placeholder="Tell us briefly about your business, entity count, deadline, or tech requirements..."></textarea></div>

          ${
            isFree
              ? `<div class="notice-box notice-ok"><b>Free Consultation:</b> No payment required. Your booking will be confirmed immediately!</div>`
              : `
              <div class="card" style="background:var(--surface-alt);">
                <h4 style="margin:0 0 8px;">Payment Preference</h4>
                <div class="stack-sm">
                  <label class="checklist-item" style="cursor:pointer;">
                    <input type="radio" name="ck_pay" value="INVOICE_BANK" checked />
                    <span><b>Request Tax Invoice / Bank Transfer / UPI</b> — Confirm booking now, pay after reviewing official invoice</span>
                  </label>
                  <label class="checklist-item" style="cursor:pointer;">
                    <input type="radio" name="ck_pay" value="ONLINE_DEMO" />
                    <span><b>Instant Online Confirmation (UPI / Ref / Sandbox)</b> — Enter UTR/ref below or leave blank for sandbox confirmation</span>
                  </label>
                </div>
                <div class="field" style="margin-top:8px;">
                  <label>UPI / Payment Reference (Optional)</label>
                  <input id="ck-pay-ref" placeholder="e.g. UPI Ref / Razorpay ID" />
                </div>
              </div>
            `
          }
        </div>

        <div class="card" style="background:var(--surface-alt);">
          <h4 style="margin:0 0 10px;">Order Summary</h4>
          <div class="stack-sm" style="margin-bottom:12px;">
            ${q.items
              .map(
                (it) => `<div class="cs-summary-line"><span>${esc(it.service_title)}${it.tier_name ? ` (${esc(it.tier_name)})` : ""} × ${it.quantity}</span><b>${csInrExact(it.line_total_inr)}</b></div>`
              )
              .join("")}
          </div>
          <div class="stack-sm" style="border-top:1px solid var(--border);padding-top:10px;">
            <div class="cs-summary-line"><span>Subtotal</span><span>${csInrExact(q.subtotal_inr)}</span></div>
            ${q.discount_inr > 0 ? `<div class="cs-summary-line" style="color:var(--success);"><span>Coupon (${esc(q.coupon_code)})</span><span>−${csInrExact(q.discount_inr)}</span></div>` : ""}
            <div class="cs-summary-line"><span>Taxable Value</span><span id="ck-sum-taxable">${csInrExact(q.taxable_inr)}</span></div>
            <div class="cs-summary-line"><span id="ck-sum-tax-label">${q.is_intra_state ? "CGST + SGST" : "IGST"}</span><span id="ck-sum-tax">${csInrExact(q.total_gst_inr)}</span></div>
            <div class="cs-summary-total"><span>Total Payable</span><span id="ck-sum-total">${csInrExact(q.total_inr)}</span></div>
          </div>
          <button type="submit" class="btn btn-primary btn-full" style="margin-top:14px;">${isFree ? "Confirm Free Booking" : "Place Booking Order"}</button>
          <p class="muted" style="font-size:11px;margin-top:8px;">You will receive a unique booking reference and a printable GST-ready Tax Invoice immediately.</p>
        </div>
      </form>
    `,
    true
  );

  document.getElementById("ck-state").onchange = async (e) => {
    csState.billingState = e.target.value;
    csSaveCart();
    try {
      const updated = await csRefreshQuote();
      if (updated) {
        q = updated;
        document.getElementById("ck-sum-taxable").textContent = csInrExact(updated.taxable_inr);
        document.getElementById("ck-sum-tax-label").textContent = updated.is_intra_state ? "CGST + SGST" : "IGST";
        document.getElementById("ck-sum-tax").textContent = csInrExact(updated.total_gst_inr);
        document.getElementById("ck-sum-total").textContent = csInrExact(updated.total_inr);
      }
    } catch (err) {
      toast(err.message, true);
    }
  };

  document.getElementById("cs-checkout-form").onsubmit = async (e) => {
    e.preventDefault();
    const payMethod = isFree ? "DISCOVERY_FREE" : (document.querySelector('input[name="ck_pay"]:checked')?.value || "INVOICE_BANK");
    const payRef = document.getElementById("ck-pay-ref")?.value.trim() || null;
    try {
      const order = await api("/api/consultancy/orders", {
        method: "POST",
        body: JSON.stringify({
          items: csState.cart.map((c) => ({
            service_id: c.service_id,
            tier_code: c.tier_code || null,
            quantity: c.quantity,
          })),
          coupon_code: q.coupon_code || null,
          customer_name: document.getElementById("ck-name").value.trim(),
          customer_email: document.getElementById("ck-email").value.trim(),
          customer_phone: document.getElementById("ck-phone").value.trim(),
          company_name: document.getElementById("ck-company").value.trim() || null,
          gstin: document.getElementById("ck-gstin").value.trim() || null,
          billing_state: document.getElementById("ck-state").value,
          billing_address: document.getElementById("ck-address").value.trim() || null,
          preferred_date: document.getElementById("ck-date").value || null,
          preferred_slot: document.getElementById("ck-slot").value || null,
          project_brief: document.getElementById("ck-brief").value.trim() || null,
          payment_method: payMethod,
          payment_ref: payRef,
        }),
      });
      csState.cart = [];
      csState.couponCode = "";
      csSaveCart();
      toast(`Booking ${order.order_ref} confirmed!`);
      csShowOrderConfirmation(order);
    } catch (err) {
      toast(err.message, true);
    }
  };
}

function csShowOrderConfirmation(order) {
  const invUrl = `/api/consultancy/orders/${encodeURIComponent(order.order_ref)}/invoice?email=${encodeURIComponent(order.customer_email)}`;
  openModal(
    `Booking Confirmed — ${order.order_ref}`,
    `
      <div class="stack-md" style="text-align:center;padding:8px 0;">
        <div style="font-size:44px;">✅</div>
        <h2 style="margin:0;">Thank you, ${esc(order.customer_name)}!</h2>
        <p class="muted">Your consultancy order has been logged with booking reference <b><code>${esc(order.order_ref)}</code></b>.</p>
        <div class="card" style="text-align:left;background:var(--surface-alt);">
          <div class="grid-2" style="font-size:13px;">
            <div><b>Assigned Partner:</b> ${esc(order.assigned_partner || "Assigning shortly")}</div>
            <div><b>Order Status:</b> ${csOrderStatusBadge(order.order_status)}</div>
            <div><b>Payment Status:</b> ${csPayStatusBadge(order.payment_status)}</div>
            <div><b>Total Amount:</b> <b>${csInrExact(order.total_inr)}</b></div>
            <div><b>Preferred Call:</b> ${esc(order.preferred_date || "Flexible")} ${esc(order.preferred_slot || "")}</div>
            <div><b>Email:</b> ${esc(order.customer_email)}</div>
          </div>
        </div>
        <div class="row-gap" style="justify-content:center;">
          <a class="btn btn-primary" href="${invUrl}" target="_blank" rel="noopener">View / Print Tax Invoice</a>
          <button type="button" class="btn" id="cs-conf-track-btn">Track Order Status</button>
          <button type="button" class="btn" onclick="closeModal()">Done</button>
        </div>
      </div>
    `
  );
  document.getElementById("cs-conf-track-btn").onclick = () => csRenderOrderDetailModal(order, false);
}

/* ==================== ORDER TRACKER & MY BOOKINGS ==================== */
function csRenderOrderStepper(status) {
  if (status === "CANCELLED") return `<div class="notice-box notice-danger">This order has been cancelled.</div>`;
  const steps = [
    ["PENDING_CONFIRMATION", "1. Received"],
    ["CONFIRMED", "2. Confirmed"],
    ["IN_PROGRESS", "3. In Progress"],
    ["COMPLETED", "4. Completed"],
  ];
  const idxMap = { PENDING_CONFIRMATION: 0, CONFIRMED: 1, AWAITING_DOCS: 2, IN_PROGRESS: 2, COMPLETED: 3 };
  const cur = idxMap[status] ?? 0;
  return `<div class="cs-stepper">${steps
    .map(([, lbl], i) => `<div class="cs-step ${i < cur ? "done" : i === cur ? "current" : ""}">${lbl}</div>`)
    .join("")}</div>`;
}

function csRenderOrderDetailModal(order, isAdmin = false) {
  const invUrl = `/api/consultancy/orders/${encodeURIComponent(order.order_ref)}/invoice?email=${encodeURIComponent(order.customer_email)}`;
  openModal(
    `Booking ${order.order_ref}`,
    `
      <div class="stack-md">
        ${csRenderOrderStepper(order.order_status)}
        <div class="between">
          <div class="row-gap">${csOrderStatusBadge(order.order_status)} ${csPayStatusBadge(order.payment_status)}</div>
          <a class="btn btn-sm btn-primary" href="${invUrl}" target="_blank" rel="noopener">Print Tax Invoice</a>
        </div>
        <div class="grid-2 card" style="background:var(--surface-alt);font-size:13px;">
          <div><b>Client:</b> ${esc(order.customer_name)} ${order.company_name ? `(${esc(order.company_name)})` : ""}</div>
          <div><b>Partner:</b> ${esc(order.assigned_partner || "Unassigned")}</div>
          <div><b>Contact:</b> ${esc(order.customer_email)} · ${esc(order.customer_phone)}</div>
          <div><b>Preferred Slot:</b> ${esc(order.preferred_date || "TBD")} ${esc(order.preferred_slot || "")}</div>
          ${order.meeting_link ? `<div style="grid-column:1/-1;"><b>Meeting Link:</b> <a href="${esc(order.meeting_link)}" target="_blank" rel="noopener">${esc(order.meeting_link)}</a></div>` : ""}
          ${order.project_brief ? `<div style="grid-column:1/-1;"><b>Brief:</b> ${esc(order.project_brief)}</div>` : ""}
        </div>
        <div class="table-wrap">
          <table class="table-compact">
            <thead><tr><th>Service</th><th>SAC</th><th>Qty</th><th>Rate</th><th>GST</th><th>Total</th></tr></thead>
            <tbody>
              ${(order.items || [])
                .map(
                  (it) => `<tr>
                    <td><b>${esc(it.service_title)}</b>${it.tier_name ? `<div class="muted">${esc(it.tier_name)}</div>` : ""}</td>
                    <td>${esc(it.sac_code)}</td>
                    <td>${it.quantity}</td>
                    <td>${csInrExact(it.unit_price_inr)}</td>
                    <td>${it.gst_rate_pct}% (${csInrExact(it.gst_amount_inr)})</td>
                    <td><b>${csInrExact(it.line_total_inr)}</b></td>
                  </tr>`
                )
                .join("")}
            </tbody>
          </table>
        </div>
        <div class="between" style="font-size:13px;">
          <span class="muted">Subtotal ${csInrExact(order.subtotal_inr)} ${order.discount_inr > 0 ? `− Discount ${csInrExact(order.discount_inr)}` : ""} + GST ${csInrExact(order.cgst_inr + order.sgst_inr + order.igst_inr)}</span>
          <b style="font-size:16px;">Total: ${csInrExact(order.total_inr)}</b>
        </div>
        <div>
          <h4 style="margin:0 0 6px;">Progress Timeline</h4>
          <div class="cs-timeline">
            ${(order.events || [])
              .map(
                (ev) => `<div class="cs-timeline-item">
                  <div class="between"><b>${esc(ev.status.replace(/_/g, " "))}</b><span class="muted" style="font-size:11px;">${esc(ev.created_by_name)} · ${ev.created_at ? new Date(ev.created_at).toLocaleString() : ""}</span></div>
                  <div>${esc(ev.note)}</div>
                </div>`
              )
              .join("")}
          </div>
        </div>
      </div>
    `,
    isAdmin
  );
}

function csOpenTrackOrderModal() {
  openModal(
    "Track Consultancy Booking",
    `
      <form id="cs-track-form" class="stack-md">
        <p class="muted">Enter your booking reference (e.g. <code>CS-2026-0001</code>) and the email used during checkout.</p>
        <div class="field"><label>Booking Reference</label><input id="tr-ref" required placeholder="CS-2026-0001" style="text-transform:uppercase;" /></div>
        <div class="field"><label>Booking Email</label><input id="tr-email" type="email" required value="${esc(state.user?.email || "")}" placeholder="you@company.com" /></div>
        <button type="submit" class="btn btn-primary btn-full">Lookup Booking &amp; Invoice</button>
      </form>
    `
  );
  document.getElementById("cs-track-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      const ref = document.getElementById("tr-ref").value.trim().toUpperCase();
      const email = document.getElementById("tr-email").value.trim();
      const order = await api(`/api/consultancy/orders/track?order_ref=${encodeURIComponent(ref)}&email=${encodeURIComponent(email)}`);
      csRenderOrderDetailModal(order, false);
    } catch (err) {
      toast(err.message, true);
    }
  };
}

async function renderMyConsultancyOrders() {
  document.getElementById("page-title").textContent = "My Consultancy Bookings";
  document.getElementById("page-subtitle").textContent = "Track engagements, meeting links, status updates, and tax invoices.";
  document.getElementById("topbar-actions").innerHTML = `<button type="button" class="btn btn-primary btn-sm" id="cs-go-store-btn">+ Book New Service</button>`;
  document.getElementById("cs-go-store-btn").onclick = async () => {
    state.view = "storefront";
    renderNav();
    await renderCurrentView();
  };

  const vc = document.getElementById("view-container");
  try {
    const orders = await api("/api/consultancy/my-orders");
    if (!orders.length) {
      vc.innerHTML = `<div class="card" style="text-align:center;padding:40px;">
        <h3>No consultancy bookings yet</h3>
        <p class="muted" style="margin:6px 0 14px;">Explore CA, CMA, tax, audit, and software engineering services.</p>
        <button type="button" class="btn btn-primary" id="cs-empty-book-btn">Browse Service Catalog</button>
      </div>`;
      document.getElementById("cs-empty-book-btn").onclick = async () => {
        state.view = "storefront";
        renderNav();
        await renderCurrentView();
      };
      return;
    }
    vc.innerHTML = `<div class="card table-wrap">
      <table>
        <thead><tr><th>Ref</th><th>Services</th><th>Total</th><th>Order Status</th><th>Payment</th><th>Partner</th><th>Actions</th></tr></thead>
        <tbody>
          ${orders
            .map(
              (o) => `<tr>
                <td><b><code>${esc(o.order_ref)}</code></b><div class="muted" style="font-size:11px;">${o.created_at ? new Date(o.created_at).toLocaleDateString() : ""}</div></td>
                <td>${(o.items || []).map((i) => esc(i.service_title)).join(", ")}</td>
                <td><b>${csInrExact(o.total_inr)}</b></td>
                <td>${csOrderStatusBadge(o.order_status)}</td>
                <td>${csPayStatusBadge(o.payment_status)}</td>
                <td>${esc(o.assigned_partner || "—")}</td>
                <td class="row-gap">
                  <button type="button" class="btn btn-sm" data-my-ord="${o.id}">View</button>
                  <a class="btn btn-sm" href="/api/consultancy/orders/${encodeURIComponent(o.order_ref)}/invoice?email=${encodeURIComponent(o.customer_email)}" target="_blank" rel="noopener">Invoice</a>
                </td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    </div>`;
    vc.querySelectorAll("[data-my-ord]").forEach((b) => {
      b.onclick = () => {
        const o = orders.find((x) => x.id === Number(b.dataset.myOrd));
        if (o) csRenderOrderDetailModal(o, false);
      };
    });
  } catch (err) {
    vc.innerHTML = `<div class="card"><div class="notice-box notice-danger">${esc(err.message)}</div></div>`;
  }
}

/* ==================== SUPER ADMIN CONSOLE ==================== */
async function renderConsultancyAdmin() {
  document.getElementById("page-title").textContent = "Consultancy Store & Orders Admin";
  document.getElementById("page-subtitle").textContent = "Manage your CA, CMA & Software Engineering catalog, pricing tiers, coupons, and client bookings.";
  document.getElementById("topbar-actions").innerHTML = `
    <button type="button" class="btn btn-sm" id="cs-adm-preview-btn">View Live Storefront</button>
    <button type="button" class="btn btn-primary btn-sm" id="cs-adm-new-svc-btn">+ Add Service</button>
  `;
  document.getElementById("cs-adm-preview-btn").onclick = async () => {
    state.view = "storefront";
    renderNav();
    await renderCurrentView();
  };
  document.getElementById("cs-adm-new-svc-btn").onclick = () => csOpenServiceEditorModal(null);

  const vc = document.getElementById("view-container");
  const tabs = [
    ["overview", "Overview & Analytics"],
    ["orders", "Orders & Bookings"],
    ["services", "Service Catalog"],
    ["categories", "Categories"],
    ["coupons", "Coupons & Offers"],
    ["settings", "Store & Invoice Settings"],
  ];

  vc.innerHTML = `
    <div class="cs-admin-tabs">
      ${tabs.map(([id, lbl]) => `<button type="button" class="btn btn-sm ${csState.adminTab === id ? "btn-primary" : ""}" data-cs-atab="${id}">${esc(lbl)}</button>`).join("")}
    </div>
    <div id="cs-admin-panel" class="stack-md"><div class="card muted">Loading...</div></div>
  `;

  vc.querySelectorAll("[data-cs-atab]").forEach((btn) => {
    btn.onclick = () => {
      csState.adminTab = btn.dataset.csAtab;
      renderConsultancyAdmin();
    };
  });

  const panel = document.getElementById("cs-admin-panel");
  try {
    if (csState.adminTab === "overview") return await csAdminOverview(panel);
    if (csState.adminTab === "orders") return await csAdminOrders(panel);
    if (csState.adminTab === "services") return await csAdminServices(panel);
    if (csState.adminTab === "categories") return await csAdminCategories(panel);
    if (csState.adminTab === "coupons") return await csAdminCoupons(panel);
    if (csState.adminTab === "settings") return await csAdminSettings(panel);
  } catch (err) {
    panel.innerHTML = `<div class="card"><div class="notice-box notice-danger">${esc(err.message)}</div></div>`;
  }
}

async function csAdminOverview(panel) {
  const ov = await api("/api/consultancy/admin/overview");
  const maxArea = Math.max(1, ov.practice_revenue.CA_CMA, ov.practice_revenue.SOFTWARE, ov.practice_revenue.JOINT);
  panel.innerHTML = `
    <div class="kpi-grid">
      <div class="kpi-card"><div class="kpi-label">Total Bookings</div><div class="kpi-val">${ov.total_orders}</div></div>
      <div class="kpi-card" style="border-left-color:var(--warning);"><div class="kpi-label">Pending Confirmation</div><div class="kpi-val">${ov.pending_orders}</div></div>
      <div class="kpi-card" style="border-left-color:var(--info);"><div class="kpi-label">Active Engagements</div><div class="kpi-val">${ov.active_orders}</div></div>
      <div class="kpi-card" style="border-left-color:var(--success);"><div class="kpi-label">Collected Revenue</div><div class="kpi-val" style="font-size:19px;">${csInrExact(ov.collected_revenue_inr)}</div></div>
      <div class="kpi-card"><div class="kpi-label">Order Pipeline</div><div class="kpi-val" style="font-size:19px;">${csInrExact(ov.pipeline_value_inr)}</div></div>
      <div class="kpi-card"><div class="kpi-label">Live Services</div><div class="kpi-val">${ov.active_services}/${ov.total_services}</div></div>
    </div>
    <div class="analytics-grid">
      <div class="card">
        <h3 style="margin:0 0 12px;">Order Value by Practice Area</h3>
        ${[
          ["CA & CMA Practice", ov.practice_revenue.CA_CMA, ov.practice_bookings.CA_CMA, "#4f46e5"],
          ["Software & Engineering", ov.practice_revenue.SOFTWARE, ov.practice_bookings.SOFTWARE, "#0ea5e9"],
          ["Joint FinTech Suites", ov.practice_revenue.JOINT, ov.practice_bookings.JOINT, "#059669"],
        ]
          .map(
            ([lbl, rev, cnt, col]) => `
            <div class="bar-row">
              <div class="between" style="font-size:12px;"><b>${lbl}</b><span>${csInrExact(rev)} (${cnt} items)</span></div>
              <div class="bar-track"><div class="bar-fill" style="width:${Math.round((rev / maxArea) * 100)}%;background:${col};"></div></div>
            </div>`
          )
          .join("")}
      </div>
      <div class="card">
        <h3 style="margin:0 0 12px;">Top Booked Services</h3>
        <table class="table-compact">
          <thead><tr><th>Service</th><th>Practice</th><th>Price</th><th>Booked</th></tr></thead>
          <tbody>
            ${(ov.top_services || [])
              .map(
                (s) => `<tr><td><b>${esc(s.title)}</b></td><td>${csPracticeBadge(s.practice_area)}</td><td>${csInr(s.base_price_inr)}</td><td><b>${s.bookings_count}</b></td></tr>`
              )
              .join("")}
          </tbody>
        </table>
      </div>
    </div>
  `;
}

async function csAdminOrders(panel) {
  const orders = await api("/api/consultancy/admin/orders");
  csState.adminCache.orders = orders;
  panel.innerHTML = `
    <div class="card table-wrap">
      <table>
        <thead><tr><th>Ref &amp; Date</th><th>Customer</th><th>Services</th><th>Total</th><th>Order Status</th><th>Payment</th><th>Partner</th><th>Action</th></tr></thead>
        <tbody>
          ${
            orders.length
              ? orders
                  .map(
                    (o) => `<tr>
                      <td><b><code>${esc(o.order_ref)}</code></b><div class="muted" style="font-size:11px;">${o.created_at ? new Date(o.created_at).toLocaleString() : ""}</div></td>
                      <td><b>${esc(o.customer_name)}</b><div class="muted" style="font-size:11px;">${esc(o.customer_email)} · ${esc(o.customer_phone)}</div>${o.company_name ? `<div style="font-size:11px;">${esc(o.company_name)}</div>` : ""}</td>
                      <td>${(o.items || []).map((i) => `${esc(i.service_title)}${i.quantity > 1 ? ` ×${i.quantity}` : ""}`).join("<br>")}</td>
                      <td><b>${csInrExact(o.total_inr)}</b><div class="muted" style="font-size:11px;">${esc(o.payment_method)}</div></td>
                      <td>${csOrderStatusBadge(o.order_status)}</td>
                      <td>${csPayStatusBadge(o.payment_status)}</td>
                      <td>${esc(o.assigned_partner || "—")}</td>
                      <td class="row-gap">
                        <button type="button" class="btn btn-sm btn-primary" data-ord-manage="${o.id}">Manage</button>
                        <a class="btn btn-sm" href="/api/consultancy/orders/${encodeURIComponent(o.order_ref)}/invoice?email=${encodeURIComponent(o.customer_email)}" target="_blank" rel="noopener">Invoice</a>
                      </td>
                    </tr>`
                  )
                  .join("")
              : `<tr><td colspan="8" class="muted" style="text-align:center;padding:28px;">No bookings yet. Share <code>/store</code> to start receiving orders!</td></tr>`
          }
        </tbody>
      </table>
    </div>
  `;
  panel.querySelectorAll("[data-ord-manage]").forEach((btn) => {
    btn.onclick = () => {
      const ord = orders.find((x) => x.id === Number(btn.dataset.ordManage));
      if (ord) csOpenAdminOrderModal(ord);
    };
  });
}

function csOpenAdminOrderModal(o) {
  openModal(
    `Manage Booking ${o.order_ref}`,
    `
      <form id="cs-adm-ord-form" class="stack-md">
        <div class="grid-2 card" style="background:var(--surface-alt);font-size:12.5px;">
          <div><b>Client:</b> ${esc(o.customer_name)} (${esc(o.customer_email)})</div>
          <div><b>Phone:</b> ${esc(o.customer_phone)} · <b>State:</b> ${esc(o.billing_state)}</div>
          <div><b>Preferred Slot:</b> ${esc(o.preferred_date || "Flexible")} ${esc(o.preferred_slot || "")}</div>
          <div><b>Total:</b> <b>${csInrExact(o.total_inr)}</b></div>
          ${o.project_brief ? `<div style="grid-column:1/-1;"><b>Client Brief:</b> ${esc(o.project_brief)}</div>` : ""}
        </div>
        <div class="grid-3">
          <div class="field"><label>Order Status</label>
            <select id="ao-status">
              ${["PENDING_CONFIRMATION", "CONFIRMED", "AWAITING_DOCS", "IN_PROGRESS", "COMPLETED", "CANCELLED"]
                .map((s) => `<option value="${s}" ${o.order_status === s ? "selected" : ""}>${s.replace(/_/g, " ")}</option>`)
                .join("")}
            </select>
          </div>
          <div class="field"><label>Payment Status</label>
            <select id="ao-pay">
              ${["UNPAID", "INVOICE_REQUESTED", "PARTIAL", "PAID", "REFUNDED"]
                .map((s) => `<option value="${s}" ${o.payment_status === s ? "selected" : ""}>${s.replace(/_/g, " ")}</option>`)
                .join("")}
            </select>
          </div>
          <div class="field"><label>Payment Reference</label><input id="ao-pay-ref" value="${esc(o.payment_ref || "")}" placeholder="UTR / Razorpay ID" /></div>
        </div>
        <div class="grid-3">
          <div class="field"><label>Assigned Partner</label>
            <input id="ao-partner" value="${esc(o.assigned_partner || "")}" list="ao-partner-list" />
            <datalist id="ao-partner-list">
              <option value="CA & CMA Partner"></option>
              <option value="Software Engineering Partner"></option>
              <option value="Joint CA/CMA + Tech Team"></option>
            </datalist>
          </div>
          <div class="field"><label>Scheduled Call Date/Time</label><input id="ao-sched" value="${esc(o.scheduled_at || "")}" placeholder="e.g. 20 Dec, 11:30 AM IST" /></div>
          <div class="field"><label>Meeting Link (Meet/Zoom)</label><input id="ao-meet" value="${esc(o.meeting_link || "")}" placeholder="https://meet.google.com/..." /></div>
        </div>
        <div class="grid-2">
          <div class="field"><label>Timeline Update Note (Optional)</label><input id="ao-ev-note" placeholder="e.g. Shared kick-off agenda and document list" /></div>
          <div class="field"><label>Internal Notes (Private)</label><input id="ao-internal" value="${esc(o.internal_notes || "")}" placeholder="Only visible to admins" /></div>
        </div>
        <label class="row-gap" style="font-size:12px;"><input type="checkbox" id="ao-ev-vis" checked /> Show timeline update to customer on Order Tracker</label>
        <div class="row-gap">
          <button type="submit" class="btn btn-primary">Save Changes</button>
          <a class="btn" href="/api/consultancy/orders/${encodeURIComponent(o.order_ref)}/invoice?email=${encodeURIComponent(o.customer_email)}" target="_blank" rel="noopener">Open Tax Invoice</a>
        </div>
      </form>
      <div style="margin-top:16px;">
        <h4 style="margin:0 0 6px;">Order Event History</h4>
        <div class="cs-timeline">
          ${(o.events || [])
            .map(
              (ev) => `<div class="cs-timeline-item">
                <div class="between"><b>${esc(ev.status.replace(/_/g, " "))} ${ev.is_client_visible ? "" : `<span class="badge badge-neutral">Internal</span>`}</b><span class="muted" style="font-size:11px;">${esc(ev.created_by_name)}</span></div>
                <div>${esc(ev.note)}</div>
              </div>`
            )
            .join("")}
        </div>
      </div>
    `,
    true
  );
  document.getElementById("cs-adm-ord-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api(`/api/consultancy/admin/orders/${o.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          order_status: document.getElementById("ao-status").value,
          payment_status: document.getElementById("ao-pay").value,
          payment_ref: document.getElementById("ao-pay-ref").value,
          assigned_partner: document.getElementById("ao-partner").value,
          scheduled_at: document.getElementById("ao-sched").value,
          meeting_link: document.getElementById("ao-meet").value,
          internal_notes: document.getElementById("ao-internal").value,
          event_note: document.getElementById("ao-ev-note").value || null,
          event_client_visible: document.getElementById("ao-ev-vis").checked,
        }),
      });
      toast(`Booking ${o.order_ref} updated.`);
      closeModal();
      renderConsultancyAdmin();
    } catch (err) {
      toast(err.message, true);
    }
  };
}

async function csAdminServices(panel) {
  const [services, categories] = await Promise.all([
    api("/api/consultancy/admin/services"),
    api("/api/consultancy/admin/categories"),
  ]);
  csState.adminCache.services = services;
  csState.adminCache.categories = categories;
  panel.innerHTML = `
    <div class="card table-wrap">
      <table>
        <thead><tr><th>SKU</th><th>Service</th><th>Category</th><th>Practice</th><th>Base Price</th><th>Tiers</th><th>Flags</th><th>Actions</th></tr></thead>
        <tbody>
          ${services
            .map(
              (s) => `<tr>
                <td><code>${esc(s.sku)}</code></td>
                <td><b>${esc(s.title)}</b><div class="muted" style="font-size:11px;">SAC ${esc(s.sac_code)} · ${s.gst_rate_pct}% GST · ${s.bookings_count} booked</div></td>
                <td>${esc(s.category_icon)} ${esc(s.category_name || "")}</td>
                <td>${csPracticeBadge(s.practice_area)}</td>
                <td><b>${csInr(s.base_price_inr)}</b><div class="muted" style="font-size:11px;">${esc(s.billing_model)}</div></td>
                <td>${(s.tiers || []).length}</td>
                <td class="row-gap" style="gap:4px;">
                  ${s.is_active ? `<span class="badge badge-green">Active</span>` : `<span class="badge badge-neutral">Hidden</span>`}
                  ${s.is_featured ? `<span class="badge badge-indigo">Feat</span>` : ""}
                </td>
                <td class="row-gap">
                  <button type="button" class="btn btn-sm" data-svc-edit="${s.id}">Edit</button>
                  <button type="button" class="btn btn-sm btn-warning" data-svc-del="${s.id}">Hide</button>
                </td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    </div>
  `;
  panel.querySelectorAll("[data-svc-edit]").forEach((b) => {
    b.onclick = () => {
      const s = services.find((x) => x.id === Number(b.dataset.svcEdit));
      if (s) csOpenServiceEditorModal(s);
    };
  });
  panel.querySelectorAll("[data-svc-del]").forEach((b) => {
    b.onclick = async () => {
      if (!confirm("Hide this service from the catalog? (It will be preserved in audit history.)")) return;
      try {
        await api(`/api/consultancy/admin/services/${b.dataset.svcDel}`, { method: "DELETE" });
        toast("Service hidden from catalog (preserved in history).");
        csAdminServices(panel);
      } catch (err) {
        toast(err.message, true);
      }
    };
  });
}

async function csOpenServiceEditorModal(svc) {
  let cats = csState.adminCache.categories;
  if (!cats || !cats.length) cats = await api("/api/consultancy/admin/categories");
  const isEdit = !!svc;
  let tiers = isEdit && Array.isArray(svc.tiers) ? JSON.parse(JSON.stringify(svc.tiers)) : [];

  openModal(
    isEdit ? `Edit Service — ${svc.sku}` : "Add New Consultancy Service",
    `
      <form id="cs-svc-form" class="stack-md">
        <div class="grid-3">
          <div class="field"><label>SKU *</label><input id="sv-sku" required ${isEdit ? "disabled" : ""} value="${esc(svc?.sku || "")}" placeholder="e.g. CA-TAX-09" /></div>
          <div class="field"><label>Category *</label>
            <select id="sv-cat">${cats.map((c) => `<option value="${c.id}" ${svc?.category_id === c.id ? "selected" : ""}>${esc(c.icon)} ${esc(c.name)}</option>`).join("")}</select>
          </div>
          <div class="field"><label>Practice Area *</label>
            <select id="sv-area">
              <option value="CA_CMA" ${svc?.practice_area === "CA_CMA" ? "selected" : ""}>CA &amp; CMA</option>
              <option value="SOFTWARE" ${svc?.practice_area === "SOFTWARE" ? "selected" : ""}>Software &amp; Tech</option>
              <option value="JOINT" ${svc?.practice_area === "JOINT" ? "selected" : ""}>Joint CA/CMA + Tech</option>
            </select>
          </div>
        </div>
        <div class="grid-2">
          <div class="field"><label>Service Title *</label><input id="sv-title" required value="${esc(svc?.title || "")}" placeholder="e.g. Transfer Pricing Study & Form 3CEB" /></div>
          <div class="field"><label>Lead Partner Label</label><input id="sv-partner" value="${esc(svc?.lead_partner || "CA & CMA Partner")}" /></div>
        </div>
        <div class="field"><label>Short Tagline *</label><input id="sv-tagline" required value="${esc(svc?.tagline || "")}" placeholder="One-line value proposition for catalog cards" /></div>
        <div class="field"><label>Full Description *</label><textarea id="sv-desc" rows="3" required>${esc(svc?.description || "")}</textarea></div>
        <div class="grid-3">
          <div class="field"><label>Billing Model</label>
            <select id="sv-bm">
              <option value="FIXED" ${svc?.billing_model === "FIXED" ? "selected" : ""}>Fixed Project</option>
              <option value="MONTHLY_RETAINER" ${svc?.billing_model === "MONTHLY_RETAINER" ? "selected" : ""}>Monthly Retainer</option>
              <option value="HOURLY" ${svc?.billing_model === "HOURLY" ? "selected" : ""}>Hourly</option>
              <option value="CUSTOM_QUOTE" ${svc?.billing_model === "CUSTOM_QUOTE" ? "selected" : ""}>Custom Quote</option>
            </select>
          </div>
          <div class="field"><label>Base Price (₹)</label><input id="sv-price" type="number" step="0.01" min="0" value="${svc?.base_price_inr ?? 0}" /></div>
          <div class="field"><label>MRP / Strike Price (₹)</label><input id="sv-mrp" type="number" step="0.01" min="0" value="${svc?.mrp_price_inr ?? ""}" /></div>
        </div>
        <div class="grid-3">
          <div class="field"><label>GST Rate (%)</label><input id="sv-gst" type="number" step="0.5" min="0" max="28" value="${svc?.gst_rate_pct ?? 18}" /></div>
          <div class="field"><label>SAC Code</label><input id="sv-sac" value="${esc(svc?.sac_code || "998231")}" /></div>
          <div class="field"><label>Turnaround (Days)</label><input id="sv-days" type="number" min="1" value="${svc?.turnaround_days ?? 7}" /></div>
        </div>
        <div class="grid-2">
          <div class="field"><label>Deliverables (one per line)</label><textarea id="sv-deliv" rows="3">${esc((svc?.deliverables || []).join("\n"))}</textarea></div>
          <div class="field"><label>Required Documents / Inputs (one per line)</label><textarea id="sv-docs" rows="3">${esc((svc?.required_docs || []).join("\n"))}</textarea></div>
        </div>
        <div class="grid-2">
          <div class="field"><label>Card Highlights (comma separated)</label><input id="sv-hl" value="${esc((svc?.highlights || []).join(", "))}" placeholder="Partner-led, Fast delivery, Audit-ready" /></div>
          <div class="field"><label>Search Tags (comma separated)</label><input id="sv-tags" value="${esc((svc?.tags || []).join(", "))}" placeholder="tax, gst, web, python" /></div>
        </div>
        <div>
          <div class="between" style="margin-bottom:6px;">
            <b>Package Tiers (Optional — Starter / Growth / Enterprise)</b>
            <button type="button" class="btn btn-sm" id="sv-add-tier-btn">+ Add Tier</button>
          </div>
          <div id="sv-tiers-box" class="stack-sm"></div>
        </div>
        <div class="row-gap">
          <label class="row-gap"><input type="checkbox" id="sv-active" ${svc?.is_active !== false ? "checked" : ""} /> Active on Store</label>
          <label class="row-gap"><input type="checkbox" id="sv-featured" ${svc?.is_featured ? "checked" : ""} /> Featured</label>
          <label class="row-gap"><input type="checkbox" id="sv-popular" ${svc?.is_popular ? "checked" : ""} /> Popular Badge</label>
        </div>
        <button type="submit" class="btn btn-primary">${isEdit ? "Save Service Changes" : "Create Service"}</button>
      </form>
    `,
    true
  );

  const paintTiers = () => {
    const box = document.getElementById("sv-tiers-box");
    box.innerHTML = tiers.length
      ? tiers
          .map(
            (t, idx) => `<div class="cs-tier-builder-row">
              <input data-tr="${idx}" data-k="code" placeholder="CODE" value="${esc(t.code || "")}" />
              <input data-tr="${idx}" data-k="name" placeholder="Plan Name" value="${esc(t.name || "")}" />
              <input data-tr="${idx}" data-k="price_inr" type="number" placeholder="Price ₹" value="${t.price_inr ?? 0}" />
              <input data-tr="${idx}" data-k="mrp_price_inr" type="number" placeholder="MRP ₹" value="${t.mrp_price_inr ?? ""}" />
              <input data-tr="${idx}" data-k="turnaround_days" type="number" placeholder="Days" value="${t.turnaround_days ?? 7}" />
              <input data-tr="${idx}" data-k="features_csv" placeholder="Feat1, Feat2" value="${esc((t.features || []).join(", "))}" />
              <button type="button" class="btn btn-sm btn-danger" data-tr-rm="${idx}">&times;</button>
            </div>`
          )
          .join("")
      : `<div class="muted" style="font-size:12px;">No custom tiers yet — base price will be used directly.</div>`;

    box.querySelectorAll("input[data-tr]").forEach((inp) => {
      inp.oninput = () => {
        const i = Number(inp.dataset.tr);
        const k = inp.dataset.k;
        if (k === "features_csv") {
          tiers[i].features = inp.value.split(",").map((x) => x.trim()).filter(Boolean);
        } else if (k === "price_inr" || k === "mrp_price_inr" || k === "turnaround_days") {
          tiers[i][k] = inp.value === "" ? null : Number(inp.value);
        } else {
          tiers[i][k] = inp.value;
        }
      };
    });
    box.querySelectorAll("[data-tr-rm]").forEach((btn) => {
      btn.onclick = () => {
        tiers.splice(Number(btn.dataset.trRm), 1);
        paintTiers();
      };
    });
  };
  paintTiers();
  document.getElementById("sv-add-tier-btn").onclick = () => {
    tiers.push({ code: `TIER_${tiers.length + 1}`, name: "Standard", price_inr: Number(document.getElementById("sv-price").value || 0), mrp_price_inr: null, turnaround_days: 7, features: [] });
    paintTiers();
  };

  document.getElementById("cs-svc-form").onsubmit = async (e) => {
    e.preventDefault();
    const payload = {
      category_id: Number(document.getElementById("sv-cat").value),
      practice_area: document.getElementById("sv-area").value,
      title: document.getElementById("sv-title").value.trim(),
      lead_partner: document.getElementById("sv-partner").value.trim(),
      tagline: document.getElementById("sv-tagline").value.trim(),
      description: document.getElementById("sv-desc").value.trim(),
      billing_model: document.getElementById("sv-bm").value,
      base_price_inr: Number(document.getElementById("sv-price").value || 0),
      mrp_price_inr: document.getElementById("sv-mrp").value ? Number(document.getElementById("sv-mrp").value) : null,
      gst_rate_pct: Number(document.getElementById("sv-gst").value || 18),
      sac_code: document.getElementById("sv-sac").value.trim(),
      turnaround_days: Number(document.getElementById("sv-days").value || 7),
      deliverables: document.getElementById("sv-deliv").value.split("\n").map((x) => x.trim()).filter(Boolean),
      required_docs: document.getElementById("sv-docs").value.split("\n").map((x) => x.trim()).filter(Boolean),
      highlights: document.getElementById("sv-hl").value.split(",").map((x) => x.trim()).filter(Boolean),
      tags: document.getElementById("sv-tags").value.split(",").map((x) => x.trim()).filter(Boolean),
      tiers: tiers.filter((t) => t.code && t.name).map((t) => ({
        code: String(t.code).toUpperCase(),
        name: t.name,
        price_inr: Number(t.price_inr || 0),
        mrp_price_inr: t.mrp_price_inr ? Number(t.mrp_price_inr) : null,
        turnaround_days: Number(t.turnaround_days || 7),
        features: Array.isArray(t.features) ? t.features : [],
      })),
      is_active: document.getElementById("sv-active").checked,
      is_featured: document.getElementById("sv-featured").checked,
      is_popular: document.getElementById("sv-popular").checked,
    };
    try {
      if (isEdit) {
        await api(`/api/consultancy/admin/services/${svc.id}`, { method: "PATCH", body: JSON.stringify(payload) });
        toast("Service updated.");
      } else {
        payload.sku = document.getElementById("sv-sku").value.trim().toUpperCase();
        await api("/api/consultancy/admin/services", { method: "POST", body: JSON.stringify(payload) });
        toast("New service added to catalog!");
      }
      closeModal();
      csState.adminTab = "services";
      renderConsultancyAdmin();
    } catch (err) {
      toast(err.message, true);
    }
  };
}

async function csAdminCategories(panel) {
  const cats = await api("/api/consultancy/admin/categories");
  csState.adminCache.categories = cats;
  panel.innerHTML = `
    <div class="card">
      <h3 style="margin:0 0 10px;">Add New Category (Expand Your Catalog Anytime)</h3>
      <form id="cs-cat-form" class="grid-3">
        <div class="field"><label>Name *</label><input id="ct-name" required placeholder="e.g. FEMA & Export Advisory" /></div>
        <div class="field"><label>Slug *</label><input id="ct-slug" required placeholder="fema-export" /></div>
        <div class="field"><label>Practice Area</label>
          <select id="ct-area"><option value="CA_CMA">CA &amp; CMA</option><option value="SOFTWARE">Software &amp; Tech</option><option value="JOINT">Joint</option></select>
        </div>
        <div class="field"><label>Icon (Emoji)</label><input id="ct-icon" value="📁" /></div>
        <div class="field"><label>Accent Color</label><input id="ct-color" type="color" value="#4f46e5" style="height:36px;padding:2px;" /></div>
        <div class="field" style="justify-content:flex-end;"><button type="submit" class="btn btn-primary">+ Create Category</button></div>
      </form>
    </div>
    <div class="card table-wrap">
      <table>
        <thead><tr><th>Icon</th><th>Category</th><th>Practice</th><th>Services</th><th>Status</th><th>Action</th></tr></thead>
        <tbody>
          ${cats
            .map(
              (c) => `<tr>
                <td style="font-size:18px;">${esc(c.icon)}</td>
                <td><b>${esc(c.name)}</b><div class="muted" style="font-size:11px;">${esc(c.slug)}</div></td>
                <td>${csPracticeBadge(c.practice_area)}</td>
                <td>${c.service_count}</td>
                <td>${c.is_active ? `<span class="badge badge-green">Active</span>` : `<span class="badge badge-neutral">Hidden</span>`}</td>
                <td><button type="button" class="btn btn-sm" data-cat-tog="${c.id}" data-cat-act="${c.is_active}">${c.is_active ? "Hide" : "Activate"}</button></td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    </div>
  `;
  document.getElementById("cs-cat-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api("/api/consultancy/admin/categories", {
        method: "POST",
        body: JSON.stringify({
          name: document.getElementById("ct-name").value.trim(),
          slug: document.getElementById("ct-slug").value.trim(),
          practice_area: document.getElementById("ct-area").value,
          icon: document.getElementById("ct-icon").value.trim() || "📁",
          color: document.getElementById("ct-color").value,
        }),
      });
      toast("Category created.");
      csAdminCategories(panel);
    } catch (err) {
      toast(err.message, true);
    }
  };
  panel.querySelectorAll("[data-cat-tog]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await api(`/api/consultancy/admin/categories/${btn.dataset.catTog}`, {
          method: "PATCH",
          body: JSON.stringify({ is_active: btn.dataset.catAct !== "true" }),
        });
        toast("Category status updated.");
        csAdminCategories(panel);
      } catch (err) {
        toast(err.message, true);
      }
    };
  });
}

async function csAdminCoupons(panel) {
  const coupons = await api("/api/consultancy/admin/coupons");
  panel.innerHTML = `
    <div class="card">
      <h3 style="margin:0 0 10px;">Create Promo Coupon</h3>
      <form id="cs-cpn-form" class="grid-3">
        <div class="field"><label>Code *</label><input id="cp-code" required placeholder="FESTIVE20" style="text-transform:uppercase;" /></div>
        <div class="field"><label>Description *</label><input id="cp-desc" required placeholder="20% off consultancy bundles" /></div>
        <div class="field"><label>Type</label><select id="cp-type"><option value="PERCENT">Percent (%)</option><option value="FLAT">Flat (₹)</option></select></div>
        <div class="field"><label>Value *</label><input id="cp-val" type="number" step="0.01" min="1" required value="10" /></div>
        <div class="field"><label>Min Order (₹)</label><input id="cp-min" type="number" min="0" value="0" /></div>
        <div class="field"><label>Max Discount (₹, optional)</label><input id="cp-max" type="number" min="0" placeholder="5000" /></div>
        <div class="field" style="grid-column:1/-1;"><button type="submit" class="btn btn-primary">+ Create Coupon</button></div>
      </form>
    </div>
    <div class="card table-wrap">
      <table>
        <thead><tr><th>Code</th><th>Offer</th><th>Min Order</th><th>Usage</th><th>Status</th><th>Action</th></tr></thead>
        <tbody>
          ${coupons
            .map(
              (c) => `<tr>
                <td><code><b>${esc(c.code)}</b></code></td>
                <td>${esc(c.description)}</td>
                <td>${csInrExact(c.min_order_inr)}</td>
                <td>${c.used_count}${c.usage_limit ? ` / ${c.usage_limit}` : ""}</td>
                <td>${c.is_active ? `<span class="badge badge-green">Active</span>` : `<span class="badge badge-neutral">Inactive</span>`}</td>
                <td><button type="button" class="btn btn-sm" data-cp-tog="${c.id}" data-cp-act="${c.is_active}">${c.is_active ? "Disable" : "Enable"}</button></td>
              </tr>`
            )
            .join("")}
        </tbody>
      </table>
    </div>
  `;
  document.getElementById("cs-cpn-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api("/api/consultancy/admin/coupons", {
        method: "POST",
        body: JSON.stringify({
          code: document.getElementById("cp-code").value.trim().toUpperCase(),
          description: document.getElementById("cp-desc").value.trim(),
          discount_type: document.getElementById("cp-type").value,
          discount_value: Number(document.getElementById("cp-val").value),
          min_order_inr: Number(document.getElementById("cp-min").value || 0),
          max_discount_inr: document.getElementById("cp-max").value ? Number(document.getElementById("cp-max").value) : null,
        }),
      });
      toast("Coupon created.");
      csAdminCoupons(panel);
    } catch (err) {
      toast(err.message, true);
    }
  };
  panel.querySelectorAll("[data-cp-tog]").forEach((btn) => {
    btn.onclick = async () => {
      try {
        await api(`/api/consultancy/admin/coupons/${btn.dataset.cpTog}`, {
          method: "PATCH",
          body: JSON.stringify({ is_active: btn.dataset.cpAct !== "true" }),
        });
        toast("Coupon updated.");
        csAdminCoupons(panel);
      } catch (err) {
        toast(err.message, true);
      }
    };
  });
}

async function csAdminSettings(panel) {
  const cfg = await api("/api/consultancy/admin/settings");
  panel.innerHTML = `
    <div class="card">
      <h3 style="margin:0 0 12px;">Storefront Branding, Partners &amp; Tax Invoice Settings</h3>
      <form id="cs-set-form" class="stack-md">
        <div class="grid-2">
          <div class="field"><label>Store / Brand Name</label><input id="st-name" value="${esc(cfg.store_name)}" /></div>
          <div class="field"><label>Legal Entity Name (on Invoice)</label><input id="st-legal" value="${esc(cfg.seller_legal_name)}" /></div>
        </div>
        <div class="field"><label>Hero Tagline</label><input id="st-tag" value="${esc(cfg.tagline)}" /></div>
        <div class="field"><label>Partners Credit Line</label><input id="st-partners" value="${esc(cfg.partners_summary)}" /></div>
        <div class="grid-3">
          <div class="field"><label>Support Email</label><input id="st-email" value="${esc(cfg.support_email)}" /></div>
          <div class="field"><label>Support Phone / WhatsApp</label><input id="st-phone" value="${esc(cfg.support_phone)}" /></div>
          <div class="field"><label>Seller GSTIN</label><input id="st-gstin" value="${esc(cfg.seller_gstin || "")}" placeholder="Optional" /></div>
        </div>
        <div class="grid-2">
          <div class="field"><label>Seller Home State (Controls CGST/SGST vs IGST)</label>
            <select id="st-state">${(cfg.indian_states || []).map((st) => `<option value="${esc(st)}" ${cfg.seller_state === st ? "selected" : ""}>${esc(st)}</option>`).join("")}</select>
          </div>
          <div class="field"><label>Registered Address</label><input id="st-addr" value="${esc(cfg.seller_address)}" /></div>
        </div>
        <div class="field"><label>Bank / UPI Details (Shown on Invoice)</label><textarea id="st-bank" rows="2">${esc(cfg.bank_details)}</textarea></div>
        <div class="field"><label>Invoice Terms</label><textarea id="st-terms" rows="2">${esc(cfg.invoice_terms)}</textarea></div>
        <div class="field"><label>Booking Time Slots (one per line)</label><textarea id="st-slots" rows="4">${esc((cfg.time_slots || []).join("\n"))}</textarea></div>
        <button type="submit" class="btn btn-primary">Save Store Settings</button>
      </form>
    </div>
  `;
  document.getElementById("cs-set-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api("/api/consultancy/admin/settings", {
        method: "PUT",
        body: JSON.stringify({
          store_name: document.getElementById("st-name").value.trim(),
          seller_legal_name: document.getElementById("st-legal").value.trim(),
          tagline: document.getElementById("st-tag").value.trim(),
          partners_summary: document.getElementById("st-partners").value.trim(),
          support_email: document.getElementById("st-email").value.trim(),
          support_phone: document.getElementById("st-phone").value.trim(),
          seller_gstin: document.getElementById("st-gstin").value.trim() || null,
          seller_state: document.getElementById("st-state").value,
          seller_address: document.getElementById("st-addr").value.trim(),
          bank_details: document.getElementById("st-bank").value.trim(),
          invoice_terms: document.getElementById("st-terms").value.trim(),
          time_slots: document.getElementById("st-slots").value.split("\n").map((x) => x.trim()).filter(Boolean),
        }),
      });
      toast("Store & invoice settings saved!");
    } catch (err) {
      toast(err.message, true);
    }
  };
}
