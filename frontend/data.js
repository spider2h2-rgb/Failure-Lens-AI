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
    const status = root.querySelector("[data-process-status]");
    status.textContent = data.processes_at
      ? "Last observed " + timeLabel(data.processes_at) + ". One fully occupied logical core is 100%."
      : "Process summaries require the collector's opt-in process flag.";
    table.replaceChildren();
    for (const item of data.processes || []) {
      const row = document.createElement("tr");
      for (const value of [
        item.name, item.pid, display(item.cpu_pct, "%"), display(item.ram_bytes, "B"),
        display(item.gpu_vram_bytes, "B"), timeLabel(item.created_at), item.status,
      ]) {
        const cell = document.createElement("td");
        cell.textContent = value;
        row.append(cell);
      }
      table.append(row);
    }
  }
  const details = root.querySelector("[data-hardware-details]");
  if (details) {
    const cores = metrics.cpu_cores_pct || [];
    const gpus = metrics.gpus || [];
    details.hidden = !cores.length && !gpus.length;
    root.querySelector("[data-cpu-cores]").textContent = cores.length
      ? "Per logical core · " + cores.map(value => display(value, "%")).join(" / ") : "";
    const gpuList = root.querySelector("[data-gpu-list]");
    gpuList.replaceChildren(...gpus.map(gpu => {
      const li = document.createElement("li");
      li.textContent = [
        gpu.name, display(gpu.gpu_pct, "%"), display(gpu.gpu_temp_c, "°C"),
        display(gpu.gpu_vram_used_bytes, "B") + " VRAM used",
      ].join(" · ");
      return li;
    }));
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
