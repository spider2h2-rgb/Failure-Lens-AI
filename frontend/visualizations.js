const STAGE_STEPS = [
  { key: "raw", label: "Raw Dataset" },
  { key: "schema", label: "Schema Validation" },
  { key: "missing_detect", label: "Missing Detection" },
  { key: "missing_handle", label: "Missing Handling" },
  { key: "duplicates", label: "Duplicate Removal" },
  { key: "transform", label: "Data Transformation" },
  { key: "scaling", label: "Training-Only Scaling" },
  { key: "features", label: "Feature Engineering" },
  { key: "processed", label: "Processed Dataset" },
];

function initPreprocessingViz(root) {
  const scriptEl = document.getElementById(root.dataset.preprocessingViz);
  if (!scriptEl) return;
  const summary = JSON.parse(scriptEl.textContent);
  const strip = root.querySelector("[data-prep-stages]");
  const detail = root.querySelector("[data-prep-detail]");
  const report = summary.job_report;
  const quality = summary.quality || {};

  const stageInfo = {
    raw: `Raw records: ${summary.raw_rows}`,
    schema: `Validated numeric & timestamp schema`,
    missing_detect: `Detected missing cells: ${quality.missing_cells ?? 0}`,
    missing_handle: report ? `After processing missing cells: ${report.after?.missing_cells ?? 0}` : "Queue preprocessing to apply missing-value policy.",
    duplicates: report ? `Raw duplicates: ${quality.duplicate_rows ?? 0} · Aligned duplicates removed: ${report.aligned_duplicates ?? 0}` : `Raw duplicates detected: ${quality.duplicate_rows ?? 0}`,
    transform: report ? `Invalid timestamps dropped: ${report.invalid_timestamps ?? 0}` : "Timestamp alignment & unit conversion ready.",
    scaling: summary.fitted_config ? `Fitted on ${summary.fitted_config.training_rows} training rows only` : "Z-score scaling fits strictly on training rows.",
    features: report ? `Generated causal features: ${report.generated_features}` : "Rolling means, lags, rates, and recovery signals.",
    processed: report ? `Processed rows: ${report.after?.rows ?? 0}` : "Run a preprocessing job to view processed output.",
  };

  strip.replaceChildren();
  STAGE_STEPS.forEach((step, idx) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "prep-stage-pill" + (report || idx < 3 ? " is-ready" : "");
    btn.textContent = step.label;
    btn.addEventListener("click", () => {
      detail.textContent = `${step.label}: ${stageInfo[step.key]}`;
    });
    strip.append(btn);
  });
  detail.textContent = stageInfo.raw;

  const traceForm = root.querySelector("[data-trace-form]");
  const traceOut = root.querySelector("[data-trace-output]");
  if (traceForm && summary.trace_url) {
    traceForm.addEventListener("submit", async e => {
      e.preventDefault();
      const row = traceForm.querySelector("input[name='row']").value || "0";
      traceOut.textContent = "Loading record trace…";
      try {
        const resp = await fetch(`${summary.trace_url}?job=${encodeURIComponent(summary.job_id)}&row=${encodeURIComponent(row)}`, { cache: "no-store" });
        const payload = await resp.json();
        if (!resp.ok) {
          traceOut.textContent = payload.detail || "Unable to trace this record.";
          return;
        }
        traceOut.replaceChildren();
        const grid = document.createElement("div");
        grid.className = "dashboard-grid mt-3";
        for (const [title, obj] of [
          [`Raw row #${payload.row_index}`, payload.raw],
          [`Processed row #${payload.processed_index}`, { ...payload.processed, ...payload.generated_features }],
        ]) {
          const card = document.createElement("div");
          card.className = "trace-card";
          const h = document.createElement("h4");
          h.textContent = title;
          const dl = document.createElement("dl");
          dl.className = "details-list";
          for (const [k, v] of Object.entries(obj || {})) {
            const d = document.createElement("div");
            const dt = document.createElement("dt");
            dt.textContent = k;
            const dd = document.createElement("dd");
            dd.textContent = v === null || v === undefined ? "Missing" : String(v);
            d.append(dt, dd);
            dl.append(d);
          }
          card.append(h, dl);
          grid.append(card);
        }
        traceOut.append(grid);
      } catch {
        traceOut.textContent = "Unable to load record trace.";
      }
    });
  }
}

async function initCharts() {
  const shapEls = [...document.querySelectorAll("[data-shap-chart]")];
  const reconEls = [...document.querySelectorAll("[data-reconstruction-chart]")];
  const cmEls = [...document.querySelectorAll("[data-confusion-chart]")];
  if (!shapEls.length && !reconEls.length && !cmEls.length) return;

  const [{ BarChart, HeatmapChart, LineChart }, { GridComponent, TooltipComponent, VisualMapComponent, LegendComponent }, { init, use }, { CanvasRenderer }] = await Promise.all([
    import("echarts/charts"),
    import("echarts/components"),
    import("echarts/core"),
    import("echarts/renderers"),
  ]);
  use([BarChart, HeatmapChart, LineChart, GridComponent, TooltipComponent, VisualMapComponent, LegendComponent, CanvasRenderer]);

  const themeColor = (el, name) => getComputedStyle(el).getPropertyValue(name).trim();

  for (const el of shapEls) {
    const script = document.getElementById(el.dataset.shapChart);
    if (!script) continue;
    const entries = JSON.parse(script.textContent);
    if (!entries.length) continue;
    const chart = init(el, null, { renderer: "canvas" });
    const labels = entries.map(e => e.feature).reverse();
    const values = entries.map(e => Number(e.contribution)).reverse();
    chart.setOption({
      animation: false,
      grid: { left: 150, right: 24, top: 16, bottom: 28 },
      tooltip: { trigger: "axis" },
      xAxis: { type: "value", axisLabel: { color: themeColor(el, "--muted") } },
      yAxis: { type: "category", data: labels, axisLabel: { color: themeColor(el, "--muted") } },
      series: [{
        type: "bar",
        data: values.map(v => ({ value: v, itemStyle: { color: v >= 0 ? "#f59e0b" : "#22c55e" } })),
      }],
    });
    new ResizeObserver(() => chart.resize()).observe(el);
  }

  for (const el of reconEls) {
    const script = document.getElementById(el.dataset.reconstructionChart);
    if (!script) continue;
    const anomaly = JSON.parse(script.textContent);
    if (!anomaly?.original_sequence?.length || !anomaly?.reconstructed_sequence?.length) continue;
    const chart = init(el, null, { renderer: "canvas" });
    const steps = anomaly.original_sequence.map((_, i) => `t-${anomaly.original_sequence.length - 1 - i}`);
    chart.setOption({
      animation: false,
      legend: { data: ["Original (normalized)", "Reconstructed"], textStyle: { color: themeColor(el, "--muted") } },
      grid: { left: 48, right: 20, top: 34, bottom: 28 },
      tooltip: { trigger: "axis" },
      xAxis: { type: "category", data: steps, axisLabel: { color: themeColor(el, "--muted") } },
      yAxis: { type: "value", axisLabel: { color: themeColor(el, "--muted") } },
      series: [
        { name: "Original (normalized)", type: "line", data: anomaly.original_sequence, itemStyle: { color: "#3b82f6" } },
        { name: "Reconstructed", type: "line", data: anomaly.reconstructed_sequence, itemStyle: { color: "#a855f7" }, lineStyle: { type: "dashed" } },
      ],
    });
    new ResizeObserver(() => chart.resize()).observe(el);
  }

  for (const el of cmEls) {
    const script = document.getElementById(el.dataset.confusionChart);
    if (!script) continue;
    const cm = JSON.parse(script.textContent);
    if (!Array.isArray(cm) || cm.length !== 2) continue;
    const chart = init(el, null, { renderer: "canvas" });
    const data = [
      [0, 1, cm[0][0]], [1, 1, cm[0][1]],
      [0, 0, cm[1][0]], [1, 0, cm[1][1]],
    ];
    chart.setOption({
      animation: false,
      grid: { left: 95, right: 25, top: 20, bottom: 45 },
      tooltip: { position: "top" },
      xAxis: { type: "category", data: ["Predicted Neg", "Predicted Pos"], axisLabel: { color: themeColor(el, "--muted") } },
      yAxis: { type: "category", data: ["Actual Pos", "Actual Neg"], axisLabel: { color: themeColor(el, "--muted") } },
      visualMap: { min: 0, max: Math.max(1, ...data.map(d => d[2])), show: false, inRange: { color: ["#1b231f", "#305723", "#d4f784"] } },
      series: [{ type: "heatmap", data, label: { show: true, color: "#f0f3ee" } }],
    });
    new ResizeObserver(() => chart.resize()).observe(el);
  }
}

async function initNeural3D() {
  for (const el of document.querySelectorAll("[data-neural-stage]")) {
    const script = document.getElementById(el.dataset.neuralStage);
    if (!script) continue;
    const cfg = JSON.parse(script.textContent);
    try {
      const { createNeural3D } = await import("./neural_3d.js");
      createNeural3D(el, cfg);
    } catch {
      el.textContent = "3D neural network layout unavailable in this browser. Numerical metrics remain visible above.";
    }
  }
}

function initAgentGraphs() {
  for (const root of document.querySelectorAll("[data-agent-graph]")) {
    const script = document.getElementById(root.dataset.agentGraph);
    if (!script) continue;
    const payload = JSON.parse(script.textContent);
    const activities = payload.activities || [];
    const evidence = payload.evidence || {};
    const panel = root.querySelector("[data-agent-tool-detail]");
    const hub = root.querySelector("[data-agent-tool-nodes]");
    if (!hub) continue;
    hub.replaceChildren();
    for (const act of activities) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "agent-tool-node status-" + (act.status === "observed" ? "agent" : "waiting");
      btn.textContent = `${act.tool} (${act.status} · ${act.duration_ms} ms)`;
      btn.addEventListener("click", () => {
        if (!panel) return;
        panel.replaceChildren();
        const title = document.createElement("h4");
        title.textContent = `${act.tool} — ${act.status} (${act.duration_ms} ms)`;
        const pre = document.createElement("pre");
        pre.className = "collector-command";
        pre.textContent = JSON.stringify(evidence[act.tool] || { detail: "No observations returned." }, null, 2);
        panel.append(title, pre);
      });
      hub.append(btn);
    }
  }
}

for (const el of document.querySelectorAll("[data-preprocessing-viz]")) initPreprocessingViz(el);
initAgentGraphs();
initCharts();
initNeural3D();
