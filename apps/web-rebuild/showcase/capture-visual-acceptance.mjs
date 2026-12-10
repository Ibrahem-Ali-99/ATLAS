// Final visual acceptance captures at 1440×900 (desktop) and 390×844 (mobile).
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "@playwright/test";

const here = path.dirname(fileURLToPath(import.meta.url));
const appDir = path.resolve(here, "..");
const repoRoot = path.resolve(appDir, "../..");
const pagesRoot = path.join(appDir, ".showcase", "pages-root");
const outDir = path.join(repoRoot, "docs", "evidence", "visual-acceptance");
const desktopDir = path.join(outDir, "desktop-1440x900");
const mobileDir = path.join(outDir, "mobile-390x844");
const port = process.env.ATLAS_SHOWCASE_SERVE_PORT ?? "4178";
const base = `http://127.0.0.1:${port}/ATLAS/`;

if (!fs.existsSync(pagesRoot)) {
  console.error("Missing pages-root. Run npm run build:showcase first.");
  process.exit(1);
}

const server = spawn(`npx --yes serve "${pagesRoot.replace(/\\/g, "/")}" -l ${port}`, {
  shell: true,
  stdio: "ignore",
  detached: true,
});
server.unref();

async function waitForHttp(url, attempts = 40) {
  for (let left = attempts; left > 0; left -= 1) {
    try {
      const response = await fetch(url);
      if (response.ok) return;
    } catch {
      // retry
    }
    await new Promise((resolve) => setTimeout(resolve, 500));
  }
  throw new Error(`Server did not start at ${url}`);
}

async function assertHealthy(page) {
  const missText = await page.getByText(/No showcase fixture/i).count();
  if (missText > 0) throw new Error("Fixture miss visible in DOM");
  const misses = await page.evaluate(() => globalThis.window.__ATLAS_SHOWCASE_UNRESOLVED__ ?? []);
  if (misses.length) throw new Error(`Unresolved fixtures: ${misses.join(", ")}`);
}

function trackConsoleErrors(page) {
  const errors = [];
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  return errors;
}

function assertNoConsoleErrors(errors, route) {
  const filtered = errors.filter((line) => !line.includes("favicon") && !line.includes("404"));
  if (filtered.length) throw new Error(`Console errors on ${route}: ${filtered.join(" | ")}`);
}

async function openWorkspace(page) {
  await page.goto(`${base}site/`);
  await page.getByRole("button", { name: "Open interactive showcase" }).first().click();
  await page.getByRole("heading", { level: 1, name: /Good (morning|afternoon|evening)/ }).waitFor({
    timeout: 45_000,
  });
  await assertHealthy(page);
}

async function ensureNavVisible(page) {
  const menu = page.getByRole("button", { name: "Open navigation" });
  if (await menu.isVisible().catch(() => false)) {
    await menu.click();
    await page.waitForTimeout(300);
  }
}

async function dismissOverlays(page) {
  for (const label of ["Close run details", "Close conversation history", "Close context"]) {
    const button = page.getByRole("button", { name: label });
    if (await button.isVisible().catch(() => false)) {
      await button.click({ force: true });
      await page.waitForTimeout(200);
    }
  }
}

async function nav(page, label) {
  await dismissOverlays(page);
  await ensureNavVisible(page);
  const btn = page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: label });
  await btn.scrollIntoViewIfNeeded();
  await btn.click();
  await page.waitForTimeout(600);
  await assertHealthy(page);
}

async function openAssistantThread(page, titlePattern) {
  await nav(page, "Assistant");
  const historyToggle = page.locator("button.history-toggle");
  if (await historyToggle.isVisible().catch(() => false)) {
    await historyToggle.click();
    await page.waitForTimeout(500);
  }
  const thread = page.locator("button.history-open").filter({ hasText: titlePattern });
  await thread.first().waitFor({ state: "visible", timeout: 20_000 });
  await thread.first().click();
  await page.getByText(/chilled bays with temperature logging/i).first().waitFor({ timeout: 20_000 });
  await page.waitForTimeout(800);
}

async function ensureRunMonitorVisible(page) {
  const heading = page.getByRole("heading", { name: "Run monitor" });
  for (let attempt = 0; attempt < 4; attempt += 1) {
    if (await heading.isVisible().catch(() => false)) return;
    const runsTab = page.getByRole("tab", { name: "Runs" });
    if (await runsTab.isVisible().catch(() => false)) {
      await runsTab.click();
    } else {
      const expand = page.getByRole("button", { name: /Run monitor/i });
      if (await expand.isVisible().catch(() => false)) await expand.click();
    }
    await page.waitForTimeout(500);
  }
  await heading.waitFor({ state: "visible", timeout: 25_000 });
}

async function captureAutomationStudio(page, dir, tag) {
  await dismissOverlays(page);
  await nav(page, "Automation Studio");
  await page.getByRole("heading", { name: "Visual workflow builder" }).waitFor({ timeout: 25_000 });
  await page.locator(".studio-node strong").first().waitFor({ timeout: 25_000 });

  const runsTab = page.getByRole("tab", { name: "Runs" });
  const canvasTab = page.getByRole("tab", { name: "Canvas" });
  const mobileTabs = tag === "mobile" && (await runsTab.isVisible().catch(() => false));

  if (mobileTabs) {
    await canvasTab.click();
    await page.waitForTimeout(600);
    await page.locator('.studio-workspace[data-mobile-panel="canvas"] .studio-node strong').first().waitFor({
      timeout: 20_000,
    });
  }

  const canvasShot = await shot(page, dir, "05-automation-studio-canvas");

  if (mobileTabs) {
    await runsTab.click();
    await page.waitForTimeout(600);
    await page
      .locator('.studio-workspace[data-mobile-panel="runs"]')
      .waitFor({ state: "visible", timeout: 25_000 });
  }
  await ensureRunMonitorVisible(page);

  await page.locator(".studio-run-row").first().waitFor({ state: "visible", timeout: 20_000 });
  if (!(await page.locator(".studio-run-detail").isVisible().catch(() => false))) {
    await page.locator(".studio-run-row").first().click();
    await page.waitForTimeout(500);
  }
  const firstStep = page.locator(".studio-step-list .studio-step-row").first();
  if (await firstStep.isVisible().catch(() => false)) {
    await firstStep.click();
    await page.waitForTimeout(300);
  }
  const detailShot = await shot(page, dir, "06-workflow-run-detail");
  return [canvasShot, detailShot];
}

async function shot(page, dir, name, opts = {}) {
  const file = path.join(dir, `${name}.png`);
  await page.screenshot({ path: file, fullPage: opts.fullPage ?? false });
  return file;
}

const shots = [];

try {
  await waitForHttp(`${base}site/`);
  for (const dir of [desktopDir, mobileDir]) fs.mkdirSync(dir, { recursive: true });

  const browser = await chromium.launch();
  const desktop = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  const mobilePage = await browser.newPage({ viewport: { width: 390, height: 844 } });

  for (const [page, dir, tag] of [
    [desktop, desktopDir, "desktop"],
    [mobilePage, mobileDir, "mobile"],
  ]) {
    const consoleErrors = trackConsoleErrors(page);

    await page.goto(`${base}site/`);
    await page.waitForTimeout(500);
    shots.push(await shot(page, dir, "01-landing", { fullPage: tag === "mobile" }));
    assertNoConsoleErrors(consoleErrors.splice(0, consoleErrors.length), `${tag} landing`);

    await page.goto(`${base}case-study/`);
    await page.waitForTimeout(500);
    shots.push(await shot(page, dir, "11-case-study", { fullPage: tag === "mobile" }));
    assertNoConsoleErrors(consoleErrors.splice(0, consoleErrors.length), `${tag} case-study`);

    await openWorkspace(page);
    shots.push(await shot(page, dir, "02-workspace-overview"));
    assertNoConsoleErrors(consoleErrors.splice(0, consoleErrors.length), `${tag} workspace`);

    await openAssistantThread(page, /Cold-chain policy/i);
    shots.push(await shot(page, dir, "03-assistant-recorded"));

    await nav(page, "Agent Runs");
    await page.getByRole("heading", { name: "Agent Runs" }).waitFor({ timeout: 20_000 });
    await page.locator(".operations-drawer").waitFor({ timeout: 20_000 });
    await page.waitForTimeout(500);
    shots.push(await shot(page, dir, "04-agent-execution"));
    await page.locator(".operations-drawer .drawer-header").getByRole("button", { name: "Close run details" }).click();
    await page.locator(".operations-drawer").waitFor({ state: "hidden", timeout: 10_000 });

    shots.push(...(await captureAutomationStudio(page, dir, tag)));

    await nav(page, "Approvals");
    await page.getByRole("heading", { name: "Approvals" }).waitFor({ timeout: 15_000 });
    await page.waitForTimeout(400);
    shots.push(await shot(page, dir, "07-approvals"));

    await nav(page, "CRM");
    await page.getByRole("heading", { name: "Companies" }).waitFor({ timeout: 15_000 });
    await page.waitForTimeout(400);
    shots.push(await shot(page, dir, "08-crm"));

    await nav(page, "Knowledge");
    await page.locator(".knowledge-row").first().waitFor({ timeout: 15_000 });
    await page.locator(".knowledge-row").first().click();
    await page.waitForTimeout(400);
    shots.push(await shot(page, dir, "09-knowledge"));

    await nav(page, "Intelligence");
    await page.getByRole("heading", { name: "Intelligence" }).waitFor({ timeout: 15_000 });
    await page.waitForTimeout(400);
    shots.push(await shot(page, dir, "10-intelligence"));

    await nav(page, "Monitoring");
    await page.getByRole("heading", { name: "Monitoring" }).waitFor({ timeout: 15_000 });
    await page.waitForTimeout(400);
    shots.push(await shot(page, dir, "12-monitoring"));

    assertNoConsoleErrors(consoleErrors, `${tag} workspace modules`);
  }

  await browser.close();

  const manifest = {
    captured_at: new Date().toISOString(),
    desktop: desktopDir,
    mobile: mobileDir,
    files: shots.map((f) => path.relative(repoRoot, f)),
  };
  fs.writeFileSync(path.join(outDir, "manifest.json"), `${JSON.stringify(manifest, null, 2)}\n`);

  const labels = [
    "01-landing",
    "02-workspace-overview",
    "03-assistant-recorded",
    "04-agent-execution",
    "05-automation-studio-canvas",
    "06-workflow-run-detail",
    "07-approvals",
    "08-crm",
    "09-knowledge",
    "10-intelligence",
    "11-case-study",
    "12-monitoring",
  ];
  const cells = labels
    .map((name) => {
      const desktop = `desktop-1440x900/${name}.png`;
      const mobile = `mobile-390x844/${name}.png`;
      return `<section class="sheet-row"><h2>${name.replace(/-/g, " ")}</h2><div class="pair"><figure><img src="${desktop}" alt="Desktop ${name}" loading="lazy" /><figcaption>Desktop 1440×900</figcaption></figure><figure><img src="${mobile}" alt="Mobile ${name}" loading="lazy" /><figcaption>Mobile 390×844</figcaption></figure></div></section>`;
    })
    .join("\n");
  fs.writeFileSync(
    path.join(outDir, "contact-sheet.html"),
    `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8" /><title>ATLAS showcase visual contact sheet</title>
<style>body{font-family:system-ui,sans-serif;margin:24px;background:#f7f8fa;color:#17191d}h1{margin:0 0 8px}.pair{display:grid;grid-template-columns:1fr 1fr;gap:16px}img{max-width:100%;border:1px solid #e3e6ea;border-radius:8px;background:#fff}.sheet-row{margin:28px 0;padding-bottom:24px;border-bottom:1px solid #e3e6ea}figcaption{font-size:12px;color:#58626e;margin-top:6px}</style></head>
<body><h1>ATLAS showcase — visual acceptance</h1><p>Captured ${manifest.captured_at}. Open individual PNGs in <code>desktop-1440x900/</code> and <code>mobile-390x844/</code> for full resolution.</p>
${cells}</body></html>`,
  );
  console.log(`visual acceptance: ${outDir}`);
} finally {
  if (server.pid) {
    try {
      process.kill(-server.pid);
    } catch {
      try {
        process.kill(server.pid);
      } catch {
        // ignore
      }
    }
  }
}