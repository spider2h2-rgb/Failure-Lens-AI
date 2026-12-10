const timeLabel = value => value ? new Date(value).toLocaleString() : "—";
const number = new Intl.NumberFormat(undefined, {maximumFractionDigits: 2});

function display(value, unit) {
  if (typeof value !== "number") return "Unavailable";
  if (unit === "B" || unit === "B/s") {
    const rates = unit.endsWith("/s") ? "/s" : "";
    const scale = Math.abs(value) >= 1073741824 ? [1073741824, "GiB"]
      : Math.abs(value) >= 1048576 ? [1048576, "MiB"]
      : Math.abs(value) >= 1024 ? [1024, "KiB"] : [1, "B"];
    return number.format(value / scale[0]) + " " + scale[1] + rates;
  }
  return number.format(value) + (unit === "%" ? "%" : " " + unit);
}

function makeBar(pct, ariaLabel, extraClass) {
  const bar = document.createElement("div");
  bar.className = extraClass ? "hw-bar " + extraClass : "hw-bar";
  if (typeof pct === "number" && Number.isFinite(pct)) {
    const clamped = Math.max(0, Math.min(100, pct));
    bar.setAttribute("role", "progressbar");
    bar.setAttribute("aria-label", ariaLabel);
    bar.setAttribute("aria-valuemin", "0");
    bar.setAttribute("aria-valuemax", "100");
    bar.setAttribute("aria-valuenow", String(Math.round(clamped)));
    const fill = document.createElement("span");
    fill.className = "hw-bar-fill";
    fill.style.width = clamped.toFixed(1) + "%";
    bar.append(fill);
  }
  return bar;
}

function makeGpuMetric(labelText, valueText, pct, ariaLabel, unavailable) {
  const wrap = document.createElement("div");
  wrap.className = "hw-gpu-metric";
  const top = document.createElement("div");
  top.className = "hw-gpu-metric-top";
  const labelEl = document.createElement("span");
  labelEl.className = "muted";
  labelEl.textContent = labelText;
  const valEl = document.createElement("strong");
  valEl.textContent = valueText;
  if (unavailable) valEl.className = "is-unavailable";
  top.append(labelEl, valEl);
  wrap.append(top);
  if (typeof pct === "number" && Number.isFinite(pct)) {
    wrap.append(makeBar(pct, ariaLabel));
  }
  return wrap;
}

function renderLive(root, data) {
  const hasSample = Boolean(data.observed_at);
  const badge = root.querySelector("[data-monitor-status]");
  if (badge) {
    badge.textContent = data.status;
    badge.classList.toggle("available", data.status === "Online");
    badge.dataset.status = String(data.status || "").toLowerCase();
  }
  const summary = document.querySelector("[data-summary-status]");
  if (summary && summary !== badge) {
    summary.textContent = data.status;
    summary.classList.toggle("available", data.status === "Online");
  }
  const header = document.querySelector("[data-device-header]");
  if (header) {
    header.querySelector(".device-state-label").textContent = data.status;
    header.title = data.label + " · " + data.status;
    header.setAttribute("aria-label", "Device status. " + header.title);
  }
  const emptyTelemetry = root.querySelector("[data-telemetry-empty]");
  const telemetryBody = root.querySelector("[data-telemetry-body]");
  if (emptyTelemetry && telemetryBody) {
    emptyTelemetry.hidden = hasSample;
    telemetryBody.hidden = !hasSample;
  }
  const freshness = root.querySelector("[data-telemetry-freshness]");
  if (freshness) {
    const stale = Boolean(data.stale);
    freshness.textContent = stale ? "Stale" : "Live";
    freshness.classList.toggle("ud-badge--stale", stale);
    freshness.classList.toggle("ud-badge--live", !stale);
  }
  const notice = root.querySelector("[data-monitor-notice]");
  if (notice) {
    if (freshness) {
      notice.textContent = data.stale
        ? (data.observed_at ? "Last recorded " + timeLabel(data.observed_at) : "Waiting for a fresh sample.")
        : "Collector samples are current.";
    } else {
      notice.textContent = data.stale
        ? (data.observed_at ? "Showing the last recorded sample. It may be stale." : "Waiting for a fresh sample.")
        : "Collector samples are current.";
    }
  }
  const lastSeenEl = root.querySelector("[data-last-seen]");
  if (lastSeenEl) lastSeenEl.textContent = timeLabel(data.last_seen);
  const lastSampleEl = root.querySelector("[data-last-sample]");
  if (lastSampleEl) lastSampleEl.textContent = timeLabel(data.observed_at);
  const lastSeenWrap = root.querySelector("[data-last-seen-wrap]");
  if (lastSeenWrap) lastSeenWrap.hidden = !data.last_seen;
  const lastSampleWrap = root.querySelector("[data-last-sample-wrap]");
  if (lastSampleWrap) lastSampleWrap.hidden = !data.observed_at;
  const waitingHeartbeat = root.querySelector("[data-waiting-heartbeat]");
  if (waitingHeartbeat) waitingHeartbeat.hidden = Boolean(data.last_seen || data.observed_at);

  const metrics = data.metrics || {};
  for (const row of root.querySelectorAll("[data-metric]")) {
    const val = metrics[row.dataset.metric];
    row.textContent = display(val, row.dataset.unit);
    row.classList.toggle("is-unavailable", typeof val !== "number");
  }
  const table = root.querySelector("[data-process-rows]");
  if (table) {
    const processes = Array.isArray(data.processes) ? data.processes : [];
    const status = root.querySelector("[data-process-status]");
    const emptyBox = root.querySelector("[data-process-empty]");
    const tableWrap = root.querySelector("[data-process-table-wrap]");
    const countBadge = root.querySelector("[data-process-count]");
    if (emptyBox) emptyBox.hidden = processes.length > 0;
    if (tableWrap) tableWrap.hidden = processes.length === 0;
    if (countBadge) {
      countBadge.hidden = processes.length === 0;
      countBadge.textContent = processes.length + (processes.length === 1 ? " process" : " processes");
    }
    if (status) {
      status.hidden = processes.length === 0 && Boolean(emptyBox);
      status.textContent = data.processes_at
        ? "Last observed " + timeLabel(data.processes_at) + " · 100% = one logical core."
        : "Process summaries require the collector's opt-in process flag.";
    }
    table.replaceChildren();
    for (const item of processes) {
      const row = document.createElement("tr");

      const nameCell = document.createElement("td");
      const nameEl = document.createElement("strong");
      nameEl.className = "proc-name";
      nameEl.textContent = item.name || "Unknown";
      nameCell.append(nameEl);

      const pidCell = document.createElement("td");
      const pidEl = document.createElement("code");
      pidEl.className = "proc-pid";
      pidEl.textContent = String(item.pid ?? "—");
      pidCell.append(pidEl);

      const cpuCell = document.createElement("td");
      if (typeof item.cpu_pct === "number") {
        const cpuWrap = document.createElement("div");
        cpuWrap.className = "proc-cpu-cell";
        const cpuText = document.createElement("span");
        cpuText.textContent = display(item.cpu_pct, "%");
        const bar = document.createElement("div");
        bar.className = "proc-mini-bar";
        const fill = document.createElement("span");
        fill.className = "proc-mini-fill";
        fill.style.width = Math.max(0, Math.min(100, item.cpu_pct)).toFixed(1) + "%";
        bar.append(fill);
        cpuWrap.append(cpuText, bar);
        cpuCell.append(cpuWrap);
      } else {
        cpuCell.textContent = "Unavailable";
        cpuCell.className = "is-unavailable";
      }

      const ramCell = document.createElement("td");
      ramCell.textContent = display(item.ram_bytes, "B");
      if (typeof item.ram_bytes !== "number") ramCell.className = "is-unavailable";

      const vramCell = document.createElement("td");
      vramCell.textContent = display(item.gpu_vram_bytes, "B");
      if (typeof item.gpu_vram_bytes !== "number") vramCell.className = "is-unavailable";

      const createdCell = document.createElement("td");
      createdCell.textContent = timeLabel(item.created_at);

      const statusCell = document.createElement("td");
      const statusPill = document.createElement("span");
      statusPill.className = "pill proc-status-pill";
      statusPill.textContent = item.status || "—";
      statusCell.append(statusPill);

      row.append(nameCell, pidCell, cpuCell, ramCell, vramCell, createdCell, statusCell);
      table.append(row);
    }
  }
  const details = root.querySelector("[data-hardware-details]");
  if (details) {
    const cores = Array.isArray(metrics.cpu_cores_pct) ? metrics.cpu_cores_pct : [];
    const gpus = Array.isArray(metrics.gpus) ? metrics.gpus : [];
    details.hidden = !cores.length && !gpus.length;

    const coresBlock = details.querySelector("[data-cpu-cores-block]");
    const coresContainer = details.querySelector("[data-cpu-cores]");
    const coresSummary = details.querySelector("[data-cpu-cores-summary]");
    if (coresBlock) coresBlock.hidden = !cores.length;
    if (coresSummary) {
      const numericCores = cores.filter(v => typeof v === "number" && Number.isFinite(v));
      if (numericCores.length) {
        const peak = Math.max(...numericCores);
        const avg = numericCores.reduce((sum, v) => sum + v, 0) / numericCores.length;
        coresSummary.textContent = cores.length + " cores · Avg " + display(avg, "%") + " · Peak " + display(peak, "%");
      } else {
        coresSummary.textContent = cores.length ? cores.length + " cores" : "";
      }
    }
    if (coresContainer) {
      coresContainer.replaceChildren(...cores.map((value, idx) => {
        const isNum = typeof value === "number" && Number.isFinite(value);
        const tile = document.createElement("div");
        let stateClass = "hw-core";
        if (isNum && value >= 90) stateClass += " hw-core--saturated";
        else if (isNum && value >= 70) stateClass += " hw-core--high";
        tile.className = stateClass;

        const top = document.createElement("div");
        top.className = "hw-core-top";
        const idEl = document.createElement("span");
        idEl.className = "hw-core-id";
        idEl.textContent = "Core " + idx;
        top.append(idEl);

        if (isNum && value >= 90) {
          const peakTag = document.createElement("span");
          peakTag.className = "hw-core-tag";
          peakTag.textContent = "Peak";
          top.append(peakTag);
        }

        const valEl = document.createElement("strong");
        valEl.className = isNum ? "hw-core-val" : "hw-core-val is-unavailable";
        valEl.textContent = display(value, "%");

        tile.append(top, valEl);
        if (isNum) tile.append(makeBar(value, "Core " + idx + " utilization"));
        return tile;
      }));
    }

    const gpuBlock = details.querySelector("[data-gpu-block]");
    const gpuList = details.querySelector("[data-gpu-list]");
    const gpuSummary = details.querySelector("[data-gpu-summary]");
    if (gpuBlock) gpuBlock.hidden = !gpus.length;
    if (gpuSummary) {
      gpuSummary.textContent = gpus.length + (gpus.length === 1 ? " GPU detected" : " GPUs detected");
    }
    if (gpuList) {
      gpuList.replaceChildren(...gpus.map(gpu => {
        const card = document.createElement("article");
        card.className = "hw-gpu-card";

        const head = document.createElement("div");
        head.className = "hw-gpu-head";
        const titleWrap = document.createElement("div");
        titleWrap.className = "hw-gpu-title";
        const nameEl = document.createElement("strong");
        nameEl.textContent = gpu.name || "Graphics adapter";
        titleWrap.append(nameEl);
        if (typeof gpu.index === "number") {
          const idxPill = document.createElement("span");
          idxPill.className = "pill";
          idxPill.textContent = "GPU #" + gpu.index;
          titleWrap.append(idxPill);
        }
        const tempPill = document.createElement("span");
        const hasTemp = typeof gpu.gpu_temp_c === "number";
        tempPill.className = hasTemp ? "pill available" : "pill is-unavailable";
        tempPill.textContent = hasTemp ? display(gpu.gpu_temp_c, "°C") : "Temp unavailable";
        head.append(titleWrap, tempPill);

        const metricsRow = document.createElement("div");
        metricsRow.className = "hw-gpu-metrics";

        const hasLoad = typeof gpu.gpu_pct === "number";
        metricsRow.append(makeGpuMetric(
          "Utilization",
          hasLoad ? display(gpu.gpu_pct, "%") : "Unavailable",
          hasLoad ? gpu.gpu_pct : null,
          (gpu.name || "GPU") + " utilization",
          !hasLoad,
        ));

        const hasUsedVram = typeof gpu.gpu_vram_used_bytes === "number";
        const hasTotalVram = typeof gpu.gpu_vram_total_bytes === "number" && gpu.gpu_vram_total_bytes > 0;
        const vramText = hasUsedVram
          ? (hasTotalVram
            ? display(gpu.gpu_vram_used_bytes, "B") + " / " + display(gpu.gpu_vram_total_bytes, "B")
            : display(gpu.gpu_vram_used_bytes, "B"))
          : "Unavailable";
        const vramPct = hasUsedVram && hasTotalVram
          ? (gpu.gpu_vram_used_bytes * 100) / gpu.gpu_vram_total_bytes
          : null;
        metricsRow.append(makeGpuMetric(
          "VRAM",
          vramText,
          vramPct,
          (gpu.name || "GPU") + " VRAM usage",
          !hasUsedVram,
        ));

        if (typeof gpu.gpu_fan_pct === "number") {
          metricsRow.append(makeGpuMetric(
            "Fan speed",
            display(gpu.gpu_fan_pct, "%"),
            gpu.gpu_fan_pct,
            (gpu.name || "GPU") + " fan speed",
            false,
          ));
        }

        card.append(head, metricsRow);
        return card;
      }));
    }
  }
}

const live = document.querySelector("[data-monitoring]");
if (live) {
  const embedded = document.getElementById("device-snapshot");
  if (embedded) renderLive(live, JSON.parse(embedded.textContent));
  let socket;
  let timer;
  let closing = false;
  const refresh = async () => {
    if (closing || document.hidden || socket?.readyState === WebSocket.OPEN) return;
    try {
      const response = await fetch(live.dataset.snapshotUrl, {cache: "no-store"});
      if ([401, 403, 404].includes(response.status)) {
        live.querySelector("[data-monitor-notice]").textContent = "This device is no longer available to this session.";
        closing = true;
        return;
      }
      if (response.ok) renderLive(live, await response.json());
    } catch {
      live.querySelector("[data-monitor-notice]").textContent = "Connection interrupted. The last sample is shown.";
    }
  };
  const connect = () => {
    if (closing || document.hidden || socket?.readyState <= WebSocket.OPEN) return;
    const url = new URL(live.dataset.socketUrl, location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    socket = new WebSocket(url);
    socket.onmessage = event => {
      const data = JSON.parse(event.data);
      if (data.event === "telemetry.snapshot") renderLive(live, data);
    };
    socket.onclose = () => {
      if (closing) return;
      live.querySelector("[data-monitor-notice]").textContent = "Live stream disconnected. Checking the latest saved sample.";
      refresh();
    };
  };
  timer = setInterval(() => { refresh(); connect(); }, 10000);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) socket?.close();
    else { refresh(); connect(); }
  });
  window.addEventListener("pagehide", () => {
    closing = true;
    clearInterval(timer);
    socket?.close();
  });
  connect();
}

for (const element of document.querySelectorAll("[data-data-chart]")) {
  const data = document.getElementById(element.dataset.dataChart);
  if (data) import("./chart.js")
    .then(({renderDataChart}) => renderDataChart(element, JSON.parse(data.textContent)))
    .catch(() => { element.textContent = "Chart unavailable. The underlying data remains available in the table or export."; });
}

const trainingStatus = document.querySelector('[data-training-status]');
if (trainingStatus) {
  const refreshTraining = async () => {
    if (!document.hidden) {
      try {
        const response = await fetch(trainingStatus.dataset.trainingStatus, {cache: 'no-store'});
        if ([401, 403, 404].includes(response.status)) return;
        if (response.ok) {
          const state = await response.json();
          trainingStatus.querySelector('[data-training-stage]').textContent = state.stage + ' · ' + state.progress + '%';
          trainingStatus.querySelector('progress').value = state.progress;
          if (state.state === 'completed' || state.state === 'failed') {
            location.reload();
            return;
          }
        }
      } catch {
        // Retain the last real status while the connection is interrupted.
      }
    }
    setTimeout(refreshTraining, 4000);
  };
  setTimeout(refreshTraining, 4000);
}
