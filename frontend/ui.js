import {
  Activity, Bell, Boxes, BrainCircuit, ChartColumn, ChartNoAxesCombined, ChevronDown, CirclePlay, Columns2,
  Cpu, Database, Eye, EyeOff, Filter, Flag, Gauge, HardDrive, HeartPulse, History, House,
  Layers, LayoutDashboard, List, ListChecks, Laptop, LockKeyhole, LogIn, LogOut, Mail,
  MemoryStick, Menu, Monitor, Network, PanelLeft, Plug, Radio, RotateCcw, RotateCw,
  ScrollText, Search, Server, Settings, ShieldCheck, Sparkles, Sun, Moon, Table,
  UserRound, Users, Workflow, X, ZoomIn, ZoomOut,
} from "lucide";

const icons = {
  activity: Activity, bell: Bell, boxes: Boxes, "brain-circuit": BrainCircuit,
  "chart-column": ChartColumn, "chart-no-axes-combined": ChartNoAxesCombined,
  "chevron-down": ChevronDown, "circle-play": CirclePlay, "columns-2": Columns2, cpu: Cpu, database: Database, eye: Eye,
  "eye-off": EyeOff, filter: Filter, flag: Flag, gauge: Gauge, "hard-drive": HardDrive,
  "heart-pulse": HeartPulse, history: History, house: House, layers: Layers,
  "layout-dashboard": LayoutDashboard, list: List, "list-checks": ListChecks, laptop: Laptop,
  "lock-keyhole": LockKeyhole, "log-in": LogIn, "log-out": LogOut, mail: Mail,
  "memory-stick": MemoryStick, menu: Menu, monitor: Monitor, network: Network,
  "panel-left": PanelLeft, plug: Plug, radio: Radio, "rotate-ccw": RotateCcw,
  "rotate-cw": RotateCw, "scroll-text": ScrollText, search: Search, server: Server,
  settings: Settings, "shield-check": ShieldCheck, sparkles: Sparkles, sun: Sun, moon: Moon,
  table: Table, "user-round": UserRound, users: Users, workflow: Workflow, x: X,
  "zoom-in": ZoomIn, "zoom-out": ZoomOut,
};
function setIcon(element, name) {
  element.innerHTML = icons[name] || "";
  element.setAttribute("aria-hidden", "true");
}

for (const icon of document.querySelectorAll("[data-icon]")) setIcon(icon, icon.dataset.icon);

const root = document.documentElement;
const themeKey = "failurelens-theme";
function syncThemeIcons() {
  for (const button of document.querySelectorAll("[data-theme-toggle]")) {
    const light = root.dataset.theme === "light";
    setIcon(button.firstElementChild, light ? "moon" : "sun");
    button.setAttribute("aria-label", light ? "Use dark theme" : "Use light theme");
    button.title = button.getAttribute("aria-label");
  }
}
syncThemeIcons();
for (const button of document.querySelectorAll("[data-theme-toggle]")) {
  button.addEventListener("click", () => {
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
    try {
      const storage = root.dataset.signedIn === "true" ? sessionStorage : localStorage;
      storage.setItem(themeKey, root.dataset.theme);
    } catch { /* Browser storage can be unavailable. */ }
    syncThemeIcons();
  });
}
document.querySelector("[data-preferences]")?.addEventListener("submit", () => {
  try { sessionStorage.removeItem(themeKey); } catch { /* Use saved account preferences. */ }
});
for (const form of document.querySelectorAll('form[action="/accounts/logout/"]')) {
  form.addEventListener("submit", () => {
    try { sessionStorage.removeItem(themeKey); } catch { /* The server still signs out. */ }
  });
}
const menuToggle = document.querySelector("[data-public-toggle]");
menuToggle?.addEventListener("click", () => {
  const menu = document.getElementById(menuToggle.getAttribute("aria-controls"));
  menuToggle.setAttribute("aria-expanded", String(menu.classList.toggle("is-open")));
});
menuToggle?.closest("header")?.addEventListener("keydown", event => {
  if (event.key === "Escape" && menuToggle.getAttribute("aria-expanded") === "true") {
    menuToggle.click();
    menuToggle.focus();
  }
});

for (const button of document.querySelectorAll("[data-password-toggle]")) {
  button.addEventListener("click", () => {
    const input = button.previousElementSibling;
    const visible = input.type === "password";
    input.type = visible ? "text" : "password";
    setIcon(button.firstElementChild, visible ? "eye-off" : "eye");
    button.setAttribute("aria-pressed", String(visible));
    button.setAttribute("aria-label", visible ? "Hide password" : "Show password");
  });
}
const strength = document.querySelector("[data-strength]");
if (strength) {
  const password = document.getElementById("id_password1");
  const confirmPassword = document.getElementById("id_password2");
  const update = () => {
    const value = password.value;
    const score = Number(value.length >= 8) + Number(value.length >= 12)
      + Number(/[a-z]/i.test(value) && /\d/.test(value)) + Number(/[^a-z0-9]/i.test(value));
    strength.hidden = !value;
    strength.querySelector("meter").value = score;
    strength.querySelector("span").textContent = ["Very weak", "Weak", "Fair", "Good", "Strong"][score];
    confirmPassword.setCustomValidity(confirmPassword.value && confirmPassword.value !== value ? "The passwords must match." : "");
  };
  password.addEventListener("input", update);
  confirmPassword.addEventListener("input", update);
}
for (const button of document.querySelectorAll("[data-copy-email]")) {
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(button.dataset.copyEmail + "\n" + button.dataset.copyPassword);
      button.textContent = "Copied";
    } catch {
      button.textContent = "Copy unavailable";
    }
  });
}
for (const button of document.querySelectorAll("[data-dismiss]")) button.addEventListener("click", () => button.closest(".toast").remove());
for (const form of document.querySelectorAll("[data-confirm]")) form.addEventListener("submit", event => {
  if (!window.confirm(form.dataset.confirm)) event.preventDefault();
});

const workspace = document.querySelector("[data-workspace]");
if (workspace) {
  const toggle = workspace.querySelector("[data-sidebar-toggle]");
  const shade = workspace.querySelector("[data-sidebar-close]");
  const mobile = matchMedia("(max-width: 760px)");
  const syncSidebar = () => {
    const visible = mobile.matches ? workspace.classList.contains("is-mobile-open") : !workspace.classList.contains("is-collapsed");
    toggle.setAttribute("aria-expanded", String(visible));
    shade.hidden = !mobile.matches || !visible;
  };
  toggle.addEventListener("click", () => {
    workspace.classList.toggle(mobile.matches ? "is-mobile-open" : "is-collapsed");
    syncSidebar();
  });
  shade.addEventListener("click", () => { workspace.classList.remove("is-mobile-open"); syncSidebar(); toggle.focus(); });
  mobile.addEventListener("change", syncSidebar);
  syncSidebar();

  const dialog = workspace.querySelector("[data-search-dialog]");
  const search = dialog.querySelector("input");
  const results = dialog.querySelector("[data-nav-results]");
  const links = [...workspace.querySelectorAll("[data-nav-link]")];
  const filter = () => {
    const query = search.value.toLowerCase().trim();
    const matches = links.filter(link => link.textContent.toLowerCase().includes(query));
    results.replaceChildren(...matches.map(link => {
      const result = document.createElement("a");
      result.textContent = link.textContent.trim();
      result.href = link.href;
      return result;
    }));
    if (!matches.length) results.textContent = "No matching pages.";
  };
  const open = () => {
    if (dialog.open) return;
    search.value = "";
    filter();
    dialog.showModal();
    search.focus();
  };
  workspace.querySelector("[data-open-search]").addEventListener("click", open);
  search.addEventListener("input", filter);
  window.addEventListener("keydown", event => {
    if (event.key === "Escape" && !dialog.open && !shade.hidden) shade.click();
    if (event.key === "/" && !event.target.closest("input,textarea,select,[contenteditable]")) {
      event.preventDefault();
      open();
    }
  });

  const menus = [...workspace.querySelectorAll("[data-bell-menu], [data-profile-menu]")];
  menus.forEach(menu => {
    menu.addEventListener("toggle", () => {
      if (!menu.open) return;
      for (const other of menus) {
        if (other !== menu) other.open = false;
      }
    });
    menu.addEventListener("keydown", event => {
      if (event.key === "Escape" && menu.open) {
        menu.open = false;
        menu.querySelector("summary")?.focus();
      }
    });
  });
  document.addEventListener("click", event => {
    for (const menu of menus) {
      if (menu.open && !menu.contains(event.target)) menu.open = false;
    }
  });
}

for (const select of document.querySelectorAll("[data-auto-submit-select]")) {
  select.addEventListener("change", () => {
    const form = select.form;
    if (form) {
      if (typeof form.requestSubmit === "function") form.requestSubmit();
      else form.submit();
    }
  });
}

for (const explorer of document.querySelectorAll("[data-explorer]")) {
  const nodes = [...explorer.querySelectorAll("[data-node]")];
  const canvas = explorer.querySelector("[data-canvas]");
  const tools = explorer.querySelector("[data-canvas-tools]");
  const diagram = explorer.querySelector("[data-diagram]");
  const status = explorer.querySelector("[data-explorer-status]");
  const modes = [...explorer.querySelectorAll("[data-view]")];
  let scene, selected = 0, revision = 0, visible = false;
  const select = index => {
    selected = (index + nodes.length) % nodes.length;
    nodes.forEach((node, position) => node.setAttribute("aria-pressed", String(position === selected)));
    explorer.querySelector("[data-component-label]").textContent = nodes[selected].dataset.label;
    explorer.querySelector("[data-component-description]").textContent = nodes[selected].dataset.description;
    scene?.select(selected);
  };
  const showStatus = text => { status.textContent = text; status.hidden = !text; };
  const view = mode => {
    diagram.hidden = mode === "3d";
    tools.hidden = canvas.hidden = !diagram.hidden;
    modes.forEach(button => button.setAttribute("aria-pressed", String(button.dataset.view === mode)));
    scene?.setActive(visible && mode === "3d");
  };
  nodes.forEach((node, index) => {
    node.addEventListener("click", () => select(index));
    node.addEventListener("keydown", event => {
      const direction = {ArrowRight: 1, ArrowLeft: -1}[event.key];
      if (!direction) return;
      event.preventDefault();
      select(index + direction);
      nodes[selected].focus();
    });
  });
  modes.forEach(button => button.addEventListener("click", async () => {
    const request = ++revision;
    if (button.dataset.view === "2d") {
      showStatus("");
      view("2d");
      return;
    }
    if (scene) { view("3d"); return; }
    showStatus("Loading 3D architecture…");
    try {
      const { createArchitecture } = await import("./architecture.js");
      if (request !== revision) return;
      view("3d");
      scene = createArchitecture(canvas, select);
      scene.select(selected);
      scene.setActive(visible);
      showStatus("");
    } catch {
      if (request !== revision) return;
      view("2d");
      showStatus("3D is unavailable in this browser. The 2D explorer is available.");
    }
  }));
  for (const button of tools.querySelectorAll("button")) button.addEventListener("click", () => scene?.move(button.dataset.camera));
  canvas.tabIndex = 0;
  canvas.setAttribute("aria-label", "3D architecture. Use left and right arrow keys to inspect components.");
  canvas.addEventListener("keydown", event => {
    const direction = {ArrowRight: 1, ArrowLeft: -1}[event.key];
    if (direction) { event.preventDefault(); select(selected + direction); }
  });
  const visibility = new IntersectionObserver(([entry]) => {
    visible = entry.isIntersecting;
    explorer.classList.toggle("is-visible", visible);
    scene?.setActive(visible && !canvas.hidden);
  });
  visibility.observe(explorer);
  document.addEventListener("visibilitychange", () => scene?.setActive(visible && !canvas.hidden && !document.hidden));
}

for (const chart of document.querySelectorAll("[data-counts-chart]")) {
  import("./chart.js").then(({ renderCounts }) => renderCounts(chart)).catch(() => chart.remove());
}

const feed = document.querySelector("[data-activity]");
if (feed) {
  const status = feed.querySelector("[data-activity-status]");
  const records = feed.querySelector("[data-events]");
  const refresh = feed.querySelector("[data-refresh]");
  let socket;
  function draw(events) {
    records.replaceChildren();
    if (!events.length) {
      const empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = "No requests recorded for this account yet.";
      records.append(empty);
    }
    for (const event of events) {
      const row = document.createElement("article");
      row.className = "record-row";
      const item = document.createElement("div");
      const name = document.createElement("strong");
      const date = document.createElement("div");
      const id = document.createElement("code");
      const result = document.createElement("span");
      name.textContent = event.event;
      date.className = "muted";
      date.textContent = new Date(event.created_at).toLocaleString();
      id.textContent = event.request_id;
      result.className = "pill available";
      result.textContent = event.status + " · " + event.duration_ms + " ms";
      item.append(name, date, id);
      row.append(item, result);
      records.append(row);
    }
    refresh.disabled = false;
  }
  function connect() {
    if (socket && socket.readyState < WebSocket.CLOSING) return;
    const address = new URL(feed.dataset.socket, location.href);
    address.protocol = location.protocol === "https:" ? "wss:" : "ws:";
    socket = new WebSocket(address);
    socket.addEventListener("message", message => {
      const data = JSON.parse(message.data);
      if (data.event === "activity.snapshot") {
        status.textContent = "WebSocket connected";
        draw(data.events);
      }
    });
    socket.addEventListener("close", () => {
      status.textContent = "WebSocket disconnected. Refresh can use the HTTP API.";
      refresh.disabled = false;
    });
  }
  refresh.addEventListener("click", async () => {
    refresh.disabled = true;
    if (socket?.readyState === WebSocket.OPEN) {
      socket.send(JSON.stringify({event: "activity.refresh"}));
      return;
    }
    try {
      const response = await fetch(feed.dataset.api, {credentials: "same-origin"});
      if (!response.ok) throw new Error("Unable to load account activity.");
      draw((await response.json()).events);
      connect();
    } catch {
      status.textContent = "Unable to refresh. Check your sign-in and try again.";
      refresh.disabled = false;
    }
  });
  connect();
}
