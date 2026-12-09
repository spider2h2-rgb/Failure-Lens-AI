import {
  AmbientLight, BoxGeometry, BufferGeometry, Color, CylinderGeometry, DirectionalLight,
  GridHelper, Group, Line, LineBasicMaterial, Mesh, MeshBasicMaterial, MeshStandardMaterial,
  PerspectiveCamera, Raycaster, Scene, SphereGeometry, Vector2, Vector3, WebGLRenderer,
} from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { gsap } from "gsap";

const accent = new Color("#d4f784");
const calm = new Color("#7b9d8a");
const shapeMaterials = [
  new MeshStandardMaterial({ color: "#80ad8c", roughness: 0.73 }),
  new MeshStandardMaterial({ color: "#263c32", roughness: 0.68 }),
];
const box = (width, height, depth, x, y, z, material = 0) => {
  const mesh = new Mesh(new BoxGeometry(width, height, depth), shapeMaterials[material]);
  mesh.position.set(x, y, z);
  return mesh;
};
function tube(radius, height, x, y, z, material = 0) {
  const mesh = new Mesh(new CylinderGeometry(radius, radius, height, 24), shapeMaterials[material]);
  mesh.position.set(x, y, z);
  return mesh;
}
function orb(radius, x, y, z) {
  const mesh = new Mesh(new SphereGeometry(radius, 12, 8), shapeMaterials[0]);
  mesh.position.set(x, y, z);
  return mesh;
}
function model(index) {
  const group = new Group();
  if (index === 0) {
    group.add(box(.82, .07, .55, 0, .13, .08),
      box(.79, .51, .06, 0, .38, -.2), box(.65, .38, .02, 0, .39, -.158, 1));
  } else if (index === 1) {
    group.add(box(.62, .25, .52, 0, .24, 0), box(.045, .32, .045, .22, .46, -.15),
      orb(.08, .22, .63, -.15));
  } else if (index === 2) {
    group.add(orb(.24, 0, .37, 0), orb(.11, .28, .57, 0), orb(.11, -.31, .19, 0));
    for (const end of [new Vector3(.28, .57, 0), new Vector3(-.31, .19, 0)]) {
      group.add(new Line(new BufferGeometry().setFromPoints([new Vector3(0, .37, 0), end]),
        new LineBasicMaterial({ color: calm })));
    }
  } else if (index === 3) {
    for (const y of [.15, .31, .47]) {
      group.add(box(.62, .125, .46, 0, y, 0), box(.36, .04, .016, .05, y, .238, 1));
    }
  } else if (index === 4) {
    for (const y of [.15, .31, .47]) group.add(tube(.31, .13, 0, y, 0));
  } else if (index === 5) {
    for (const [x, height] of [[-.22, .24], [0, .4], [.22, .61]]) {
      group.add(box(.15, height, .28, x, .08 + height / 2, 0));
    }
  } else if (index === 6) {
    const left = [.25, .49].map(y => new Vector3(-.27, y, 0));
    const right = [.17, .37, .57].map(y => new Vector3(.27, y, 0));
    for (const point of [...left, ...right]) group.add(orb(.087, point.x, point.y, point.z));
    for (const start of left) for (const end of right) group.add(new Line(
      new BufferGeometry().setFromPoints([start, end]), new LineBasicMaterial({ color: calm })
    ));
  } else {
    group.add(box(.49, .36, .34, 0, .38, 0), box(.32, .12, .025, 0, .41, .179, 1),
      orb(.095, 0, .66, 0), box(.64, .1, .24, 0, .15, 0));
  }
  return group;
}

export function createArchitecture(slot, onSelect) {
  const renderer = new WebGLRenderer({ alpha: true, antialias: true, powerPreference: "low-power" });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
  renderer.setClearColor(0, 0);
  renderer.domElement.setAttribute("aria-hidden", "true");
  slot.append(renderer.domElement);
  const scene = new Scene();
  const camera = new PerspectiveCamera(36, 1, .1, 100);
  camera.position.set(4.4, 5.8, 8.4);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = false;
  controls.enablePan = false;
  controls.minDistance = 5;
  controls.maxDistance = 17;
  controls.maxPolarAngle = Math.PI / 2.08;
  controls.target.set(0, .2, 0);
  controls.update();

  const grid = new GridHelper(13, 26, "#5c796b", "#334a3d");
  grid.material.transparent = true;
  grid.material.opacity = .45;
  scene.add(grid, new AmbientLight(0xe4ffde, 1.8));
  const light = new DirectionalLight(0xd8f7ff, 3);
  light.position.set(3, 6, 5);
  scene.add(light);

  const positions = [-2.55, -.85, .85, 2.55].map(x => new Vector3(x, .15, .8))
    .concat([2.55, .85, -.85, -2.55].map(x => new Vector3(x, .15, -.8)));
  const interactables = [];
  const bases = positions.map((point, index) => {
    const material = new MeshStandardMaterial({ color: calm, transparent: true, opacity: .8 });
    const base = new Mesh(new BoxGeometry(1, .08, .88), material);
    base.position.copy(point);
    const figure = model(index);
    figure.position.copy(point);
    figure.traverse(object => { if (object.isMesh) { object.userData.index = index; interactables.push(object); } });
    base.userData.index = index;
    interactables.push(base);
    scene.add(base, figure);
    return base;
  });

  const packets = [];
  for (let index = 1; index < positions.length; index += 1) {
    const a = positions[index - 1].clone().setY(.18);
    const b = positions[index].clone().setY(.18);
    scene.add(new Line(new BufferGeometry().setFromPoints([a, b]), new LineBasicMaterial({ color: calm })));
    const packet = new Mesh(new SphereGeometry(.055, 10, 8), new MeshBasicMaterial({ color: accent }));
    packet.position.copy(a);
    packets.push({ packet, a, b });
    scene.add(packet);
  }

  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  const draw = () => renderer.render(scene, camera);
  const clock = { pulse: 0 };
  const flow = gsap.to(clock, {
    pulse: 1, duration: 3.6, repeat: -1, ease: "none", paused: true,
    onUpdate: () => {
      for (const [index, { packet, a, b }] of packets.entries()) {
        packet.position.lerpVectors(a, b, (clock.pulse + index / packets.length) % 1);
      }
      draw();
    },
  });
  let active = false;
  function syncAnimation() {
    flow.paused(!active || reduced.matches || document.hidden);
  }
  reduced.addEventListener("change", syncAnimation);
  controls.addEventListener("change", draw);
  const resize = () => {
    const { clientWidth: width, clientHeight: height } = slot;
    if (!width || !height) return;
    renderer.setSize(width, height, false);
    camera.aspect = width / height;
    camera.fov = width < 450 ? 49 : 36;
    camera.updateProjectionMatrix();
    draw();
  };
  new ResizeObserver(resize).observe(slot);

  const pointer = new Vector2();
  const ray = new Raycaster();
  let down;
  renderer.domElement.addEventListener("pointerdown", event => { down = [event.clientX, event.clientY]; });
  renderer.domElement.addEventListener("click", event => {
    if (!down || Math.hypot(event.clientX - down[0], event.clientY - down[1]) > 5) return;
    const bounds = renderer.domElement.getBoundingClientRect();
    pointer.set((event.clientX - bounds.left) / bounds.width * 2 - 1, -(event.clientY - bounds.top) / bounds.height * 2 + 1);
    ray.setFromCamera(pointer, camera);
    const hit = ray.intersectObjects(interactables, false)[0];
    if (hit) onSelect(hit.object.userData.index);
  });
  let selected = -1;
  return {
    setActive(value) { active = value; syncAnimation(); if (value) resize(); },
    select(index) {
      if (selected >= 0) bases[selected].material.color.copy(calm);
      bases[index].material.color.copy(accent);
      selected = index;
      draw();
    },
    move(action) {
      const offset = camera.position.clone().sub(controls.target);
      if (action === "in" || action === "out") {
        const factor = action === "in" ? .83 : 1.2;
        offset.setLength(Math.max(controls.minDistance, Math.min(controls.maxDistance, offset.length() * factor)));
      } else {
        offset.applyAxisAngle(new Vector3(0, 1, 0), action === "left" ? .27 : -.27);
      }
      camera.position.copy(controls.target).add(offset);
      controls.update();
      draw();
    },
  };
}
