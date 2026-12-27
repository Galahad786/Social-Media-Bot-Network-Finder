"use strict";

const state = {
  overview: null,
  activeResult: null,
  groupsData: null,
  selectedGroup: null,
  subgraph: null,
  scalingN: 10000,
  sweepN: 10000,
  activeView: "overview",
};

const VIEW_META = {
  overview: ["Overview", "Summary of detected bot groups, accuracy, and parallel speedup."],
  explorer: ["Network Explorer", "Interactive force-directed view of any detected bot group and its connections."],
  scaling: ["Scaling Benchmarks", "OpenMP vs MPI runtime, speedup, and phase breakdown across 1–8 workers."],
  sweep: ["k-Sweep Analysis", "How common-neighbor threshold k trades recall against false positives."],
  lookup: ["Lookup & Live Run", "Inspect individual accounts or execute bots_omp live with custom parameters."],
};

const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => Array.from(document.querySelectorAll(sel));

const chartTooltip = $("#chartTooltip");
function showTooltip(html, evt) {
  chartTooltip.innerHTML = html;
  chartTooltip.style.opacity = "1";
  const x = Math.min(window.innerWidth - 270, evt.clientX + 14);
  const y = Math.max(10, evt.clientY - 12);
  chartTooltip.style.left = `${x}px`;
  chartTooltip.style.top = `${y}px`;
}
function hideTooltip() {
  chartTooltip.style.opacity = "0";
}

function fmtNum(v) {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  return Number(v).toLocaleString();
}
function fmtPct(v) {
  if (v === null || v === undefined) return "—";
  return `${(v * 100).toFixed(1)}%`;
}
function fmtSec(v) {
  if (v === null || v === undefined) return "—";
  return v < 0.01 ? v.toFixed(5) : v < 1 ? v.toFixed(4) : v.toFixed(3);
}

async function apiGet(url) {
  const res = await fetch(url);
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

/* ==================== Navigation ==================== */
function switchView(view) {
  state.activeView = view;
  $$(".nav-btn").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${view}`));
  const [title, sub] = VIEW_META[view] || ["Dashboard", ""];
  $("#pageTitle").textContent = title;
  $("#pageSubtitle").textContent = sub;

  if (view === "explorer") {
    resizeCanvas();
    if (!state.subgraph && state.groupsData?.groups?.length) {
      selectGroup(state.groupsData.groups[0].label);
    }
  } else if (view === "scaling") {
    renderScaling();
  } else if (view === "sweep") {
    renderSweep();
  }
}

/* ==================== SVG Chart Helpers ==================== */
function svgEl(tag, attrs = {}) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  return el;
}

function renderBarChart(container, data, { color = "#38bdf8", yLabel = "", height = 240 } = {}) {
  container.innerHTML = "";
  if (!data.length) {
    container.innerHTML = `<div class="muted" style="padding:20px;">No data available.</div>`;
    return;
  }
  const W = 560, H = height, pad = { l: 52, r: 16, t: 18, b: 44 };
  const plotW = W - pad.l - pad.r;
  const plotH = H - pad.t - pad.b;
  const maxY = Math.max(...data.map((d) => d.value), 1) * 1.12;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}` });

  for (let i = 0; i <= 4; i++) {
    const val = (maxY * i) / 4;
    const y = pad.t + plotH - (val / maxY) * plotH;
    svg.appendChild(svgEl("line", { x1: pad.l, y1: y, x2: W - pad.r, y2: y, stroke: "#253149", "stroke-dasharray": "3 3" }));
    const t = svgEl("text", { x: pad.l - 8, y: y + 4, fill: "#8fa0bc", "font-size": 10.5, "text-anchor": "end" });
    t.textContent = maxY >= 100 ? Math.round(val).toLocaleString() : val.toFixed(1);
    svg.appendChild(t);
  }

  const slot = plotW / data.length;
  const barW = Math.max(10, Math.min(44, slot * 0.64));
  data.forEach((d, idx) => {
    const x = pad.l + idx * slot + (slot - barW) / 2;
    const h = Math.max(2, (d.value / maxY) * plotH);
    const y = pad.t + plotH - h;
    const rect = svgEl("rect", {
      x, y, width: barW, height: h, rx: 5,
      fill: d.color || color, opacity: "0.9",
    });
    rect.style.cursor = "pointer";
    rect.addEventListener("mousemove", (e) => {
      rect.setAttribute("opacity", "1");
      showTooltip(`<strong>${d.label}</strong><br>${yLabel ? yLabel + ": " : ""}${d.fmt ? d.fmt(d.value) : fmtNum(d.value)}`, e);
    });
    rect.addEventListener("mouseleave", () => {
      rect.setAttribute("opacity", "0.9");
      hideTooltip();
    });
    svg.appendChild(rect);

    const lbl = svgEl("text", {
      x: x + barW / 2, y: H - pad.b + 16,
      fill: "#8fa0bc", "font-size": 10.5, "text-anchor": "middle",
    });
    lbl.textContent = d.shortLabel || d.label;
    svg.appendChild(lbl);
  });

  container.appendChild(svg);
}

function renderGroupedBarChart(container, categories, series, { yLabel = "", height = 250 } = {}) {
  container.innerHTML = "";
  const W = 560, H = height, pad = { l: 52, r: 16, t: 28, b: 40 };
  const plotW = W - pad.l - pad.r;
  const plotH = H - pad.t - pad.b;
  const allVals = series.flatMap((s) => s.values);
  const maxY = Math.max(...allVals, 1) * 1.15;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}` });

  // Legend
  let lx = pad.l;
  series.forEach((s) => {
    svg.appendChild(svgEl("rect", { x: lx, y: 6, width: 10, height: 10, rx: 2, fill: s.color }));
    const tx = svgEl("text", { x: lx + 14, y: 15, fill: "#cbd5e1", "font-size": 11 });
    tx.textContent = s.name;
    svg.appendChild(tx);
    lx += s.name.length * 6.8 + 30;
  });

  for (let i = 0; i <= 4; i++) {
    const val = (maxY * i) / 4;
    const y = pad.t + plotH - (val / maxY) * plotH;
    svg.appendChild(svgEl("line", { x1: pad.l, y1: y, x2: W - pad.r, y2: y, stroke: "#253149", "stroke-dasharray": "3 3" }));
    const t = svgEl("text", { x: pad.l - 8, y: y + 4, fill: "#8fa0bc", "font-size": 10.5, "text-anchor": "end" });
    t.textContent = val.toFixed(maxY >= 5 ? 1 : 3);
    svg.appendChild(t);
  }

  const slot = plotW / categories.length;
  const groupW = slot * 0.68;
  const barW = groupW / series.length - 3;

  categories.forEach((cat, ci) => {
    const gx = pad.l + ci * slot + (slot - groupW) / 2;
    series.forEach((s, si) => {
      const val = s.values[ci] ?? 0;
      const h = Math.max(2, (val / maxY) * plotH);
      const x = gx + si * (barW + 3);
      const y = pad.t + plotH - h;
      const r = svgEl("rect", { x, y, width: barW, height: h, rx: 4, fill: s.color, opacity: "0.9" });
      r.addEventListener("mousemove", (e) => {
        r.setAttribute("opacity", "1");
        showTooltip(`<strong>${cat} · ${s.name}</strong><br>${yLabel}: ${val.toFixed(val >= 5 ? 2 : 4)}`, e);
      });
      r.addEventListener("mouseleave", () => { r.setAttribute("opacity", "0.9"); hideTooltip(); });
      svg.appendChild(r);
    });
    const lbl = svgEl("text", { x: pad.l + ci * slot + slot / 2, y: H - pad.b + 17, fill: "#8fa0bc", "font-size": 10.5, "text-anchor": "middle" });
    lbl.textContent = cat;
    svg.appendChild(lbl);
  });

  container.appendChild(svg);
}

function renderStackedBarChart(container, categories, layers, { height = 245 } = {}) {
  container.innerHTML = "";
  const W = 560, H = height, pad = { l: 56, r: 16, t: 28, b: 40 };
  const plotW = W - pad.l - pad.r;
  const plotH = H - pad.t - pad.b;
  const totals = categories.map((_, i) => layers.reduce((acc, l) => acc + (l.values[i] || 0), 0));
  const maxY = Math.max(...totals, 0.0001) * 1.15;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}` });

  let lx = pad.l;
  layers.forEach((l) => {
    svg.appendChild(svgEl("rect", { x: lx, y: 6, width: 10, height: 10, rx: 2, fill: l.color }));
    const tx = svgEl("text", { x: lx + 14, y: 15, fill: "#cbd5e1", "font-size": 11 });
    tx.textContent = l.name;
    svg.appendChild(tx);
    lx += l.name.length * 6.8 + 30;
  });

  for (let i = 0; i <= 4; i++) {
    const val = (maxY * i) / 4;
    const y = pad.t + plotH - (val / maxY) * plotH;
    svg.appendChild(svgEl("line", { x1: pad.l, y1: y, x2: W - pad.r, y2: y, stroke: "#253149", "stroke-dasharray": "3 3" }));
    const t = svgEl("text", { x: pad.l - 8, y: y + 4, fill: "#8fa0bc", "font-size": 10.5, "text-anchor": "end" });
    t.textContent = fmtSec(val);
    svg.appendChild(t);
  }

  const slot = plotW / categories.length;
  const barW = Math.min(54, slot * 0.56);
  categories.forEach((cat, ci) => {
    const x = pad.l + ci * slot + (slot - barW) / 2;
    let yCursor = pad.t + plotH;
    layers.forEach((l) => {
      const val = l.values[ci] || 0;
      const h = (val / maxY) * plotH;
      if (h > 0.2) {
        yCursor -= h;
        const r = svgEl("rect", { x, y: yCursor, width: barW, height: h, fill: l.color, opacity: "0.92" });
        r.addEventListener("mousemove", (e) => {
          showTooltip(`<strong>${cat} · ${l.name}</strong><br>${fmtSec(val)} s<br>Total: ${fmtSec(totals[ci])} s`, e);
        });
        r.addEventListener("mouseleave", hideTooltip);
        svg.appendChild(r);
      }
    });
    const lbl = svgEl("text", { x: x + barW / 2, y: H - pad.b + 17, fill: "#8fa0bc", "font-size": 10.5, "text-anchor": "middle" });
    lbl.textContent = cat;
    svg.appendChild(lbl);
  });

  container.appendChild(svg);
}

function renderLineChart(container, xLabels, series, { height = 250, xTitle = "", yFmt = (v) => v.toString(), maxYOverride = null } = {}) {
  container.innerHTML = "";
  const W = 560, H = height, pad = { l: 56, r: 20, t: 28, b: 42 };
  const plotW = W - pad.l - pad.r;
  const plotH = H - pad.t - pad.b;
  const allVals = series.flatMap((s) => s.values.filter((v) => v !== null && v !== undefined));
  const maxY = maxYOverride ?? Math.max(...allVals, 1) * 1.12;
  const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}` });

  let lx = pad.l;
  series.forEach((s) => {
    svg.appendChild(svgEl("line", { x1: lx, y1: 11, x2: lx + 16, y2: 11, stroke: s.color, "stroke-width": 2.5, "stroke-dasharray": s.dash || "" }));
    const tx = svgEl("text", { x: lx + 21, y: 15, fill: "#cbd5e1", "font-size": 11 });
    tx.textContent = s.name;
    svg.appendChild(tx);
    lx += s.name.length * 6.8 + 38;
  });

  for (let i = 0; i <= 4; i++) {
    const val = (maxY * i) / 4;
    const y = pad.t + plotH - (val / maxY) * plotH;
    svg.appendChild(svgEl("line", { x1: pad.l, y1: y, x2: W - pad.r, y2: y, stroke: "#253149", "stroke-dasharray": "3 3" }));
    const t = svgEl("text", { x: pad.l - 8, y: y + 4, fill: "#8fa0bc", "font-size": 10.5, "text-anchor": "end" });
    t.textContent = yFmt(val);
    svg.appendChild(t);
  }

  const xPos = (i) => pad.l + (xLabels.length === 1 ? plotW / 2 : (i / (xLabels.length - 1)) * plotW);
  const yPos = (v) => pad.t + plotH - (v / maxY) * plotH;

  xLabels.forEach((xl, i) => {
    const t = svgEl("text", { x: xPos(i), y: H - pad.b + 17, fill: "#8fa0bc", "font-size": 10.5, "text-anchor": "middle" });
    t.textContent = xl;
    svg.appendChild(t);
  });
  if (xTitle) {
    const xt = svgEl("text", { x: pad.l + plotW / 2, y: H - 6, fill: "#8fa0bc", "font-size": 10.5, "text-anchor": "middle" });
    xt.textContent = xTitle;
    svg.appendChild(xt);
  }

  series.forEach((s) => {
    const pts = s.values.map((v, i) => `${xPos(i)},${yPos(v)}`).join(" ");
    svg.appendChild(svgEl("polyline", {
      fill: "none", stroke: s.color, "stroke-width": 2.4,
      "stroke-dasharray": s.dash || "", points: pts,
    }));
    if (!s.noDots) {
      s.values.forEach((v, i) => {
        const c = svgEl("circle", { cx: xPos(i), cy: yPos(v), r: 4, fill: s.color, stroke: "#0b0f17", "stroke-width": 1.5 });
        c.style.cursor = "pointer";
        c.addEventListener("mousemove", (e) => {
          c.setAttribute("r", "6");
          showTooltip(`<strong>${s.name}</strong><br>${xTitle || "x"}: ${xLabels[i]}<br>Value: ${yFmt(v)}`, e);
        });
        c.addEventListener("mouseleave", () => { c.setAttribute("r", "4"); hideTooltip(); });
        svg.appendChild(c);
      });
    }
  });

  container.appendChild(svg);
}

/* ==================== Data Loading ==================== */
async function loadOverview() {
  const data = await apiGet("/api/overview");
  state.overview = data;

  const sel = $("#resultSelect");
  const prev = state.activeResult || data.default_result;
  sel.innerHTML = "";
  data.results.forEach((r) => {
    const opt = document.createElement("option");
    opt.value = r.name;
    opt.textContent = `${r.name}${r.has_graph ? " ●" : ""}`;
    sel.appendChild(opt);
  });
  if (data.results.some((r) => r.name === prev)) {
    sel.value = prev;
    state.activeResult = prev;
  } else if (data.default_result) {
    sel.value = data.default_result;
    state.activeResult = data.default_result;
  }

  // Live run datasets dropdown
  const dsSel = $("#runDataset");
  dsSel.innerHTML = "";
  data.datasets.forEach((d) => {
    const opt = document.createElement("option");
    opt.value = d.n;
    opt.textContent = `N = ${fmtNum(d.n)} (${d.size_mb} MB)`;
    dsSel.appendChild(opt);
  });
  $("#ompStatusPill").textContent = data.has_omp_binary ? "bots_omp ready" : "binary missing";

  // System info
  const si = data.system_info || {};
  $("#sysInfoBox").innerHTML = `
    <div class="sys-label">Benchmark Host</div>
    <div>Cores: <strong>${si.logical_cores || "—"}</strong></div>
    <div>MPI: ${si.mpirun || "—"}</div>
    <div>Python: ${si.python || "—"}</div>
  `;

  if (state.activeResult) {
    await loadGroups(state.activeResult);
  }
  renderScaling();
  renderSweep();
}

async function loadGroups(resultName) {
  state.activeResult = resultName;
  state.selectedGroup = null;
  state.subgraph = null;
  const data = await apiGet(`/api/groups?result=${encodeURIComponent(resultName)}&min_size=10&limit=150`);
  state.groupsData = data;
  renderOverview();
  renderExplorerTable();
  if (state.activeView === "explorer" && data.groups.length) {
    await selectGroup(data.groups[0].label);
  }
}

/* ==================== Overview ==================== */
function renderOverview() {
  const s = state.groupsData?.summary;
  if (!s) return;

  const omp8 = (state.overview?.timings_omp || []).filter((r) => r.threads === 8);
  const bestOmp = omp8.length ? Math.max(...omp8.map((r) => r.speedup_total)) : null;
  const mpi8 = (state.overview?.timings_mpi || []).filter((r) => r.procs === 8);
  const bestMpi = mpi8.length ? Math.max(...mpi8.map((r) => r.speedup_total)) : null;

  const kpis = [
    { label: "Total Accounts", value: fmtNum(s.num_accounts), sub: `${fmtNum(s.num_groups_total)} connected components`, color: "#38bdf8" },
    { label: "Bot Groups Found", value: s.has_truth ? `${s.found_groups}/${s.num_true_groups}` : fmtNum(s.detected_groups), sub: s.has_truth ? `${s.detected_groups} detected (≥ 10)` : "No ground truth file", color: "#34d399" },
    { label: "Bots Flagged", value: s.has_truth ? `${s.bot_flagged}/${s.total_bots}` : fmtNum(s.total_flagged), sub: s.has_truth ? `${fmtPct(s.bot_flagged / Math.max(1, s.total_bots))} bot recall` : "Total flagged accounts", color: "#fb7185" },
    { label: "Normal Flagged", value: s.has_truth ? fmtNum(s.normal_flagged) : "—", sub: s.has_truth ? `${fmtPct(s.normal_flagged / Math.max(1, s.num_accounts - s.total_bots))} false-positive rate` : "Truth unavailable", color: "#fbbf24" },
    { label: "Best OpenMP Speedup", value: bestOmp ? `${bestOmp.toFixed(2)}×` : "—", sub: "8 threads (N = 500k, k = 10)", color: "#38bdf8" },
    { label: "Best MPI Speedup", value: bestMpi ? `${bestMpi.toFixed(2)}×` : "—", sub: "8 processes (N = 500k, k = 10)", color: "#818cf8" },
  ];

  $("#overviewKpis").innerHTML = kpis
    .map(
      (k) => `
      <div class="kpi-card" style="--kpi-color:${k.color}">
        <div class="kpi-label">${k.label}</div>
        <div class="kpi-value">${k.value}</div>
        <div class="kpi-sub">${k.sub}</div>
      </div>`
    )
    .join("");

  // Size histogram
  renderBarChart(
    $("#histChart"),
    (state.groupsData.size_histogram || []).map((b) => ({
      label: b.bucket,
      shortLabel: b.bucket.replace(" (isolated)", ""),
      value: b.count,
      color: b.bucket.startsWith("1 ") ? "#64748b" : (b.bucket.includes("25") || b.bucket.includes("50") || b.bucket.includes("100") ? "#fb7185" : "#38bdf8"),
    })),
    { yLabel: "Groups", height: 245 }
  );

  // Top groups table
  const tbody = $("#overviewGroupsTable tbody");
  tbody.innerHTML = "";
  (state.groupsData.groups || []).slice(0, 12).forEach((g) => {
    const tr = document.createElement("tr");
    tr.className = "clickable";
    tr.innerHTML = `
      <td><strong>#${g.label}</strong></td>
      <td>${g.size}</td>
      <td>${g.bots !== null ? `<span class="pill pill-bot">${g.bots}</span>` : "—"}</td>
      <td>${g.normal !== null ? `<span class="pill pill-normal">${g.normal}</span>` : "—"}</td>
      <td>${fmtPct(g.purity)}</td>
      <td>${fmtPct(g.recall)}</td>
      <td><button class="btn btn-sm btn-ghost">Inspect →</button></td>
    `;
    tr.addEventListener("click", () => {
      switchView("explorer");
      selectGroup(g.label);
    });
    tbody.appendChild(tr);
  });

  // Overview speedup grouped bar chart (8 workers across N)
  const sizes = [10000, 100000, 500000];
  renderGroupedBarChart(
    $("#overviewSpeedupChart"),
    sizes.map((n) => `N = ${n / 1000}k`),
    [
      {
        name: "OpenMP (8 threads)",
        color: "#38bdf8",
        values: sizes.map((n) => (state.overview.timings_omp.find((r) => r.N === n && r.threads === 8) || {}).speedup_total || 0),
      },
      {
        name: "MPI (8 procs)",
        color: "#818cf8",
        values: sizes.map((n) => (state.overview.timings_mpi.find((r) => r.N === n && r.procs === 8) || {}).speedup_total || 0),
      },
    ],
    { yLabel: "Speedup (×)", height: 255 }
  );
}

/* ==================== Scaling View ==================== */
function renderScaling() {
  if (!state.overview) return;
  const n = state.scalingN;
  const omp = state.overview.timings_omp.filter((r) => r.N === n).sort((a, b) => a.threads - b.threads);
  const mpi = state.overview.timings_mpi.filter((r) => r.N === n).sort((a, b) => a.procs - b.procs);
  const labels = omp.map((r) => `${r.threads}`);

  renderLineChart(
    $("#scalingSpeedupChart"),
    labels,
    [
      { name: "Ideal Linear", color: "#64748b", dash: "5 4", noDots: true, values: omp.map((r) => r.threads) },
      { name: "OpenMP", color: "#38bdf8", values: omp.map((r) => r.speedup_total) },
      { name: "MPI", color: "#818cf8", values: mpi.map((r) => r.speedup_total) },
    ],
    { xTitle: "Workers (Threads / MPI Ranks)", yFmt: (v) => `${v.toFixed(1)}×`, maxYOverride: 8.5 }
  );

  renderLineChart(
    $("#scalingRuntimeChart"),
    labels,
    [
      { name: "OpenMP", color: "#38bdf8", values: omp.map((r) => r.total_s) },
      { name: "MPI", color: "#818cf8", values: mpi.map((r) => r.total_s) },
    ],
    { xTitle: "Workers (Threads / MPI Ranks)", yFmt: (v) => `${fmtSec(v)}s` }
  );

  renderStackedBarChart(
    $("#ompBreakdownChart"),
    omp.map((r) => `${r.threads} th`),
    [
      { name: "Step 1 (Filter)", color: "#38bdf8", values: omp.map((r) => r.step1_s) },
      { name: "Step 2 (Propagate)", color: "#34d399", values: omp.map((r) => r.step2_s) },
    ]
  );

  renderStackedBarChart(
    $("#mpiBreakdownChart"),
    mpi.map((r) => `${r.procs} np`),
    [
      { name: "Broadcast", color: "#fbbf24", values: mpi.map((r) => r.bcast_s) },
      { name: "Step 1 (Filter)", color: "#818cf8", values: mpi.map((r) => r.step1_s) },
      { name: "Step 2 (Propagate)", color: "#34d399", values: mpi.map((r) => r.step2_s) },
    ]
  );

  const tbody = $("#scalingTable tbody");
  tbody.innerHTML = "";
  omp.forEach((r) => {
    tbody.innerHTML += `<tr><td><span class="pill pill-accent">OpenMP</span></td><td>${r.threads}</td><td>—</td><td>${fmtSec(r.step1_s)}</td><td>${fmtSec(r.step2_s)}</td><td><strong>${fmtSec(r.total_s)}</strong></td><td>${r.speedup_total.toFixed(3)}×</td><td>${r.speedup_step1.toFixed(3)}×</td></tr>`;
  });
  mpi.forEach((r) => {
    tbody.innerHTML += `<tr><td><span class="pill" style="background:rgba(129,140,248,0.16);color:#a5b4fc;">MPI</span></td><td>${r.procs}</td><td>${fmtSec(r.bcast_s)}</td><td>${fmtSec(r.step1_s)}</td><td>${fmtSec(r.step2_s)}</td><td><strong>${fmtSec(r.total_s)}</strong></td><td>${r.speedup_total.toFixed(3)}×</td><td>${r.speedup_step1.toFixed(3)}×</td></tr>`;
  });
}

/* ==================== k-Sweep View ==================== */
function renderSweep() {
  if (!state.overview) return;
  const rows = state.overview.k_sweep.filter((r) => r.N === state.sweepN).sort((a, b) => a.k - b.k);
  const ks = rows.map((r) => String(r.k));

  renderLineChart(
    $("#sweepFoundChart"),
    ks,
    [{ name: "Groups Found", color: "#34d399", values: rows.map((r) => r.found) }],
    { xTitle: "Common-Neighbor Threshold (k)", yFmt: (v) => `${Math.round(v)}`, maxYOverride: 22 }
  );

  renderLineChart(
    $("#sweepFalsePosChart"),
    ks,
    [{ name: "Normal Flagged", color: "#fbbf24", values: rows.map((r) => r.normal_flagged) }],
    { xTitle: "Common-Neighbor Threshold (k)", yFmt: (v) => Math.round(v).toLocaleString() }
  );

  renderLineChart(
    $("#sweepEdgesChart"),
    ks,
    [{ name: "Strong Edges", color: "#38bdf8", values: rows.map((r) => r.strong_edges) }],
    { xTitle: "Common-Neighbor Threshold (k)", yFmt: (v) => Math.round(v).toLocaleString() }
  );

  renderLineChart(
    $("#sweepRuntimeChart"),
    ks,
    [{ name: "Total Time (s)", color: "#818cf8", values: rows.map((r) => r.total_s) }],
    { xTitle: "Common-Neighbor Threshold (k)", yFmt: (v) => `${fmtSec(v)}s` }
  );

  const tbody = $("#sweepTable tbody");
  tbody.innerHTML = rows
    .map(
      (r) => `
      <tr class="${r.k === 10 || r.k === 15 ? "selected" : ""}">
        <td><strong>k = ${r.k}</strong></td>
        <td>${fmtNum(r.strong_edges)}</td>
        <td>${r.rounds}</td>
        <td>${fmtSec(r.total_s)}</td>
        <td><span class="pill ${r.found === 20 ? "pill-ok" : "pill-normal"}">${r.found}/${r.total_groups}</span></td>
        <td>${r.detected_groups}</td>
        <td>${r.bot_flagged}</td>
        <td>${fmtNum(r.normal_flagged)}</td>
      </tr>`
    )
    .join("");
}

/* ==================== Explorer Table & Interactive Force Graph ==================== */
function renderExplorerTable() {
  const filter = ($("#groupSearch").value || "").trim().toLowerCase();
  const tbody = $("#explorerGroupsTable tbody");
  tbody.innerHTML = "";
  const groups = (state.groupsData?.groups || []).filter((g) => {
    if (!filter) return true;
    return String(g.label).includes(filter) || String(g.truth_group ?? "").includes(filter);
  });

  groups.forEach((g) => {
    const tr = document.createElement("tr");
    tr.className = `clickable${state.selectedGroup === g.label ? " selected" : ""}`;
    tr.innerHTML = `
      <td><strong>#${g.label}</strong></td>
      <td>${g.size}</td>
      <td>${fmtPct(g.purity)}</td>
      <td>${g.truth_group !== null ? `<span class="pill ${g.matched_found ? "pill-ok" : "pill-normal"}">G${g.truth_group}</span>` : "—"}</td>
    `;
    tr.addEventListener("click", () => selectGroup(g.label));
    tbody.appendChild(tr);
  });
}

const graphState = {
  nodes: [],
  edges: [],
  simSteps: 0,
  rafId: null,
  zoom: 1,
  panX: 0,
  panY: 0,
  dragNode: null,
  panning: false,
  lastMouse: { x: 0, y: 0 },
  hoverNode: null,
  width: 600,
  height: 520,
};

function resizeCanvas() {
  const stage = $("#canvasStage");
  const canvas = $("#networkCanvas");
  const dpr = window.devicePixelRatio || 1;
  graphState.width = Math.max(300, stage.clientWidth);
  graphState.height = Math.max(320, stage.clientHeight);
  canvas.width = graphState.width * dpr;
  canvas.height = graphState.height * dpr;
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  drawGraph();
}

async function selectGroup(label) {
  state.selectedGroup = label;
  renderExplorerTable();
  $("#graphEmpty").style.display = "grid";
  $("#graphEmpty").textContent = `Loading subgraph for group #${label}…`;

  try {
    const data = await apiGet(`/api/subgraph?result=${encodeURIComponent(state.activeResult)}&group=${label}&max_outside=16`);
    state.subgraph = data;
    $("#graphEmpty").style.display = "none";
    $("#graphTitle").textContent = `Detected Group #${data.group_label}`;
    $("#graphMeta").textContent =
      `Size: ${data.total_size}${data.truncated ? ` (showing top ${data.shown_size})` : ""} · ` +
      `Internal edges: ${data.internal_edge_count} · Density: ${(data.density * 100).toFixed(1)}% · ` +
      `Outside shown: ${data.outside_shown}/${data.outside_total}`;
    initSimulation(data);
  } catch (err) {
    state.subgraph = null;
    $("#graphTitle").textContent = `Group #${label}`;
    $("#graphMeta").textContent = "Graph unavailable locally";
    $("#graphEmpty").style.display = "grid";
    $("#graphEmpty").textContent = err.message;
    graphState.nodes = [];
    graphState.edges = [];
    drawGraph();
  }
}

function initSimulation(data) {
  const cx = graphState.width / 2;
  const cy = graphState.height / 2;
  const nodeMap = new Map();
  const innerCount = data.nodes.filter((n) => !n.role.startsWith("outside")).length;
  let ii = 0, oi = 0;

  graphState.nodes = data.nodes.map((n) => {
    const isOut = n.role.startsWith("outside");
    const angle = isOut
      ? (oi++ / Math.max(1, data.outside_shown)) * Math.PI * 2
      : (ii++ / Math.max(1, innerCount)) * Math.PI * 2;
    const rad = isOut ? 175 + Math.random() * 25 : 40 + Math.random() * 70;
    const obj = { ...n, x: cx + Math.cos(angle) * rad, y: cy + Math.sin(angle) * rad, vx: 0, vy: 0 };
    nodeMap.set(n.id, obj);
    return obj;
  });

  graphState.edges = data.edges
    .map((e) => ({ source: nodeMap.get(e.source), target: nodeMap.get(e.target), kind: e.kind }))
    .filter((e) => e.source && e.target);

  graphState.zoom = 1;
  graphState.panX = 0;
  graphState.panY = 0;
  graphState.simSteps = 180;
  startLoop();
}

function stepPhysics() {
  const nodes = graphState.nodes;
  const showOut = $("#toggleOutside").checked;
  const cx = graphState.width / 2;
  const cy = graphState.height / 2;
  const active = showOut ? nodes : nodes.filter((n) => !n.role.startsWith("outside"));

  // Repulsion
  for (let i = 0; i < active.length; i++) {
    for (let j = i + 1; j < active.length; j++) {
      const a = active[i], b = active[j];
      let dx = b.x - a.x, dy = b.y - a.y;
      const dist2 = dx * dx + dy * dy + 0.01;
      const f = (a.role.startsWith("outside") || b.role.startsWith("outside") ? 1900 : 1200) / dist2;
      const dist = Math.sqrt(dist2);
      dx /= dist; dy /= dist;
      a.vx -= dx * f; a.vy -= dy * f;
      b.vx += dx * f; b.vy += dy * f;
    }
  }

  // Springs
  graphState.edges.forEach((e) => {
    if (!showOut && e.kind === "external") return;
    const targetLen = e.kind === "internal" ? 58 : 135;
    const k = e.kind === "internal" ? 0.035 : 0.018;
    const dx = e.target.x - e.source.x;
    const dy = e.target.y - e.source.y;
    const dist = Math.sqrt(dx * dx + dy * dy) || 0.01;
    const force = (dist - targetLen) * k;
    const fx = (dx / dist) * force, fy = (dy / dist) * force;
    e.source.vx += fx; e.source.vy += fy;
    e.target.vx -= fx; e.target.vy -= fy;
  });

  // Gravity & integrate
  active.forEach((n) => {
    if (n === graphState.dragNode) { n.vx = 0; n.vy = 0; return; }
    const g = n.role.startsWith("outside") ? 0.008 : 0.025;
    n.vx += (cx - n.x) * g;
    n.vy += (cy - n.y) * g;
    n.vx *= 0.82; n.vy *= 0.82;
    n.x += Math.max(-14, Math.min(14, n.vx));
    n.y += Math.max(-14, Math.min(14, n.vy));
  });
}

function drawGraph() {
  const canvas = $("#networkCanvas");
  const ctx = canvas.getContext("2d");
  const { width, height, zoom, panX, panY, hoverNode } = graphState;
  const showOut = $("#toggleOutside").checked;
  const showLabels = $("#toggleLabels").checked;

  ctx.clearRect(0, 0, width, height);
  ctx.save();
  ctx.translate(width / 2 + panX, height / 2 + panY);
  ctx.scale(zoom, zoom);
  ctx.translate(-width / 2, -height / 2);

  // Edges
  graphState.edges.forEach((e) => {
    if (!showOut && e.kind === "external") return;
    const isHi = hoverNode && (e.source === hoverNode || e.target === hoverNode);
    ctx.beginPath();
    ctx.moveTo(e.source.x, e.source.y);
    ctx.lineTo(e.target.x, e.target.y);
    if (isHi) {
      ctx.strokeStyle = e.kind === "internal" ? "rgba(251,113,133,0.9)" : "rgba(56,189,248,0.85)";
      ctx.lineWidth = 1.8;
    } else {
      ctx.strokeStyle = e.kind === "internal" ? "rgba(148,163,184,0.28)" : "rgba(100,116,139,0.22)";
      ctx.lineWidth = e.kind === "internal" ? 0.9 : 0.8;
    }
    ctx.stroke();
  });

  // Nodes
  graphState.nodes.forEach((n) => {
    if (!showOut && n.role.startsWith("outside")) return;
    const color =
      n.role === "bot" ? "#fb7185" :
      n.role === "normal_flagged" ? "#fbbf24" :
      n.role === "outside_bot" ? "#818cf8" :
      n.role === "member" ? "#38bdf8" : "#64748b";
    const r = n.role.startsWith("outside") ? 6.5 : 8.5 + Math.min(4, n.internal_degree * 0.12);
    ctx.beginPath();
    ctx.arc(n.x, n.y, n === hoverNode ? r + 3 : r, 0, Math.PI * 2);
    ctx.fillStyle = color;
    ctx.fill();
    ctx.lineWidth = n === hoverNode ? 2.5 : 1.4;
    ctx.strokeStyle = n === hoverNode ? "#ffffff" : "#0b0f17";
    ctx.stroke();

    if (showLabels || n === hoverNode) {
      ctx.fillStyle = "#e6ecf5";
      ctx.font = "10.5px Inter, Segoe UI, sans-serif";
      ctx.textAlign = "center";
      ctx.fillText(String(n.id), n.x, n.y - r - 4);
    }
  });

  ctx.restore();
}

function startLoop() {
  if (graphState.rafId) return;
  const tick = () => {
    if (graphState.simSteps > 0 || graphState.dragNode) {
      stepPhysics();
      if (!graphState.dragNode) graphState.simSteps--;
      drawGraph();
      graphState.rafId = requestAnimationFrame(tick);
    } else {
      graphState.rafId = null;
      drawGraph();
    }
  };
  graphState.rafId = requestAnimationFrame(tick);
}

function screenToWorld(clientX, clientY) {
  const rect = $("#networkCanvas").getBoundingClientRect();
  const sx = clientX - rect.left;
  const sy = clientY - rect.top;
  const { width, height, zoom, panX, panY } = graphState;
  return {
    x: (sx - width / 2 - panX) / zoom + width / 2,
    y: (sy - height / 2 - panY) / zoom + height / 2,
  };
}

function hitTestNode(wx, wy) {
  const showOut = $("#toggleOutside").checked;
  for (let i = graphState.nodes.length - 1; i >= 0; i--) {
    const n = graphState.nodes[i];
    if (!showOut && n.role.startsWith("outside")) continue;
    const dx = n.x - wx, dy = n.y - wy;
    if (dx * dx + dy * dy <= 144) return n;
  }
  return null;
}

function setupCanvasEvents() {
  const canvas = $("#networkCanvas");
  const tip = $("#graphTooltip");

  canvas.addEventListener("mousedown", (e) => {
    const pt = screenToWorld(e.clientX, e.clientY);
    const hit = hitTestNode(pt.x, pt.y);
    if (hit) {
      graphState.dragNode = hit;
      graphState.simSteps = Math.max(graphState.simSteps, 45);
      startLoop();
    } else {
      graphState.panning = true;
    }
    graphState.lastMouse = { x: e.clientX, y: e.clientY };
  });

  window.addEventListener("mousemove", (e) => {
    if (graphState.dragNode) {
      const pt = screenToWorld(e.clientX, e.clientY);
      graphState.dragNode.x = pt.x;
      graphState.dragNode.y = pt.y;
      drawGraph();
      return;
    }
    if (graphState.panning) {
      graphState.panX += e.clientX - graphState.lastMouse.x;
      graphState.panY += e.clientY - graphState.lastMouse.y;
      graphState.lastMouse = { x: e.clientX, y: e.clientY };
      drawGraph();
      return;
    }
    if (state.activeView !== "explorer") return;
    const pt = screenToWorld(e.clientX, e.clientY);
    const hit = hitTestNode(pt.x, pt.y);
    if (hit !== graphState.hoverNode) {
      graphState.hoverNode = hit;
      drawGraph();
    }
    if (hit) {
      const roleLabel =
        hit.role === "bot" ? "True Bot" :
        hit.role === "normal_flagged" ? "Normal (Flagged)" :
        hit.role === "outside_bot" ? "Outside Bot" :
        hit.role === "member" ? "Group Member" : "Outside Neighbor";
      tip.innerHTML =
        `<strong>Account #${hit.id}</strong><br>` +
        `Type: ${roleLabel}${hit.truth_group !== null ? ` (Truth G${hit.truth_group})` : ""}<br>` +
        `Detected Group: #${hit.group}<br>` +
        `Total deg: ${hit.degree} · Links in view: ${hit.internal_degree}`;
      tip.style.opacity = "1";
      tip.style.left = `${Math.min(window.innerWidth - 260, e.clientX + 14)}px`;
      tip.style.top = `${Math.max(10, e.clientY - 12)}px`;
    } else {
      tip.style.opacity = "0";
    }
  });

  window.addEventListener("mouseup", () => {
    graphState.dragNode = null;
    graphState.panning = false;
  });

  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    const factor = e.deltaY < 0 ? 1.12 : 0.89;
    graphState.zoom = Math.max(0.35, Math.min(4.0, graphState.zoom * factor));
    drawGraph();
  }, { passive: false });
}

/* ==================== Lookup & Live Run ==================== */
async function runAccountLookup(idVal) {
  const panel = $("#lookupResult");
  panel.className = "result-panel";
  panel.textContent = "Searching…";
  try {
    const d = await apiGet(`/api/account?result=${encodeURIComponent(state.activeResult)}&id=${encodeURIComponent(idVal)}`);
    const statusBadge = d.flagged
      ? `<span class="pill pill-bot">Flagged (Group size ≥ 10)</span>`
      : `<span class="pill pill-ok">Not Flagged</span>`;
    const truthBadge = d.is_true_bot === null
      ? "—"
      : d.is_true_bot
        ? `<span class="pill pill-bot">True Bot (G${d.truth_group})</span>`
        : `<span class="pill pill-normal">Normal Account</span>`;

    const neighborsHtml = d.neighbors_sample?.length
      ? `<div style="margin-top:10px;"><span class="chip-label">Neighbors (${d.neighbors_sample.length} shown):</span><div class="id-pills">${
          d.neighbors_sample.map((nb) => `<span class="id-pill ${nb.same_group ? "same" : ""}" data-acct="${nb.id}">#${nb.id}${nb.is_bot ? " •" : ""}</span>`).join("")
        }</div></div>`
      : "";

    panel.innerHTML = `
      <div class="kv-grid">
        <div class="kv-item"><span>Account ID</span><strong>#${d.account}</strong></div>
        <div class="kv-item"><span>Status</span>${statusBadge}</div>
        <div class="kv-item"><span>Detected Group</span><strong>#${d.group} (size ${d.group_size})</strong></div>
        <div class="kv-item"><span>Ground Truth</span>${truthBadge}</div>
        <div class="kv-item"><span>Degree</span><strong>${d.degree !== null ? d.degree : "—"}</strong></div>
      </div>
      ${d.flagged ? `<button class="btn btn-sm btn-ghost" id="jumpGroupBtn">◉ Open Group #${d.group} in Explorer</button>` : ""}
      ${neighborsHtml}
    `;
    const jump = $("#jumpGroupBtn");
    if (jump) {
      jump.addEventListener("click", () => {
        switchView("explorer");
        selectGroup(d.group);
      });
    }
    panel.querySelectorAll(".id-pill").forEach((el) => {
      el.addEventListener("click", () => {
        $("#lookupInput").value = el.dataset.acct;
        runAccountLookup(el.dataset.acct);
      });
    });
  } catch (err) {
    panel.className = "result-panel error";
    panel.textContent = err.message;
  }
}

async function runLiveDetector(evt) {
  evt.preventDefault();
  const btn = $("#runSubmitBtn");
  const panel = $("#runResult");
  btn.disabled = true;
  btn.textContent = "Running…";
  panel.className = "result-panel";
  panel.textContent = "Executing OpenMP detector…";

  try {
    const res = await fetch("/api/run", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        n: Number($("#runDataset").value),
        k: Number($("#runK").value),
        threads: Number($("#runThreads").value),
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);

    const m = data.metrics;
    const s = data.summary;
    panel.innerHTML = `
      <div class="kv-grid">
        <div class="kv-item"><span>Saved Result</span><strong>${data.result_file}</strong></div>
        <div class="kv-item"><span>Runtime (Total)</span><strong>${fmtSec(m.total_s ?? m.wall_s)} s</strong></div>
        <div class="kv-item"><span>Strong Edges / Rounds</span><strong>${fmtNum(m.strong_edges)} / ${m.rounds ?? "—"}</strong></div>
        <div class="kv-item"><span>Found Bot Groups</span><strong>${s?.has_truth ? `${s.found_groups}/${s.num_true_groups}` : s?.detected_groups}</strong></div>
        <div class="kv-item"><span>Bots Flagged</span><strong>${s?.has_truth ? `${s.bot_flagged}/${s.total_bots}` : fmtNum(s?.total_flagged)}</strong></div>
        <div class="kv-item"><span>Normal Flagged</span><strong>${s?.has_truth ? fmtNum(s.normal_flagged) : "—"}</strong></div>
      </div>
      <button class="btn btn-sm btn-primary" id="openNewResultBtn">View in Overview →</button>
    `;
    await loadOverview();
    $("#resultSelect").value = data.result_file;
    await loadGroups(data.result_file);
    $("#openNewResultBtn").addEventListener("click", () => switchView("overview"));
  } catch (err) {
    panel.className = "result-panel error";
    panel.textContent = err.message;
  } finally {
    btn.disabled = false;
    btn.textContent = "▶ Run Detection";
  }
}

/* ==================== Bootstrap ==================== */
document.addEventListener("DOMContentLoaded", () => {
  $$(".nav-btn").forEach((b) => b.addEventListener("click", () => switchView(b.dataset.view)));

  $("#resultSelect").addEventListener("change", (e) => loadGroups(e.target.value));
  $("#refreshBtn").addEventListener("click", loadOverview);
  $("#groupSearch").addEventListener("input", renderExplorerTable);

  $("#toggleOutside").addEventListener("change", () => { graphState.simSteps = 30; startLoop(); drawGraph(); });
  $("#toggleLabels").addEventListener("change", drawGraph);
  $("#btnReheat").addEventListener("click", () => { if (state.subgraph) initSimulation(state.subgraph); });
  $("#btnResetView").addEventListener("click", () => { graphState.zoom = 1; graphState.panX = 0; graphState.panY = 0; drawGraph(); });

  $$("#scalingSizeTabs .seg-btn").forEach((b) => b.addEventListener("click", () => {
    $$("#scalingSizeTabs .seg-btn").forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    state.scalingN = Number(b.dataset.n);
    renderScaling();
  }));

  $$("#sweepSizeTabs .seg-btn").forEach((b) => b.addEventListener("click", () => {
    $$("#sweepSizeTabs .seg-btn").forEach((x) => x.classList.remove("active"));
    b.classList.add("active");
    state.sweepN = Number(b.dataset.n);
    renderSweep();
  }));

  $("#lookupForm").addEventListener("submit", (e) => {
    e.preventDefault();
    runAccountLookup($("#lookupInput").value);
  });
  $("#tryBotBtn").addEventListener("click", () => {
    const id = state.groupsData?.groups?.[0]?.sample_accounts?.[0] ?? 10;
    $("#lookupInput").value = id;
    runAccountLookup(id);
  });
  $("#tryNormalBtn").addEventListener("click", () => {
    $("#lookupInput").value = 0;
    runAccountLookup(0);
  });
  $("#tryInvalidBtn").addEventListener("click", () => {
    $("#lookupInput").value = 999999999;
    runAccountLookup(999999999);
  });

  $("#runForm").addEventListener("submit", runLiveDetector);

  setupCanvasEvents();
  window.addEventListener("resize", () => {
    if (state.activeView === "explorer") resizeCanvas();
  });

  loadOverview().catch((err) => {
    console.error(err);
    $("#overviewKpis").innerHTML = `<div class="result-panel error">Failed to load dashboard data: ${err.message}</div>`;
  });
});
