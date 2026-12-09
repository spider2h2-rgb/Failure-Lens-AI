import {
  AmbientLight, BoxGeometry, BufferGeometry, Color, CylinderGeometry, DirectionalLight,
  GridHelper, Group, Line, LineBasicMaterial, Mesh, MeshBasicMaterial, MeshStandardMaterial,
  OctahedronGeometry, PerspectiveCamera, Raycaster, Scene, SphereGeometry, TorusGeometry,
  Vector2, Vector3, WebGLRenderer,
} from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { gsap } from "gsap";

const STATUS_COLORS = {
  waiting: "#64748b",
  processing: "#3b82f6",
  completed: "#22c55e",
  warning: "#f59e0b",
  error: "#ef4444",
  dl: "#a855f7",
  agent: "#14b8a6",
  skipped: "#475569",
};

const QUALITY_SETTINGS = {
  low: { ratio: 1, fps: 24 },
  balanced: { ratio: 1.25, fps: 30 },
  high: { ratio: 2, fps: 60 },
};

const EDGES = [
  ["user", "browser"],
  ["browser", "django"],
  ["laptop", "collector"],
  ["remote_server", "collector"],
  ["collector", "network"],
  ["network", "django"],
  ["django", "auth"],
  ["auth", "database"],
  ["django", "database"],
  ["database", "preprocessing"],
  ["preprocessing", "features"],
  ["features", "ml_engine"],
  ["ml_engine", "confidence"],
  ["confidence", "dl_network"],
  ["confidence", "decision_engine"],
  ["dl_network", "decision_engine"],
  ["decision_engine", "ai_agent"],
  ["decision_engine", "dashboard"],
  ["ai_agent", "tools"],
  ["tools", "ai_agent"],
  ["ai_agent", "approval_center"],
  ["user", "approval_center"],
  ["approval_center", "action_executor"],
  ["action_executor", "dashboard"],
  ["ai_agent", "dashboard"],
];

function buildNodeMesh(id, accentColor) {
  const group = new Group();
  const bodyMat = new MeshStandardMaterial({ color: "#80ad8c", roughness: 0.65 });
  const darkMat = new MeshStandardMaterial({ color: "#1d2e26", roughness: 0.7 });
  const part = (geom, mat, x = 0, y = 0, z = 0) => {
    const m = new Mesh(geom, mat);
    m.position.set(x, y, z);
    return m;
  };

  if (id === "laptop" || id === "browser") {
    group.add(
      part(new BoxGeometry(0.66, 0.06, 0.44), bodyMat, 0, 0.12, 0.05),
      part(new BoxGeometry(0.64, 0.4, 0.05), bodyMat, 0, 0.34, -0.17),
      part(new BoxGeometry(0.54, 0.31, 0.02), darkMat, 0, 0.35, -0.135)
    );
  } else if (id === "database") {
    for (const y of [0.16, 0.31, 0.46]) {
      group.add(part(new CylinderGeometry(0.26, 0.26, 0.11, 20), bodyMat, 0, y, 0));
    }
  } else if (id === "remote_server" || id === "django" || id === "auth") {
    for (const y of [0.16, 0.31, 0.46]) {
      group.add(
        part(new BoxGeometry(0.54, 0.11, 0.4), bodyMat, 0, y, 0),
        part(new BoxGeometry(0.3, 0.04, 0.02), darkMat, 0, y, 0.21)
      );
    }
  } else if (id === "dl_network") {
    const left = [0.22, 0.46].map(y => new Vector3(-0.22, y, 0));
    const right = [0.16, 0.34, 0.52].map(y => new Vector3(0.22, y, 0));
    for (const pt of [...left, ...right]) {
      group.add(part(new SphereGeometry(0.075, 10, 8), bodyMat, pt.x, pt.y, pt.z));
    }
    const lineMat = new LineBasicMaterial({ color: accentColor });
    for (const a of left) {
      for (const b of right) {
        group.add(new Line(new BufferGeometry().setFromPoints([a, b]), lineMat));
      }
    }
  } else if (id === "ai_agent" || id === "decision_engine") {
    group.add(
      part(new OctahedronGeometry(0.24), bodyMat, 0, 0.36, 0),
      part(new TorusGeometry(0.32, 0.025, 8, 24), darkMat, 0, 0.36, 0)
    );
  } else if (id === "ml_engine" || id === "confidence") {
    for (const [x, h] of [[-0.18, 0.2], [0, 0.34], [0.18, 0.48]]) {
      group.add(part(new BoxGeometry(0.12, h, 0.22), bodyMat, x, 0.08 + h / 2, 0));
    }
  } else if (id === "collector" || id === "network" || id === "tools") {
    group.add(
      part(new SphereGeometry(0.18, 12, 10), bodyMat, 0, 0.3, 0),
      part(new CylinderGeometry(0.035, 0.035, 0.28, 10), darkMat, 0.16, 0.44, 0),
      part(new SphereGeometry(0.06, 10, 8), bodyMat, 0.16, 0.58, 0)
    );
  } else {
    group.add(
      part(new BoxGeometry(0.46, 0.3, 0.32), bodyMat, 0, 0.27, 0),
      part(new SphereGeometry(0.09, 10, 8), darkMat, 0, 0.52, 0)
    );
  }
  return group;
}

export function createLivePipeline3D(slot, nodes, { onSelectNode, onSelectPacket } = {}) {
  const renderer = new WebGLRenderer({ alpha: true, antialias: true, powerPreference: "low-power" });
  renderer.setClearColor(0, 0);
  renderer.domElement.setAttribute("aria-hidden", "true");
  slot.append(renderer.domElement);

  const scene = new Scene();
  const camera = new PerspectiveCamera(40, 1, 0.1, 100);
  const defaultCam = new Vector3(0, 8.2, 10.2);
  camera.position.copy(defaultCam);

  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  controls.dampingFactor = 0.08;
  controls.enablePan = true;
  controls.minDistance = 4;
  controls.maxDistance = 24;
  controls.maxPolarAngle = Math.PI / 2.05;
  controls.target.set(0, 0.2, 0);
  controls.update();

  const grid = new GridHelper(16, 32, "#4a6357", "#273830");
  grid.material.transparent = true;
  grid.material.opacity = 0.45;
  scene.add(grid, new AmbientLight(0xe4ffde, 1.8));
  const sun = new DirectionalLight(0xd8f7ff, 2.8);
  sun.position.set(4, 9, 6);
  scene.add(sun);

  const nodeMap = new Map();
  const interactables = [];
  const rowCounts = [0, 0, 0, 0];
  const rowTotals = [0, 0, 0, 0];
  for (const node of nodes) rowTotals[node.tier] += 1;

  for (const node of nodes) {
    const tier = node.tier ?? 0;
    const col = rowCounts[tier]++;
    const total = Math.max(1, rowTotals[tier]);
    const x = (col - (total - 1) / 2) * 2.15;
    const z = (tier - 1.5) * 2.15;
    const pos = new Vector3(x, 0.08, z);

    const baseMat = new MeshStandardMaterial({
      color: new Color(STATUS_COLORS.waiting),
      roughness: 0.55,
      transparent: true,
      opacity: 0.88,
    });
    const base = new Mesh(new BoxGeometry(1.1, 0.09, 0.9), baseMat);
    base.position.copy(pos);
    base.userData.nodeId = node.id;

    const ringMat = new MeshBasicMaterial({
      color: new Color(STATUS_COLORS.waiting),
      transparent: true,
      opacity: 0.45,
    });
    const ring = new Mesh(new BoxGeometry(1.18, 0.02, 0.98), ringMat);
    ring.position.set(x, 0.04, z);

    const figure = buildNodeMesh(node.id, STATUS_COLORS.waiting);
    figure.position.copy(pos);
    figure.traverse(obj => {
      if (obj.isMesh) {
        obj.userData.nodeId = node.id;
        interactables.push(obj);
      }
    });
    interactables.push(base);
    scene.add(base, ring, figure);
    nodeMap.set(node.id, { node, pos, base, ring, figure, role: "waiting" });
  }

  for (const [srcId, dstId] of EDGES) {
    const src = nodeMap.get(srcId);
    const dst = nodeMap.get(dstId);
    if (!src || !dst) continue;
    const lineGeo = new BufferGeometry().setFromPoints([
      src.pos.clone().setY(0.16),
      dst.pos.clone().setY(0.16),
    ]);
    scene.add(new Line(lineGeo, new LineBasicMaterial({ color: "#4c6b5a", transparent: true, opacity: 0.55 })));
  }

  const packetGroup = new Group();
  scene.add(packetGroup);
  const activeTweens = new Set();

  let quality = "balanced";
  let speed = 1;
  let paused = false;
  let active = true;
  let selectedId = null;
  let lastFrame = 0;
  let rafId = null;

  const reduced = matchMedia("(prefers-reduced-motion: reduce)");

  const applyQuality = () => {
    const cfg = QUALITY_SETTINGS[quality] || QUALITY_SETTINGS.balanced;
    renderer.setPixelRatio(Math.min(devicePixelRatio || 1, cfg.ratio));
  };
  applyQuality();

  const renderNow = () => renderer.render(scene, camera);

  const tick = now => {
    if (!active) {
      rafId = null;
      return;
    }
    const cfg = QUALITY_SETTINGS[quality] || QUALITY_SETTINGS.balanced;
    const minInterval = 1000 / cfg.fps;
    if (now - lastFrame >= minInterval) {
      lastFrame = now;
      controls.update();
      renderNow();
    }
    rafId = requestAnimationFrame(tick);
  };

  const syncLoop = () => {
    const run = active && !document.hidden;
    if (run && !rafId) rafId = requestAnimationFrame(tick);
    if (!run && rafId) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
    for (const tw of activeTweens) tw.paused(paused || !active || document.hidden);
  };

  const resize = () => {
    const { clientWidth: width, clientHeight: height } = slot;
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.fov = width < 480 ? 52 : 40;
    camera.updateProjectionMatrix();
    renderNow();
  };
  const ro = new ResizeObserver(resize);
  ro.observe(slot);

  const setNodeStatus = (nodeId, role) => {
    const entry = nodeMap.get(nodeId);
    if (!entry) return;
    entry.role = role;
    const color = new Color(STATUS_COLORS[role] || STATUS_COLORS.waiting);
    entry.base.material.color.copy(color);
    entry.ring.material.color.copy(color);
    entry.ring.material.opacity = selectedId === nodeId ? 0.95 : 0.5;
    renderNow();
  };

  const selectNode = nodeId => {
    if (selectedId && nodeMap.has(selectedId)) {
      const prev = nodeMap.get(selectedId);
      prev.ring.material.opacity = 0.45;
      prev.figure.scale.setScalar(1);
    }
    selectedId = nodeId;
    if (nodeId && nodeMap.has(nodeId)) {
      const curr = nodeMap.get(nodeId);
      curr.ring.material.color.set("#d4f784");
      curr.ring.material.opacity = 0.95;
      curr.figure.scale.setScalar(1.1);
    }
    renderNow();
  };

  const spawnPacket = event => {
    if (paused || reduced.matches) return;
    const src = nodeMap.get(event.source_node);
    const dst = nodeMap.get(event.dest_node);
    if (!src || !dst) return;
    if (packetGroup.children.length >= 24) {
      const oldest = packetGroup.children[0];
      packetGroup.remove(oldest);
      oldest.geometry.dispose();
      oldest.material.dispose();
    }
    const color = new Color(STATUS_COLORS[event.status_role] || STATUS_COLORS.processing);
    const mesh = new Mesh(
      new SphereGeometry(0.11, 12, 10),
      new MeshBasicMaterial({ color })
    );
    const start = src.pos.clone().setY(0.28);
    const end = dst.pos.clone().setY(0.28);
    mesh.position.copy(start);
    mesh.userData.packetEvent = event;
    packetGroup.add(mesh);

    const dur = Math.max(0.28, 1.15 / Math.max(0.25, speed));
    const tw = gsap.to(mesh.position, {
      x: end.x,
      y: end.y,
      z: end.z,
      duration: dur,
      ease: "power1.inOut",
      onComplete: () => {
        activeTweens.delete(tw);
        packetGroup.remove(mesh);
        mesh.geometry.dispose();
        mesh.material.dispose();
        renderNow();
      },
    });
    activeTweens.add(tw);
  };

  const pointer = new Vector2();
  const ray = new Raycaster();
  let downPos = null;
  renderer.domElement.addEventListener("pointerdown", e => {
    downPos = [e.clientX, e.clientY];
  });
  renderer.domElement.addEventListener("click", e => {
    if (!downPos || Math.hypot(e.clientX - downPos[0], e.clientY - downPos[1]) > 6) return;
    const rect = renderer.domElement.getBoundingClientRect();
    pointer.set(
      ((e.clientX - rect.left) / rect.width) * 2 - 1,
      -((e.clientY - rect.top) / rect.height) * 2 + 1
    );
    ray.setFromCamera(pointer, camera);
    const packetHits = ray.intersectObjects(packetGroup.children, false);
    if (packetHits.length && onSelectPacket) {
      onSelectPacket(packetHits[0].object.userData.packetEvent);
      return;
    }
    const nodeHits = ray.intersectObjects(interactables, false);
    if (nodeHits.length && onSelectNode) {
      const id = nodeHits[0].object.userData.nodeId;
      selectNode(id);
      onSelectNode(id);
    }
  });

  const onVis = () => syncLoop();
  document.addEventListener("visibilitychange", onVis);
  controls.addEventListener("change", renderNow);
  resize();
  syncLoop();

  return {
    applyEvent(event, { animate = true } = {}) {
      if (event.source_node) setNodeStatus(event.source_node, event.status_role === "skipped" ? "completed" : event.status_role);
      if (event.dest_node) setNodeStatus(event.dest_node, event.status_role);
      if (animate) spawnPacket(event);
    },
    resetStatuses() {
      for (const [id] of nodeMap) setNodeStatus(id, "waiting");
    },
    setNodeStatus,
    selectNode,
    setSpeed(value) {
      speed = Number(value) || 1;
    },
    setPaused(value) {
      paused = Boolean(value);
      syncLoop();
    },
    setQuality(value) {
      quality = value in QUALITY_SETTINGS ? value : "balanced";
      applyQuality();
      renderNow();
    },
    moveCamera(action) {
      if (action === "reset") {
        camera.position.copy(defaultCam);
        controls.target.set(0, 0.2, 0);
        controls.update();
        renderNow();
        return;
      }
      const offset = camera.position.clone().sub(controls.target);
      if (action === "in" || action === "out") {
        const factor = action === "in" ? 0.82 : 1.22;
        offset.setLength(Math.max(controls.minDistance, Math.min(controls.maxDistance, offset.length() * factor)));
      } else {
        offset.applyAxisAngle(new Vector3(0, 1, 0), action === "left" ? 0.3 : -0.3);
      }
      camera.position.copy(controls.target).add(offset);
      controls.update();
      renderNow();
    },
    setActive(value) {
      active = Boolean(value);
      syncLoop();
      if (active) resize();
    },
    dispose() {
      active = false;
      syncLoop();
      for (const tw of activeTweens) tw.kill();
      activeTweens.clear();
      ro.disconnect();
      document.removeEventListener("visibilitychange", onVis);
      renderer.dispose();
      renderer.domElement.remove();
    },
  };
}
