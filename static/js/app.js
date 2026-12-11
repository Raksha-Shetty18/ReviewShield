// ReviewShield Enterprise Intelligence Frontend Engine
let currentSingleResult = null;
let bulkAnalysisResults = [];
let bulkFilteredResults = [];
let bulkCurrentPage = 1;
const BULK_PAGE_SIZE = 20;
let pendingBulkFile = null;

// Chart references for cleanup
let chartDashDist = null;
let chartDashHistory = null;
let chartXaiWaterfall = null;
let chartPatternRating = null;
let chartPatternTiming = null;
let chartPatternBurst = null;
let chartPatternProducts = null;
let chartInsightCurves = null;

let chartHomeDist = null;
let chartHomePlatforms = null;
let chartHomeActivity = null;
let homeCapabilitiesData = [];
let homeCurrentPlatformFilter = "ALL";
let homeSelectedPlatformId = "flipkart";

let modelInsightsData = null;
let patternAnalysisData = null;
let currentInsightGraph = "roc";

document.addEventListener("DOMContentLoaded", () => {
  initTheme();
  initNavigation();
  initStarRating();
  loadSampleReviews();
  loadPlatformCapabilities();
  loadDashboardStats();
  loadHistoryPage(0);
  initDragAndDrop();
  initUrlFallbackDropzone();

  // Load initial tab from hash or default to home
  const hash = window.location.hash.replace("#", "") || "home";
  switchTab(hash);
});

function initTheme() {
  try {
    const saved = typeof localStorage !== "undefined" ? localStorage.getItem("rs_theme") : null;
    applyTheme(saved === "dark" ? "dark" : "light");
  } catch (_) {
    applyTheme("light");
  }
}

function applyTheme(theme) {
  if (typeof document !== "undefined" && document.documentElement) {
    document.documentElement.setAttribute("data-theme", theme);
  }
  const icon = document.getElementById("themeToggleIcon");
  const lbl = document.getElementById("themeToggleLabel");
  if (icon) icon.innerHTML = theme === "dark" ? "&#9728;" : "&#9789;";
  if (lbl) lbl.textContent = theme === "dark" ? "Light Mode" : "Dark Mode";
}

function toggleTheme() {
  const cur = (document.documentElement && document.documentElement.getAttribute("data-theme")) || "light";
  const next = cur === "dark" ? "light" : "dark";
  applyTheme(next);
  try {
    if (typeof localStorage !== "undefined") localStorage.setItem("rs_theme", next);
  } catch (_) {}
}

function toggleMobileSidebar() {
  const sb = document.getElementById("appSidebar");
  if (sb) sb.classList.toggle("mobile-open");
}

function handleTopbarSearchInput() {
  const qEl = document.getElementById("topbarQuickSearch");
  const homeSearch = document.getElementById("homePlatformSearch");
  if (qEl && homeSearch) {
    homeSearch.value = qEl.value;
    if (typeof renderHomePlatformsCatalog === "function") {
      renderHomePlatformsCatalog();
    }
  }
}

function handleTopbarSearchKeydown(e) {
  if (e.key === "Enter") {
    const qEl = document.getElementById("topbarQuickSearch");
    const histInput = document.getElementById("historySearchInput");
    if (qEl && qEl.value.trim() && histInput) {
      histInput.value = qEl.value.trim();
      switchTab("history");
      loadHistoryPage(0);
    }
  }
}

/* ================= NAVIGATION ================= */
function initNavigation() {
  const navItems = document.querySelectorAll(".sidebar-nav .nav-item");
  navItems.forEach(item => {
    item.addEventListener("click", () => {
      const tabId = item.getAttribute("data-tab");
      switchTab(tabId);
    });
  });

  window.addEventListener("hashchange", () => {
    const hash = window.location.hash.replace("#", "") || "home";
    switchTab(hash);
  });
}

function switchTab(tabId) {
  // Update sidebar and topbar nav active state
  document.querySelectorAll(".sidebar-nav .nav-item, .topbar-nav-link").forEach(item => {
    if (item.getAttribute("data-tab") === tabId) {
      item.classList.add("active");
    } else {
      item.classList.remove("active");
    }
  });

  if (document.body && document.body.classList) {
    if (tabId === "home") {
      document.body.classList.add("is-home-view");
    } else {
      document.body.classList.remove("is-home-view");
    }
  }

  // Update tab pane active state
  document.querySelectorAll(".tab-pane").forEach(pane => {
    pane.classList.remove("active");
  });

  const targetPane = document.getElementById(`pane-${tabId}`);
  if (targetPane) {
    targetPane.classList.add("active");
  }

  // Update header title (clean internal page names; no duplicated long title on Home)
  const titles = {
    "home": "Home",
    "dashboard": "Review Intelligence Dashboard",
    "single-review": "Single Review Prediction & Analysis",
    "bulk-review": "Universal CSV / XLSX Review Import",
    "product-url": "Multi-Platform Product Review Analysis",
    "review-sources": "Review Sources & Connector Readiness",
    "history": "Prediction History & Reports",
    "explainable-ai": "Explainable AI (TreeSHAP & Signal Breakdown)",
    "behaviour-patterns": "Behaviour & Temporal Pattern Intelligence",
    "model-insights": "Model Performance, Validation & Held-Out Test Insights",
    "settings": "Settings & Policy Summary"
  };
  const titleEl = document.getElementById("pageTitle");
  if (titleEl) titleEl.textContent = titles[tabId] || "ReviewShield";
  window.location.hash = tabId;

  const sb = document.getElementById("appSidebar");
  if (sb && sb.classList) sb.classList.remove("mobile-open");

  // Lazy render charts if tab newly opened
  if (tabId === "behaviour-patterns") {
    loadPatternAnalysis();
  } else if (tabId === "model-insights") {
    loadModelInsights();
  } else if (tabId === "dashboard") {
    loadDashboardStats();
  } else if (tabId === "history") {
    loadHistoryPage(0);
  } else if (tabId === "review-sources") {
    loadReviewSources(false);
  }
}

/* ================= STAR RATING WIDGET ================= */
function initStarRating() {
  const stars = document.querySelectorAll("#starRatingSelector .star");
  const hiddenInput = document.getElementById("singleRating");

  stars.forEach(star => {
    star.addEventListener("click", () => {
      const val = parseInt(star.getAttribute("data-value"));
      hiddenInput.value = val;
      updateStars(val);
    });

    star.addEventListener("mouseenter", () => {
      const val = parseInt(star.getAttribute("data-value"));
      stars.forEach(s => {
        const sv = parseInt(s.getAttribute("data-value"));
        if (sv <= val) s.classList.add("hovered");
        else s.classList.remove("hovered");
      });
    });

    star.addEventListener("mouseleave", () => {
      stars.forEach(s => s.classList.remove("hovered"));
    });
  });
}

function updateStars(value) {
  const stars = document.querySelectorAll("#starRatingSelector .star");
  stars.forEach(s => {
    const sv = parseInt(s.getAttribute("data-value"));
    if (sv <= value) s.classList.add("selected");
    else s.classList.remove("selected");
  });
}

/* ================= QUICK SAMPLES & DASHBOARD ================= */
async function loadSampleReviews() {
  try {
    const res = await fetch("/api/sample-reviews");
    const data = await res.json();
    const container = document.getElementById("sampleReviewsContainer");
    if (!container) return;

    container.innerHTML = "";
    data.samples.forEach(sample => {
      const card = document.createElement("div");
      card.className = "sample-card";
      card.innerHTML = `
        <div>
          <span class="sample-badge ${sample.type === 'fake' ? 'fake' : 'genuine'}">${sample.tag}</span>
          <div class="sample-title">${escapeHtml(sample.title)}</div>
          <div class="sample-snippet">${escapeHtml(sample.text.length > 110 ? sample.text.substring(0, 107) + '...' : sample.text)}</div>
        </div>
        <div class="sample-footer">
          <span>★ ${sample.rating}.0 Rating</span>
          <span>Click to Test →</span>
        </div>
      `;
      card.addEventListener("click", () => {
        loadSampleIntoForm(sample);
        switchTab("single-review");
        document.getElementById("singleReviewForm").requestSubmit();
      });
      container.appendChild(card);
    });
  } catch (err) {
    console.error("Failed to load sample reviews:", err);
  }
}

function loadSampleIntoForm(sample) {
  document.getElementById("singleTitle").value = sample.title || "";
  document.getElementById("singleText").value = sample.text || "";
  document.getElementById("singleRating").value = sample.rating || 5;
  updateStars(sample.rating || 5);
  document.getElementById("singleDate").value = sample.date || new Date().toISOString().split("T")[0];
  document.getElementById("singleReviewerId").value = sample.reviewer_id || "";
  document.getElementById("singleProductId").value = sample.product_id || "";
}

async function loadRandomSampleIntoForm() {
  try {
    const res = await fetch("/api/sample-reviews");
    const data = await res.json();
    if (data.samples && data.samples.length > 0) {
      const rand = data.samples[Math.floor(Math.random() * data.samples.length)];
      loadSampleIntoForm(rand);
    }
  } catch (e) {
    console.error(e);
  }
}

function resetSingleForm() {
  document.getElementById("singleReviewForm").reset();
  document.getElementById("singleRating").value = 5;
  updateStars(5);
  document.getElementById("singleResultContainer").innerHTML = `
    <div class="card" style="height: 100%; display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; color: var(--text-dim); min-height: 480px;">
      <svg width="64" height="64" viewBox="0 0 24 24" fill="none" stroke="rgba(255,255,255,0.15)" stroke-width="1.5"><polygon points="12 2 2 7 12 12 22 7 12 2"></polygon><polyline points="2 17 12 22 22 17"></polyline><polyline points="2 12 12 17 22 12"></polyline></svg>
      <h4 style="color: var(--text-muted); margin-top: 16px;">Ready to Predict</h4>
      <p style="font-size: 0.85rem; max-width: 320px; margin-top: 6px;">Submit a review or pick an interactive sample on the left to see ensemble prediction gauges and individual model scores.</p>
    </div>
  `;
}

async function loadDashboardStats() {
  try {
    const res = await fetch("/api/dashboard/stats");
    const stats = await res.json();

    // Safely update KPI cards across both possible element IDs
    const elTotal = document.getElementById("kpiTotalPredictions") || document.getElementById("dashTotalAnalyzed");
    if (elTotal) elTotal.textContent = stats.total_analyzed.toLocaleString();

    const elFake = document.getElementById("kpiFakeDetected") || document.getElementById("dashFakeCount");
    if (elFake) elFake.textContent = stats.fake_count.toLocaleString();

    const elFakePct = document.getElementById("kpiFakePercent") || document.getElementById("dashFakePct");
    if (elFakePct) elFakePct.textContent = `${stats.fake_percentage}% flagged as suspicious`;

    const elGen = document.getElementById("kpiGenuineDetected") || document.getElementById("dashGenuineCount");
    if (elGen) elGen.textContent = stats.genuine_count.toLocaleString();

    const elGenPct = document.getElementById("kpiGenuinePercent") || document.getElementById("dashGenuinePct");
    if (elGenPct) elGenPct.textContent = `${stats.genuine_percentage}% verified organic`;

    const elBatches = document.getElementById("kpiTotalBatches");
    if (elBatches) elBatches.textContent = (stats.batch_count || 0).toLocaleString();

    const elLegFake = document.getElementById("dashLegFake");
    if (elLegFake) elLegFake.textContent = `Fake: ${stats.fake_percentage}%`;
    const elLegGen = document.getElementById("dashLegGen");
    if (elLegGen) elLegGen.textContent = `Genuine: ${stats.genuine_percentage}%`;

    // Sync Redesigned Homepage Analytics Cards & Hero Live Snapshot
    const setTxt = (id, val) => { const el = document.getElementById(id); if (el) el.textContent = val; };
    setTxt("homeHeroTotal", (stats.total_analyzed || 0).toLocaleString());
    setTxt("homeHeroFake", (stats.fake_count || 0).toLocaleString());
    setTxt("homeHeroGenuine", (stats.genuine_count || 0).toLocaleString());
    setTxt("homeStatTotal", (stats.total_analyzed || 0).toLocaleString());
    setTxt("homeStatFake", (stats.fake_count || 0).toLocaleString());
    setTxt("homeStatFakePct", `${stats.fake_percentage || 0}% of total`);
    setTxt("homeStatGenuine", (stats.genuine_count || 0).toLocaleString());
    setTxt("homeStatGenuinePct", `${stats.genuine_percentage || 0}% of total`);
    setTxt("homeStatFakeRate", `${stats.fake_percentage || 0}%`);
    setTxt("homeStatBatches", (stats.batch_count || 0).toLocaleString());

    renderHomeAnalyticsCharts(stats);
    renderHomeRecentHistory(stats.recent_activity || []);

    // Render Doughnut Chart
    renderDashboardDoughnut(stats.fake_count, stats.genuine_count);

    // Render Recent Risk Score Distribution Chart
    if (stats.distribution_points && stats.distribution_points.length > 0) {
      renderDashboardHistoryChart(stats.distribution_points);
    }

    // Render Recent Live Activity Table
    const tbody = document.getElementById("dashRecentActivityBody");
    if (tbody) {
      if (!stats.recent_activity || stats.recent_activity.length === 0) {
        tbody.innerHTML = `<tr><td colspan="7" style="text-align:center; padding: 28px; color: var(--text-dim);">No reviews analysed yet. Submit a review in Single Review Analysis or upload a batch to see live results!</td></tr>`;
      } else {
        tbody.innerHTML = "";
        stats.recent_activity.forEach(item => {
          const isFake = item.ensemble_prediction === "Potentially Fake";
          const ratingVal = item.rating || 5.0;
          const starsStr = "★".repeat(Math.min(5, Math.max(1, Math.round(ratingVal)))) + "☆".repeat(Math.max(0, 5 - Math.round(ratingVal)));
          const predId = item.prediction_id || `PRED_${item.id}`;
          const timeStr = item.analysis_timestamp ? String(item.analysis_timestamp).slice(0, 19).replace('T', ' ') : 'Just now';

          const row = document.createElement("tr");
          row.innerHTML = `
            <td>
              <code style="font-size:0.75rem; background:var(--primary-soft); color:var(--primary); padding:3px 6px; border-radius:4px; font-weight:600;">${predId}</code>
            </td>
            <td style="font-size:0.8rem; color:var(--text-dim); white-space:nowrap;">
              ${timeStr}
            </td>
            <td>
              <div style="font-weight: 600; color: var(--text-main); font-size: 0.88rem;">${escapeHtml(item.review_title || 'Untitled Review')}</div>
              <div style="font-size: 0.78rem; color: var(--text-muted); max-width: 280px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
                ${escapeHtml(item.review_text || '')}
              </div>
            </td>
            <td style="color:#d97706; font-size:0.85rem; white-space:nowrap;">
              ${starsStr}
            </td>
            <td>
              <strong style="color: ${isFake ? 'var(--fake-red)' : 'var(--genuine-green)'}; font-size:0.92rem;">${(item.ensemble_fake_prob * 100).toFixed(1)}%</strong>
            </td>
            <td>
              <span class="sample-badge ${isFake ? 'fake' : 'genuine'}">${item.ensemble_prediction}</span>
            </td>
            <td>
              <button class="btn btn-pdf btn-sm" onclick="downloadSinglePdf('${predId}')" title="Download Official PDF Audit Report">
                <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
                PDF
              </button>
            </td>
          `;
          tbody.appendChild(row);
        });
      }
    }
  } catch (err) {
    console.error("Dashboard stats error:", err);
  }
}

function renderDashboardDoughnut(fakeCount, genCount) {
  const ctx = document.getElementById("chartDashboardPie") || document.getElementById("chartDashboardDistribution");
  if (!ctx) return;

  if (chartDashDist) chartDashDist.destroy();

  const total = fakeCount + genCount;
  const fakeVal = total > 0 ? fakeCount : 1;
  const genVal = total > 0 ? genCount : 1;

  chartDashDist = new Chart(ctx, {
    type: "doughnut",
    data: {
      labels: ["Potentially Fake", "Potentially Genuine"],
      datasets: [{
        data: [fakeVal, genVal],
        backgroundColor: ["#dc2626", "#16a34a"],
        borderColor: ["#ffffff", "#ffffff"],
        borderWidth: 2,
        hoverOffset: 4
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      cutout: "70%",
      plugins: {
        legend: {
          display: true,
          position: "bottom",
          labels: {
            boxWidth: 12,
            font: { size: 11, family: "Inter, sans-serif" },
            color: "#64748b"
          }
        },
        tooltip: {
          callbacks: {
            label: (ctx) => `${ctx.label}: ${ctx.raw} reviews`
          }
        }
      }
    }
  });
}

function renderDashboardHistoryChart(points) {
  const ctx = document.getElementById("chartDashboardHistory");
  if (!ctx || !points || points.length === 0) return;

  if (chartDashHistory) chartDashHistory.destroy();

  const labels = points.map((_, i) => `#${i + 1}`);
  const fakeData = points.map(p => (p.ensemble_fake_prob * 100).toFixed(1));
  const bgColors = points.map(p => p.ensemble_prediction === "Potentially Fake" ? "rgba(220, 38, 38, 0.75)" : "rgba(22, 163, 74, 0.75)");

  chartDashHistory = new Chart(ctx, {
    type: "bar",
    data: {
      labels: labels,
      datasets: [{
        label: "Fake Risk %",
        data: fakeData,
        backgroundColor: bgColors,
        borderRadius: 4,
        maxBarThickness: 16
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (ctx) => `Fake Risk: ${ctx.raw}% (${points[ctx.dataIndex].ensemble_prediction})`
          }
        }
      },
      scales: {
        y: {
          min: 0,
          max: 100,
          ticks: {
            callback: (v) => v + "%",
            font: { size: 10 }
          },
          grid: {
            color: "rgba(226, 232, 240, 0.6)"
          }
        },
        x: {
          grid: { display: false },
          ticks: {
            maxTicksLimit: 10,
            font: { size: 10 }
          }
        }
      }
    }
  });
}

function reAnalyzeFromDashboard(id, title, text, rating, revId, prodId) {
  document.getElementById("singleTitle").value = title || "";
  document.getElementById("singleText").value = text || "";
  document.getElementById("singleRating").value = rating || 5;
  updateStars(rating || 5);
  document.getElementById("singleReviewerId").value = revId || "";
  document.getElementById("singleProductId").value = prodId || "";
  switchTab("single-review");
  document.getElementById("singleReviewForm").requestSubmit();
}

/* ================= TAB 2: SINGLE REVIEW ANALYSIS ================= */
let singleSubmitInFlight = false;

async function handleSingleReviewSubmit(e) {
  e.preventDefault();
  if (singleSubmitInFlight) return;
  const btn = document.getElementById("btnAnalyzeSingle");
  const originalText = btn.innerHTML;
  const chkAll = document.getElementById("chkIncludeAllModels");
  const includeAll = chkAll ? chkAll.checked : false;
  singleSubmitInFlight = true;
  btn.innerHTML = includeAll
    ? `<span class="spinner" style="width:16px;height:16px;border-width:2px;"></span> Predicting Across 4 Models...`
    : `<span class="spinner" style="width:16px;height:16px;border-width:2px;"></span> Predicting Ensemble (XGB + RoBERTa)...`;
  btn.disabled = true;

  const payload = {
    review_title: document.getElementById("singleTitle").value,
    review_text: document.getElementById("singleText").value,
    rating: parseFloat(document.getElementById("singleRating").value) || 5.0,
    review_date: document.getElementById("singleDate").value.trim() || null,
    reviewer_id: document.getElementById("singleReviewerId").value.trim() || null,
    product_id: document.getElementById("singleProductId").value.trim() || null,
    include_all_models: includeAll
  };

  try {
    const res = await fetch("/api/predict/single", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || "Prediction failed.");
    }

    const data = await res.json();
    currentSingleResult = data;
    renderSinglePredictionResult(data);
    loadDashboardStats(); // refresh live counters
    loadHistoryPage(0); // refresh history table
  } catch (err) {
    alert("Error running review prediction: " + err.message);
  } finally {
    singleSubmitInFlight = false;
    btn.innerHTML = originalText;
    btn.disabled = false;
  }
}

function renderSinglePredictionResult(data) {
  const container = document.getElementById("singleResultContainer");
  const isFake = data.prediction === "Potentially Fake";
  const fakePct = data.ensemble_fake_pct;
  const genuinePct = data.ensemble_genuine_pct;

  // Circular gauge circumference
  const radius = 80;
  const circumference = 2 * Math.PI * radius; // approx 502.65
  // Calculate offset based on fake probability
  const fakeRatio = Math.min(Math.max(data.ensemble_fake_prob, 0), 1);
  const strokeDashoffset = circumference - (fakeRatio * circumference);

  container.innerHTML = `
    <div class="result-card ${isFake ? 'fake' : 'genuine'}">
      <div class="result-header">
        <div class="result-verdict">
          <span class="verdict-badge ${isFake ? 'fake' : 'genuine'}">
            ${isFake ? '⚠️ Potentially Fake' : '✓ Potentially Genuine'}
          </span>
        </div>
        <span class="ensemble-badge" style="background: #ffffff; border-color: var(--border-color); color: var(--text-muted);">
          Primary Ensemble (55% XGB + 45% RoBERTa)
        </span>
      </div>

      <!-- Animated Circular Gauge -->
      <div class="gauge-container">
        <svg class="gauge-svg" viewBox="0 0 200 200">
          <circle class="gauge-bg" cx="100" cy="100" r="${radius}"></circle>
          <circle class="gauge-bar ${isFake ? 'fake' : 'genuine'}" cx="100" cy="100" r="${radius}"
                  style="stroke-dasharray: ${circumference}; stroke-dashoffset: ${strokeDashoffset};"></circle>
        </svg>
        <div class="gauge-center-text">
          <div class="gauge-percentage ${isFake ? 'fake' : 'genuine'}">${fakePct}%</div>
          <div class="gauge-label">Fake Probability</div>
        </div>
      </div>

      <!-- Complementary Probability Bar -->
      <div class="prob-complement-bar">
        <div class="prob-segment-fake" style="width: ${fakePct}%" title="Fake: ${fakePct}%"></div>
        <div class="prob-segment-genuine" style="width: ${genuinePct}%" title="Genuine: ${genuinePct}%"></div>
      </div>
      <div class="prob-legend">
        <span class="fake-leg">Potentially Fake: ${fakePct}%</span>
        <span class="genuine-leg">Potentially Genuine: ${genuinePct}%</span>
      </div>

      <div class="disclaimer-box">
        <strong>Probabilistic Intelligence Note:</strong>
        This classification represents a statistical probability derived from empirical linguistic markers, behavioral pacing, and deep semantic embeddings.
        Do not confuse probability with absolute legal certainty. Decision threshold: 0.54.
      </div>

      <!-- All Four Existing Models Breakdown -->
      <div style="margin-top: 24px;">
        <h4 style="font-size: 0.95rem; font-weight: 700; color: var(--text-main); margin-bottom: 12px; display:flex; justify-content:space-between; align-items:center;">
          <span>All 4 Individual Model Predictions</span>
          <span style="font-size:0.75rem; color:var(--text-dim); font-weight:normal;">Individual Decision Cutoff: 0.50</span>
        </h4>
        <div class="models-grid">
          ${renderModelBox(data.models_breakdown.xgboost)}
          ${renderModelBox(data.models_breakdown.roberta)}
          ${renderModelBox(data.models_breakdown.bert)}
          ${renderModelBox(data.models_breakdown.deberta)}
        </div>
      </div>

      <!-- Action Buttons: Download PDF and Navigate to History -->
      <div style="margin-top: 20px; display: flex; flex-direction: column; gap: 10px;">
        <button class="btn btn-primary" style="width: 100%; justify-content: center; font-weight: 700; padding: 12px; font-size: 0.95rem;" onclick="downloadSinglePdf('${data.prediction_id}')">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
          Download Complete Report (PDF)
        </button>
        <div style="display: flex; gap: 10px;">
          <button class="btn btn-secondary" style="flex: 1; justify-content: center;" onclick="switchTab('history')">
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>
            View in Prediction History
          </button>
          <button class="btn btn-outline-cyan" style="flex: 1.2; justify-content: center;" onclick="navigateToXai()">
            Inspect TreeSHAP Signals →
          </button>
        </div>
      </div>
    </div>
  `;
}

function renderModelBox(model) {
  if (!model) return '';
  const isFake = model.prediction === "Potentially Fake";
  const isStandby = model.status === "standby" || model.fake_pct === null || model.fake_pct === undefined;
  const probDisplay = isStandby ? '<span style="font-size:0.85rem; color:var(--text-dim); font-weight:normal;">Standby</span>' : `${model.fake_pct}%`;
  const tagClass = isStandby ? 'neutral' : (isFake ? 'fake' : 'genuine');
  const tagLabel = isStandby ? 'Standby' : model.prediction;
  return `
    <div class="model-box">
      <div>
        <div class="model-name">${escapeHtml(model.name)}</div>
        <div class="model-prob">${probDisplay}</div>
      </div>
      <span class="model-tag ${tagClass}">${tagLabel}</span>
    </div>
  `;
}

function navigateToXai() {
  if (currentSingleResult) {
    populateExplainableAiTab(currentSingleResult);
  }
  switchTab("explainable-ai");
}

/* ================= TAB 3: BULK REVIEW ANALYSIS ================= */
function initDragAndDrop() {
  const dropzone = document.getElementById("uploadDropzone");
  if (!dropzone) return;

  ["dragenter", "dragover"].forEach(eventName => {
    dropzone.addEventListener(eventName, (e) => {
      e.preventDefault();
      dropzone.classList.add("dragover");
    });
  });

  ["dragleave", "drop"].forEach(eventName => {
    dropzone.addEventListener(eventName, (e) => {
      e.preventDefault();
      dropzone.classList.remove("dragover");
    });
  });

  dropzone.addEventListener("drop", (e) => {
    const files = e.dataTransfer.files;
    if (files.length > 0) {
      processBulkFileInput(files[0]);
    }
  });
}

function handleFileSelected(e) {
  const files = e.target.files;
  if (files.length > 0) {
    processBulkFileInput(files[0]);
  }
}

function processBulkFileInput(file) {
  const ext = file.name.split(".").pop().toLowerCase();
  if (!["csv", "xlsx", "xls"].includes(ext)) {
    alert("Please upload a CSV or Excel (.xlsx/.xls) file.");
    return;
  }
  pendingBulkFile = file;

  // Read header row to populate column mapping modal
  const reader = new FileReader();
  if (ext === "csv") {
    reader.onload = (e) => {
      const text = String(e.target.result || "").replace(/^\uFEFF/, "");
      const firstLine = text.split(/\r?\n/)[0] || "";
      const cols = firstLine.split(",").map(c => c.trim().replace(/^["']|["']$/g, "")).filter(Boolean);
      openColumnModal(cols);
    };
    reader.readAsText(file.slice(0, 8192));
  } else {
    // For Excel, proceed cleanly with backend auto-mapping
    runBulkAnalysisWithMapping({});
  }
}

function openColumnModal(columns) {
  const modal = document.getElementById("columnMappingModal");
  const selects = [
    "mapTitle",
    "mapText",
    "mapRating",
    "mapDate",
    "mapReviewerId",
    "mapProductId",
    "mapReviewerName",
    "mapVerifiedPurchase",
    "mapHelpfulVotes"
  ];

  selects.forEach(id => {
    const sel = document.getElementById(id);
    if (!sel) return;
    sel.innerHTML = `<option value="">-- Auto Detect / Not Provided --</option>`;
    columns.forEach(col => {
      sel.innerHTML += `<option value="${escapeHtml(col)}">${escapeHtml(col)}</option>`;
    });
  });

  // Pre-select best guesses
  preselectMapping("mapTitle", ["review_title", "title", "summary", "subject", "heading"], columns);
  preselectMapping("mapText", ["review_text", "text", "body", "content", "comment", "review"], columns);
  preselectMapping("mapRating", ["review_rating", "rating", "stars", "score"], columns);
  preselectMapping("mapDate", ["review_date", "date", "timestamp"], columns);
  preselectMapping("mapReviewerId", ["reviewer_id", "user_id", "author_id"], columns);
  preselectMapping("mapProductId", ["asin", "product_id", "item_id", "sku"], columns);
  preselectMapping("mapReviewerName", ["reviewer_name", "reviewer", "author", "customer_name"], columns);
  preselectMapping("mapVerifiedPurchase", ["verified_purchase", "verified", "certified_buyer"], columns);
  preselectMapping("mapHelpfulVotes", ["helpful_votes", "helpful", "upvotes", "votes"], columns);

  modal.classList.add("active");
}

function preselectMapping(elementId, patterns, columns) {
  const sel = document.getElementById(elementId);
  if (!sel) return;
  for (let c of columns) {
    const cl = c.toLowerCase();
    if (patterns.some(p => cl.includes(p))) {
      sel.value = c;
      break;
    }
  }
}

function closeColumnModal(clearPending = true) {
  document.getElementById("columnMappingModal").classList.remove("active");
  if (clearPending) {
    pendingBulkFile = null;
    const inputEl = document.getElementById("bulkFileInput");
    if (inputEl) inputEl.value = "";
  }
}

function confirmColumnMappingAndAnalyze() {
  const getVal = (id) => {
    const el = document.getElementById(id);
    return el ? (el.value || null) : null;
  };
  const mapping = {
    review_title: getVal("mapTitle"),
    review_text: getVal("mapText"),
    rating: getVal("mapRating"),
    review_date: getVal("mapDate"),
    reviewer_id: getVal("mapReviewerId"),
    product_id: getVal("mapProductId"),
    reviewer_name: getVal("mapReviewerName"),
    verified_purchase: getVal("mapVerifiedPurchase"),
    helpful_votes: getVal("mapHelpfulVotes")
  };
  closeColumnModal(false);
  runBulkAnalysisWithMapping(mapping);
}

async function runBulkAnalysisWithMapping(mapping) {
  if (!pendingBulkFile) return;

  const dropzone = document.getElementById("uploadDropzone");
  const loading = document.getElementById("bulkLoadingIndicator");
  const summarySec = document.getElementById("bulkSummarySection");

  dropzone.style.display = "none";
  loading.classList.add("active");
  summarySec.style.display = "none";

  const formData = new FormData();
  formData.append("file", pendingBulkFile);
  formData.append("mapping_json", JSON.stringify(mapping));
  const platSel = document.getElementById("bulkPlatformSelect");
  const prodNameEl = document.getElementById("bulkProductName");
  const prodUrlEl = document.getElementById("bulkProductUrl");
  const dedupEl = document.getElementById("bulkDeduplicateCheckbox");
  if (platSel && platSel.value) formData.append("platform_id", platSel.value);
  if (prodNameEl && prodNameEl.value.trim()) formData.append("product_name", prodNameEl.value.trim());
  if (prodUrlEl && prodUrlEl.value.trim()) formData.append("product_url", prodUrlEl.value.trim());
  if (dedupEl) formData.append("deduplicate", dedupEl.checked ? "true" : "false");

  try {
    const res = await fetch("/api/predict/bulk", {
      method: "POST",
      body: formData
    });

    if (!res.ok) {
      const err = await res.json();
      throw new Error(err.detail || "Bulk analysis failed.");
    }

    const data = await res.json();
    bulkAnalysisResults = data.results || [];
    bulkFilteredResults = [...bulkAnalysisResults];

    // Populate summary statistics
    document.getElementById("bulkTotalUploaded").textContent = (data.valid_count ?? data.total_uploaded ?? 0).toLocaleString();
    document.getElementById("bulkFakeCount").textContent = data.fake_count.toLocaleString();
    document.getElementById("bulkFakePct").textContent = `${data.fake_pct}% of batch`;
    document.getElementById("bulkGenuineCount").textContent = data.genuine_count.toLocaleString();
    document.getElementById("bulkGenuinePct").textContent = `${data.genuine_pct}% of batch`;

    const platMetaEl = document.getElementById("bulkUploadPlatformMeta");
    if (platMetaEl) {
      const pName = data.platform_id ? `${data.platform_id.toUpperCase()} export` : "Processed in batch";
      platMetaEl.textContent = data.product_name ? `${pName} • ${data.product_name}` : pName;
    }
    const dedupElVal = document.getElementById("bulkDedupCount");
    const rejDupMeta = document.getElementById("bulkRejectedDupMeta");
    const rejCount = Number(data.rejected_count || 0);
    const dupCount = Number(data.duplicates_removed || 0);
    if (dedupElVal) dedupElVal.textContent = String(rejCount + dupCount);
    if (rejDupMeta) rejDupMeta.textContent = `${rejCount} rejected, ${dupCount} duplicates removed`;

    bulkCurrentPage = 1;
    renderBulkTable();
    summarySec.style.display = "block";
    loadDashboardStats(); // update counters
    loadHistoryPage(0); // update history table
  } catch (err) {
    alert("Bulk Upload Error: " + err.message);
    dropzone.style.display = "block";
  } finally {
    loading.classList.remove("active");
    dropzone.style.display = "block";
    pendingBulkFile = null;
    const bulkInput = document.getElementById("bulkFileInput");
    if (bulkInput) bulkInput.value = "";
  }
}

function sortReviewResultsArray(items, sortMode) {
  const arr = [...items];
  if (sortMode === "rating_desc") {
    arr.sort((a, b) => Number(b.rating ?? -1) - Number(a.rating ?? -1));
  } else if (sortMode === "rating_asc") {
    arr.sort((a, b) => Number(a.rating ?? 99) - Number(b.rating ?? 99));
  } else if (sortMode === "fake_desc") {
    arr.sort((a, b) => Number(b.fake_prob ?? 0) - Number(a.fake_prob ?? 0));
  }
  return arr;
}

function filterBulkTable() {
  const q = (document.getElementById("bulkTableSearch") ? document.getElementById("bulkTableSearch").value : "").toLowerCase();
  const filterPred = document.getElementById("bulkFilterPrediction") ? document.getElementById("bulkFilterPrediction").value : "ALL";
  const sortMode = document.getElementById("bulkSortSelect") ? document.getElementById("bulkSortSelect").value : "default";

  const filtered = bulkAnalysisResults.filter(row => {
    const matchesSearch = !q || (row.review_text && row.review_text.toLowerCase().includes(q)) ||
                                (row.review_title && row.review_title.toLowerCase().includes(q)) ||
                                (row.reviewer_name && row.reviewer_name.toLowerCase().includes(q)) ||
                                (row.reviewer_id && row.reviewer_id.toLowerCase().includes(q)) ||
                                (row.row_id && row.row_id.toString().includes(q));

    const matchesPred = filterPred === "ALL" || row.prediction === filterPred;
    return matchesSearch && matchesPred;
  });

  bulkFilteredResults = sortReviewResultsArray(filtered, sortMode);
  bulkCurrentPage = 1;
  renderBulkTable();
}

function renderBulkTable() {
  const tbody = document.getElementById("bulkTableBody");
  if (!tbody) return;

  const total = bulkFilteredResults.length;
  const startIdx = (bulkCurrentPage - 1) * BULK_PAGE_SIZE;
  const endIdx = Math.min(startIdx + BULK_PAGE_SIZE, total);
  const pageItems = bulkFilteredResults.slice(startIdx, endIdx);

  tbody.innerHTML = "";
  if (pageItems.length === 0) {
    tbody.innerHTML = `<tr><td colspan="7" style="text-align:center; padding: 20px;">No matching reviews found.</td></tr>`;
  } else {
    pageItems.forEach(item => {
      const isFake = item.prediction === "Potentially Fake";
      const ratingDisplay = (item.rating !== null && item.rating !== undefined && item.rating !== "")
        ? `★ ${escapeHtml(String(item.rating))}`
        : "N/A";
      const metaBits = [];
      if (item.reviewer_name) metaBits.push(`Reviewer: ${escapeHtml(item.reviewer_name)}`);
      if (item.review_date) metaBits.push(`Date: ${escapeHtml(item.review_date)}`);
      if (item.verified_purchase === true) metaBits.push("Verified Purchase");
      const metaLine = metaBits.length
        ? `<div style="font-size:0.73rem; color:var(--text-dim); margin-top:3px;">${metaBits.join(" &bull; ")}</div>`
        : "";
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${item.row_id}</td>
        <td style="white-space:nowrap;">${ratingDisplay}</td>
        <td>
          <div style="font-weight:600; color:var(--text-main);">${escapeHtml(item.review_title || 'Untitled')}</div>
          <div style="font-size:0.8rem; color:var(--text-muted); max-width: 320px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
            ${item.review_text ? escapeHtml(item.preview || item.review_text) : (item.review_title ? '<span style="font-style:italic; color:var(--text-dim);">Title-only review (no body text)</span>' : '')}
          </div>
          ${metaLine}
        </td>
        <td><strong style="color:#dc2626;">${item.fake_pct}%</strong></td>
        <td><strong style="color:#16a34a;">${item.genuine_pct}%</strong></td>
        <td><span class="sample-badge ${isFake ? 'fake' : 'genuine'}">${item.prediction}</span></td>
        <td>
          <div style="display:flex; gap:6px; align-items:center;">
            <button class="btn btn-secondary btn-sm" onclick="inspectBulkReviewInSingle(${item.row_id})">Inspect</button>
            ${item.prediction_id ? `<button class="btn btn-pdf btn-sm" onclick="downloadSinglePdf('${escapeQuote(item.prediction_id)}')">PDF</button>` : ""}
          </div>
        </td>
      `;
      tbody.appendChild(tr);
    });
  }

  // Update pagination info
  const info = document.getElementById("bulkPaginationInfo");
  if (info) {
    info.textContent = total > 0 ? `Showing ${startIdx + 1} to ${endIdx} of ${total} reviews` : `0 reviews`;
  }

  document.getElementById("btnPrevPage").disabled = bulkCurrentPage <= 1;
  document.getElementById("btnNextPage").disabled = endIdx >= total;
}

function changeBulkPage(delta) {
  bulkCurrentPage += delta;
  renderBulkTable();
}

function inspectBulkReviewInSingle(rowId) {
  const item = bulkAnalysisResults.find(r => r.row_id === rowId);
  if (!item) return;

  document.getElementById("singleTitle").value = item.review_title || "";
  document.getElementById("singleText").value = item.review_text || "";
  document.getElementById("singleRating").value = item.rating || 5;
  updateStars(item.rating || 5);
  document.getElementById("singleDate").value = /^\d{4}-\d{2}-\d{2}$/.test(item.review_date || "")
    ? item.review_date
    : "";
  document.getElementById("singleReviewerId").value = item.reviewer_id || "";
  document.getElementById("singleProductId").value = item.product_id || "";

  switchTab("single-review");
  document.getElementById("singleReviewForm").requestSubmit();
}

async function exportBulkToCSV() {
  if (!bulkAnalysisResults || bulkAnalysisResults.length === 0) {
    alert("No batch review analysis data available to export.");
    return;
  }

  try {
    const res = await fetch("/api/export/bulk", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ results: bulkAnalysisResults })
    });

    if (!res.ok) throw new Error("Export failed.");

    const blob = await res.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "reviewshield_bulk_analysis.csv";
    document.body.appendChild(a);
    a.click();
    a.remove();
  } catch (err) {
    alert("Failed to download CSV: " + err.message);
  }
}

function downloadSampleTemplate() {
  const csvContent = `review_title,review_text,rating,review_date,reviewer_id,product_id\n` +
    `"Superb quality!","Loved everything about this product, works perfectly out of the box.",5,2026-11-14,AE222NWVQMRJ5Z2NRWQS7VR2Z7RQ,B001\n` +
    `"Defective on arrival","Plastic casing was completely snapped, very disappointed with build.",1,2026-11-12,AE224FTQKEHGCNQA66HNIDEAZEQQ,B002\n` +
    `"Decent purchase","Good value for the price point, does what it claims.",4,2026-11-10,,B003\n`;

  const blob = new Blob([csvContent], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = "reviewshield_sample_template.csv";
  document.body.appendChild(a);
  a.click();
  a.remove();
}

/* ================= TAB 4: EXPLAINABLE AI ================= */
function populateExplainableAiTab(data) {
  const xai = data.explainable_ai;
  if (!xai) {
    const dyn = document.getElementById("xaiDynamicText");
    if (dyn) dyn.textContent = "Explainability details were not returned for this prediction.";
    return;
  }

  // 1. Natural Language Explanation Card
  document.getElementById("xaiDynamicText").textContent = xai.natural_language_summary || "No natural-language summary available for this prediction.";

  // 2. TF-IDF Terms Container
  const tfidfContainer = document.getElementById("xaiTfidfTermsContainer");
  if (tfidfContainer) {
    tfidfContainer.innerHTML = "";
    if (!xai.top_tfidf_signals || xai.top_tfidf_signals.length === 0) {
      tfidfContainer.innerHTML = `<span style="font-size:0.85rem; color:var(--text-dim);">No dominant vocabulary outliers detected.</span>`;
    } else {
      xai.top_tfidf_signals.forEach(sig => {
        const isPos = sig.influence === "Increases fake score";
        const tag = document.createElement("div");
        tag.style.display = "flex";
        tag.style.justifyContent = "space-between";
        tag.style.padding = "6px 10px";
        tag.style.borderRadius = "4px";
        tag.style.background = isPos ? "var(--fake-red-soft)" : "var(--genuine-green-soft)";
        tag.style.border = `1px solid ${isPos ? "var(--fake-red-border)" : "var(--genuine-green-border)"}`;
        tag.style.fontSize = "0.8rem";
        tag.innerHTML = `
          <strong style="color:var(--text-main);">"${escapeHtml(sig.term)}"</strong>
          <span style="color: ${isPos ? '#f87171' : '#34d399'}; font-weight:600;">${sig.shap > 0 ? '+' : ''}${sig.shap}</span>
        `;
        tfidfContainer.appendChild(tag);
      });
    }
  }

  // 3. Populate Factor Tables
  renderFactorTable("xaiTextualTableBody", xai.textual_factors);
  renderFactorTable("xaiBehaviouralTableBody", xai.behavioural_factors);
  renderFactorTable("xaiTemporalTableBody", xai.temporal_factors);

  // 4. Render Waterfall / Bar Chart of SHAP Contributions
  renderShapWaterfallChart(xai);
}

function renderFactorTable(tbodyId, factors) {
  const tbody = document.getElementById(tbodyId);
  if (!tbody) return;

  tbody.innerHTML = "";
  if (!factors || factors.length === 0) {
    tbody.innerHTML = `<tr><td colspan="4" style="color:var(--text-dim)">No data available for this factor group.</td></tr>`;
    return;
  }

  factors.forEach(f => {
    let badgeClass = "neutral";
    let sign = "";
    if (f.influence === "Increases fake score") {
      badgeClass = "positive";
      sign = "+";
    } else if (f.influence === "Decreases fake score") {
      badgeClass = "negative";
    }

    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><strong>${escapeHtml(f.factor)}</strong></td>
      <td><span style="color:var(--cyan-light); font-weight:500;">${escapeHtml(f.actual_value)}</span></td>
      <td>
        <span class="influence-badge ${badgeClass}">
          ${f.influence} (${sign}${f.shap_value})
        </span>
      </td>
      <td style="color:#64748b; font-size:0.83rem;">${escapeHtml(f.explanation)}</td>
    `;
    tbody.appendChild(tr);
  });
}

function renderShapWaterfallChart(xai) {
  const ctx = document.getElementById("chartXaiWaterfall");
  if (!ctx) return;

  if (chartXaiWaterfall) chartXaiWaterfall.destroy();

  // Combine top factors from all groups
  const allFactors = [
    ...(xai.textual_factors || []),
    ...(xai.behavioural_factors || []),
    ...(xai.temporal_factors || [])
  ];

  // Filter out neutral or very small
  const activeFactors = allFactors.filter(f => Math.abs(f.shap_value) > 0.005);
  activeFactors.sort((a, b) => Math.abs(b.shap_value) - Math.abs(a.shap_value));
  const topFactors = activeFactors.slice(0, 8);

  const labels = topFactors.map(f => f.factor);
  const values = topFactors.map(f => f.shap_value);
  const colors = values.map(v => v > 0 ? "#ef4444" : "#10b981");

  chartXaiWaterfall = new Chart(ctx, {
    type: "bar",
    data: {
      labels: labels,
      datasets: [{
        label: "XGBoost Log-Odds Contribution (SHAP)",
        data: values,
        backgroundColor: colors,
        borderRadius: 4
      }]
    },
    options: {
      indexAxis: "y",
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (ctx) => `Contribution: ${ctx.raw > 0 ? '+' : ''}${ctx.raw} log-odds`
          }
        }
      },
      scales: {
        x: {
          grid: { color: "rgba(0,0,0,0.06)" },
          ticks: { color: "#64748b" }
        },
        y: {
          grid: { display: false },
          ticks: { color: "#0f172a" }
        }
      }
    }
  });
}

/* ================= TAB 5: BEHAVIOUR & PATTERNS ================= */
async function loadPatternAnalysis() {
  if (patternAnalysisData) return; // already loaded

  try {
    const res = await fetch("/api/patterns");
    if (!res.ok) throw new Error("Failed to load pattern analysis.");
    const data = await res.json();
    patternAnalysisData = data;

    renderPatternCharts(data);
    renderPatternTextMetrics(data.textual_metrics);
  } catch (err) {
    console.error("Pattern analysis error:", err);
  }
}

function renderPatternCharts(data) {
  // Chart 1: Rating Distribution (Fake vs Genuine)
  const ctxRating = document.getElementById("chartPatternRating");
  if (ctxRating && !chartPatternRating) {
    chartPatternRating = new Chart(ctxRating, {
      type: "bar",
      data: {
        labels: data.rating_distribution.labels,
        datasets: [
          {
            label: "Fake Reviews",
            data: data.rating_distribution.fake,
            backgroundColor: "#ef4444",
            borderRadius: 4
          },
          {
            label: "Genuine Reviews",
            data: data.rating_distribution.genuine,
            backgroundColor: "#10b981",
            borderRadius: 4
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: "#0f172a" } }
        },
        scales: {
          x: { grid: { color: "rgba(0,0,0,0.05)" }, ticks: { color: "#64748b" } },
          y: { grid: { color: "rgba(0,0,0,0.06)" }, ticks: { color: "#64748b" } }
        }
      }
    });
  }

  // Chart 2: Timing / Temporal Gaps
  const ctxTiming = document.getElementById("chartPatternTiming");
  if (ctxTiming && !chartPatternTiming) {
    chartPatternTiming = new Chart(ctxTiming, {
      type: "bar",
      data: {
        labels: data.temporal_gaps.labels,
        datasets: [
          {
            label: "Fake Reviews",
            data: data.temporal_gaps.fake,
            backgroundColor: "#ef4444",
            borderRadius: 4
          },
          {
            label: "Genuine Reviews",
            data: data.temporal_gaps.genuine,
            backgroundColor: "#10b981",
            borderRadius: 4
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: "#0f172a" } }
        },
        scales: {
          x: { grid: { color: "rgba(0,0,0,0.05)" }, ticks: { color: "#64748b" } },
          y: { grid: { color: "rgba(0,0,0,0.06)" }, ticks: { color: "#64748b" } }
        }
      }
    });
  }

  // Chart 3: Burst Activity (7-Day clusters)
  const ctxBurst = document.getElementById("chartPatternBurst");
  if (ctxBurst && !chartPatternBurst) {
    chartPatternBurst = new Chart(ctxBurst, {
      type: "bar",
      data: {
        labels: data.burst_patterns_7day.labels,
        datasets: [
          {
            label: "Fake Reviews",
            data: data.burst_patterns_7day.fake,
            backgroundColor: "#ef4444",
            borderRadius: 4
          },
          {
            label: "Genuine Reviews",
            data: data.burst_patterns_7day.genuine,
            backgroundColor: "#10b981",
            borderRadius: 4
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: "#0f172a" } }
        },
        scales: {
          x: { grid: { color: "rgba(0,0,0,0.05)" }, ticks: { color: "#64748b" } },
          y: { grid: { color: "rgba(0,0,0,0.06)" }, ticks: { color: "#64748b" } }
        }
      }
    });
  }

  // Chart 4: Product Diversity
  const ctxProducts = document.getElementById("chartPatternProducts");
  if (ctxProducts && !chartPatternProducts) {
    chartPatternProducts = new Chart(ctxProducts, {
      type: "bar",
      data: {
        labels: data.product_diversity.labels,
        datasets: [
          {
            label: "Fake Reviews",
            data: data.product_diversity.fake,
            backgroundColor: "#ef4444",
            borderRadius: 4
          },
          {
            label: "Genuine Reviews",
            data: data.product_diversity.genuine,
            backgroundColor: "#10b981",
            borderRadius: 4
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: "#0f172a" } }
        },
        scales: {
          x: { grid: { color: "rgba(0,0,0,0.05)" }, ticks: { color: "#64748b" } },
          y: { grid: { color: "rgba(0,0,0,0.06)" }, ticks: { color: "#64748b" } }
        }
      }
    });
  }
}

function renderPatternTextMetrics(tm) {
  const container = document.getElementById("patternTextMetricsGrid");
  if (!container || !tm) return;

  container.innerHTML = `
    <div class="stat-card">
      <div class="stat-icon cyan"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"></path><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"></path></svg></div>
      <div>
        <div class="stat-label">Average Word Count</div>
        <div class="stat-value" style="font-size:1.4rem;">${tm.avg_word_count.fake} vs ${tm.avg_word_count.genuine}</div>
        <div class="stat-meta">Fake (sparse) vs Genuine (descriptive)</div>
      </div>
    </div>
    <div class="stat-card">
      <div class="stat-icon red"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg></div>
      <div>
        <div class="stat-label">Exclamations Per Review</div>
        <div class="stat-value" style="font-size:1.4rem;">${tm.exclamation_per_review.fake} vs ${tm.exclamation_per_review.genuine}</div>
        <div class="stat-meta">Higher emotional exaggeration in fakes</div>
      </div>
    </div>
    <div class="stat-card">
      <div class="stat-icon blue"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="4 7 4 4 20 4 20 7"></polyline><line x1="9" y1="20" x2="15" y2="20"></line><line x1="12" y1="4" x2="12" y2="20"></line></svg></div>
      <div>
        <div class="stat-label">Uppercase Ratio</div>
        <div class="stat-value" style="font-size:1.4rem;">${tm.uppercase_ratio.fake}% vs ${tm.uppercase_ratio.genuine}%</div>
        <div class="stat-meta">Elevated capitalization emphasis</div>
      </div>
    </div>
    <div class="stat-card">
      <div class="stat-icon green"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="23 4 23 10 17 10"></polyline><polyline points="1 20 1 14 7 14"></polyline><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"></path></svg></div>
      <div>
        <div class="stat-label">Repeated Words</div>
        <div class="stat-value" style="font-size:1.4rem;">${tm.repeated_words_avg.fake} vs ${tm.repeated_words_avg.genuine}</div>
        <div class="stat-meta">Keyword stuffing and redundancy</div>
      </div>
    </div>
  `;
}

/* ================= TAB 6: MODEL INSIGHTS ================= */
async function loadModelInsights() {
  if (modelInsightsData) return;

  try {
    const res = await fetch("/api/model-insights");
    if (!res.ok) throw new Error("Failed to load model insights.");
    const data = await res.json();
    modelInsightsData = data;

    renderValidationComparisonTable(data.validation_benchmark.models);
    renderHeldOutTestMetrics(data.held_out_test);
    switchInsightGraph("roc");
    renderSelectedConfusionMatrix();
  } catch (err) {
    console.error("Model insights error:", err);
  }
}

function renderValidationComparisonTable(models) {
  const tbody = document.getElementById("valModelsTableBody");
  if (!tbody) return;

  tbody.innerHTML = "";
  const modelOrder = ["xgboost", "roberta", "bert", "deberta", "ensemble"];
  const typeMap = {
    "xgboost": "Gradient Boosted Trees (Tabular + TF-IDF)",
    "roberta": "Transformer (Dynamic Masking)",
    "bert": "Transformer (Bidirectional Encoder)",
    "deberta": "Transformer (Disentangled Attention)",
    "ensemble": "Primary Ensemble (55% XGB + 45% RoBERTa)"
  };

  modelOrder.forEach(key => {
    const m = models[key];
    if (!m) return;
    const isEns = key === "ensemble";
    const tr = document.createElement("tr");
    if (isEns) {
      tr.style.background = "#eff6ff";
      tr.style.fontWeight = "600";
    }
    tr.innerHTML = `
      <td>
        <div style="font-weight:700; color:${isEns ? 'var(--primary)' : 'var(--text-main)'};">
          ${m.name} ${isEns ? '★' : ''}
        </div>
      </td>
      <td style="color:var(--text-dim); font-size:0.8rem;">${typeMap[key]}</td>
      <td><strong>${(m.metrics.accuracy * 100).toFixed(2)}%</strong></td>
      <td>${(m.metrics.precision * 100).toFixed(2)}%</td>
      <td><span style="color:#16a34a; font-weight:600;">${(m.metrics.recall * 100).toFixed(2)}%</span></td>
      <td>${(m.metrics.f1 * 100).toFixed(2)}%</td>
      <td><strong style="color:var(--cyan-light);">${(m.metrics.roc_auc * 100).toFixed(2)}%</strong></td>
    `;
    tbody.appendChild(tr);
  });
}

function renderHeldOutTestMetrics(testData) {
  const container = document.getElementById("testSetMetricsGrid");
  if (!container) return;

  const ens = testData.ensemble_metrics;
  const xgbFull = testData.xgboost_full_test_metrics;

  container.innerHTML = `
    <div class="stat-card">
      <div class="stat-icon cyan"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polyline points="20 6 9 17 4 12"></polyline></svg></div>
      <div>
        <div class="stat-label">Ensemble Test Accuracy</div>
        <div class="stat-value">${(ens.accuracy * 100).toFixed(3)}%</div>
        <div class="stat-meta">Cutoff: 0.54 | 6,665 Test Reviews</div>
      </div>
    </div>
    <div class="stat-card">
      <div class="stat-icon blue"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg></div>
      <div>
        <div class="stat-label">Fake Review Precision</div>
        <div class="stat-value" style="color:#60a5fa;">${(ens.precision * 100).toFixed(3)}%</div>
        <div class="stat-meta">TP / (TP + FP) on 6,665 reviews</div>
      </div>
    </div>
    <div class="stat-card">
      <div class="stat-icon green"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"></path></svg></div>
      <div>
        <div class="stat-label">Fake Review Recall</div>
        <div class="stat-value" style="color:#16a34a;">${(ens.recall * 100).toFixed(3)}%</div>
        <div class="stat-meta">Captures 94.568% of fake reviews</div>
      </div>
    </div>
    <div class="stat-card">
      <div class="stat-icon amber"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"></polygon></svg></div>
      <div>
        <div class="stat-label">Fake F1-Score</div>
        <div class="stat-value" style="color:#fbbf24;">${(ens.f1 * 100).toFixed(3)}%</div>
        <div class="stat-meta">Harmonic mean of precision & recall</div>
      </div>
    </div>
    <div class="stat-card">
      <div class="stat-icon cyan"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 12h-4l-3 9L9 3l-3 9H2"></path></svg></div>
      <div>
        <div class="stat-label">Ensemble ROC-AUC</div>
        <div class="stat-value" style="color:var(--cyan-light);">${(ens.roc_auc * 100).toFixed(3)}%</div>
        <div class="stat-meta">PR-AUC: ${(ens.pr_auc * 100).toFixed(3)}%</div>
      </div>
    </div>
    <div class="stat-card">
      <div class="stat-icon red"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg></div>
      <div>
        <div class="stat-label">Full XGBoost Test Acc</div>
        <div class="stat-value">${(xgbFull.accuracy * 100).toFixed(3)}%</div>
        <div class="stat-meta">Standalone XGBoost (6,665 reviews)</div>
      </div>
    </div>
  `;
}

function switchInsightGraph(type) {
  currentInsightGraph = type;
  const buttons = {
    "roc": document.getElementById("btnCurveRoc"),
    "pr": document.getElementById("btnCurvePr"),
    "gains": document.getElementById("btnCurveGains"),
    "lift": document.getElementById("btnCurveLift")
  };

  Object.keys(buttons).forEach(k => {
    if (buttons[k]) {
      if (k === type) {
        buttons[k].className = "btn btn-primary btn-sm";
      } else {
        buttons[k].className = "btn btn-secondary btn-sm";
      }
    }
  });

  const ctx = document.getElementById("chartModelInsightsCurves");
  if (!ctx || !modelInsightsData) return;

  if (chartInsightCurves) chartInsightCurves.destroy();

  const valModels = modelInsightsData.validation_benchmark.models;
  const testData = modelInsightsData.held_out_test;

  if (type === "roc") {
    document.getElementById("insightChartCaption").innerHTML = `
      <strong>Validation Benchmark Split (1,000 Reviews) &amp; Full Held-Out Test (6,665 Reviews):</strong><br>
      ROC Curves show True Positive Rate vs False Positive Rate. The genuine full 6,665-record test set curve for <strong>Tuned XGBoost (AUC: 91.22%)</strong> is plotted alongside the 1,000-sample validation benchmarks.<br>
      <span style="font-size:0.75rem; color:var(--text-dim);">Official verified Primary Ensemble held-out test ROC-AUC is <strong>93.715%</strong>. Full continuous probability array for 6,665 transformer test records is marked unavailable on disk to avoid synthetic interpolation.</span>
    `;

    chartInsightCurves = new Chart(ctx, {
      type: "line",
      data: {
        datasets: [
          {
            label: "Primary Ensemble (Validation Split - AUC: 0.945)",
            data: valModels.ensemble.roc_curve,
            borderColor: "#06b6d4",
            borderWidth: 3,
            fill: false,
            tension: 0.2
          },
          {
            label: "Tuned XGBoost (Full Held-Out Test - AUC: 0.912)",
            data: testData.xgboost_full_test_metrics.roc_curve,
            borderColor: "#818cf8",
            borderWidth: 2.5,
            fill: false,
            tension: 0.2
          },
          {
            label: "Tuned XGBoost (Validation Split - AUC: 0.922)",
            data: valModels.xgboost.roc_curve,
            borderColor: "#6366f1",
            borderWidth: 1.5,
            borderDash: [4, 4],
            fill: false,
            tension: 0.2
          },
          {
            label: "RoBERTa (Validation Split - AUC: 0.921)",
            data: valModels.roberta.roc_curve,
            borderColor: "#10b981",
            borderWidth: 2,
            fill: false,
            tension: 0.2
          },
          {
            label: "BERT (Validation Split - AUC: 0.850)",
            data: valModels.bert.roc_curve,
            borderColor: "#f59e0b",
            borderWidth: 1.5,
            fill: false,
            tension: 0.2
          },
          {
            label: "DeBERTa (Validation Split - AUC: 0.859)",
            data: valModels.deberta.roc_curve,
            borderColor: "#ec4899",
            borderWidth: 1.5,
            fill: false,
            tension: 0.2
          },
          {
            label: "Random Chance Baseline",
            data: [{x: 0, y: 0}, {x: 1, y: 1}],
            borderColor: "rgba(255,255,255,0.25)",
            borderDash: [5, 5],
            borderWidth: 1.5,
            fill: false
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: "#0f172a" } } },
        scales: {
          x: { type: "linear", min: 0, max: 1, title: { display: true, text: "False Positive Rate (FPR)", color: "#64748b" }, grid: { color: "rgba(0,0,0,0.06)" }, ticks: { color: "#64748b" } },
          y: { type: "linear", min: 0, max: 1, title: { display: true, text: "True Positive Rate (TPR / Recall)", color: "#64748b" }, grid: { color: "rgba(0,0,0,0.06)" }, ticks: { color: "#64748b" } }
        }
      }
    });
  } else if (type === "pr") {
    document.getElementById("insightChartCaption").innerHTML = `
      <strong>Precision-Recall Curves:</strong> Precision vs Recall trade-off across classification thresholds.<br>
      The genuine full 6,665-record test set PR curve for <strong>Tuned XGBoost (PR-AUC: 95.89%)</strong> is shown alongside the 1,000-sample validation benchmarks.<br>
      <span style="font-size:0.75rem; color:var(--text-dim);">Official verified Primary Ensemble test PR-AUC is <strong>96.935%</strong>. Full continuous probability array for 6,665 transformer test records is marked unavailable on disk to avoid synthetic interpolation.</span>
    `;

    chartInsightCurves = new Chart(ctx, {
      type: "line",
      data: {
        datasets: [
          {
            label: "Primary Ensemble (Validation Split - PR-AUC: 0.958)",
            data: valModels.ensemble.pr_curve,
            borderColor: "#06b6d4",
            borderWidth: 3,
            fill: false,
            tension: 0.2
          },
          {
            label: "Tuned XGBoost (Full Held-Out Test - PR-AUC: 0.959)",
            data: testData.xgboost_full_test_metrics.pr_curve,
            borderColor: "#818cf8",
            borderWidth: 2.5,
            fill: false,
            tension: 0.2
          },
          {
            label: "Tuned XGBoost (Validation Split - PR-AUC: 0.950)",
            data: valModels.xgboost.pr_curve,
            borderColor: "#6366f1",
            borderWidth: 1.5,
            borderDash: [4, 4],
            fill: false,
            tension: 0.2
          },
          {
            label: "RoBERTa (Validation Split - PR-AUC: 0.951)",
            data: valModels.roberta.pr_curve,
            borderColor: "#10b981",
            borderWidth: 2,
            fill: false,
            tension: 0.2
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: "#0f172a" } } },
        scales: {
          x: { type: "linear", min: 0, max: 1, title: { display: true, text: "Recall", color: "#64748b" }, grid: { color: "rgba(0,0,0,0.06)" }, ticks: { color: "#64748b" } },
          y: { type: "linear", min: 0.5, max: 1, title: { display: true, text: "Precision", color: "#64748b" }, grid: { color: "rgba(0,0,0,0.06)" }, ticks: { color: "#64748b" } }
        }
      }
    });
  } else if (type === "gains") {
    document.getElementById("insightChartCaption").textContent = "Cumulative Gains Chart: Percentage of total fake reviews captured as a function of the percentage of population contacted/screened.";

    chartInsightCurves = new Chart(ctx, {
      type: "line",
      data: {
        datasets: [
          {
            label: "Primary Ensemble Gains",
            data: valModels.ensemble.gains_curve,
            borderColor: "#06b6d4",
            borderWidth: 3,
            fill: false,
            tension: 0.2
          },
          {
            label: "Tuned XGBoost Gains",
            data: valModels.xgboost.gains_curve,
            borderColor: "#6366f1",
            borderWidth: 2,
            fill: false,
            tension: 0.2
          },
          {
            label: "Baseline (Random Selection)",
            data: [{x: 0, y: 0}, {x: 100, y: 100}],
            borderColor: "rgba(255,255,255,0.25)",
            borderDash: [5, 5],
            borderWidth: 1.5,
            fill: false
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { labels: { color: "#0f172a" } } },
        scales: {
          x: { type: "linear", min: 0, max: 100, title: { display: true, text: "% of Total Reviews Screened", color: "#64748b" }, grid: { color: "rgba(0,0,0,0.06)" }, ticks: { color: "#64748b" } },
          y: { type: "linear", min: 0, max: 100, title: { display: true, text: "% of Total Fake Reviews Detected", color: "#64748b" }, grid: { color: "rgba(0,0,0,0.06)" }, ticks: { color: "#64748b" } }
        }
      }
    });
  } else if (type === "lift") {
    document.getElementById("insightChartCaption").textContent = "Lift Chart: Multiplier of detection efficiency over random selection across population deciles (Baseline = 1.0).";

    const liftData = valModels.ensemble.lift_curve;
    const labels = liftData.map(d => d.decile);
    const values = liftData.map(d => d.lift);

    chartInsightCurves = new Chart(ctx, {
      type: "bar",
      data: {
        labels: labels,
        datasets: [
          {
            label: "Ensemble Cumulative Lift",
            data: values,
            backgroundColor: "#06b6d4",
            borderRadius: 4
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (ctx) => `Lift: ${ctx.raw}x random selection`
            }
          }
        },
        scales: {
          x: { title: { display: true, text: "Population Deciles", color: "#64748b" }, grid: { color: "rgba(0,0,0,0.06)" }, ticks: { color: "#64748b" } },
          y: { title: { display: true, text: "Lift Multiplier", color: "#64748b" }, min: 0, max: 2.5, grid: { color: "rgba(0,0,0,0.06)" }, ticks: { color: "#64748b" } }
        }
      }
    });
  }
}

function renderSelectedConfusionMatrix() {
  const container = document.getElementById("confusionMatrixContainer");
  const selVal = document.getElementById("selectConfusionModel").value;
  if (!container || !modelInsightsData) return;

  let cm, name, split;
  const valModels = modelInsightsData.validation_benchmark.models;
  const testData = modelInsightsData.held_out_test;

  if (selVal === "ensemble_test") {
    cm = testData.ensemble_metrics.confusion_matrix;
    name = "Primary Ensemble (55% XGB + 45% RoBERTa)";
    split = "Official Held-Out Test Set (6,665 reviews)";
  } else if (selVal === "xgboost_full_test") {
    cm = testData.xgboost_full_test_metrics.confusion_matrix;
    name = "Tuned XGBoost (Standalone)";
    split = "Official Held-Out Test Set (6,665 reviews)";
  } else if (valModels[selVal]) {
    cm = valModels[selVal].metrics.confusion_matrix;
    name = valModels[selVal].name;
    split = "Validation Benchmark (1,000 reviews)";
  } else {
    return;
  }

  const tn = cm[0][0];
  const fp = cm[0][1];
  const fn = cm[1][0];
  const tp = cm[1][1];

  const total = tn + fp + fn + tp;
  const acc = ((tn + tp) / total * 100).toFixed(3);
  const prec = ((tp) / (tp + fp) * 100).toFixed(3);
  const rec = ((tp) / (tp + fn) * 100).toFixed(3);
  const spec = ((tn) / (tn + fp) * 100).toFixed(3);

  container.innerHTML = `
    <div style="display:flex; flex-direction:column; align-items:center; gap:16px; width:100%; max-width:620px;">
      <div style="font-size:0.9rem; color:var(--text-muted); text-align:center;">
        <strong>${name}</strong> — ${split}
      </div>

      <div style="display:grid; grid-template-columns: 120px 180px 180px; gap:12px; width:100%;">
        <div></div>
        <div style="text-align:center; font-weight:700; color:var(--text-dim); font-size:0.8rem; text-transform:uppercase;">Predicted Genuine</div>
        <div style="text-align:center; font-weight:700; color:var(--text-dim); font-size:0.8rem; text-transform:uppercase;">Predicted Fake</div>

        <div style="display:flex; align-items:center; font-weight:700; color:var(--text-dim); font-size:0.8rem; text-transform:uppercase;">Actual Genuine</div>
        <div style="background:var(--genuine-green-soft); border:1px solid var(--genuine-green-border); border-radius:8px; padding:20px; text-align:center;">
          <div style="font-size:1.6rem; font-weight:800; color:#16a34a;">${tn.toLocaleString()}</div>
          <div style="font-size:0.75rem; color:#64748b; margin-top:4px;">True Negatives (TN)</div>
        </div>
        <div style="background:var(--fake-red-soft); border:1px solid var(--fake-red-border); border-radius:8px; padding:20px; text-align:center;">
          <div style="font-size:1.6rem; font-weight:800; color:#dc2626;">${fp.toLocaleString()}</div>
          <div style="font-size:0.75rem; color:#64748b; margin-top:4px;">False Positives (FP)</div>
        </div>

        <div style="display:flex; align-items:center; font-weight:700; color:var(--text-dim); font-size:0.8rem; text-transform:uppercase;">Actual Fake</div>
        <div style="background:var(--fake-red-soft); border:1px solid var(--fake-red-border); border-radius:8px; padding:20px; text-align:center;">
          <div style="font-size:1.6rem; font-weight:800; color:#dc2626;">${fn.toLocaleString()}</div>
          <div style="font-size:0.75rem; color:#64748b; margin-top:4px;">False Negatives (FN)</div>
        </div>
        <div style="background:var(--genuine-green-soft); border:1px solid var(--genuine-green-border); border-radius:8px; padding:20px; text-align:center;">
          <div style="font-size:1.6rem; font-weight:800; color:#16a34a;">${tp.toLocaleString()}</div>
          <div style="font-size:0.75rem; color:#64748b; margin-top:4px;">True Positives (TP)</div>
        </div>
      </div>

      <div style="display:flex; justify-content:space-around; width:100%; font-size:0.85rem; color:var(--text-muted); padding-top:12px; border-top:1px solid var(--border-color);">
        <span>Accuracy: <strong style="color:var(--text-main);">${acc}%</strong></span>
        <span>Precision: <strong style="color:var(--text-main);">${prec}%</strong></span>
        <span>Recall (Sensitivity): <strong style="color:#16a34a;">${rec}%</strong></span>
        <span>Specificity: <strong style="color:var(--text-main);">${spec}%</strong></span>
      </div>
    </div>
  `;
}

/* ================= UTILITIES ================= */
function escapeHtml(str) {
  if (!str) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function escapeQuote(str) {
  if (!str) return "";
  return String(str)
    .replace(/\\/g, "\\\\")
    .replace(/'/g, "\\'")
    .replace(/"/g, '\\"')
    .replace(/\n/g, " ");
}


// ============================================================================
// PREDICTION HISTORY & REPORT GENERATION HELPERS
// ============================================================================

let currentHistoryPage = 0;
const historyPageSize = 15;
let currentModalPredictionId = null;
let historySearchDebounceTimer = null;

function downloadSinglePdf(predId) {
  if (!predId) {
    alert("Prediction ID is not available.");
    return;
  }
  const cleanId = encodeURIComponent(predId);
  window.open(`/api/prediction/${cleanId}/pdf`, '_blank');
}

async function loadHistoryPage(page = 0) {
  currentHistoryPage = page;
  const tbody = document.getElementById("historyTableBody");
  if (!tbody) return;

  tbody.innerHTML = `<tr><td colspan="10" style="text-align:center; padding:24px; color:var(--text-dim);"><div class="spinner" style="margin:0 auto 10px;"></div>Loading database history...</td></tr>`;

  const search = (document.getElementById("historySearchInput") ? document.getElementById("historySearchInput").value : "").trim();
  const category = document.getElementById("historyCategoryFilter") ? document.getElementById("historyCategoryFilter").value : "ALL";

  const offset = page * historyPageSize;
  const url = `/api/history?limit=${historyPageSize}&offset=${offset}&category=${encodeURIComponent(category)}&search=${encodeURIComponent(search)}`;

  try {
    const res = await fetch(url);
    const data = await res.json();
    renderHistoryTable(data);
  } catch (err) {
    console.error("Failed to load history:", err);
    tbody.innerHTML = `<tr><td colspan="10" style="text-align:center; padding:24px; color:var(--fake-red);">Failed to load history records. Please check database connection.</td></tr>`;
  }
}

function renderHistoryTable(data) {
  const tbody = document.getElementById("historyTableBody");
  const paginationInfo = document.getElementById("historyPaginationInfo");
  const btnPrev = document.getElementById("btnPrevHistory");
  const btnNext = document.getElementById("btnNextHistory");

  if (!tbody) return;

  const records = data.records || [];
  const total = data.total || 0;
  const offset = data.offset || 0;

  if (records.length === 0) {
    tbody.innerHTML = `<tr><td colspan="10" style="text-align:center; padding:32px; color:var(--text-dim);">No prediction records found matching your filters.</td></tr>`;
    if (paginationInfo) paginationInfo.textContent = "Showing 0 of 0";
    if (btnPrev) btnPrev.disabled = true;
    if (btnNext) btnNext.disabled = true;
    return;
  }

  tbody.innerHTML = "";
  records.forEach(item => {
    const isFake = item.ensemble_prediction === "Potentially Fake";
    const hasRating = item.rating !== null && item.rating !== undefined && item.rating !== "";
    const starsStr = hasRating
      ? ("★".repeat(Math.min(5, Math.max(0, Math.round(Number(item.rating))))) + "☆".repeat(Math.max(0, 5 - Math.round(Number(item.rating)))))
      : "N/A";
    const predId = item.prediction_id || `PRED_${item.id}`;
    const dateStr = item.analysis_timestamp ? String(item.analysis_timestamp).slice(0, 19).replace('T', ' ') : (item.review_date || 'N/A');
    const sourceVal = (item.source || "single").toLowerCase();
    const fakeProbPct = (Number(item.ensemble_fake_prob || 0) * 100).toFixed(1);
    const genProbPct = (Number(item.ensemble_genuine_prob || 0) * 100).toFixed(1);
    const sourceBadgeCls = (sourceVal === 'bulk' || sourceVal.startsWith('csv_')) ? 'bulk' : ((sourceVal === 'amazon_url' || sourceVal.startsWith('url_')) ? 'amazon_url' : 'single');

    const row = document.createElement("tr");
    row.innerHTML = `
      <td>
        <code style="font-size:0.75rem; background:var(--primary-soft); color:var(--primary); padding:3px 6px; border-radius:4px; font-weight:600;">${predId}</code>
      </td>
      <td style="font-size:0.8rem; color:var(--text-dim); white-space:nowrap;">
        ${dateStr}
      </td>
      <td>
        <div style="font-weight:600; color:var(--text-main); font-size:0.88rem; max-width:180px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">
          ${escapeHtml(item.review_title || 'Untitled Review')}
        </div>
      </td>
      <td>
        <div style="font-size:0.78rem; color:var(--text-muted); max-width:240px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">
          ${escapeHtml(item.review_text || '')}
        </div>
      </td>
      <td style="color:#d97706; font-size:0.85rem; white-space:nowrap;">
        ${starsStr}
      </td>
      <td>
        <span class="sample-badge ${isFake ? 'fake' : 'genuine'}">${item.ensemble_prediction}</span>
      </td>
      <td>
        <strong style="color:var(--fake-red); font-size:0.88rem;">${fakeProbPct}%</strong>
      </td>
      <td>
        <strong style="color:var(--genuine-green); font-size:0.88rem;">${genProbPct}%</strong>
      </td>
      <td>
        <span class="badge-source ${sourceBadgeCls}">${escapeHtml(formatSourceLabel(sourceVal))}</span>
      </td>
      <td>
        <div style="display:flex; gap:6px; align-items:center;">
          <button class="btn btn-secondary btn-sm" onclick="inspectHistoryRecord('${predId}')" title="View Full Prediction Details">
            Inspect
          </button>
          <button class="btn btn-pdf btn-sm" onclick="downloadSinglePdf('${predId}')" title="Download Official PDF Audit Report">
            <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>
            PDF
          </button>
        </div>
      </td>
    `;
    tbody.appendChild(row);
  });

  const startIdx = offset + 1;
  const endIdx = Math.min(offset + records.length, total);
  if (paginationInfo) paginationInfo.textContent = `Showing ${startIdx} to ${endIdx} of ${total.toLocaleString()} reviews`;

  if (btnPrev) btnPrev.disabled = currentHistoryPage <= 0;
  if (btnNext) btnNext.disabled = endIdx >= total;
}

function debounceHistorySearch() {
  clearTimeout(historySearchDebounceTimer);
  historySearchDebounceTimer = setTimeout(() => {
    loadHistoryPage(0);
  }, 300);
}

function changeHistoryPage(delta) {
  const newPage = currentHistoryPage + delta;
  if (newPage >= 0) {
    loadHistoryPage(newPage);
  }
}

async function inspectHistoryRecord(predId) {
  try {
    const res = await fetch(`/api/prediction/${encodeURIComponent(predId)}`);
    if (!res.ok) {
      alert("Could not load prediction details.");
      return;
    }
    const data = await res.json();
    currentModalPredictionId = data.prediction_id;

    document.getElementById("histModalTitle").textContent = data.review_title || "Review Prediction Details";
    document.getElementById("histModalSubtitle").textContent = `Prediction ID: ${data.prediction_id} • Date: ${data.analysis_timestamp || data.review_date || 'N/A'}`;

    const isFake = data.ensemble_prediction === "Potentially Fake";
    const modalBody = document.getElementById("histModalBody");

    modalBody.innerHTML = `
      <div style="display:flex; align-items:center; justify-content:space-between; margin-bottom:16px; padding:12px; border-radius:8px; background:${isFake ? 'var(--fake-red-soft)' : 'var(--genuine-green-soft)'}; border:1px solid ${isFake ? 'var(--fake-red-border)' : 'var(--genuine-green-border)'};">
        <div>
          <span class="sample-badge ${isFake ? 'fake' : 'genuine'}">${data.ensemble_prediction}</span>
          <div style="font-size:0.8rem; color:var(--text-muted); margin-top:4px;">Validated 55% XGBoost + 45% RoBERTa (Threshold: 0.54)</div>
        </div>
        <div style="text-align:right;">
          <div style="font-size:1.4rem; font-weight:800; color:${isFake ? 'var(--fake-red)' : 'var(--genuine-green)'};">${(data.ensemble_fake_prob * 100).toFixed(1)}%</div>
          <div style="font-size:0.75rem; color:var(--text-dim);">Fake Probability</div>
        </div>
      </div>

      <div class="form-group">
        <label class="form-label">Full Review Content</label>
        <div style="background:#f8fafc; border:1px solid var(--border-color); border-radius:8px; padding:12px; font-size:0.88rem; color:var(--text-main); line-height:1.5;">
          ${escapeHtml(data.review_text || 'No text content.')}
        </div>
      </div>

      <div style="display:grid; grid-template-columns:1fr 1fr; gap:12px; margin-bottom:16px;">
        <div class="hero-stat-box">
          <div class="hero-stat-val" style="font-size:1rem; color:var(--primary);">${data.xgb_fake_prob != null ? (data.xgb_fake_prob * 100).toFixed(1) + '%' : 'N/A'}</div>
          <div class="hero-stat-lbl">Tuned XGBoost Score</div>
        </div>
        <div class="hero-stat-box">
          <div class="hero-stat-val" style="font-size:1rem; color:var(--teal);">${data.roberta_fake_prob != null ? (data.roberta_fake_prob * 100).toFixed(1) + '%' : 'N/A'}</div>
          <div class="hero-stat-lbl">RoBERTa Context Score</div>
        </div>
      </div>

      ${data.explanation_data && data.explanation_data.natural_language_explanation ? `
        <div class="disclaimer-box" style="margin-top:0; margin-bottom:12px;">
          <strong>Explainable AI Summary:</strong> ${escapeHtml(data.explanation_data.natural_language_explanation)}
        </div>
      ` : ""}

      <div style="font-size:0.82rem; color:var(--text-dim); margin-top:10px;">
        Reviewer ID: <code>${escapeHtml(data.reviewer_id || 'Unprovided')}</code> | Product ID: <code>${escapeHtml(data.product_id || 'Unprovided')}</code>
      </div>
    `;

    document.getElementById("historyDetailModal").classList.add("active");
  } catch (err) {
    console.error("Inspect record error:", err);
  }
}

function closeHistoryModal() {
  const modal = document.getElementById("historyDetailModal");
  if (modal) modal.classList.remove("active");
}

function downloadModalPdf() {
  if (currentModalPredictionId) {
    downloadSinglePdf(currentModalPredictionId);
  }
}

// ============================================================================
// MULTI-PLATFORM PRODUCT URL ANALYSIS & CSV FALLBACK
// ============================================================================

let amazonAnalysisResults = [];
let amazonFilteredResults = [];
let amazonCurrentPage = 1;
const AMAZON_PAGE_SIZE = 20;

const PLATFORM_DOMAIN_RULES = [
  { id: "amazon", name: "Amazon", pattern: /(^|\.)(amazon\.[a-z.]+|amzn\.to|a\.co|amzn\.in|amzn\.eu|amzn\.asia)$/i },
  { id: "flipkart", name: "Flipkart", pattern: /(^|\.)flipkart\.com$/i },
  { id: "ajio", name: "AJIO", pattern: /(^|\.)ajio\.com$/i, uploadOnly: true },
  { id: "myntra", name: "Myntra", pattern: /(^|\.)myntra\.com$/i, uploadOnly: true },
  { id: "mamaearth", name: "Mamaearth", pattern: /(^|\.)mamaearth\.in$/i, uploadOnly: true },
  { id: "ebay", name: "eBay", pattern: /(^|\.)ebay\.[a-z.]+$/i },
  { id: "walmart", name: "Walmart", pattern: /(^|\.)walmart\.(com|ca)$/i },
  { id: "target", name: "Target", pattern: /(^|\.)target\.com$/i },
  { id: "bestbuy", name: "Best Buy", pattern: /(^|\.)bestbuy\.(com|ca)$/i },
  { id: "newegg", name: "Newegg", pattern: /(^|\.)newegg\.(com|ca)$/i },
  { id: "aliexpress", name: "AliExpress", pattern: /(^|\.)aliexpress\.(com|us|ru)$/i },
  { id: "etsy", name: "Etsy", pattern: /(^|\.)etsy\.com$/i },
  { id: "steam", name: "Steam", pattern: /(^|\.)(store\.steampowered\.com|steamcommunity\.com|steampowered\.com)$/i },
  { id: "apple_app_store", name: "Apple App Store", pattern: /(^|\.)(apps\.apple\.com|itunes\.apple\.com)$/i },
  { id: "google_play", name: "Google Play Store", pattern: /^play\.google\.com$/i },
  { id: "wordpress_plugins", name: "WordPress.org Plugins", pattern: /(^|\.)wordpress\.org$/i },
  { id: "trustpilot", name: "Trustpilot", pattern: /(^|\.)trustpilot\.com$/i, uploadOnly: true },
  { id: "g2", name: "G2", pattern: /(^|\.)g2\.com$/i, uploadOnly: true },
  { id: "yelp", name: "Yelp", pattern: /(^|\.)yelp\.(com|co\.uk|ca)$/i, uploadOnly: true },
  { id: "google_places", name: "Google Maps / Places", pattern: /(^|\.)(maps\.google\.[a-z.]+|places\.googleapis\.com)$/i, pathCheck: () => true },
  { id: "google_places", name: "Google Maps / Places", pattern: /(^|\.)google\.com$/i, pathCheck: (p) => p.toLowerCase().startsWith("/maps") }
];

function formatSourceLabel(rawSource) {
  const s = String(rawSource || "single").toLowerCase();
  if (s === "bulk") return "Bulk Upload";
  if (s === "amazon_url") return "Amazon URL";
  if (s.startsWith("url_")) return s.replace("url_", "").replace(/_/g, " ").toUpperCase() + " URL";
  if (s.startsWith("csv_")) return s.replace("csv_", "").replace(/_/g, " ").toUpperCase() + " CSV";
  return "Single";
}

function handleProductUrlPlatformSelectChange() {
  const sel = document.getElementById("productUrlPlatformSelect");
  const formEl = document.getElementById("amazonUrlForm");
  const noticeEl = document.getElementById("urlUploadOnlyNotice");
  const noticeTitle = document.getElementById("urlUploadOnlyTitle");
  const noticeMsg = document.getElementById("urlUploadOnlyMessage");
  if (!sel || !formEl || !noticeEl) return;

  const pid = sel.value;
  const uploadOnlyIds = new Set(["ajio", "myntra", "mamaearth", "trustpilot", "g2", "yelp"]);
  if (uploadOnlyIds.has(pid)) {
    const cap = homeCapabilitiesData.find(c => c.platform_id === pid);
    const label = cap ? cap.platform_name : pid.toUpperCase();
    const reason = (cap && cap.access_summary) || `Automated URL extraction is unavailable for ${label}. Use CSV/XLSX review upload instead.`;
    if (noticeTitle) noticeTitle.textContent = `${label} — Upload Only`;
    if (noticeMsg) noticeMsg.textContent = reason;
    noticeEl.style.display = "block";
    formEl.style.display = "none";
    toggleUrlCsvFallback(true);
  } else {
    noticeEl.style.display = "none";
    formEl.style.display = "block";
  }
}

function openUploadForSelectedUrlPlatform() {
  const sel = document.getElementById("productUrlPlatformSelect");
  const bulkPlat = document.getElementById("bulkPlatformSelect");
  if (sel && bulkPlat && sel.value && sel.value !== "auto") {
    bulkPlat.value = sel.value;
  }
  switchTab("bulk-review");
}

function detectPlatformFromUrlInput(rawUrl) {
  try {
    const parsed = new URL(rawUrl.trim());
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
    const host = parsed.hostname.toLowerCase();
    const path = parsed.pathname || "";
    for (const rule of PLATFORM_DOMAIN_RULES) {
      if (rule.pattern.test(host) && (!rule.pathCheck || rule.pathCheck(path))) {
        return rule;
      }
    }
    return { id: "unsupported", name: host };
  } catch (_) {
    return null;
  }
}

function updateDetectedPlatformPreview() {
  const inputEl = document.getElementById("amazonProductUrlInput");
  const pill = document.getElementById("detectedPlatformPill");
  const bar = document.getElementById("supportedPlatformsBar");
  if (!inputEl || !pill || !bar) return;

  const val = inputEl.value.trim();
  const detected = val ? detectPlatformFromUrlInput(val) : null;

  bar.querySelectorAll(".platform-pill").forEach(el => {
    const pid = el.getAttribute("data-platform");
    if (detected && pid === detected.id) el.classList.add("active");
    else el.classList.remove("active");
  });

  if (!val) {
    pill.textContent = "Auto-Detect Ready";
    pill.style.background = "var(--secondary-soft)";
    pill.style.borderColor = "#bfdbfe";
    pill.style.color = "var(--secondary)";
  } else if (!detected) {
    pill.textContent = "Enter valid http(s) URL";
    pill.style.background = "var(--amber-soft)";
    pill.style.borderColor = "var(--amber-border)";
    pill.style.color = "#92400E";
  } else if (detected.id === "unsupported") {
    pill.textContent = `Unsupported: ${detected.name}`;
    pill.style.background = "var(--fake-red-soft)";
    pill.style.borderColor = "var(--fake-red-border)";
    pill.style.color = "var(--fake-red)";
  } else if (detected.uploadOnly) {
    pill.textContent = `Upload Only: ${detected.name}`;
    pill.style.background = "var(--amber-soft)";
    pill.style.borderColor = "var(--amber-border)";
    pill.style.color = "#92400E";
  } else {
    pill.textContent = `Detected: ${detected.name}`;
    pill.style.background = "var(--primary-soft)";
    pill.style.borderColor = "#99f6e4";
    pill.style.color = "var(--primary-hover)";
  }
}

function isValidHttpUrlInput(value) {
  try {
    const parsed = new URL(value);
    return parsed.protocol === "http:" || parsed.protocol === "https:";
  } catch (_) {
    return false;
  }
}

function showAmazonError(title, message, variant = "error", showCsvFallbackBtn = true) {
  const banner = document.getElementById("amazonErrorBanner");
  const titleEl = document.getElementById("amazonErrorTitle");
  const msgEl = document.getElementById("amazonErrorMessage");
  const fallbackBtn = document.getElementById("btnErrorCsvFallback");
  if (!banner || !titleEl || !msgEl) return;

  banner.className = variant === "warning" ? "alert-banner warning" : "alert-banner";
  titleEl.textContent = title;
  msgEl.textContent = message;
  if (fallbackBtn) {
    fallbackBtn.style.display = showCsvFallbackBtn ? "inline-flex" : "none";
  }
  banner.style.display = "block";
}

function hideAmazonError() {
  const banner = document.getElementById("amazonErrorBanner");
  if (banner) banner.style.display = "none";
}

function toggleUrlCsvFallback(forceOpen) {
  const card = document.getElementById("urlCsvFallbackCard");
  if (!card) return;
  const shouldShow = typeof forceOpen === "boolean" ? forceOpen : card.style.display === "none";
  card.style.display = shouldShow ? "block" : "none";
}

function openUrlCsvFallback() {
  toggleUrlCsvFallback(true);
  const card = document.getElementById("urlCsvFallbackCard");
  if (card) card.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

function initUrlFallbackDropzone() {
  const dz = document.getElementById("urlCsvDropzone");
  if (!dz) return;

  ["dragenter", "dragover"].forEach(ev => {
    dz.addEventListener(ev, e => {
      e.preventDefault();
      dz.classList.add("dragover");
    });
  });

  ["dragleave", "drop"].forEach(ev => {
    dz.addEventListener(ev, e => {
      e.preventDefault();
      dz.classList.remove("dragover");
    });
  });

  dz.addEventListener("drop", e => {
    const files = e.dataTransfer.files;
    if (files && files.length > 0) {
      runUrlFallbackCsvUpload(files[0]);
    }
  });
}

function handleUrlFallbackCsvSelected(e) {
  const files = e.target.files;
  if (files && files.length > 0) {
    runUrlFallbackCsvUpload(files[0]);
  }
}

async function runUrlFallbackCsvUpload(file) {
  hideAmazonError();
  const ext = (file.name.split(".").pop() || "").toLowerCase();
  if (!["csv", "xlsx", "xls"].includes(ext)) {
    showAmazonError("Invalid Fallback File", "Please upload a .csv, .xlsx, or .xls file containing product reviews.", "warning", false);
    return;
  }

  const dropzone = document.getElementById("urlCsvDropzone");
  const loading = document.getElementById("urlFallbackLoadingIndicator");
  const resultsSec = document.getElementById("amazonResultsSection");

  dropzone.style.display = "none";
  loading.classList.add("active");
  resultsSec.style.display = "none";

  const formData = new FormData();
  formData.append("file", file);
  formData.append("mapping_json", JSON.stringify({}));

  try {
    const res = await fetch("/api/predict/bulk", {
      method: "POST",
      body: formData
    });
    const data = await res.json();
    if (!res.ok) {
      throw new Error(data.detail || "CSV fallback analysis failed.");
    }

    const results = data.results || [];
    const avgFakeProb = results.length
      ? results.reduce((acc, r) => acc + Number(r.fake_prob || 0), 0) / results.length
      : 0;

    renderAmazonResults({
      platform: "csv_fallback",
      platform_name: "CSV Fallback",
      product: {
        product_id: (results[0] && results[0].product_id) ? results[0].product_id : file.name,
        title: `CSV Fallback Upload: ${file.name}`,
        domain: "Local CSV Upload",
        url: ""
      },
      batch_id: data.batch_id,
      total_extracted: data.total_uploaded,
      analyzed_count: data.analyzed_count,
      fake_count: data.fake_count,
      genuine_count: data.genuine_count,
      fake_pct: data.fake_pct,
      genuine_pct: data.genuine_pct,
      average_fake_prob: avgFakeProb,
      average_fake_pct: Number((avgFakeProb * 100).toFixed(1)),
      results: results
    });
    if (!data.ml_analysis_gated) {
      loadDashboardStats();
      loadHistoryPage(0);
    }
  } catch (err) {
    showAmazonError("CSV Fallback Error", err.message || "Unable to analyse CSV file.", "error", false);
  } finally {
    loading.classList.remove("active");
    dropzone.style.display = "block";
    const fileInput = document.getElementById("urlFallbackCsvInput");
    if (fileInput) fileInput.value = "";
  }
}

let amazonUrlInFlight = false;

async function handleAmazonUrlSubmit(e) {
  e.preventDefault();
  if (amazonUrlInFlight) return;
  hideAmazonError();
  updateDetectedPlatformPreview();

  const inputEl = document.getElementById("amazonProductUrlInput");
  const btn = document.getElementById("btnFetchAmazonReviews");
  const loading = document.getElementById("amazonLoadingIndicator");
  const loadingTitle = document.getElementById("amazonLoadingTitle");
  const resultsSec = document.getElementById("amazonResultsSection");

  const rawUrl = (inputEl ? inputEl.value : "").trim();
  if (!rawUrl) {
    showAmazonError("Invalid Product URL", "Please paste a product URL before clicking Fetch Reviews.", "warning", true);
    return;
  }

  if (!isValidHttpUrlInput(rawUrl)) {
    showAmazonError(
      "Invalid Product URL",
      "Please enter a complete URL starting with http:// or https:// (for example, https://www.amazon.com/dp/B08N5WRWNW).",
      "warning",
      true
    );
    return;
  }

  const previewPlatform = detectPlatformFromUrlInput(rawUrl);
  if (loadingTitle) {
    loadingTitle.textContent = (previewPlatform && previewPlatform.id !== "unsupported")
      ? `Fetching ${previewPlatform.name} Reviews...`
      : "Detecting Platform & Fetching Reviews...";
  }

  const originalBtnHtml = btn.innerHTML;
  amazonUrlInFlight = true;
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner" style="width:16px;height:16px;border-width:2px;"></span> Fetching...`;
  loading.classList.add("active");
  resultsSec.style.display = "none";

  try {
    const res = await fetch("/api/predict/product-url", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: rawUrl })
    });

    let data = null;
    try {
      data = await res.json();
    } catch (_) {
      data = null;
    }

    if (!res.ok) {
      const detail = (data && data.detail) ? data.detail : `Request failed with HTTP ${res.status}.`;
      const errorCode = data && data.error_code ? data.error_code : "";
      const outcomeCode = data && data.outcome ? data.outcome : "";
      const restrictionType = data && data.restriction_type ? data.restriction_type : "";
      const diag = (data && data.diagnostics && typeof data.diagnostics === "object") ? data.diagnostics : null;
      const isWarning = (
        res.status === 403 ||
        res.status === 404 ||
        res.status === 429 ||
        res.status === 503 ||
        errorCode === "unsupported_platform" ||
        errorCode === "api_credential_missing"
      );
      const restrictionTitles = {
        authentication_required: "Authentication Required",
        captcha_or_bot_protection: "CAPTCHA / Anti-Bot Protection",
        http_403: "HTTP 403 Access Restriction"
      };
      const outcomeTitleMap = {
        SUCCESS_ZERO_REVIEWS: "No Reviews Returned by Extraction Service",
        ACTOR_FAILED: "Review Extraction Actor Failed",
        EXTRACTION_BLOCKED: "Extraction Blocked / Access Restricted",
        INVALID_PRODUCT_URL: "Invalid Product URL",
        DATASET_RETRIEVAL_FAILED: "Dataset Retrieval Failed",
        INVALID_ACTOR_RESPONSE: "Invalid Extraction Response"
      };
      const titleMap = {
        unsupported_platform: "Unsupported Website",
        invalid_url: "Invalid URL",
        invalid_identifier: "Invalid Product or App Identifier",
        unsafe_redirect: "Unsafe Redirect Blocked",
        access_restricted: restrictionTitles[restrictionType] || "Access Restricted",
        rate_limited: "HTTP 429 Rate Limit Reached",
        api_credential_missing: "API Credential Missing",
        api_quota_exceeded: "API Quota Exceeded",
        reviews_unavailable: "No Reviews Returned by Extraction Service",
        invalid_actor_response: "Invalid Extraction Response",
        dataset_retrieval_failed: "Dataset Retrieval Failed",
        actor_failed: "Review Extraction Actor Failed",
        extraction_error: "Review Extraction Failed",
        network_timeout: "Network Timeout",
        request_error: "Network Request Error"
      };
      const statusFallbackMap = {
        400: "Invalid URL",
        401: "Authentication Required",
        403: "Access Restricted",
        404: "No Reviews Returned by Extraction Service",
        422: "Review Extraction Failed",
        429: "Rate Limit / Quota Exceeded",
        502: "Review Extraction Service Error",
        503: "API Credential Missing",
        504: "Network Timeout"
      };
      let displayDetail = detail;
      if (outcomeCode === "SUCCESS_ZERO_REVIEWS" && (!displayDetail || !displayDetail.includes("does not necessarily mean"))) {
        displayDetail = "No reviews were returned by the review extraction service for this product. This does not necessarily mean the product has no customer reviews.";
      }
      if (diag) {
        const diagParts = [];
        if (diag.product_id) diagParts.push(`Product ID: ${diag.product_id}`);
        if (diag.actor_run_status) diagParts.push(`Run Status: ${diag.actor_run_status}`);
        if (diag.dataset_retrieval_status) diagParts.push(`Dataset: ${diag.dataset_retrieval_status}`);
        if (diag.dataset_item_count !== null && diag.dataset_item_count !== undefined) diagParts.push(`Items: ${diag.dataset_item_count}`);
        if (diag.extraction_duration_ms !== null && diag.extraction_duration_ms !== undefined) diagParts.push(`Duration: ${diag.extraction_duration_ms} ms`);
        if (diagParts.length > 0) {
          displayDetail = `${displayDetail} (${diagParts.join(" | ")})`;
        }
      }
      showAmazonError(
        outcomeTitleMap[outcomeCode] || titleMap[errorCode] || statusFallbackMap[res.status] || "Unable to Analyse Product URL",
        displayDetail,
        isWarning ? "warning" : "error",
        true
      );
      if (
        errorCode === "access_restricted" ||
        errorCode === "reviews_unavailable" ||
        errorCode === "unsupported_platform" ||
        errorCode === "api_credential_missing" ||
        errorCode === "rate_limited" ||
        errorCode === "api_quota_exceeded" ||
        errorCode === "invalid_actor_response" ||
        errorCode === "dataset_retrieval_failed" ||
        errorCode === "actor_failed" ||
        outcomeCode === "SUCCESS_ZERO_REVIEWS"
      ) {
        toggleUrlCsvFallback(true);
      }
      return;
    }

    renderAmazonResults(data);
    if (!data.ml_analysis_gated) {
      loadDashboardStats();
      loadHistoryPage(0);
    }
  } catch (err) {
    showAmazonError(
      "Network / Request Error",
      "Could not complete the request to ReviewShield backend: " + (err && err.message ? err.message : "Unknown error"),
      "error",
      true
    );
  } finally {
    amazonUrlInFlight = false;
    loading.classList.remove("active");
    btn.disabled = false;
    btn.innerHTML = originalBtnHtml;
  }
}

let amazonGoogleAttrState = null;
let amazonIsMlGatedState = false;

function isSafeHttpUrl(rawUrl) {
  if (!rawUrl || typeof rawUrl !== "string") return null;
  const trimmed = rawUrl.trim();
  if (!trimmed) return null;
  try {
    const parsed = new URL(trimmed);
    if (parsed.protocol === "http:" || parsed.protocol === "https:") {
      return parsed.href;
    }
  } catch (_) {
    return null;
  }
  return null;
}

function renderGoogleAttributionBannerHtml(data, gpAttr, product) {
  const safePlaceUri = isSafeHttpUrl((gpAttr && gpAttr.place_google_maps_uri) || (product && product.google_maps_uri));
  const brandingText = (gpAttr && gpAttr.attribution_text) ? gpAttr.attribution_text : "Powered by Google / Google Maps";
  const billingText = (gpAttr && gpAttr.billing_disclosure)
    ? gpAttr.billing_disclosure
    : "Requesting the reviews field triggers the Places API (New) Place Details Enterprise + Atmosphere SKU. Google Cloud Billing must be enabled. Charges depend on current Google Maps Platform pricing.";
  const gatingNotice = data && data.ml_analysis_gated
    ? (data.ml_gating_reason || "Automated ML scoring and database persistence are disabled for Google Maps reviews under Google Maps Platform Terms.")
    : "";

  return `
    <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px; margin-bottom:6px;">
      <div style="display:flex; align-items:center; gap:8px; flex-wrap:wrap;">
        <span style="display:inline-flex; align-items:center; padding:2px 8px; border-radius:999px; background:#1d4ed8; color:#ffffff; font-weight:700; font-size:0.74rem; letter-spacing:0.02em;">Google Maps Content</span>
        <strong>${escapeHtml(brandingText)}</strong>
      </div>
      ${safePlaceUri ? `<a href="${escapeHtml(safePlaceUri)}" target="_blank" rel="noopener noreferrer" style="color:#1d4ed8; font-weight:600; text-decoration:underline;">View Place on Google Maps &rarr;</a>` : ""}
    </div>
    ${gatingNotice ? `<div style="margin-bottom:4px;"><strong>Policy Notice:</strong> ${escapeHtml(gatingNotice)}</div>` : ""}
    <div style="font-size:0.78rem; color:#1e40af;"><strong>Billing Tier:</strong> ${escapeHtml(billingText)}</div>
  `;
}

function renderGoogleReviewAuthorAndSourceHtml(attr, fallbackName, placeMapsUri) {
  const authorName = (attr && attr.author_display_name) || fallbackName || "";
  const safeAuthorUri = isSafeHttpUrl(attr && attr.author_uri);
  const safePhotoUri = isSafeHttpUrl(attr && attr.author_photo_uri);
  const safeReviewUri = isSafeHttpUrl((attr && attr.review_google_maps_uri) || placeMapsUri);
  const relTime = (attr && attr.relative_publish_time_description) ? String(attr.relative_publish_time_description) : "";

  const photoHtml = safePhotoUri
    ? `<img src="${escapeHtml(safePhotoUri)}" alt="${escapeHtml(authorName || "Google reviewer")}" referrerpolicy="no-referrer" loading="lazy" style="width:20px; height:20px; border-radius:50%; object-fit:cover; vertical-align:middle; margin-right:6px;">`
    : "";
  const authorLabelHtml = authorName
    ? (safeAuthorUri
        ? `<a href="${escapeHtml(safeAuthorUri)}" target="_blank" rel="noopener noreferrer" style="color:#1d4ed8; font-weight:600; text-decoration:underline;">${escapeHtml(authorName)}</a>`
        : `<span style="font-weight:600; color:var(--text-main);">${escapeHtml(authorName)}</span>`)
    : `<span style="color:var(--text-dim);">Author unavailable</span>`;
  const sourceLinkHtml = safeReviewUri
    ? `<a href="${escapeHtml(safeReviewUri)}" target="_blank" rel="noopener noreferrer" style="color:#1d4ed8; font-size:0.74rem; font-weight:600; text-decoration:underline; margin-left:8px;">View on Google Maps &rarr;</a>`
    : "";
  const timeHtml = relTime ? `<span style="color:var(--text-dim); font-size:0.74rem; margin-left:6px;">(${escapeHtml(relTime)})</span>` : "";

  return `
    <div style="display:flex; align-items:center; flex-wrap:wrap; gap:4px; margin-bottom:4px; font-size:0.78rem;">
      ${photoHtml}${authorLabelHtml}${timeHtml}${sourceLinkHtml}
      <span style="font-size:0.7rem; color:#1e40af; background:#dbeafe; padding:1px 6px; border-radius:4px; margin-left:4px;">Google Maps</span>
    </div>
  `;
}

function renderAmazonResults(data) {
  const product = data.product || {};
  const platformName = data.platform_name || "Amazon";
  const productId = product.product_id || product.asin || "N/A";
  const isGoogle = data.platform === "google_places" || data.platform === "google_maps" || Boolean(data.google_places_attribution);
  const gpAttr = data.google_places_attribution || null;
  amazonGoogleAttrState = isGoogle ? (gpAttr || { place_google_maps_uri: product.google_maps_uri || null }) : null;
  amazonIsMlGatedState = Boolean(data.ml_analysis_gated);
  amazonAnalysisResults = data.results || [];
  amazonFilteredResults = [...amazonAnalysisResults];

  const platformBadge = document.getElementById("amazonPlatformBadge");
  if (platformBadge) platformBadge.textContent = platformName;

  document.getElementById("amazonProductTitle").textContent = product.title || `${platformName} Product (${productId})`;
  document.getElementById("amazonProductAsin").textContent = productId;
  document.getElementById("amazonProductDomain").textContent = product.domain || platformName;

  const srcLink = document.getElementById("amazonSourceLink");
  const srcLinkWrap = document.getElementById("amazonSourceLinkWrap");
  const preferredPlaceUrl = isGoogle
    ? (isSafeHttpUrl((gpAttr && gpAttr.place_google_maps_uri) || product.google_maps_uri) || isSafeHttpUrl(product.url))
    : isSafeHttpUrl(product.url);
  if (srcLink && srcLinkWrap) {
    if (preferredPlaceUrl) {
      srcLink.href = preferredPlaceUrl;
      srcLink.innerHTML = isGoogle ? "View on Google Maps &rarr;" : "Open Product Page &rarr;";
      srcLinkWrap.style.display = "inline";
    } else {
      srcLinkWrap.style.display = "none";
    }
  }

  const gpBanner = document.getElementById("amazonGoogleAttributionBanner");
  if (gpBanner) {
    if (isGoogle) {
      gpBanner.innerHTML = renderGoogleAttributionBannerHtml(data, gpAttr, product);
      gpBanner.style.display = "block";
    } else {
      gpBanner.style.display = "none";
      gpBanner.innerHTML = "";
    }
  }

  const fakePct = Number(data.fake_pct || 0);
  const genuinePct = Number(data.genuine_pct || 0);
  const hasAvgFake = data.average_fake_pct !== null && data.average_fake_pct !== undefined;
  const avgFakePct = hasAvgFake ? Number(data.average_fake_pct) : null;

  const totalExtracted = Number(data.total_extracted ?? data.analyzed_count ?? 0);
  const totalAnalyzed = Number(data.analyzed_count || 0);
  document.getElementById("amazonTotalReviews").textContent = totalAnalyzed.toLocaleString();
  const metaEl = document.getElementById("amazonExtractedMeta");
  if (metaEl) {
    metaEl.textContent = data.ml_analysis_gated
      ? `${totalExtracted.toLocaleString()} extracted (ML gated)`
      : `${totalExtracted.toLocaleString()} extracted`;
  }
  document.getElementById("amazonFakeCount").textContent = data.ml_analysis_gated ? "—" : (data.fake_count || 0).toLocaleString();
  document.getElementById("amazonFakePct").textContent = data.ml_analysis_gated ? "ML gated" : `${fakePct}% of analysed`;
  document.getElementById("amazonGenuineCount").textContent = data.ml_analysis_gated ? "—" : (data.genuine_count || 0).toLocaleString();
  document.getElementById("amazonGenuinePct").textContent = data.ml_analysis_gated ? "ML gated" : `${genuinePct}% of analysed`;
  document.getElementById("amazonAvgFakePct").textContent = data.ml_analysis_gated || avgFakePct === null ? "Gated" : `${avgFakePct}%`;

  document.getElementById("amazonProbFakeBar").style.width = `${data.ml_analysis_gated ? 0 : fakePct}%`;
  document.getElementById("amazonProbGenuineBar").style.width = `${data.ml_analysis_gated ? 0 : genuinePct}%`;
  document.getElementById("amazonProbFakeLegend").textContent = data.ml_analysis_gated
    ? "Potentially Fake: Policy Gated"
    : `Potentially Fake: ${data.fake_count} (${fakePct}%)`;
  document.getElementById("amazonProbGenuineLegend").textContent = data.ml_analysis_gated
    ? "Potentially Genuine: Policy Gated"
    : `Potentially Genuine: ${data.genuine_count} (${genuinePct}%)`;

  const badge = document.getElementById("amazonOverallVerdictBadge");
  if (data.ml_analysis_gated) {
    badge.className = "verdict-badge";
    badge.textContent = isGoogle ? "Google Maps (ML Gated)" : `${platformName} (ML Gated)`;
  } else {
    const majorityFake = data.fake_count > data.genuine_count;
    badge.className = `verdict-badge ${majorityFake ? "fake" : "genuine"}`;
    badge.textContent = majorityFake ? "⚠️ Elevated Fake Risk" : "✓ Mostly Genuine";
  }

  const sourceNote = data.platform === "csv_fallback"
    ? "via CSV fallback upload"
    : `from ${escapeHtml(platformName)} (${escapeHtml(productId)})`;

  if (data.ml_analysis_gated) {
    if (isGoogle) {
      document.getElementById("amazonOverallSummaryText").innerHTML =
        `<strong>Transient Google Maps Display:</strong> Retrieved <strong>${totalExtracted}</strong> Google Maps review(s) (${escapeHtml(productId)}) with Google attribution. ` +
        `<strong>0</strong> reviews were sent to ML scoring or saved to SQLite (policy gated).`;
    } else {
      document.getElementById("amazonOverallSummaryText").innerHTML =
        `<strong>Policy-Gated Platform (${escapeHtml(platformName)}):</strong> ${escapeHtml(data.ml_gating_reason || "Automated extraction/ML scoring and SQLite storage are disabled for this platform under platform policy.")} ` +
        `<strong>0</strong> reviews were sent to ML scoring or saved to SQLite.`;
    }
  } else {
    document.getElementById("amazonOverallSummaryText").innerHTML =
      `<strong>Analysis Summary:</strong> Extracted <strong>${totalExtracted}</strong> and analysed <strong>${totalAnalyzed}</strong> reviews ${sourceNote}. ` +
      `<strong>${data.genuine_count}</strong> (${genuinePct}%) were classified as <strong>Potentially Genuine</strong> and <strong>${data.fake_count}</strong> (${fakePct}%) were flagged as <strong>Potentially Fake</strong> ` +
      `(mean ensemble fake risk: <strong>${avgFakePct ?? 0}%</strong>).`;
  }

  document.getElementById("amazonTableSearch").value = "";
  document.getElementById("amazonFilterPrediction").value = "ALL";
  amazonCurrentPage = 1;
  renderAmazonTable();
  document.getElementById("amazonResultsSection").style.display = "block";
}

function filterAmazonTable() {
  const q = (document.getElementById("amazonTableSearch").value || "").toLowerCase();
  const filterPred = document.getElementById("amazonFilterPrediction").value;
  const sortMode = document.getElementById("amazonSortSelect") ? document.getElementById("amazonSortSelect").value : "default";

  const filtered = amazonAnalysisResults.filter(row => {
    const matchesSearch =
      !q ||
      (row.review_text && row.review_text.toLowerCase().includes(q)) ||
      (row.review_title && row.review_title.toLowerCase().includes(q)) ||
      (row.reviewer_name && row.reviewer_name.toLowerCase().includes(q)) ||
      (row.row_id && row.row_id.toString().includes(q));

    const matchesPred = filterPred === "ALL" || row.prediction === filterPred;
    return matchesSearch && matchesPred;
  });

  amazonFilteredResults = sortReviewResultsArray(filtered, sortMode);
  amazonCurrentPage = 1;
  renderAmazonTable();
}

function renderAmazonTable() {
  const tbody = document.getElementById("amazonTableBody");
  if (!tbody) return;

  const total = amazonFilteredResults.length;
  const startIdx = (amazonCurrentPage - 1) * AMAZON_PAGE_SIZE;
  const endIdx = Math.min(startIdx + AMAZON_PAGE_SIZE, total);
  const pageItems = amazonFilteredResults.slice(startIdx, endIdx);

  tbody.innerHTML = "";
  if (pageItems.length === 0) {
    tbody.innerHTML = `<tr><td colspan="8" style="text-align:center; padding: 20px;">No matching reviews found.</td></tr>`;
  } else {
    pageItems.forEach(item => {
      const isGated = Boolean(item.ml_gated || amazonIsMlGatedState);
      const isFake = !isGated && item.prediction === "Potentially Fake";
      const ratingStr = (item.rating !== null && item.rating !== undefined && item.rating !== "")
        ? `★ ${escapeHtml(String(item.rating))}`
        : "N/A";
      const itemAttr = item.attribution || null;
      const placeMapsUri = amazonGoogleAttrState ? amazonGoogleAttrState.place_google_maps_uri : null;
      const isGoogleRow = Boolean(amazonGoogleAttrState || item.source_platform === "google_places" || item.source_platform === "google_maps");
      const googleHeaderHtml = isGoogleRow
        ? renderGoogleReviewAuthorAndSourceHtml(itemAttr, item.reviewer_name, placeMapsUri)
        : "";
      const nonGoogleMetaHtml = !isGoogleRow
        ? `<div style="font-size:0.74rem; color:var(--text-dim); margin-top:4px; display:flex; gap:10px; flex-wrap:wrap; align-items:center;">
             <span>Reviewer: <strong>${escapeHtml(item.reviewer_name || "N/A")}</strong></span>
             <span>Helpful votes: ${item.helpful_votes !== null && item.helpful_votes !== undefined ? escapeHtml(String(item.helpful_votes)) : "N/A"}</span>
             ${item.verified_purchase === true ? '<span style="color:var(--teal); font-weight:600;">Verified Purchase</span>' : ""}
           </div>`
        : "";
      const safeRowMapsUri = isSafeHttpUrl((itemAttr && itemAttr.review_google_maps_uri) || placeMapsUri);
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${item.row_id}</td>
        <td style="white-space:nowrap;">${ratingStr}</td>
        <td>
          ${googleHeaderHtml}
          <div style="font-weight:600; color:var(--text-main);">${escapeHtml(item.review_title || (googleHeaderHtml ? "Google Maps Review" : "Untitled"))}</div>
          <div style="font-size:0.8rem; color:var(--text-muted); max-width: 340px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;" title="${escapeHtml(item.review_text || "")}">
            ${item.review_text ? escapeHtml(item.preview || item.review_text) : (item.review_title ? '<span style="font-style:italic; color:var(--text-dim);">Title-only review (no body text)</span>' : '')}
          </div>
          ${nonGoogleMetaHtml}
        </td>
        <td style="font-size:0.8rem; color:var(--text-dim); white-space:nowrap;">${escapeHtml(item.review_date || "N/A")}</td>
        <td>${isGated || item.fake_pct === null || item.fake_pct === undefined ? '<span style="color:var(--text-dim);">Gated</span>' : `<strong style="color:#dc2626;">${item.fake_pct}%</strong>`}</td>
        <td>${isGated || item.genuine_pct === null || item.genuine_pct === undefined ? '<span style="color:var(--text-dim);">Gated</span>' : `<strong style="color:#16a34a;">${item.genuine_pct}%</strong>`}</td>
        <td>${isGated ? `<span class="sample-badge" style="background:#dbeafe; color:#1e40af;">${escapeHtml(item.prediction || "Policy Gated")}</span>` : `<span class="sample-badge ${isFake ? "fake" : "genuine"}">${escapeHtml(item.prediction)}</span>`}</td>
        <td>
          <div style="display:flex; gap:6px; align-items:center;">
            ${isGated
              ? (safeRowMapsUri ? `<a class="btn btn-secondary btn-sm" href="${escapeHtml(safeRowMapsUri)}" target="_blank" rel="noopener noreferrer">Source &rarr;</a>` : '<span style="font-size:0.75rem; color:var(--text-dim);">Gated</span>')
              : `<button class="btn btn-secondary btn-sm" onclick="inspectAmazonReviewInSingle(${item.row_id})">Inspect</button>${item.prediction_id ? `<button class="btn btn-pdf btn-sm" onclick="downloadSinglePdf('${escapeQuote(item.prediction_id)}')">PDF</button>` : ""}`}
          </div>
        </td>
      `;
      tbody.appendChild(tr);
    });
  }

  const info = document.getElementById("amazonPaginationInfo");
  if (info) {
    info.textContent = total > 0 ? `Showing ${startIdx + 1} to ${endIdx} of ${total} reviews` : "0 reviews";
  }

  document.getElementById("btnAmazonPrevPage").disabled = amazonCurrentPage <= 1;
  document.getElementById("btnAmazonNextPage").disabled = endIdx >= total;
}

function changeAmazonPage(delta) {
  amazonCurrentPage += delta;
  renderAmazonTable();
}

function inspectAmazonReviewInSingle(rowId) {
  const item = amazonAnalysisResults.find(r => r.row_id === rowId);
  if (!item) return;

  document.getElementById("singleTitle").value = item.review_title || "";
  document.getElementById("singleText").value = item.review_text || "";
  document.getElementById("singleRating").value = item.rating || 5;
  updateStars(item.rating || 5);
  document.getElementById("singleDate").value = /^\d{4}-\d{2}-\d{2}$/.test(item.review_date || "")
    ? item.review_date
    : "";
  document.getElementById("singleReviewerId").value = item.reviewer_id || "";
  document.getElementById("singleProductId").value = item.product_id || "";

  switchTab("single-review");
  document.getElementById("singleReviewForm").requestSubmit();
}

async function exportAmazonToCSV() {
  if (amazonIsMlGatedState) {
    alert("CSV export is disabled for Google Maps Places reviews under Google Maps Platform redistribution and storage restrictions.");
    return;
  }
  if (!amazonAnalysisResults || amazonAnalysisResults.length === 0) {
    alert("No extracted review analysis data available to export.");
    return;
  }

  try {
    const res = await fetch("/api/export/bulk", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ results: amazonAnalysisResults })
    });

    if (!res.ok) throw new Error("Export failed.");

    const blob = await res.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "reviewshield_amazon_url_analysis.csv";
    document.body.appendChild(a);
    a.click();
    a.remove();
  } catch (err) {
    alert("Failed to download CSV: " + err.message);
  }
}

// ============================================================================
// REVIEW SOURCES MANAGER & UNIVERSAL EXTRACTION (PHASE A0 STEP 5)
// ============================================================================

let rsCachedPlatforms = [];
let rsHasLoaded = false;
let rsLoadInFlight = false;
let rsValidateInFlight = false;
let rsFetchInFlight = false;
const rsCheckingPlatforms = new Set();

const CONNECTOR_STATUS_META = {
  SUCCESS: { label: "SUCCESS", cls: "rs-status-success", title: "Extraction Succeeded" },
  CONFIGURED: { label: "CONFIGURED", cls: "rs-status-configured", title: "Configured" },
  NOT_CONFIGURED: { label: "NOT_CONFIGURED", cls: "rs-status-not-configured", title: "Credentials Not Configured" },
  ACCESS_RESTRICTED: { label: "ACCESS_RESTRICTED", cls: "rs-status-access-restricted", title: "Access Restricted" },
  CAPTCHA_REQUIRED: { label: "CAPTCHA_REQUIRED", cls: "rs-status-captcha-required", title: "CAPTCHA / Anti-Bot Protection" },
  RATE_LIMITED: { label: "RATE_LIMITED", cls: "rs-status-rate-limited", title: "Rate Limit Exceeded" },
  NETWORK_TIMEOUT: { label: "NETWORK_TIMEOUT", cls: "rs-status-network-timeout", title: "Network Timeout" },
  PARTIAL_SUCCESS: { label: "PARTIAL_SUCCESS", cls: "rs-status-partial-success", title: "Partial Extraction" },
  UNSUPPORTED: { label: "UNSUPPORTED", cls: "rs-status-unsupported", title: "Unsupported Platform / URL" },
  AUTHENTICATION_FAILED: { label: "AUTHENTICATION_FAILED", cls: "rs-status-authentication-failed", title: "Authentication Failed" },
  CONNECTION_FAILED: { label: "CONNECTION_FAILED", cls: "rs-status-connection-failed", title: "Connection / Request Error" }
};

function getConnectorStatusMeta(status) {
  const key = String(status || "CONNECTION_FAILED").toUpperCase();
  return CONNECTOR_STATUS_META[key] || {
    label: key,
    cls: "rs-status-connection-failed",
    title: key
  };
}

function renderStatusBadgeHtml(status) {
  const meta = getConnectorStatusMeta(status);
  return `<span class="rs-status-badge ${meta.cls}">${escapeHtml(meta.label)}</span>`;
}

function formatCategoryLabel(category) {
  const map = {
    shopping: "Shopping",
    app_store: "App Store / Software",
    business: "Business Reviews"
  };
  return map[category] || (category || "Platform");
}

function formatAccessMethodLabel(method) {
  const map = {
    official_api: "Official API",
    permitted_public: "Permitted Public",
    third_party_provider: "Third-Party Provider",
    none_not_configured: "Not Configured"
  };
  return map[method] || method;
}

async function safeParseJsonResponse(res) {
  const rawText = await res.text();
  if (!rawText) return null;
  try {
    return JSON.parse(rawText);
  } catch (_) {
    return { _malformed: true, detail: rawText.slice(0, 240) };
  }
}

function showRsLoadError(title, message) {
  const banner = document.getElementById("rsLoadErrorBanner");
  const titleEl = document.getElementById("rsLoadErrorTitle");
  const msgEl = document.getElementById("rsLoadErrorMessage");
  if (!banner || !titleEl || !msgEl) return;
  titleEl.textContent = title;
  msgEl.textContent = message;
  banner.style.display = "block";
}

function hideRsLoadError() {
  const banner = document.getElementById("rsLoadErrorBanner");
  if (banner) banner.style.display = "none";
}

function showRsFetchError(title, message, statusCode) {
  const banner = document.getElementById("rsFetchErrorBanner");
  const titleEl = document.getElementById("rsFetchErrorTitle");
  const msgEl = document.getElementById("rsFetchErrorMessage");
  if (!banner || !titleEl || !msgEl) return;

  const warningStatuses = new Set([
    "NOT_CONFIGURED",
    "CAPTCHA_REQUIRED",
    "ACCESS_RESTRICTED",
    "RATE_LIMITED",
    "PARTIAL_SUCCESS",
    "UNSUPPORTED"
  ]);
  const isWarn = warningStatuses.has(String(statusCode || "").toUpperCase());
  banner.className = isWarn ? "alert-banner warning" : "alert-banner";
  titleEl.textContent = statusCode ? `${title} (${statusCode})` : title;
  msgEl.textContent = message;
  banner.style.display = "block";
}

function hideRsFetchError() {
  const banner = document.getElementById("rsFetchErrorBanner");
  if (banner) banner.style.display = "none";
}

async function loadReviewSources(forceRefresh = false) {
  if (rsLoadInFlight) return;
  if (rsHasLoaded && !forceRefresh) return;

  const btn = document.getElementById("btnRefreshReviewSources");
  const originalHtml = btn ? btn.innerHTML : "";
  rsLoadInFlight = true;
  hideRsLoadError();

  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner" style="width:14px;height:14px;border-width:2px;"></span> Refreshing...`;
  }

  try {
    const res = await fetch("/api/review-sources");
    const data = await safeParseJsonResponse(res);
    if (!res.ok || !data || data._malformed || !Array.isArray(data.platforms)) {
      throw new Error((data && data.detail) || `Failed to load review sources (HTTP ${res.status}).`);
    }

    rsCachedPlatforms = data.platforms;
    rsHasLoaded = true;
    updateReviewSourcesCounters(rsCachedPlatforms);
    renderReviewSourcesGrid();
  } catch (err) {
    showRsLoadError(
      "Unable to Load Review Sources",
      (err && err.message) ? err.message : "Network or server error while loading platform statuses."
    );
  } finally {
    rsLoadInFlight = false;
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = originalHtml;
    }
  }
}

function updateReviewSourcesCounters(platforms) {
  const totalEl = document.getElementById("rsTotalPlatformsCount");
  const cfgEl = document.getElementById("rsConfiguredCount");
  const uncfgEl = document.getElementById("rsNotConfiguredCount");
  const total = platforms.length;
  const configured = platforms.filter(p => p.connector_status === "CONFIGURED" || p.configured).length;
  const notConfigured = platforms.filter(p => p.connector_status === "NOT_CONFIGURED").length;
  if (totalEl) totalEl.textContent = String(total);
  if (cfgEl) cfgEl.textContent = String(configured);
  if (uncfgEl) uncfgEl.textContent = String(notConfigured);
}

function renderReviewSourcesGrid() {
  const grid = document.getElementById("reviewSourcesGrid");
  if (!grid) return;

  const filterEl = document.getElementById("rsCategoryFilter");
  const filterCategory = filterEl ? filterEl.value : "ALL";
  const items = rsCachedPlatforms.filter(
    p => filterCategory === "ALL" || p.platform_category === filterCategory
  );

  if (items.length === 0) {
    grid.innerHTML = `<div style="grid-column: 1 / -1; text-align:center; padding:24px; color:var(--text-dim);">No matching review sources found.</div>`;
    return;
  }

  grid.innerHTML = "";
  items.forEach(src => {
    const card = document.createElement("div");
    card.className = "rs-platform-card";
    const pid = src.platform_id || "";
    const statusVal = src.connector_status || src.status || "NOT_CONFIGURED";
    const methods = Array.isArray(src.supported_access_methods) ? src.supported_access_methods : [];
    const reqVars = Array.isArray(src.required_env_vars) ? src.required_env_vars : [];
    const missingVars = Array.isArray(src.missing_env_vars) ? src.missing_env_vars : [];

    const methodHtml = methods.map(m => `<span class="rs-method-chip">${escapeHtml(formatAccessMethodLabel(m))}</span>`).join("");
    const credsNote = reqVars.length > 0
      ? `Required key(s): <code>${escapeHtml(reqVars.join(", "))}</code>` + (missingVars.length ? ` (Missing: <code>${escapeHtml(missingVars.join(", "))}</code>)` : "")
      : (src.selected_access_method ? `Active mode: <strong>${escapeHtml(formatAccessMethodLabel(src.selected_access_method))}</strong>` : "No API key required");

    card.innerHTML = `
      <div>
        <div class="rs-card-top">
          <div>
            <div class="rs-platform-name">${escapeHtml(src.display_name || pid)}</div>
            <div class="rs-platform-meta">${escapeHtml(formatCategoryLabel(src.platform_category))} &bull; <code>${escapeHtml(pid)}</code></div>
          </div>
          <div id="rsCardBadge-${escapeHtml(pid)}">${renderStatusBadgeHtml(statusVal)}</div>
        </div>
        <div class="rs-meta-tags" style="margin-top: 10px;">
          ${methodHtml || '<span class="rs-method-chip">Public Fallback</span>'}
        </div>
        <div style="font-size:0.76rem; color:var(--text-muted); margin-top: 8px;">${credsNote}</div>
        <div class="rs-limitations-text" style="margin-top: 8px;">${escapeHtml(src.limitations || src.explanation || "")}</div>
      </div>
      <div>
        <div class="rs-check-feedback" id="rsCheckFeedback-${escapeHtml(pid)}" style="margin-bottom: 10px;">
          ${escapeHtml(src.explanation || "")}
        </div>
        <div class="rs-card-footer">
          <span style="font-size:0.72rem; color:var(--text-dim);">Readiness check only</span>
          <button type="button" class="btn btn-secondary btn-sm" id="btnCheckRs-${escapeHtml(pid)}" onclick="checkSingleReviewSource('${escapeQuote(pid)}')">
            Check Status
          </button>
        </div>
      </div>
    `;
    grid.appendChild(card);
  });
}

async function checkSingleReviewSource(platformId) {
  if (!platformId || rsCheckingPlatforms.has(platformId)) return;

  const btn = document.getElementById(`btnCheckRs-${platformId}`);
  const feedbackEl = document.getElementById(`rsCheckFeedback-${platformId}`);
  const badgeWrap = document.getElementById(`rsCardBadge-${platformId}`);
  const origBtnText = btn ? btn.textContent : "Check Status";

  rsCheckingPlatforms.add(platformId);
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Checking...";
  }

  try {
    const res = await fetch("/api/review-sources/check", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ platform_id: platformId })
    });
    const data = await safeParseJsonResponse(res);
    if (!data || data._malformed) {
      throw new Error("Received malformed response from platform check endpoint.");
    }

    const returnedStatus = data.connector_status || data.status || "CONNECTION_FAILED";
    if (badgeWrap) {
      badgeWrap.innerHTML = renderStatusBadgeHtml(returnedStatus);
    }
    if (feedbackEl) {
      const note = data.status_note ? ` (${data.status_note})` : "";
      feedbackEl.textContent = `${data.explanation || returnedStatus}${note}`;
    }
  } catch (err) {
    if (feedbackEl) {
      feedbackEl.textContent = `Check failed: ${(err && err.message) ? err.message : "Network error"}`;
    }
  } finally {
    rsCheckingPlatforms.delete(platformId);
    if (btn) {
      btn.disabled = false;
      btn.textContent = origBtnText;
    }
  }
}

async function handleValidateReviewSourceUrl() {
  if (rsValidateInFlight) return;
  hideRsFetchError();

  const urlInput = document.getElementById("rsUrlInput");
  const btn = document.getElementById("btnValidateRsUrl");
  const box = document.getElementById("rsValidationResult");
  const badge = document.getElementById("rsValidationStatusBadge");
  const details = document.getElementById("rsValidationDetails");

  const rawUrl = (urlInput ? urlInput.value : "").trim();
  if (!rawUrl) {
    showRsFetchError("Invalid URL", "Please enter a product, app, or business URL to validate.", "UNSUPPORTED");
    return;
  }

  rsValidateInFlight = true;
  const origHtml = btn ? btn.innerHTML : "Validate URL";
  if (btn) {
    btn.disabled = true;
    btn.textContent = "Validating...";
  }

  try {
    const res = await fetch("/api/review-sources/validate-url", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url: rawUrl })
    });
    const data = await safeParseJsonResponse(res);
    if (!data || data._malformed) {
      throw new Error((data && data.detail) || "Malformed response from URL validation endpoint.");
    }

    if (box && badge && details) {
      const st = data.status || (data.valid ? "CONFIGURED" : "UNSUPPORTED");
      const meta = getConnectorStatusMeta(st);
      badge.className = `rs-status-badge ${meta.cls}`;
      badge.textContent = meta.label;

      const errs = Array.isArray(data.validation_errors) && data.validation_errors.length > 0
        ? data.validation_errors.join(" ")
        : (data.error || "None");

      details.innerHTML = `
        <div><strong>Detected Platform:</strong> ${escapeHtml(data.display_name || data.platform_id || "Unsupported / Unknown")}</div>
        <div><strong>Identifier:</strong> <code>${escapeHtml(data.identifier || (data.requires_redirect_resolution ? "Resolved on redirect" : "None"))}</code></div>
        <div><strong>Identifier Validity:</strong> ${data.identifier_valid ? '<span style="color:var(--genuine-green);font-weight:700;">Valid</span>' : '<span style="color:var(--fake-red);font-weight:700;">Invalid</span>'}</div>
        <div><strong>Redirect Resolution:</strong> ${data.requires_redirect_resolution ? "Required (short URL)" : "Direct"}</div>
        <div style="grid-column: 1 / -1;"><strong>Validation Notes:</strong> ${escapeHtml(errs)}</div>
      `;
      box.style.display = "block";
    }
  } catch (err) {
    showRsFetchError(
      "URL Validation Error",
      (err && err.message) ? err.message : "Could not validate URL.",
      "CONNECTION_FAILED"
    );
  } finally {
    rsValidateInFlight = false;
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origHtml;
    }
  }
}

async function handleReviewSourceFetchSubmit(e) {
  e.preventDefault();
  if (rsFetchInFlight) return;

  hideRsFetchError();
  const urlInput = document.getElementById("rsUrlInput");
  const limitInput = document.getElementById("rsReviewLimit");
  const analyzeChk = document.getElementById("rsAnalyzeCheckbox");
  const btn = document.getElementById("btnFetchRsReviews");
  const resultsSec = document.getElementById("rsFetchResultsSection");

  const rawUrl = (urlInput ? urlInput.value : "").trim();
  if (!rawUrl) {
    showRsFetchError("Invalid URL", "Please enter a product, app, or business URL before extracting.", "UNSUPPORTED");
    return;
  }

  let limitVal = null;
  if (limitInput && limitInput.value.trim() !== "") {
    const parsed = parseInt(limitInput.value.trim(), 10);
    if (Number.isNaN(parsed) || parsed < 1) {
      showRsFetchError("Invalid Review Limit", "Review limit must be a positive integer (1 to 1000).", "CONNECTION_FAILED");
      return;
    }
    limitVal = Math.min(parsed, 1000);
  }

  const analyzeFlag = Boolean(analyzeChk && analyzeChk.checked);
  const origHtml = btn ? btn.innerHTML : "Extract Reviews";

  rsFetchInFlight = true;
  if (btn) {
    btn.disabled = true;
    btn.innerHTML = `<span class="spinner" style="width:15px;height:15px;border-width:2px;"></span> Extracting...`;
  }
  if (resultsSec) resultsSec.style.display = "none";

  try {
    const payload = {
      url: rawUrl,
      limit: limitVal,
      max_pages: 1,
      analyze: analyzeFlag
    };
    const res = await fetch("/api/review-sources/fetch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload)
    });
    const data = await safeParseJsonResponse(res);

    if (!data || data._malformed) {
      throw new Error((data && data.detail) || `Server returned malformed response (HTTP ${res.status}).`);
    }

    if (!res.ok || !data.success) {
      const st = data.status || "CONNECTION_FAILED";
      const meta = getConnectorStatusMeta(st);
      const msg = data.error || data.explanation || data.detail || `Extraction failed (HTTP ${res.status}).`;
      showRsFetchError(meta.title, msg, st);
      return;
    }

    renderReviewSourceFetchResult(data);
  } catch (err) {
    showRsFetchError(
      "Network / Request Error",
      (err && err.message) ? err.message : "Could not complete review extraction request.",
      "CONNECTION_FAILED"
    );
  } finally {
    rsFetchInFlight = false;
    if (btn) {
      btn.disabled = false;
      btn.innerHTML = origHtml;
    }
  }
}

function renderReviewSourceFetchResult(data) {
  const sec = document.getElementById("rsFetchResultsSection");
  if (!sec) return;

  const statusVal = data.status || "SUCCESS";
  const statusMeta = getConnectorStatusMeta(statusVal);
  const badge = document.getElementById("rsFetchResultStatusBadge");
  if (badge) {
    badge.className = `rs-status-badge ${statusMeta.cls}`;
    badge.textContent = statusMeta.label;
  }

  const platBadge = document.getElementById("rsFetchPlatformBadge");
  if (platBadge) platBadge.textContent = data.display_name || data.platform_name || data.platform_id || "Platform";

  const product = data.product || {};
  const titleEl = document.getElementById("rsFetchProductTitle");
  if (titleEl) titleEl.textContent = product.title || product.name || `${data.display_name || "Item"} (${data.identifier || "N/A"})`;

  const subEl = document.getElementById("rsFetchMetadataSubtitle");
  if (subEl) {
    subEl.innerHTML =
      `Identifier: <code>${escapeHtml(String(data.identifier || "N/A"))}</code>` +
      ` &bull; Access Mode: <strong>${escapeHtml(formatAccessMethodLabel(data.access_mode || "permitted_public"))}</strong>`;
  }

  document.getElementById("rsStatRetrieved").textContent = String(data.raw_retrieved_count ?? 0);
  document.getElementById("rsStatNormalized").textContent = String(data.normalized_count ?? 0);
  document.getElementById("rsStatReturnedMeta").textContent = `${data.review_count ?? 0} returned`;
  document.getElementById("rsStatDuplicates").textContent = String(data.duplicate_count ?? 0);

  const missingObj = data.missing_fields || {};
  const alwaysMissing = Array.isArray(missingObj.fields_always_missing) ? missingObj.fields_always_missing : [];
  document.getElementById("rsStatMissingFieldsCount").textContent = String(alwaysMissing.length);

  // Missing fields + limitations disclosure
  const limPanel = document.getElementById("rsLimitationsPanel");
  const limList = Array.isArray(data.limitations) ? data.limitations : [];
  if (limPanel) {
    const missingText = alwaysMissing.length > 0
      ? `<strong>Unavailable Source Metadata (preserved as null):</strong> <code>${escapeHtml(alwaysMissing.join(", "))}</code><br>`
      : "";
    const limText = limList.length > 0
      ? `<strong>Access Limitations &amp; Notes:</strong> ${limList.map(l => escapeHtml(l)).join(" &bull; ")}`
      : "<strong>Access Limitations &amp; Notes:</strong> Standard permitted retrieval.";
    limPanel.innerHTML = missingText + limText;
  }

  const isGoogle = data.platform_id === "google_maps" || data.platform_id === "google_places" || Boolean(data.google_places_attribution);
  const gpAttr = data.google_places_attribution || null;
  const rsGpBanner = document.getElementById("rsGoogleAttributionBanner");
  if (rsGpBanner) {
    if (isGoogle) {
      rsGpBanner.innerHTML = renderGoogleAttributionBannerHtml(data, gpAttr, product);
      rsGpBanner.style.display = "block";
    } else {
      rsGpBanner.style.display = "none";
      rsGpBanner.innerHTML = "";
    }
  }

  // Optional ML prediction summary
  const mlWrap = document.getElementById("rsMlSummaryWrap");
  const mlBadge = document.getElementById("rsFetchAnalysisVerdictBadge");
  const analysis = data.analysis || null;
  if (data.ml_analysis_gated) {
    if (mlWrap) mlWrap.style.display = "none";
    if (mlBadge) {
      mlBadge.className = "verdict-badge";
      mlBadge.textContent = isGoogle
        ? "Google Maps (ML Gated)"
        : `${data.display_name || data.platform_name || "Platform"} (ML Gated)`;
      mlBadge.style.display = "inline-flex";
    }
  } else if (analysis && analysis.analyzed_count > 0) {
    const fakePct = Number(analysis.fake_pct || 0);
    const genuinePct = Number(analysis.genuine_pct || 0);
    if (mlWrap) mlWrap.style.display = "block";
    document.getElementById("rsMlFakeBar").style.width = `${fakePct}%`;
    document.getElementById("rsMlGenuineBar").style.width = `${genuinePct}%`;
    document.getElementById("rsMlFakeLegend").textContent = `Potentially Fake: ${analysis.fake_count} (${fakePct}%)`;
    document.getElementById("rsMlGenuineLegend").textContent = `Potentially Genuine: ${analysis.genuine_count} (${genuinePct}%)`;
    if (mlBadge) {
      const majFake = analysis.fake_count > analysis.genuine_count;
      mlBadge.className = `verdict-badge ${majFake ? "fake" : "genuine"}`;
      mlBadge.textContent = majFake ? "Elevated Fake Risk" : "Mostly Genuine";
      mlBadge.style.display = "inline-flex";
    }
  } else {
    if (mlWrap) mlWrap.style.display = "none";
    if (mlBadge) mlBadge.style.display = "none";
  }

  if (statusVal === "PARTIAL_SUCCESS" || (data.review_count || 0) === 0) {
    const emptyMsg = data.outcome === "SUCCESS_ZERO_REVIEWS"
      ? (data.error || "No reviews were returned by the review extraction service for this product. This does not necessarily mean the product has no customer reviews.")
      : (data.error || "Only partial or zero reviews could be extracted from this source. You can upload a CSV file as fallback.");
    const emptyTitle = data.outcome === "SUCCESS_ZERO_REVIEWS"
      ? "No Reviews Returned by Extraction Service"
      : statusMeta.title;
    showRsFetchError(emptyTitle, emptyMsg, statusVal);
  }

  const tbody = document.getElementById("rsReviewsTableBody");
  const reviews = Array.isArray(data.reviews) ? data.reviews : [];
  const mlResults = analysis && Array.isArray(analysis.results) ? analysis.results : [];
  const gpAttrRows = (gpAttr && Array.isArray(gpAttr.review_attributions)) ? gpAttr.review_attributions : [];
  const gpAttrById = {};
  gpAttrRows.forEach(a => {
    if (a && a.review_id) gpAttrById[String(a.review_id)] = a;
  });

  if (tbody) {
    tbody.innerHTML = "";
    if (reviews.length === 0) {
      tbody.innerHTML = `<tr><td colspan="6" style="text-align:center; padding:22px; color:var(--text-dim);">No reviews returned. No fake-review predictions were fabricated. Use CSV upload fallback if needed.</td></tr>`;
    } else {
      reviews.forEach((rev, idx) => {
        const pred = mlResults[idx] || null;
        const ratingStr = rev.rating !== null && rev.rating !== undefined ? `★ ${rev.rating}` : "N/A";
        const attr = isGoogle ? (gpAttrById[String(rev.review_id || "")] || gpAttrRows[idx] || null) : null;
        const placeMapsUri = gpAttr ? gpAttr.place_google_maps_uri : product.google_maps_uri;

        let reviewerCellHtml;
        if (isGoogle) {
          const authorName = (attr && attr.author_display_name) || rev.reviewer_name || "";
          const safeAuthorUri = isSafeHttpUrl(attr && attr.author_uri);
          const safePhotoUri = isSafeHttpUrl(attr && attr.author_photo_uri);
          const photoImg = safePhotoUri
            ? `<img src="${escapeHtml(safePhotoUri)}" alt="${escapeHtml(authorName || "Google reviewer")}" referrerpolicy="no-referrer" loading="lazy" style="width:20px; height:20px; border-radius:50%; object-fit:cover; vertical-align:middle; margin-right:6px;">`
            : "";
          const nameMarkup = authorName
            ? (safeAuthorUri
                ? `<a href="${escapeHtml(safeAuthorUri)}" target="_blank" rel="noopener noreferrer" style="color:#1d4ed8; text-decoration:underline;">${escapeHtml(authorName)}</a>`
                : escapeHtml(authorName))
            : `<span style="color:var(--text-dim);">Unavailable</span>`;
          reviewerCellHtml = `
            <div style="font-weight:600; font-size:0.84rem; display:flex; align-items:center; flex-wrap:wrap;">${photoImg}${nameMarkup}</div>
            <span style="font-size:0.7rem; color:#1e40af; background:#dbeafe; padding:1px 6px; border-radius:4px;">Google Maps</span>
          `;
        } else {
          const reviewerLabel = rev.reviewer_name || rev.reviewer_id || "N/A";
          reviewerCellHtml = `
            <div style="font-weight:600; font-size:0.84rem;">${escapeHtml(reviewerLabel)}</div>
            <div style="font-size:0.72rem; color:var(--text-dim);">Helpful votes: ${rev.helpful_votes !== null && rev.helpful_votes !== undefined ? escapeHtml(String(rev.helpful_votes)) : "N/A"}</div>
            ${rev.verified_purchase === true ? '<span style="font-size:0.7rem; color:var(--teal); font-weight:600;">Verified Purchase</span>' : ""}
          `;
        }

        const safeSourceLink = isGoogle ? isSafeHttpUrl((attr && attr.review_google_maps_uri) || placeMapsUri) : null;
        const sourceLinkHtml = safeSourceLink
          ? `<div style="margin-top:4px;"><a href="${escapeHtml(safeSourceLink)}" target="_blank" rel="noopener noreferrer" style="color:#1d4ed8; font-size:0.75rem; font-weight:600; text-decoration:underline;">View on Google Maps &rarr;</a></div>`
          : "";

        const mlCell = data.ml_analysis_gated
          ? `<span class="sample-badge" style="background:#dbeafe; color:#1e40af;">Not Analyzed (Policy Gated)</span>`
          : (pred
              ? `<span class="sample-badge ${pred.prediction === "Potentially Fake" ? "fake" : "genuine"}">${escapeHtml(pred.prediction)}</span> <span style="font-size:0.76rem; color:var(--text-muted);">(${pred.fake_pct}% fake)</span>`
              : `<span style="font-size:0.78rem; color:var(--text-dim);">Not analyzed</span>`);

        const tr = document.createElement("tr");
        tr.innerHTML = `
          <td>${idx + 1}</td>
          <td style="white-space:nowrap;">${escapeHtml(ratingStr)}</td>
          <td>${reviewerCellHtml}</td>
          <td>
            <div style="font-weight:600; color:var(--text-main); font-size:0.86rem;">${escapeHtml(rev.review_title || (isGoogle ? "Google Maps Review" : "Untitled"))}</div>
            <div style="font-size:0.8rem; color:var(--text-muted); max-width:360px; overflow-wrap:anywhere; word-break:break-word;">${rev.review_text ? escapeHtml(rev.review_text) : (rev.review_title ? '<span style="font-style:italic; color:var(--text-dim);">Title-only review (no body text)</span>' : '')}</div>
            ${sourceLinkHtml}
          </td>
          <td style="white-space:nowrap; font-size:0.8rem; color:var(--text-dim);">${escapeHtml(rev.review_date || "N/A")}</td>
          <td>${mlCell}</td>
        `;
        tbody.appendChild(tr);
      });
    }
  }

  sec.style.display = "block";
}

function goToCsvFallbackFromSources() {
  switchTab("product-url");
  openUrlCsvFallback();
}

// ============================================================================
// REDESIGNED HOMEPAGE ENGINE (PHASES G & H)
// ============================================================================

function getCapabilityBadgeMeta(intStatus) {
  const status = String(intStatus || "NOT_AVAILABLE").toUpperCase();
  if (status === "API_AVAILABLE") {
    return { cls: "cap-badge-api", label: "API Available" };
  }
  if (status === "AUTHORIZED_URL_EXTRACTION") {
    return { cls: "cap-badge-url", label: "URL Analysis Available" };
  }
  if (status === "UPLOAD_ONLY") {
    return { cls: "cap-badge-upload", label: "Upload Only" };
  }
  return { cls: "cap-badge-soon", label: "Coming Soon" };
}

function getPlatformInitials(name, pid) {
  const clean = String(name || pid || "RS").trim();
  const words = clean.split(/[\s./-]+/).filter(Boolean);
  if (words.length >= 2) return (words[0][0] + words[1][0]).toUpperCase();
  return clean.slice(0, 2).toUpperCase();
}

async function loadPlatformCapabilities() {
  try {
    const res = await fetch("/api/platforms/capabilities");
    if (!res.ok) return;
    const data = await res.json();
    if (!data || !Array.isArray(data.platforms)) return;
    homeCapabilitiesData = data.platforms;

    const totalStr = String(data.total_platforms || homeCapabilitiesData.length);
    const elHeroPlat = document.getElementById("homeHeroPlatforms");
    const elStatPlat = document.getElementById("homeStatPlatforms");
    if (elHeroPlat) elHeroPlat.textContent = totalStr;
    if (elStatPlat) elStatPlat.textContent = totalStr;

    const sel = document.getElementById("homePlatformSelect");
    if (sel) {
      const prev = sel.value || homeSelectedPlatformId;
      sel.innerHTML = "";
      homeCapabilitiesData.forEach(p => {
        const opt = document.createElement("option");
        opt.value = p.platform_id;
        opt.textContent = `${p.platform_name} — ${p.status_label}`;
        sel.appendChild(opt);
      });
      if (homeCapabilitiesData.some(p => p.platform_id === prev)) {
        sel.value = prev;
      }
      handleHomePlatformSelectionChange();
    }

    renderHomePlatformsCatalog();
  } catch (err) {
    console.error("Failed to load platform capabilities:", err);
  }
}

function setHomePlatformFilter(filterVal, btnEl) {
  homeCurrentPlatformFilter = filterVal || "ALL";
  const bar = document.getElementById("homePlatformFilterChips");
  if (bar && bar.querySelectorAll) {
    bar.querySelectorAll(".filter-chip").forEach(chip => chip.classList.remove("active"));
  }
  if (btnEl && btnEl.classList) btnEl.classList.add("active");
  renderHomePlatformsCatalog();
}

function renderHomePlatformsCatalog() {
  const grid = document.getElementById("homePlatformsGrid");
  if (!grid) return;

  const qEl = document.getElementById("homePlatformSearch");
  const query = (qEl ? qEl.value : "").trim().toLowerCase();

  const items = homeCapabilitiesData.filter(p => {
    const f = homeCurrentPlatformFilter;
    const matchesFilter =
      f === "ALL" ||
      p.integration_status === f ||
      p.platform_category === f;
    const matchesQuery =
      !query ||
      String(p.platform_name || "").toLowerCase().includes(query) ||
      String(p.platform_id || "").toLowerCase().includes(query) ||
      String(p.short_description || "").toLowerCase().includes(query) ||
      String(p.access_summary || "").toLowerCase().includes(query);
    return matchesFilter && matchesQuery;
  });

  if (items.length === 0) {
    grid.innerHTML = `<div style="grid-column:1 / -1; text-align:center; padding:24px; color:var(--text-dim);">No matching platforms found. Clear filter or search terms to view all supported integrations.</div>`;
    return;
  }

  grid.innerHTML = "";
  items.forEach(p => {
    const pid = p.platform_id || "";
    const meta = getCapabilityBadgeMeta(p.integration_status);
    const isUploadOnly = !p.supports_url_extraction;
    const isSelected = pid === homeSelectedPlatformId;

    const card = document.createElement("div");
    card.className = `platform-card${isSelected ? " selected" : ""}`;
    card.setAttribute("data-platform-id", pid);

    const primaryActionHtml = isUploadOnly
      ? `<button type="button" class="btn btn-teal btn-sm" onclick="openUploadForPlatform('${escapeQuote(pid)}')">Upload CSV / XLSX &rarr;</button>`
      : `<button type="button" class="btn btn-primary btn-sm" onclick="selectPlatformOnHome('${escapeQuote(pid)}', true)">Analyze URL &rarr;</button>`;

    const secondaryActionHtml = isUploadOnly
      ? `<span style="font-size:0.72rem; color:var(--text-dim);">CSV / XLSX Only</span>`
      : `<button type="button" class="btn btn-secondary btn-sm" onclick="openUploadForPlatform('${escapeQuote(pid)}')">CSV</button>`;

    card.innerHTML = `
      <div>
        <div class="platform-card-head">
          <div class="platform-identity">
            <span class="platform-avatar" aria-hidden="true">${escapeHtml(getPlatformInitials(p.platform_name, pid))}</span>
            <div>
              <div class="platform-card-title">${escapeHtml(p.platform_name)}</div>
              <div class="platform-card-cat">${escapeHtml(formatCategoryLabel(p.platform_category))}</div>
            </div>
          </div>
          <span class="cap-badge ${meta.cls}">${escapeHtml(meta.label)}</span>
        </div>
        <div class="platform-card-desc" style="margin-top:10px;">
          ${escapeHtml(p.short_description || p.access_summary || p.limitations || "")}
        </div>
      </div>
      <div class="platform-card-actions">
        ${secondaryActionHtml}
        ${primaryActionHtml}
      </div>
    `;
    grid.appendChild(card);
  });
}

function selectPlatformOnHome(platformId, scrollToBox = false) {
  homeSelectedPlatformId = platformId;
  const sel = document.getElementById("homePlatformSelect");
  if (sel) sel.value = platformId;
  handleHomePlatformSelectionChange();
  renderHomePlatformsCatalog();
  if (scrollToBox) {
    scrollToQuickWorkspace();
  }
}

function handleHomePlatformSelectionChange() {
  const sel = document.getElementById("homePlatformSelect");
  if (!sel) return;
  const pid = sel.value || "flipkart";
  homeSelectedPlatformId = pid;

  const cap = homeCapabilitiesData.find(p => p.platform_id === pid) || {
    platform_id: pid,
    platform_name: pid.toUpperCase(),
    integration_status: ["ajio", "myntra", "mamaearth", "trustpilot", "g2", "yelp"].includes(pid) ? "UPLOAD_ONLY" : "AUTHORIZED_URL_EXTRACTION",
    supports_url_extraction: !["ajio", "myntra", "mamaearth", "trustpilot", "g2", "yelp"].includes(pid),
    status_label: ["ajio", "myntra", "mamaearth", "trustpilot", "g2", "yelp"].includes(pid) ? "Upload Only" : "URL Analysis Available",
    access_summary: ""
  };

  const badge = document.getElementById("homeSelectedCapBadge");
  const summaryEl = document.getElementById("homeSelectedPlatformSummary");
  const urlPanel = document.getElementById("homeUrlActionPanel");
  const uploadPanel = document.getElementById("homeUploadOnlyPanel");
  const uploadTitle = document.getElementById("homeUploadOnlyTitle");
  const uploadNotice = document.getElementById("homeUploadOnlyNotice");

  const meta = getCapabilityBadgeMeta(cap.integration_status);
  if (badge) {
    badge.className = `cap-badge ${meta.cls}`;
    badge.textContent = meta.label;
  }
  if (summaryEl) {
    summaryEl.innerHTML = `<strong>${escapeHtml(cap.platform_name)}:</strong> ${escapeHtml(cap.access_summary || cap.short_description || "")}`;
  }

  if (cap.supports_url_extraction) {
    if (urlPanel) urlPanel.style.display = "block";
    if (uploadPanel) uploadPanel.style.display = "none";
  } else {
    if (urlPanel) urlPanel.style.display = "none";
    if (uploadPanel) uploadPanel.style.display = "block";
    if (uploadTitle) uploadTitle.textContent = `${cap.platform_name} — Upload Only`;
    if (uploadNotice) {
      uploadNotice.textContent = cap.access_summary ||
        `Automated URL extraction is unavailable for ${cap.platform_name}. Please upload an authorized CSV or XLSX review file instead.`;
    }
  }
}

function submitHomeQuickUrl() {
  const quickInput = document.getElementById("homeQuickUrlInput");
  const feedback = document.getElementById("homeQuickUrlFeedback");
  const rawUrl = (quickInput ? quickInput.value : "").trim();
  if (!rawUrl || !isValidHttpUrlInput(rawUrl)) {
    if (feedback) {
      feedback.style.color = "var(--fake-red)";
      feedback.textContent = "Please enter a valid http:// or https:// product or app URL.";
    }
    return;
  }
  const targetInput = document.getElementById("amazonProductUrlInput");
  if (targetInput) targetInput.value = rawUrl;
  const platSel = document.getElementById("productUrlPlatformSelect");
  if (platSel && homeSelectedPlatformId) platSel.value = homeSelectedPlatformId;
  switchTab("product-url");
  updateDetectedPlatformPreview();
  const form = document.getElementById("amazonUrlForm");
  if (form) form.requestSubmit();
}

function openUploadForPlatform(platformId) {
  const bulkPlat = document.getElementById("bulkPlatformSelect");
  if (bulkPlat && platformId) {
    bulkPlat.value = platformId;
  }
  switchTab("bulk-review");
}

function openUploadForSelectedPlatform() {
  openUploadForPlatform(homeSelectedPlatformId);
}

function scrollToQuickWorkspace() {
  const dashPane = document.getElementById("pane-dashboard");
  if (dashPane && dashPane.classList && !dashPane.classList.contains("active")) {
    switchTab("dashboard");
  }
  const card = document.getElementById("homeQuickAnalysisCard");
  if (card && card.scrollIntoView) {
    card.scrollIntoView({ behavior: "smooth", block: "start" });
  }
}

function renderHomeAnalyticsCharts(stats) {
  if (typeof Chart === "undefined") return;

  const total = Number(stats.total_analyzed || 0);
  const fakeCount = Number(stats.fake_count || 0);
  const genCount = Number(stats.genuine_count || 0);

  // 1. Fake vs Genuine distribution
  const distCanvas = document.getElementById("chartHomeDistribution");
  const distEmpty = document.getElementById("homeEmptyDist");
  if (distCanvas) {
    if (chartHomeDist) { chartHomeDist.destroy(); chartHomeDist = null; }
    if (total === 0) {
      distCanvas.style.display = "none";
      if (distEmpty) distEmpty.style.display = "flex";
    } else {
      distCanvas.style.display = "block";
      if (distEmpty) distEmpty.style.display = "none";
      chartHomeDist = new Chart(distCanvas, {
        type: "doughnut",
        data: {
          labels: ["Potentially Fake", "Potentially Genuine"],
          datasets: [{
            data: [fakeCount, genCount],
            backgroundColor: ["#DC2626", "#16A34A"],
            borderColor: ["#FFFFFF", "#FFFFFF"],
            borderWidth: 2
          }]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          cutout: "68%",
          plugins: { legend: { position: "bottom", labels: { boxWidth: 12, font: { size: 11 } } } }
        }
      });
    }
  }

  // 2. Analyses by Platform / Source
  const platCanvas = document.getElementById("chartHomePlatforms");
  const platEmpty = document.getElementById("homeEmptyPlatforms");
  const breakdown = Array.isArray(stats.platform_breakdown) ? stats.platform_breakdown : [];
  if (platCanvas) {
    if (chartHomePlatforms) { chartHomePlatforms.destroy(); chartHomePlatforms = null; }
    if (breakdown.length === 0) {
      platCanvas.style.display = "none";
      if (platEmpty) platEmpty.style.display = "flex";
    } else {
      platCanvas.style.display = "block";
      if (platEmpty) platEmpty.style.display = "none";
      chartHomePlatforms = new Chart(platCanvas, {
        type: "bar",
        data: {
          labels: breakdown.map(b => formatSourceLabel(b.source_key)),
          datasets: [
            { label: "Fake", data: breakdown.map(b => b.fake_count || 0), backgroundColor: "#DC2626", borderRadius: 4 },
            { label: "Genuine", data: breakdown.map(b => b.genuine_count || 0), backgroundColor: "#16A34A", borderRadius: 4 }
          ]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            x: { stacked: true, grid: { display: false }, ticks: { font: { size: 10 } } },
            y: { stacked: true, beginAtZero: true, ticks: { precision: 0, font: { size: 10 } } }
          },
          plugins: { legend: { position: "bottom", labels: { boxWidth: 10, font: { size: 11 } } } }
        }
      });
    }
  }

  // 3. Recent Analysis Activity by Day
  const actCanvas = document.getElementById("chartHomeActivity");
  const actEmpty = document.getElementById("homeEmptyActivity");
  const days = Array.isArray(stats.activity_by_day) ? stats.activity_by_day : [];
  if (actCanvas) {
    if (chartHomeActivity) { chartHomeActivity.destroy(); chartHomeActivity = null; }
    if (days.length === 0) {
      actCanvas.style.display = "none";
      if (actEmpty) actEmpty.style.display = "flex";
    } else {
      actCanvas.style.display = "block";
      if (actEmpty) actEmpty.style.display = "none";
      chartHomeActivity = new Chart(actCanvas, {
        type: "line",
        data: {
          labels: days.map(d => d.day),
          datasets: [{
            label: "Reviews Analyzed",
            data: days.map(d => d.total || 0),
            borderColor: "#0D9488",
            backgroundColor: "rgba(13, 148, 136, 0.14)",
            fill: true,
            tension: 0.25,
            pointRadius: 3
          }]
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          scales: {
            x: { grid: { display: false }, ticks: { font: { size: 10 } } },
            y: { beginAtZero: true, ticks: { precision: 0, font: { size: 10 } } }
          },
          plugins: { legend: { display: false } }
        }
      });
    }
  }
}

function renderHomeRecentHistory(items) {
  const tbody = document.getElementById("homeRecentHistoryBody");
  if (!tbody) return;
  if (!Array.isArray(items) || items.length === 0) {
    tbody.innerHTML = `<tr><td colspan="7" style="text-align:center; padding:24px; color:var(--text-dim);">No reviews analyzed yet. Submit a review or upload a CSV/XLSX dataset to view live audit history.</td></tr>`;
    return;
  }
  tbody.innerHTML = "";
  items.slice(0, 8).forEach(item => {
    const isFake = item.ensemble_prediction === "Potentially Fake";
    const hasRating = item.rating !== null && item.rating !== undefined && item.rating !== "";
    const ratingStr = hasRating ? `★ ${Number(item.rating).toFixed(1)}` : "N/A";
    const predId = item.prediction_id || `PRED_${item.id}`;
    const timeStr = item.analysis_timestamp ? String(item.analysis_timestamp).slice(0, 19).replace("T", " ") : (item.review_date || "N/A");
    const sourceLabel = formatSourceLabel(item.source || "single");
    const prodOrTitle = item.product_id ? `[${item.product_id}] ${item.review_title || "Review"}` : (item.review_title || "Untitled Review");

    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>
        <div style="font-weight:600; color:var(--text-main); font-size:0.86rem; max-width:240px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${escapeHtml(prodOrTitle)}</div>
        <div style="font-size:0.75rem; color:var(--text-dim); max-width:240px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis;">${escapeHtml(item.review_text || "")}</div>
      </td>
      <td><span class="badge-source single">${escapeHtml(sourceLabel)}</span></td>
      <td><span class="sample-badge ${isFake ? "fake" : "genuine"}">${escapeHtml(item.ensemble_prediction)}</span></td>
      <td><strong style="color:${isFake ? "var(--fake-red)" : "var(--genuine-green)"};">${(Number(item.ensemble_fake_prob || 0) * 100).toFixed(1)}%</strong></td>
      <td style="white-space:nowrap;">${escapeHtml(ratingStr)}</td>
      <td style="font-size:0.78rem; color:var(--text-dim); white-space:nowrap;">${escapeHtml(timeStr)}</td>
      <td>
        <div style="display:flex; gap:6px; align-items:center;">
          <button type="button" class="btn btn-secondary btn-sm" onclick="inspectHistoryRecord('${escapeQuote(predId)}')">View</button>
          <button type="button" class="btn btn-pdf btn-sm" onclick="downloadSinglePdf('${escapeQuote(predId)}')">PDF</button>
        </div>
      </td>
    `;
    tbody.appendChild(tr);
  });
}
