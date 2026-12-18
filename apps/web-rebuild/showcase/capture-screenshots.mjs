// Capture key showcase routes and workspace modules for engineering evidence.
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium, devices } from "@playwright/test";

const here = path.dirname(fileURLToPath(import.meta.url));
const appDir = path.resolve(here, "..");
const repoRoot = path.resolve(appDir, "../..");
const pagesRoot = path.join(appDir, ".showcase", "pages-root");
const evidenceDir = path.join(repoRoot, "docs", "evidence", "showcase-screenshots");
const portfolioDir = path.join(appDir, "public", "portfolio");
const port = process.env.ATLAS_SHOWCASE_SERVE_PORT ?? "4177";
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

const portfolioMap = [
  { nav: "Overview", file: "01-overview.png" },
  { nav: "CRM", file: "02-crm.png" },
  { nav: "Inbox", file: "03-inbox.png" },
  { nav: "Assistant", file: "04-assistant.png" },
  { nav: "Knowledge", file: "05-knowledge.png" },
  { nav: "Approvals", file: "06-approvals.png" },
  { nav: "Automation Studio", file: "07-automation-studio.png" },
  { nav: "Agent Runs", file: "08-agent-runs.png" },
  { nav: "Analytics", file: "09-analytics.png" },
  { nav: "Integrations", file: "10-integrations.png" },
];

try {
  await waitForHttp(base + "site/");
  fs.mkdirSync(evidenceDir, { recursive: true });
  fs.mkdirSync(portfolioDir, { recursive: true });

  const desktop = await chromium.launch();
  const page = await desktop.newPage({ viewport: { width: 1280, height: 800 } });
  for (const route of [
    { name: "site-landing", path: "site/" },
    { name: "demo-page", path: "demo/" },
    { name: "case-study", path: "case-study/" },
    { name: "workspace-overview", path: "workspace/" },
  ]) {
    await page.goto(base + route.path);
    await page.waitForTimeout(800);
    await page.screenshot({ path: path.join(evidenceDir, `${route.name}.png`), fullPage: true });
  }

  await page.goto(base + "site/");
  await page.getByRole("button", { name: "Open interactive showcase" }).first().click();
  await page.getByRole("heading", { level: 1, name: "Overview" }).waitFor({
    timeout: 30_000,
  });
  async function dismissBlockingOverlays() {
    for (const label of ["Close run details", "Close details"]) {
      const close = page.getByRole("button", { name: label });
      if (await close.isVisible().catch(() => false)) {
        await close.click();
        await page.waitForTimeout(250);
      }
    }
    const backdrop = page.locator("button.drawer-backdrop");
    if (await backdrop.isVisible().catch(() => false)) {
      await backdrop.click();
      await page.waitForTimeout(250);
    }
  }

  for (const shot of portfolioMap) {
    await dismissBlockingOverlays();
    await page
      .getByRole("navigation", { name: "Primary navigation" })
      .getByRole("button", { name: shot.nav })
      .click();
    await page.waitForTimeout(700);
    await page.screenshot({ path: path.join(portfolioDir, shot.file), fullPage: false });
    await page.screenshot({
      path: path.join(evidenceDir, `workspace-${shot.nav.toLowerCase().replace(/\s+/g, "-")}.png`),
      fullPage: false,
    });
  }

  const iphone = devices["iPhone 13"];
  const mobile = await desktop.newPage({ ...iphone });
  await mobile.goto(base + "site/");
  await mobile.screenshot({ path: path.join(evidenceDir, "site-mobile.png"), fullPage: true });
  await mobile.goto(base + "workspace/");
  await mobile.waitForTimeout(1000);
  await mobile.screenshot({ path: path.join(portfolioDir, "11-overview-mobile.png"), fullPage: false });

  await desktop.close();
  console.log(`screenshots: ${evidenceDir}`);
  console.log(`portfolio refreshed: ${portfolioDir}`);
} finally {
  if (server.pid) {
    try {
      process.kill(-server.pid);
    } catch {
      try {
        process.kill(server.pid);
      } catch {
        // serve may already have exited
      }
    }
  }
}