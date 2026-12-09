import assert from "node:assert/strict";
import { mkdir } from "node:fs/promises";
import { chromium } from "playwright-core";

const address = process.env.FAILURELENS_URL || "http://127.0.0.1:8000";
const artifacts = ".local-qa";
await mkdir(artifacts, {recursive: true});
const browser = await chromium.launch({
  channel: process.env.FAILURELENS_BROWSER || "chrome",
  headless: true,
  chromiumSandbox: true,
});
const pageErrors = [];
function trackErrors(page) {
  page.setDefaultTimeout(10000);
  page.on("pageerror", error => pageErrors.push(error.message));
}
async function noOverflow(page) {
  const dimensions = await page.evaluate(() => [document.documentElement.scrollWidth, innerWidth]);
  assert.ok(dimensions[0] <= dimensions[1] + 1, "Page overflows the viewport: " + dimensions.join(" / "));
}
async function signIn(page, role) {
  await page.goto(address + "/accounts/login/");
  await page.getByRole("button", {name: "Login as " + role, exact: true}).click();
  await page.waitForURL("**/dashboard/" + role.toLowerCase() + "/");
  assert.ok(await page.getByRole("link", {name: role + " Dashboard", exact: true}).isVisible());
}

try {
  const desktop = await browser.newContext({viewport: {width: 1440, height: 900}, colorScheme: "dark"});
  const home = await desktop.newPage();
  trackErrors(home);
  await home.goto(address);
  await home.getByRole("heading", {name: /Predict Failures Before They Happen/i}).waitFor();
  await noOverflow(home);
  await home.screenshot({path: artifacts + "/home-desktop.png"});
  await home.getByRole("button", {name: "Database", exact: true}).click();
  assert.equal(await home.getByRole("button", {name: "Database", exact: true}).getAttribute("aria-pressed"), "true");
  await home.getByRole("button", {name: "3D", exact: true}).click();
  const canvas = home.locator("[data-canvas] canvas");
  let mode = "3D";
  try {
    await canvas.waitFor({timeout: 6000});
  } catch {
    await home.getByText("3D is unavailable in this browser. The 2D explorer is available.").waitFor();
    assert.ok(await home.getByRole("button", {name: "Database", exact: true}).isVisible());
    mode = "2D fallback";
  }
  if (mode === "3D") {
    await home.getByRole("button", {name: "Rotate right"}).click();
    await home.getByRole("button", {name: "Zoom in"}).click();
    await home.locator("[data-canvas]").press("ArrowRight");
    assert.equal(await home.locator("[data-component-label]").textContent(), "ML model");
    await home.screenshot({path: artifacts + "/architecture-3d.png"});
    await home.getByRole("button", {name: "2D", exact: true}).click();
  }
  await home.getByRole("button", {name: "Use light theme"}).click();
  assert.equal(await home.locator("html").getAttribute("data-theme"), "light");
  await home.getByRole("button", {name: "Use dark theme"}).click();
  await signIn(home, "Admin");
  await home.locator("[data-counts-chart] canvas").waitFor();
  await noOverflow(home);
  await home.screenshot({path: artifacts + "/admin-desktop.png"});
  await home.getByRole("button", {name: "Search workspace"}).click();
  await home.getByRole("searchbox", {name: "Find a page"}).fill("live intelligence");
  await home.getByRole("dialog").getByRole("link", {name: "Live Intelligence Pipeline"}).click();
  await home.getByText("WebSocket connected").waitFor();
  assert.ok(await home.getByText("authentication.succeeded", {exact: true}).first().isVisible());
  await home.getByRole("button", {name: "Refresh", exact: true}).click();
  await home.locator("[data-refresh]:enabled").waitFor();
  // Verify Phase 4 interactive 20-node pipeline controls and views
  await home.getByText("Live pipeline WebSocket connected").waitFor();
  assert.equal(await home.locator("[data-pipeline-2d] .pipeline-node").count(), 20);
  await home.locator("[data-pipeline-2d] .pipeline-node").first().click();
  await home.getByRole("button", {name: "Disable Animations"}).click();
  assert.equal(await home.getByRole("button", {name: "Animations Disabled"}).getAttribute("aria-pressed"), "true");
  await home.getByRole("button", {name: "Replay", exact: true}).click();
  await home.getByText("Historical Replay Mode").waitFor();
  await home.getByRole("button", {name: "Live", exact: true}).click();
  await home.getByRole("button", {name: "3D", exact: true}).click();
  await home.waitForTimeout(300);
  await home.getByRole("button", {name: "2D", exact: true}).click();
  await noOverflow(home);
  await home.screenshot({path: artifacts + "/admin-pipeline-desktop.png"});
  // Verify Admin Phase 4 pages
  await home.goto(address + "/dashboard/admin/logs/");
  await noOverflow(home);
  await home.goto(address + "/dashboard/admin/decision-engine/");
  await noOverflow(home);
  await home.goto(address + "/dashboard/admin/performance/");
  await noOverflow(home);
  await home.getByRole("link", {name: "Home", exact: true}).click();
  await home.getByRole("link", {name: "Dashboard", exact: true}).click();
  await home.waitForURL("**/dashboard/admin/");
  await home.locator(".profile-menu summary").click();
  await home.locator(".profile-menu").getByRole("button", {name: "Logout", exact: true}).click();
  await home.waitForURL(address + "/");
  await desktop.close();

  const mobile = await browser.newContext({
    viewport: {width: 390, height: 844}, isMobile: true, hasTouch: true, colorScheme: "dark",
  });
  const phone = await mobile.newPage();
  trackErrors(phone);
  await phone.goto(address);
  await noOverflow(phone);
  assert.match(await phone.locator("h1").textContent(), /Failures Before/);
  await phone.screenshot({path: artifacts + "/home-mobile.png"});
  await phone.getByRole("button", {name: "Menu", exact: true}).click();
  await phone.getByRole("link", {name: "Login", exact: true}).click();
  await phone.getByRole("button", {name: "Show password"}).click();
  assert.equal(await phone.locator("#id_password").getAttribute("type"), "text");
  await phone.getByRole("button", {name: "Hide password"}).click();
  await signIn(phone, "User");
  await noOverflow(phone);
  await phone.screenshot({path: artifacts + "/user-mobile.png"});
  await phone.getByRole("button", {name: "Toggle sidebar"}).click();
  await phone.getByRole("link", {name: "My Devices", exact: true}).click();
  await phone.waitForURL("**/dashboard/user/devices/");
  await phone.goto(address + "/dashboard/user/system-health/");
  await noOverflow(phone);
  await phone.goto(address + "/dashboard/user/reports/");
  await noOverflow(phone);
  await phone.goto(address + "/dashboard/user/pipeline/");
  await noOverflow(phone);
  await phone.locator(".profile-menu summary").click();
  await phone.locator(".profile-menu").getByRole("button", {name: "Logout", exact: true}).click();
  await phone.waitForURL(address + "/");
  await mobile.close();
  assert.deepEqual(pageErrors, []);
  console.log("Browser checks passed at 1440×900 and 390×844. Architecture mode: " + mode + ".");
} finally {
  await browser.close();
}
