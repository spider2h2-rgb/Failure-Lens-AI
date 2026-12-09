const STATUS_LABELS = {
  waiting: "Waiting",
  processing: "Processing",
  completed: "Completed",
  warning: "Warning",
  error: "Error",
  dl: "Deep Learning",
  agent: "Agent Investigation",
  skipped: "Skipped / Not Required",
};

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function initLivePipeline(root) {
  const bootstrapEl = document.getElementById("pipeline-bootstrap");
  if (!bootstrapEl) return;
  const bootstrap = JSON.parse(bootstrapEl.textContent);

  const nodes = bootstrap.nodes || [];
  const nodeById = new Map(nodes.map(n => [n.id, n]));
  const eventMap = new Map();
  let sortedEvents = [];
  let correlations = bootstrap.correlations || [];

  let mode = "live"; // live | replay
  let viewMode = "2d"; // 2d | 3d
  let animationsDisabled = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let paused = false;
  let speed = 1;
  let quality = "balanced";
  let selectedDevice = bootstrap.selected_device || "";
  let selectedCorrelation = "";
  let replayIndex = 0;
  let replayTimer = null;
  let socket = null;
  let reconnectDelay = 2000;
  let reconnectTimer = null;
  let scene3d = null;
  let closing = false;

  const diagramEl = root.querySelector("[data-pipeline-2d]");
  const canvas3dEl = root.querySelector("[data-pipeline-3d]");
  const tools3dEl = root.querySelector("[data-pipeline-3d-tools]");
  const statusEl = root.querySelector("[data-pipeline-ws-status]");
  const modeBadgeEl = root.querySelector("[data-pipeline-mode-badge]");
  const inspectorEl = root.querySelector("[data-packet-inspector]");
  const timelineEl = root.querySelector("[data-pipeline-timeline]");
  const corrSelectEl = root.querySelector("[data-correlation-select]");
  const replayControlsEl = root.querySelector("[data-replay-controls]");
  const replayProgressEl = root.querySelector("[data-replay-progress]");
  const deviceSelectEl = root.querySelector("[data-device-select]");
  const exportLinkEl = root.querySelector("[data-export-report]");
  const animToggleBtn = root.querySelector("[data-toggle-animations]");
  const pauseBtn = root.querySelector("[data-toggle-pause]");
  const speedSelectEl = root.querySelector("[data-speed-select]");
  const qualitySelectEl = root.querySelector("[data-quality-select]");
  const fullscreenBtn = root.querySelector("[data-toggle-fullscreen]");
  const viewBtns = [...root.querySelectorAll("[data-pipeline-view]")];
  const modeBtns = [...root.querySelectorAll("[data-pipeline-mode]")];

  const nodeCards = new Map();
  const nodeState = new Map();

  function render2DBoard() {
    diagramEl.replaceChildren();
    const tiers = [0, 1, 2, 3];
    for (const tier of tiers) {
      const row = el("div", "pipeline-tier");
      const tierNodes = nodes.filter(n => n.tier === tier);
      for (const n of tierNodes) {
        const btn = el("button", "pipeline-node status-waiting");
        btn.type = "button";
        btn.dataset.nodeId = n.id;
        btn.setAttribute("aria-pressed", "false");
        const title = el("strong", "pipeline-node-title", n.label);
        const badge = el("span", "pipeline-status-badge", "Waiting");
        const meta = el("small", "pipeline-node-meta", "Idle");
        btn.append(title, badge, meta);
        btn.addEventListener("click", () => inspectNode(n.id));
        nodeCards.set(n.id, { btn, badge, meta });
        nodeState.set(n.id, { role: "waiting", lastEvent: null });
        row.append(btn);
      }
      diagramEl.append(row);
    }
  }

  function updateNodeVisual(nodeId, role, ev) {
    const card = nodeCards.get(nodeId);
    if (card) {
      card.btn.className = "pipeline-node status-" + role + (card.btn.getAttribute("aria-pressed") === "true" ? " is-selected" : "");
      card.badge.textContent = STATUS_LABELS[role] || role;
      if (ev) {
        const ms = typeof ev.duration_ms === "number" ? ` · ${ev.duration_ms} ms` : "";
        card.meta.textContent = `${ev.stage}${ms}`;
      } else {
        card.meta.textContent = "Idle";
      }
    }
    nodeState.set(nodeId, { role, lastEvent: ev || null });
  }

  function resetAllNodes() {
    for (const n of nodes) updateNodeVisual(n.id, "waiting", null);
    scene3d?.resetStatuses();
  }

  function applyEventToBoard(ev, { animate = true } = {}) {
    if (!ev) return;
    if (ev.source_node) {
      const srcRole = ev.status_role === "skipped" ? "completed" : ev.status_role;
      updateNodeVisual(ev.source_node, srcRole, ev);
    }
    if (ev.dest_node) {
      updateNodeVisual(ev.dest_node, ev.status_role, ev);
    }
    if (scene3d) {
      scene3d.applyEvent(ev, { animate: animate && !animationsDisabled && !paused });
    }
  }

  function inspectNode(nodeId) {
    const info = nodeById.get(nodeId);
    const state = nodeState.get(nodeId);
    for (const [id, card] of nodeCards) {
      const pressed = id === nodeId;
      card.btn.setAttribute("aria-pressed", String(pressed));
      card.btn.classList.toggle("is-selected", pressed);
    }
    scene3d?.selectNode(nodeId);
    if (state?.lastEvent) {
      renderInspector(state.lastEvent, info);
      return;
    }
    inspectorEl.replaceChildren();
    inspectorEl.append(
      el("h3", null, info ? info.label : nodeId),
      el("p", "muted", info ? info.description : ""),
      el("p", "muted", "Status: " + (STATUS_LABELS[state?.role || "waiting"] || "Waiting"))
    );
  }

  function renderInspector(ev, nodeInfo = null) {
    inspectorEl.replaceChildren();
    const heading = el("h3", null, `${ev.stage} (${STATUS_LABELS[ev.status_role] || ev.status})`);
    inspectorEl.append(heading);
    if (nodeInfo) inspectorEl.append(el("p", "muted", nodeInfo.description));
    const dl = el("dl", "details-list");
    const fields = [
      ["Packet / Event ID", ev.id],
      ["Correlation ID", ev.correlation_id],
      ["Parent Event ID", ev.parent_event_id || "Root"],
      ["Device ID", ev.device_id || "Account / Global"],
      ["Route", `${ev.source} → ${ev.destination}`],
      ["Timestamp", new Date(ev.timestamp).toLocaleString()],
      ["Processing status", `${ev.status} (${STATUS_LABELS[ev.status_role] || ev.status_role})`],
      ["Duration", `${ev.duration_ms} ms`],
      ["Model version", ev.model_version || "—"],
    ];
    if (ev.error) fields.push(["Error detail", ev.error]);
    for (const [label, value] of fields) {
      const row = el("div");
      row.append(el("dt", null, label), el("dd", null, value));
      dl.append(row);
    }
    inspectorEl.append(dl);
    const previewKeys = Object.keys(ev.preview || {});
    if (previewKeys.length) {
      const preTitle = el("h4", "mt-3", "Redacted payload preview");
      const pre = el("pre", "collector-command", JSON.stringify(ev.preview, null, 2));
      inspectorEl.append(preTitle, pre);
    }
  }

  function renderTimeline() {
    timelineEl.replaceChildren();
    const list = sortedEvents.slice(-50).reverse();
    if (!list.length) {
      timelineEl.append(el("p", "empty", "No pipeline events recorded for the current filter yet."));
      return;
    }
    for (const ev of list) {
      const row = el("button", "timeline-item");
      row.type = "button";
      const left = el("div");
      left.append(
        el("strong", null, ev.stage),
        el("span", "muted", ` · ${ev.source} → ${ev.destination} · ${new Date(ev.timestamp).toLocaleTimeString()}`)
      );
      const pill = el("span", `pill pipeline-pill-${ev.status_role}`, `${STATUS_LABELS[ev.status_role] || ev.status} · ${ev.duration_ms} ms`);
      row.append(left, pill);
      row.addEventListener("click", () => {
        renderInspector(ev);
        if (ev.dest_node) scene3d?.selectNode(ev.dest_node);
      });
      timelineEl.append(row);
    }
  }

  function renderCorrelations() {
    const current = corrSelectEl.value || selectedCorrelation;
    corrSelectEl.replaceChildren(el("option", null, "All recent traces"));
    corrSelectEl.firstElementChild.value = "";
    for (const c of correlations) {
      const opt = el("option", null, `${c.label} (${c.count} events · ${new Date(c.started_at).toLocaleTimeString()})`);
      opt.value = c.correlation_id;
      corrSelectEl.append(opt);
    }
    corrSelectEl.value = current;
  }

  function updateExportHref() {
    const params = new URLSearchParams();
    if (selectedDevice) params.set("device", selectedDevice);
    if (selectedCorrelation) params.set("correlation_id", selectedCorrelation);
    const qs = params.toString();
    exportLinkEl.href = "/api/v1/pipeline/export/" + (qs ? "?" + qs : "");
  }

  function ingestEvents(incoming, { replace = false, animateNew = true } = {}) {
    if (replace) eventMap.clear();
    const added = [];
    for (const ev of incoming) {
      if (!eventMap.has(ev.id)) added.push(ev);
      eventMap.set(ev.id, ev);
    }
    sortedEvents = [...eventMap.values()].sort((a, b) => {
      if (a.timestamp !== b.timestamp) return a.timestamp < b.timestamp ? -1 : 1;
      return a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
    });
    if (sortedEvents.length > 200) {
      const keep = sortedEvents.slice(-200);
      eventMap.clear();
      for (const ev of keep) eventMap.set(ev.id, ev);
      sortedEvents = keep;
    }
    if (mode === "live") {
      if (replace) {
        resetAllNodes();
        for (const ev of sortedEvents.slice(-20)) applyEventToBoard(ev, { animate: false });
      } else {
        for (const ev of added) applyEventToBoard(ev, { animate: animateNew });
      }
      if (sortedEvents.length && !inspectorEl.querySelector("dl")) {
        renderInspector(sortedEvents[sortedEvents.length - 1]);
      }
    }
    renderTimeline();
  }

  function stopReplayTimer() {
    if (replayTimer) {
      clearTimeout(replayTimer);
      replayTimer = null;
    }
  }

  function stepReplay(advance = true) {
    const trace = selectedCorrelation
      ? sortedEvents.filter(e => e.correlation_id === selectedCorrelation)
      : sortedEvents;
    if (!trace.length) {
      replayProgressEl.textContent = "No events to replay.";
      return;
    }
    if (replayIndex >= trace.length) replayIndex = 0;
    if (replayIndex === 0) resetAllNodes();
    const ev = trace[replayIndex];
    applyEventToBoard(ev, { animate: !animationsDisabled });
    renderInspector(ev);
    replayProgressEl.textContent = `Step ${replayIndex + 1} / ${trace.length}: ${ev.stage}`;
    if (advance) {
      replayIndex += 1;
      if (replayIndex < trace.length && mode === "replay" && !paused) {
        replayTimer = setTimeout(() => stepReplay(true), Math.max(250, 950 / speed));
      }
    }
  }

  function setMode(nextMode) {
    mode = nextMode;
    stopReplayTimer();
    modeBtns.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.pipelineMode === mode)));
    replayControlsEl.hidden = mode !== "replay";
    modeBadgeEl.textContent = mode === "replay" ? "Historical Replay Mode" : "Live Execution Mode";
    modeBadgeEl.className = "pill " + (mode === "replay" ? "pipeline-pill-warning" : "available");
    if (mode === "replay") {
      replayIndex = 0;
      resetAllNodes();
      stepReplay(false);
    } else {
      resetAllNodes();
      for (const ev of sortedEvents.slice(-20)) applyEventToBoard(ev, { animate: false });
    }
  }

  async function setViewMode(nextView) {
    viewMode = nextView;
    viewBtns.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.pipelineView === viewMode)));
    if (viewMode === "2d") {
      diagramEl.hidden = false;
      canvas3dEl.hidden = true;
      tools3dEl.hidden = true;
      scene3d?.setActive(false);
      return;
    }
    if (!scene3d) {
      statusEl.textContent = "Loading 3D pipeline scene…";
      try {
        const { createLivePipeline3D } = await import("./pipeline_3d.js");
        scene3d = createLivePipeline3D(canvas3dEl, nodes, {
          onSelectNode: id => inspectNode(id),
          onSelectPacket: ev => renderInspector(ev),
        });
        scene3d.setSpeed(speed);
        scene3d.setQuality(quality);
        scene3d.setPaused(paused || animationsDisabled);
        for (const ev of sortedEvents.slice(-20)) scene3d.applyEvent(ev, { animate: false });
      } catch {
        statusEl.textContent = "3D WebGL is unavailable in this browser. Using lightweight 2D fallback.";
        setViewMode("2d");
        return;
      }
    }
    diagramEl.hidden = true;
    canvas3dEl.hidden = false;
    tools3dEl.hidden = false;
    scene3d.setActive(true);
  }

  async function fetchRestSnapshot() {
    const params = new URLSearchParams();
    if (selectedDevice) params.set("device", selectedDevice);
    if (selectedCorrelation) params.set("correlation_id", selectedCorrelation);
    try {
      const resp = await fetch("/api/v1/pipeline/events/?" + params.toString(), { cache: "no-store" });
      if (resp.ok) {
        const data = await resp.json();
        correlations = data.correlations || correlations;
        renderCorrelations();
        ingestEvents(data.events || [], { replace: true, animateNew: false });
      }
    } catch {
      // Keep last known events if offline.
    }
  }

  function connectSocket() {
    if (closing || (socket && socket.readyState <= WebSocket.OPEN)) return;
    const params = new URLSearchParams();
    if (selectedDevice) params.set("device", selectedDevice);
    if (selectedCorrelation) params.set("correlation_id", selectedCorrelation);
    const url = new URL("/ws/pipeline/" + (params.toString() ? "?" + params.toString() : ""), location.href);
    url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    socket = new WebSocket(url);
    socket.onopen = () => {
      reconnectDelay = 2000;
      statusEl.textContent = "Live pipeline WebSocket connected";
    };
    socket.onmessage = msg => {
      const payload = JSON.parse(msg.data);
      if (payload.correlations) {
        correlations = payload.correlations;
        renderCorrelations();
      }
      if (payload.event === "pipeline.snapshot") {
        ingestEvents(payload.events || [], { replace: true, animateNew: false });
      } else if (payload.event === "pipeline.batch") {
        ingestEvents(payload.events || [], { replace: false, animateNew: true });
      }
    };
    socket.onclose = () => {
      if (closing) return;
      statusEl.textContent = "Pipeline WebSocket disconnected. Reconnecting…";
      fetchRestSnapshot();
      clearTimeout(reconnectTimer);
      reconnectTimer = setTimeout(connectSocket, reconnectDelay);
      reconnectDelay = Math.min(20000, reconnectDelay * 2);
    };
  }

  render2DBoard();
  renderCorrelations();
  ingestEvents(bootstrap.events || [], { replace: true, animateNew: false });
  updateExportHref();
  connectSocket();

  viewBtns.forEach(btn => btn.addEventListener("click", () => setViewMode(btn.dataset.pipelineView)));
  modeBtns.forEach(btn => btn.addEventListener("click", () => setMode(btn.dataset.pipelineMode)));
  tools3dEl?.querySelectorAll("button").forEach(btn => btn.addEventListener("click", () => scene3d?.moveCamera(btn.dataset.camera)));

  animToggleBtn?.addEventListener("click", () => {
    animationsDisabled = !animationsDisabled;
    animToggleBtn.setAttribute("aria-pressed", String(animationsDisabled));
    animToggleBtn.textContent = animationsDisabled ? "Animations Disabled" : "Disable Animations";
    scene3d?.setPaused(paused || animationsDisabled);
  });

  pauseBtn?.addEventListener("click", () => {
    paused = !paused;
    pauseBtn.setAttribute("aria-pressed", String(paused));
    pauseBtn.textContent = paused ? "Resume" : "Pause";
    scene3d?.setPaused(paused || animationsDisabled);
    if (!paused && mode === "replay") stepReplay(true);
  });

  speedSelectEl?.addEventListener("change", () => {
    speed = Number(speedSelectEl.value) || 1;
    scene3d?.setSpeed(speed);
  });

  qualitySelectEl?.addEventListener("change", () => {
    quality = qualitySelectEl.value;
    scene3d?.setQuality(quality);
  });

  fullscreenBtn?.addEventListener("click", () => {
    if (!document.fullscreenElement) root.requestFullscreen?.().catch(() => {});
    else document.exitFullscreen?.().catch(() => {});
  });

  deviceSelectEl?.addEventListener("change", () => {
    selectedDevice = deviceSelectEl.value;
    updateExportHref();
    if (socket?.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ event: "pipeline.filter", device: selectedDevice, correlation_id: selectedCorrelation }));
    } else {
      fetchRestSnapshot();
    }
  });

  corrSelectEl?.addEventListener("change", () => {
    selectedCorrelation = corrSelectEl.value;
    updateExportHref();
    if (mode === "replay") {
      replayIndex = 0;
      stepReplay(false);
    } else if (socket?.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({ event: "pipeline.filter", device: selectedDevice, correlation_id: selectedCorrelation }));
    } else {
      fetchRestSnapshot();
    }
  });

  root.querySelector("[data-replay-play]")?.addEventListener("click", () => {
    paused = false;
    stopReplayTimer();
    stepReplay(true);
  });
  root.querySelector("[data-replay-step]")?.addEventListener("click", () => {
    stopReplayTimer();
    stepReplay(false);
    replayIndex += 1;
  });
  root.querySelector("[data-replay-reset]")?.addEventListener("click", () => {
    stopReplayTimer();
    replayIndex = 0;
    resetAllNodes();
    stepReplay(false);
  });

  window.addEventListener("pagehide", () => {
    closing = true;
    clearTimeout(reconnectTimer);
    stopReplayTimer();
    socket?.close();
    scene3d?.dispose();
  });
}

const pipelineRoot = document.querySelector("[data-live-pipeline]");
if (pipelineRoot) initLivePipeline(pipelineRoot);
