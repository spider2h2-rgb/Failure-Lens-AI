(() => {
  const root = document.documentElement;
  const preference = root.dataset.themePreference || "system";
  try {
    const saved = root.dataset.signedIn === "true" ? sessionStorage.getItem("failurelens-theme") : localStorage.getItem("failurelens-theme");
    root.dataset.theme = saved || (preference === "system" ? (matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark") : preference);
  } catch {
    root.dataset.theme = preference === "light" ? "light" : "dark";
  }
})();
