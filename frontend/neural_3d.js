import {
  AmbientLight, BoxGeometry, BufferGeometry, Color, DirectionalLight, Group, Line,
  LineBasicMaterial, Mesh, MeshBasicMaterial, MeshStandardMaterial, PerspectiveCamera,
  Scene, SphereGeometry, Vector3, WebGLRenderer,
} from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { gsap } from "gsap";

export function createNeural3D(slot, config = {}) {
  const renderer = new WebGLRenderer({ alpha: true, antialias: true, powerPreference: "low-power" });
  renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 1.5));
  renderer.setClearColor(0, 0);
  renderer.domElement.setAttribute("aria-hidden", "true");
  slot.append(renderer.domElement);

  const scene = new Scene();
  const camera = new PerspectiveCamera(36, 1, 0.1, 80);
  camera.position.set(0, 3.6, 8.2);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enablePan = true;
  controls.enableDamping = true;
  controls.minDistance = 4;
  controls.maxDistance = 15;
  controls.target.set(0, 0.5, 0);
  controls.update();

  scene.add(new AmbientLight(0xe4ffde, 1.8));
  const light = new DirectionalLight(0xd8f7ff, 2.6);
  light.position.set(3, 6, 5);
  scene.add(light);

  const unusual = Boolean(config.unusual);
  const active = Boolean(config.active);
  const accent = new Color(unusual ? "#f59e0b" : "#a855f7");
  const calm = new Color("#5b8270");
  const wireMat = new LineBasicMaterial({ color: active ? accent : calm, transparent: true, opacity: 0.65 });

  const stageX = [-3.3, -2.2, -1.1, 0, 1.1, 2.2, 3.3];
  const nodesPerStage = [
    Math.min(5, Math.max(2, Number(config.feature_count) || 3)),
    4,
    Math.min(4, Math.max(2, Math.round((Number(config.hidden_units) || 8) / 4))),
    2,
    Math.min(4, Math.max(2, Math.round((Number(config.hidden_units) || 8) / 4))),
    4,
    1,
  ];

  const layerPoints = [];
  const root = new Group();
  scene.add(root);

  stageX.forEach((x, layerIdx) => {
    const count = nodesPerStage[layerIdx];
    const pts = [];
    for (let i = 0; i < count; i++) {
      const y = 0.55 + (i - (count - 1) / 2) * 0.45;
      const pt = new Vector3(x, y, 0);
      pts.push(pt);
      const isOutput = layerIdx === stageX.length - 1;
      const mesh = new Mesh(
        isOutput ? new BoxGeometry(0.32, 0.38, 0.32) : new SphereGeometry(layerIdx === 3 ? 0.14 : 0.11, 12, 10),
        new MeshStandardMaterial({
          color: layerIdx >= 5 && unusual ? "#ef4444" : (active ? accent : calm),
          roughness: 0.5,
        })
      );
      mesh.position.copy(pt);
      root.add(mesh);
    }
    layerPoints.push(pts);
  });

  for (let l = 0; l < layerPoints.length - 1; l++) {
    for (const a of layerPoints[l]) {
      for (const b of layerPoints[l + 1]) {
        root.add(new Line(new BufferGeometry().setFromPoints([a, b]), wireMat));
      }
    }
  }

  const pulse = new Mesh(new SphereGeometry(0.08, 10, 8), new MeshBasicMaterial({ color: "#d4f784" }));
  pulse.visible = active && !matchMedia("(prefers-reduced-motion: reduce)").matches;
  pulse.position.set(stageX[0], 0.55, 0);
  scene.add(pulse);

  const renderNow = () => renderer.render(scene, camera);
  let tween = null;
  if (pulse.visible) {
    tween = gsap.to(pulse.position, {
      x: stageX[stageX.length - 1],
      duration: 2.6,
      repeat: -1,
      ease: "none",
      onUpdate: renderNow,
    });
  }

  const resize = () => {
    const { clientWidth: w, clientHeight: h } = slot;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
    renderNow();
  };
  const ro = new ResizeObserver(resize);
  ro.observe(slot);
  controls.addEventListener("change", renderNow);
  resize();

  return {
    reset() {
      camera.position.set(0, 3.6, 8.2);
      controls.target.set(0, 0.5, 0);
      controls.update();
      renderNow();
    },
    dispose() {
      tween?.kill();
      ro.disconnect();
      renderer.dispose();
      renderer.domElement.remove();
    },
  };
}
