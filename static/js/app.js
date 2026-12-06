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

let modelInsightsData = null;
let patternAnalysisData = null;
let currentInsightGraph = "roc";

document.addEventListener("DOMContentLoaded", () => {
  initNavigation();
  initStarRating();
  loadSampleReviews();
  loadDashboardStats();
  loadHistoryPage(0);
  initDragAndDrop();

  // Load initial tab from hash or default to home
  const hash = window.location.hash.replace("#", "") || "home";
  switchTab(hash);
});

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
  // Update sidebar active state
  document.querySelectorAll(".sidebar-nav .nav-item").forEach(item => {
    if (item.getAttribute("data-tab") === tabId) {
      item.classList.add("active");
    } else {
      item.classList.remove("active");
    }
  });

  // Update tab pane active state
  document.querySelectorAll(".tab-pane").forEach(pane => {
    pane.classList.remove("active");
  });

  const targetPane = document.getElementById(`pane-${tabId}`);
  if (targetPane) {
    targetPane.classList.add("active");
  }

  // Update header title
  const titles = {
    "home": "ReviewShield – AI-Powered Fake Review Detection",
    "dashboard": "Review Intelligence Dashboard",
    "single-review": "Single Review Prediction & Analysis",
    "bulk-review": "Bulk Review Dataset Inference",
    "history": "ReviewShield – Prediction History Audit Trail",
    "explainable-ai": "Explainable AI (TreeSHAP & Signal Breakdown)",
    "behaviour-patterns": "Behaviour & Temporal Pattern Intelligence",
    "model-insights": "Model Performance, Validation & Held-Out Test Insights"
  };
  document.getElementById("pageTitle").textContent = titles[tabId] || "ReviewShield Intelligence";
  window.location.hash = tabId;

  // Lazy render charts if tab newly opened
  if (tabId === "behaviour-patterns") {
    loadPatternAnalysis();
  } else if (tabId === "model-insights") {
    loadModelInsights();
  } else if (tabId === "dashboard") {
    loadDashboardStats();
  } else if (tabId === "history") {
    loadHistoryPage(0);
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
async function handleSingleReviewSubmit(e) {
  e.preventDefault();
  const btn = document.getElementById("btnAnalyzeSingle");
  const originalText = btn.innerHTML;
  const chkAll = document.getElementById("chkIncludeAllModels");
  const includeAll = chkAll ? chkAll.checked : false;
  btn.innerHTML = includeAll
    ? `<span class="spinner" style="width:16px;height:16px;border-width:2px;"></span> Predicting Across 4 Models...`
    : `<span class="spinner" style="width:16px;height:16px;border-width:2px;"></span> Predicting Ensemble (XGB + RoBERTa)...`;
  btn.disabled = true;

  const payload = {
    review_title: document.getElementById("singleTitle").value,
    review_text: document.getElementById("singleText").value,
    rating: parseFloat(document.getElementById("singleRating").value) || 5.0,
    review_date: document.getElementById("singleDate").value || new Date().toISOString().split("T")[0],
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
      const text = e.target.result;
      const firstLine = text.split("\n")[0];
      const cols = firstLine.split(",").map(c => c.trim().replace(/^["']|["']$/g, ""));
      openColumnModal(cols);
    };
    reader.readAsText(file.slice(0, 5000));
  } else {
    // For Excel, proceed directly with auto-mapping
    runBulkAnalysisWithMapping({});
  }
}

function openColumnModal(columns) {
  const modal = document.getElementById("columnMappingModal");
  const selects = ["mapTitle", "mapText", "mapRating", "mapDate", "mapReviewerId", "mapProductId"];

  selects.forEach(id => {
    const sel = document.getElementById(id);
    sel.innerHTML = `<option value="">-- Auto Detect / Not Provided --</option>`;
    columns.forEach(col => {
      sel.innerHTML += `<option value="${escapeHtml(col)}">${escapeHtml(col)}</option>`;
    });
  });

  // Pre-select best guesses
  preselectMapping("mapTitle", ["review_title", "title", "summary"], columns);
  preselectMapping("mapText", ["review_text", "text", "body", "content", "review"], columns);
  preselectMapping("mapRating", ["review_rating", "rating", "stars", "score"], columns);
  preselectMapping("mapDate", ["review_date", "date", "timestamp"], columns);
  preselectMapping("mapReviewerId", ["reviewer_id", "user_id", "author_id", "reviewer"], columns);
  preselectMapping("mapProductId", ["asin", "product_id", "item_id", "product"], columns);

  modal.classList.add("active");
}

function preselectMapping(elementId, patterns, columns) {
  const sel = document.getElementById(elementId);
  for (let c of columns) {
    const cl = c.toLowerCase();
    if (patterns.some(p => cl.includes(p))) {
      sel.value = c;
      break;
    }
  }
}

function closeColumnModal() {
  document.getElementById("columnMappingModal").classList.remove("active");
}

function confirmColumnMappingAndAnalyze() {
  const mapping = {
    review_title: document.getElementById("mapTitle").value || null,
    review_text: document.getElementById("mapText").value || null,
    rating: document.getElementById("mapRating").value || null,
    review_date: document.getElementById("mapDate").value || null,
    reviewer_id: document.getElementById("mapReviewerId").value || null,
    product_id: document.getElementById("mapProductId").value || null
  };
  closeColumnModal();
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
    document.getElementById("bulkTotalUploaded").textContent = data.total_uploaded.toLocaleString();
    document.getElementById("bulkFakeCount").textContent = data.fake_count.toLocaleString();
    document.getElementById("bulkFakePct").textContent = `${data.fake_pct}% of batch`;
    document.getElementById("bulkGenuineCount").textContent = data.genuine_count.toLocaleString();
    document.getElementById("bulkGenuinePct").textContent = `${data.genuine_pct}% of batch`;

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
  }
}

function filterBulkTable() {
  const q = document.getElementById("bulkTableSearch").value.toLowerCase();
  const filterPred = document.getElementById("bulkFilterPrediction").value;

  bulkFilteredResults = bulkAnalysisResults.filter(row => {
    const matchesSearch = !q || (row.review_text && row.review_text.toLowerCase().includes(q)) ||
                                (row.review_title && row.review_title.toLowerCase().includes(q)) ||
                                (row.reviewer_id && row.reviewer_id.toLowerCase().includes(q)) ||
                                (row.row_id && row.row_id.toString().includes(q));

    const matchesPred = filterPred === "ALL" || row.prediction === filterPred;
    return matchesSearch && matchesPred;
  });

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
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${item.row_id}</td>
        <td>★ ${item.rating}</td>
        <td>
          <div style="font-weight:600; color:var(--text-main);">${escapeHtml(item.review_title || 'Untitled')}</div>
          <div style="font-size:0.8rem; color:var(--text-muted); max-width: 320px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;">
            ${escapeHtml(item.preview)}
          </div>
        </td>
        <td><strong style="color:#dc2626;">${item.fake_pct}%</strong></td>
        <td><strong style="color:#16a34a;">${item.genuine_pct}%</strong></td>
        <td><span class="sample-badge ${isFake ? 'fake' : 'genuine'}">${item.prediction}</span></td>
        <td>
          <button class="btn btn-secondary btn-sm" onclick="inspectBulkReviewInSingle(${item.row_id})">
            Inspect
          </button>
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
  document.getElementById("singleDate").value = item.review_date || new Date().toISOString().split("T")[0];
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
  if (!xai) return;

  // 1. Natural Language Explanation Card
  document.getElementById("xaiDynamicText").textContent = xai.natural_language_summary;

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
    const ratingVal = item.rating || 5.0;
    const starsStr = "★".repeat(Math.min(5, Math.max(1, Math.round(ratingVal)))) + "☆".repeat(Math.max(0, 5 - Math.round(ratingVal)));
    const predId = item.prediction_id || `PRED_${item.id}`;
    const dateStr = item.analysis_timestamp ? String(item.analysis_timestamp).slice(0, 19).replace('T', ' ') : (item.review_date || 'N/A');
    const sourceVal = (item.source || "single").toLowerCase();
    const fakeProbPct = (Number(item.ensemble_fake_prob || 0) * 100).toFixed(1);
    const genProbPct = (Number(item.ensemble_genuine_prob || 0) * 100).toFixed(1);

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
        <span class="badge-source ${sourceVal === 'bulk' ? 'bulk' : 'single'}">${sourceVal === 'bulk' ? 'Bulk' : 'Single'}</span>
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
          <div class="hero-stat-val" style="font-size:1rem; color:var(--primary);">${data.xgb_fake_prob !== null ? (data.xgb_fake_prob * 100).toFixed(1) + '%' : 'N/A'}</div>
          <div class="hero-stat-lbl">Tuned XGBoost Score</div>
        </div>
        <div class="hero-stat-box">
          <div class="hero-stat-val" style="font-size:1rem; color:var(--teal);">${data.roberta_fake_prob !== null ? (data.roberta_fake_prob * 100).toFixed(1) + '%' : 'N/A'}</div>
          <div class="hero-stat-lbl">RoBERTa Context Score</div>
        </div>
      </div>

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
