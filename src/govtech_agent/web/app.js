const state = {
  opportunities: [],
  sites: [],
  keywords: [],
  qualifications: [],
  scans: [],
  health: null,
};

function esc(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function showToast(msg, isError = false) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.style.background = isError ? "#b91c1c" : "#0f2544";
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 3500);
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const data = await res.json();
      detail = data.detail || detail;
    } catch (_) {}
    throw new Error(detail);
  }
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res.text();
}

function setupTabs() {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");
    });
  });
}

async function refreshHealthAndStats() {
  const [health, stats] = await Promise.all([api("/api/health"), api("/api/stats")]);
  state.health = health;
  const pill = document.getElementById("apiKeyStatus");
  if (health.gemini_configured) {
    pill.textContent = health.sam_gov_configured
      ? "Gemini + SAM.gov Ready"
      : "Gemini Ready (SAM.gov optional)";
    pill.className = "status-pill ok";
  } else {
    pill.textContent = "Set GEMINI_API_KEY in .env to run scans";
    pill.className = "status-pill warn";
  }

  document.getElementById("statsGrid").innerHTML = `
    <div class="stat-card"><div class="label">Opportunities</div><div class="value">${stats.total_opportunities}</div></div>
    <div class="stat-card danger"><div class="label">Mandatory Gaps</div><div class="value">${stats.mandatory_gaps}</div></div>
    <div class="stat-card warning"><div class="label">Verify In PDF</div><div class="value">${stats.verify_pdf}</div></div>
    <div class="stat-card success"><div class="label">Qualified Matches</div><div class="value">${stats.qualified_matches}</div></div>
    <div class="stat-card"><div class="label">Active Sites</div><div class="value">${stats.active_sites}</div></div>
    <div class="stat-card"><div class="label">Pursuing</div><div class="value">${stats.pursuing_count}</div></div>
  `;
}

function getOppFilterParams() {
  const params = new URLSearchParams();
  const s = document.getElementById("filterSearch").value.trim();
  const st = document.getElementById("filterState").value;
  const al = document.getElementById("filterAlert").value;
  const tp = document.getElementById("filterType").value;
  const ws = document.getElementById("filterStatus").value;
  const ms = document.getElementById("filterMinScore").value;
  if (s) params.set("search", s);
  if (st) params.set("state_code", st);
  if (al) params.set("alert_level", al);
  if (tp) params.set("opp_type", tp);
  if (ws) params.set("workflow_status", ws);
  if (ms) params.set("min_score", ms);
  return params;
}

async function loadOpportunities() {
  const params = getOppFilterParams();
  state.opportunities = await api(`/api/opportunities?${params.toString()}`);
  renderOpportunities();
}

function renderOpportunities() {
  const container = document.getElementById("opportunitiesList");
  if (!state.opportunities.length) {
    container.innerHTML = `
      <div class="empty-state">
        <h3>No opportunities match your current filters yet.</h3>
        <p>Verify your sites, keywords, and qualifications across tabs, then click <strong>Run Active Scan</strong> to discover GA, TX, FL, OH &amp; federal health IT RFPs.</p>
      </div>`;
    return;
  }

  container.innerHTML = state.opportunities
    .map((opp) => {
      const mandatoryFlags = (opp.flags || []).filter(
        (f) => f.enforcement === "mandatory" && f.status === "gap"
      );
      const goalFlags = (opp.flags || []).filter(
        (f) => (f.enforcement === "goal" || f.enforcement === "preferred") && f.status !== "met"
      );

      return `
        <article class="opp-card alert-${esc(opp.highest_alert_level)}" data-opp-id="${opp.id}">
          <div class="opp-header">
            <div class="opp-meta">
              <span class="state-chip">${esc(opp.state_code)}</span>
              <span><strong>${esc(opp.agency_name)}</strong></span>
              <span>• ${esc(opp.opp_type)}</span>
              ${opp.external_sol_id ? `<span>• ID: ${esc(opp.external_sol_id)}</span>` : ""}
              ${opp.due_date ? `<span>• Due: <strong>${esc(opp.due_date)}</strong></span>` : ""}
            </div>
            <div style="display:flex; gap:8px; align-items:center;">
              <span class="badge badge-${esc(opp.highest_alert_level)}">${esc(opp.badge_label)}</span>
              <span class="score-pill">Fit ${opp.fit_score}/100</span>
              <span class="badge" style="background:#f1f5f9;color:#334155;">${esc(opp.workflow_status)}</span>
            </div>
          </div>
          <div class="opp-title">${esc(opp.title)}</div>
          <div class="opp-summary">${esc(opp.summary)}</div>
          ${mandatoryFlags
            .map(
              (f) => `
              <div class="flag-callout blocker">
                <strong>MANDATORY QUALIFICATION GAP — ${esc(f.requirement_type)}:</strong>
                "${esc(f.evidence_quote || "See solicitation text")}"
                ${f.evidence_source ? `<em>(${esc(f.evidence_source)})</em>` : ""}
              </div>`
            )
            .join("")}
          ${goalFlags
            .slice(0, 2)
            .map(
              (f) => `
              <div class="flag-callout goal">
                <strong>${esc(f.enforcement.toUpperCase())} — ${esc(f.requirement_type)}:</strong>
                ${esc(f.evidence_quote || "")}
              </div>`
            )
            .join("")}
          <div class="kw-chips">
            ${(opp.matched_keywords || []).map((k) => `<span class="kw-chip">${esc(k)}</span>`).join("")}
          </div>
        </article>`;
    })
    .join("");

  container.querySelectorAll(".opp-card").forEach((card) => {
    card.addEventListener("click", () => {
      const opp = state.opportunities.find((o) => o.id === Number(card.dataset.oppId));
      if (opp) openDrawer(opp);
    });
  });
}

function openDrawer(opp) {
  document.getElementById("drawerTitle").textContent = `[${opp.state_code}] ${opp.title}`;
  const breakdown = opp.score_breakdown || {};
  const flagsHtml = (opp.flags || []).length
    ? opp.flags
        .map(
          (f) => `
        <div class="card" style="padding:12px;margin-bottom:10px;">
          <div style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <strong>${esc(f.requirement_type)}</strong>
            <span>
              <span class="badge" style="background:#f1f5f9;">${esc(f.enforcement.toUpperCase())}</span>
              <span class="badge badge-${f.status === "gap" ? "blocker" : f.status === "met" ? "clear" : "warning"}">${esc(f.status.toUpperCase())}</span>
            </span>
          </div>
          ${f.evidence_quote ? `<p style="margin:8px 0 4px;font-size:0.86rem;">“${esc(f.evidence_quote)}”</p>` : ""}
          <div class="muted" style="font-size:0.78rem;">Source: ${esc(f.evidence_source || "Solicitation page")} • Confidence: ${esc(f.confidence)}</div>
        </div>`
        )
        .join("")
    : `<p class="muted">No specific qualification clauses flagged on public summary. Check full RFP PDF if linked below.</p>`;

  const docsHtml = (opp.document_urls || []).length
    ? `<ul>${opp.document_urls.map((u) => `<li><a href="${esc(u)}" target="_blank" rel="noopener">${esc(u)}</a></li>`).join("")}</ul>`
    : `<p class="muted">No separate PDF links extracted.</p>`;

  document.getElementById("drawerBody").innerHTML = `
    <div style="display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin-bottom:14px;">
      <span class="badge badge-${esc(opp.highest_alert_level)}">${esc(opp.badge_label)}</span>
      <span class="score-pill">Fit Score: ${opp.fit_score}/100</span>
      <select id="drawerStatusSelect">
        ${["New", "Reviewing", "Pursuing", "No-Bid"]
          .map((s) => `<option value="${s}" ${opp.workflow_status === s ? "selected" : ""}>${s}</option>`)
          .join("")}
      </select>
      <a class="btn btn-secondary" href="${esc(opp.source_url)}" target="_blank" rel="noopener">Open Official Notice ↗</a>
    </div>
    <p><strong>Agency:</strong> ${esc(opp.agency_name)}<br/>
       <strong>Solicitation ID:</strong> ${esc(opp.external_sol_id || "N/A")} • <strong>Type:</strong> ${esc(opp.opp_type)}<br/>
       <strong>Posted:</strong> ${esc(opp.posted_date || "N/A")} • <strong>Due:</strong> ${esc(opp.due_date || "N/A")}
       ${opp.estimated_value ? ` • <strong>Est. Value:</strong> ${esc(opp.estimated_value)}` : ""}
    </p>
    <h4>Scope Summary</h4>
    <p>${esc(opp.summary)}</p>
    <h4>Fit Score Breakdown</h4>
    <p class="muted">
      Relevance: <strong>${breakdown.relevance ?? 0}/40</strong> •
      Mandatory Match: <strong>${breakdown.mandatory_match ?? 0}/35</strong> •
      Compliance: <strong>${breakdown.compliance ?? 0}/15</strong> •
      Experience/Bonus: <strong>${breakdown.experience_and_bonus ?? 0}/10</strong>
    </p>
    <h4>Qualification &amp; Set-Aside Clauses</h4>
    ${flagsHtml}
    <h4>Linked Documents</h4>
    ${docsHtml}
  `;

  document.getElementById("drawerStatusSelect").addEventListener("change", async (e) => {
    try {
      await api(`/api/opportunities/${opp.id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ workflow_status: e.target.value }),
      });
      showToast("Workflow status updated");
      await Promise.all([loadOpportunities(), refreshHealthAndStats()]);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  document.getElementById("drawerBackdrop").classList.remove("hidden");
  document.getElementById("oppDrawer").classList.remove("hidden");
}

function closeDrawer() {
  document.getElementById("drawerBackdrop").classList.add("hidden");
  document.getElementById("oppDrawer").classList.add("hidden");
}

async function loadSites() {
  state.sites = await api("/api/sites");
  const states = [...new Set(state.sites.map((s) => s.state_code))].sort();
  const stateFilter = document.getElementById("filterState");
  const prev = stateFilter.value;
  stateFilter.innerHTML = `<option value="">All States</option>${states
    .map((st) => `<option value="${esc(st)}">${esc(st)}</option>`)
    .join("")}`;
  stateFilter.value = prev;

  document.getElementById("sitesTableBody").innerHTML = state.sites
    .map(
      (s) => `
      <tr>
        <td><input type="checkbox" ${s.is_active ? "checked" : ""} data-toggle-site="${s.id}" /></td>
        <td><span class="state-chip">${esc(s.state_code)}</span></td>
        <td>
          <strong>${esc(s.portal_name)}</strong><br/>
          <span class="muted">${esc(s.agency_name)}</span><br/>
          <a href="${esc(s.base_url)}" target="_blank" rel="noopener" style="font-size:0.78rem;">${esc(s.base_url)}</a>
        </td>
        <td style="font-size:0.8rem;">${esc(s.search_domains || "-")}</td>
        <td>${esc(s.connector_type)}</td>
        <td style="font-size:0.8rem;">${s.last_scanned_at ? esc(s.last_scanned_at.slice(0, 16).replace("T", " ")) : "Never"}</td>
        <td><button class="btn btn-danger" data-del-site="${s.id}">Delete</button></td>
      </tr>`
    )
    .join("");

  document.querySelectorAll("[data-toggle-site]").forEach((cb) => {
    cb.addEventListener("change", async () => {
      await api(`/api/sites/${cb.dataset.toggleSite}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: cb.checked }),
      });
      await refreshHealthAndStats();
    });
  });

  document.querySelectorAll("[data-del-site]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await api(`/api/sites/${btn.dataset.delSite}`, { method: "DELETE" });
      await Promise.all([loadSites(), refreshHealthAndStats()]);
      showToast("Site removed");
    });
  });
}

async function loadKeywords() {
  state.keywords = await api("/api/keywords");
  document.getElementById("keywordsTableBody").innerHTML = state.keywords
    .map(
      (k) => `
      <tr>
        <td><input type="checkbox" ${k.is_active ? "checked" : ""} data-toggle-kw="${k.id}" /></td>
        <td><span class="badge ${k.match_type === "exclude" ? "badge-blocker" : "badge-clear"}">${esc(k.match_type.toUpperCase())}</span></td>
        <td><strong>${esc(k.term)}</strong></td>
        <td>${esc(k.category)}</td>
        <td class="muted">${esc(k.synonyms || "-")}</td>
        <td><button class="btn btn-danger" data-del-kw="${k.id}">Delete</button></td>
      </tr>`
    )
    .join("");

  document.querySelectorAll("[data-toggle-kw]").forEach((cb) => {
    cb.addEventListener("change", async () => {
      await api(`/api/keywords/${cb.dataset.toggleKw}`, {
        method: "PATCH",
        body: JSON.stringify({ is_active: cb.checked }),
      });
      await refreshHealthAndStats();
    });
  });

  document.querySelectorAll("[data-del-kw]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await api(`/api/keywords/${btn.dataset.delKw}`, { method: "DELETE" });
      await Promise.all([loadKeywords(), refreshHealthAndStats()]);
      showToast("Keyword removed");
    });
  });
}

async function loadQualifications() {
  state.qualifications = await api("/api/qualifications");
  document.getElementById("qualsTableBody").innerHTML = state.qualifications
    .map(
      (q) => `
      <tr>
        <td><span class="badge" style="background:#f1f5f9;">${esc(q.category)}</span></td>
        <td><strong>${esc(q.label)}</strong><br/><span class="muted" style="font-size:0.75rem;">key: ${esc(q.key)}</span></td>
        <td>
          <select data-qual-status="${q.id}">
            <option value="yes" ${q.has_qualification === "yes" ? "selected" : ""}>Yes</option>
            <option value="partial" ${q.has_qualification === "partial" ? "selected" : ""}>Partial</option>
            <option value="no" ${q.has_qualification === "no" ? "selected" : ""}>No</option>
          </select>
        </td>
        <td class="muted">${esc(q.details)}</td>
        <td><button class="btn btn-danger" data-del-qual="${q.id}">Delete</button></td>
      </tr>`
    )
    .join("");

  document.querySelectorAll("[data-qual-status]").forEach((sel) => {
    sel.addEventListener("change", async () => {
      await api(`/api/qualifications/${sel.dataset.qualStatus}`, {
        method: "PATCH",
        body: JSON.stringify({ has_qualification: sel.value }),
      });
      showToast("Qualification updated & opportunities re-scored");
      await Promise.all([loadOpportunities(), refreshHealthAndStats()]);
    });
  });

  document.querySelectorAll("[data-del-qual]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await api(`/api/qualifications/${btn.dataset.delQual}`, { method: "DELETE" });
      await Promise.all([loadQualifications(), loadOpportunities(), refreshHealthAndStats()]);
      showToast("Qualification deleted");
    });
  });
}

async function loadScans() {
  state.scans = await api("/api/scans");
  document.getElementById("scansTableBody").innerHTML = state.scans.length
    ? state.scans
        .map(
          (s) => `
        <tr>
          <td>#${s.id}</td>
          <td><span class="badge ${s.status === "completed" ? "badge-clear" : s.status === "running" ? "badge-info" : "badge-blocker"}">${esc(s.status)}</span></td>
          <td>${esc(s.scope_summary)}</td>
          <td>+${s.new_found} / ~${s.updated_found}</td>
          <td>${s.manual_check_flags}</td>
        </tr>`
        )
        .join("")
    : `<tr><td colspan="5" class="muted">No scans run yet.</td></tr>`;
}

async function startScan(stateCodes = [], maxResults = 8) {
  try {
    const scan = await api("/api/scans/run", {
      method: "POST",
      body: JSON.stringify({ state_codes: stateCodes, max_results_per_site: maxResults }),
    });
    showToast(`Scan #${scan.id} started...`);
    await loadScans();
    pollScan(scan.id);
  } catch (err) {
    showToast(err.message, true);
  }
}

function pollScan(scanId) {
  const timer = setInterval(async () => {
    try {
      const scan = await api(`/api/scans/${scanId}`);
      await loadScans();
      if (scan.status !== "running") {
        clearInterval(timer);
        showToast(`Scan #${scanId} ${scan.status}: +${scan.new_found} new, ~${scan.updated_found} updated`);
        await Promise.all([loadOpportunities(), loadSites(), refreshHealthAndStats()]);
      }
    } catch (_) {
      clearInterval(timer);
    }
  }, 3000);
}

function bindEvents() {
  document.getElementById("closeDrawerBtn").addEventListener("click", closeDrawer);
  document.getElementById("drawerBackdrop").addEventListener("click", closeDrawer);
  document.getElementById("quickScanBtn").addEventListener("click", () => startScan([], 8));

  ["filterSearch", "filterState", "filterAlert", "filterType", "filterStatus", "filterMinScore"].forEach((id) => {
    const el = document.getElementById(id);
    el.addEventListener(id === "filterSearch" || id === "filterMinScore" ? "input" : "change", loadOpportunities);
  });

  document.getElementById("exportCsvBtn").addEventListener("click", () => {
    const params = getOppFilterParams();
    window.location.href = `/api/opportunities/export.csv?${params.toString()}`;
  });

  document.getElementById("addSiteForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api("/api/sites", {
        method: "POST",
        body: JSON.stringify(Object.fromEntries(fd.entries())),
      });
      e.target.reset();
      showToast("Research site added");
      await Promise.all([loadSites(), refreshHealthAndStats()]);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  document.getElementById("loadStateTemplateBtn").addEventListener("click", async () => {
    try {
      const res = await api("/api/sites/import-csv", {
        method: "POST",
        body: JSON.stringify({ use_template: true }),
      });
      showToast(`Template imported: ${res.added} sites added (${res.skipped} already present)`);
      await Promise.all([loadSites(), refreshHealthAndStats()]);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  document.getElementById("addKeywordForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api("/api/keywords", {
        method: "POST",
        body: JSON.stringify(Object.fromEntries(fd.entries())),
      });
      e.target.reset();
      showToast("Keyword added");
      await Promise.all([loadKeywords(), refreshHealthAndStats()]);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  document.getElementById("addQualForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    try {
      await api("/api/qualifications", {
        method: "POST",
        body: JSON.stringify(Object.fromEntries(fd.entries())),
      });
      e.target.reset();
      showToast("Qualification added & opportunities re-scored");
      await Promise.all([loadQualifications(), loadOpportunities(), refreshHealthAndStats()]);
    } catch (err) {
      showToast(err.message, true);
    }
  });

  document.getElementById("runScanForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const statesRaw = (fd.get("state_codes") || "").toString();
    const states = statesRaw.split(",").map((s) => s.trim().toUpperCase()).filter(Boolean);
    const maxRes = Number(fd.get("max_results_per_site") || 8);
    await startScan(states, maxRes);
  });

  document.getElementById("assistantForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const input = document.getElementById("assistantInput");
    const log = document.getElementById("assistantLog");
    const msg = input.value.trim();
    if (!msg) return;
    input.value = "";

    log.insertAdjacentHTML("beforeend", `<div class="assistant-msg user">${esc(msg)}</div>`);
    log.insertAdjacentHTML("beforeend", `<div class="assistant-msg system" id="thinkingMsg">Thinking via AGY SDK...</div>`);
    log.scrollTop = log.scrollHeight;

    try {
      const res = await api("/api/assistant/chat", {
        method: "POST",
        body: JSON.stringify({ message: msg }),
      });
      document.getElementById("thinkingMsg")?.remove();
      log.insertAdjacentHTML("beforeend", `<div class="assistant-msg bot">${esc(res.reply)}</div>`);
    } catch (err) {
      document.getElementById("thinkingMsg")?.remove();
      log.insertAdjacentHTML("beforeend", `<div class="assistant-msg system">Error: ${esc(err.message)}</div>`);
    }
    log.scrollTop = log.scrollHeight;
  });
}

async function init() {
  setupTabs();
  bindEvents();
  await Promise.all([
    refreshHealthAndStats(),
    loadSites(),
    loadKeywords(),
    loadQualifications(),
    loadOpportunities(),
    loadScans(),
  ]);
}

init().catch((err) => showToast(err.message, true));
