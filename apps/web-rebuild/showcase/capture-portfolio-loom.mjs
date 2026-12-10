// Loom walkthrough screenshots (1440×900, dark default) for docs/evidence/portfolio-loom.
import { spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "@playwright/test";

const here = path.dirname(fileURLToPath(import.meta.url));
const appDir = path.resolve(here, "..");
const repoRoot = path.resolve(appDir, "../..");
const pagesRoot = path.join(appDir, ".showcase", "pages-root");
const outDir = path.join(repoRoot, "docs", "evidence", "portfolio-loom");
const port = process.env.ATLAS_SHOWCASE_LOOM_PORT ?? "4181";
const remoteBase = process.env.ATLAS_SHOWCASE_REMOTE_BASE?.replace(/\/+$/, "");
const base = remoteBase ? `${remoteBase}/` : `http://127.0.0.1:${port}/ATLAS/`;

let server = null;
if (!remoteBase) {
  if (!fs.existsSync(pagesRoot)) {
    console.error("Missing pages-root. Run npm run build:showcase first.");
    process.exit(1);
  }
  server = spawn(`npx --yes serve "${pagesRoot.replace(/\\/g, "/")}" -l ${port}`, {
    shell: true,
    stdio: "ignore",
    detached: true,
  });
  server.unref();
}

const captures = [
  ["01-overview.png", "overview"],
  ["02-assistant-cold-chain.png", "assistant"],
  ["03-agent-run.png", "agent-runs"],
  ["04-automation-studio.png", "automation"],
  ["05-approvals.png", "approvals"],
  ["06-crm.png", "crm"],
  ["07-knowledge.png", "knowledge"],
  ["08-intelligence.png", "intelligence"],
];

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

async function nav(page, label) {
  const menu = page.getByRole("button", { name: "Open navigation" });
  if (await menu.isVisible().catch(() => false)) await menu.click();
  await page
    .getByRole("navigation", { name: "Primary navigation" })
    .getByRole("button", { name: label })
    .click();
  await page.waitForTimeout(700);
  await assertHealthy(page);
}

try {
  await waitForHttp(`${base}site/`);
  fs.mkdirSync(outDir, { recursive: true });

  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.addInitScript(() => {
    localStorage.setItem("atlas.theme", "dark");
    document.documentElement.dataset.theme = "dark";
    document.documentElement.style.colorScheme = "dark";
  });

  await page.goto(`${base}workspace/`);
  await page.getByRole("heading", { level: 1, name: /Good (morning|afternoon|evening)/ }).waitFor({ timeout: 45_000 });
  await assertHealthy(page);
  await page.screenshot({ path: path.join(outDir, captures[0][0]) });

  await nav(page, "Assistant");
  const historyToggle = page.locator("button.history-toggle");
  if (await historyToggle.isVisible().catch(() => false)) await historyToggle.click();
  await page.locator("button.history-open").filter({ hasText: /Cold-chain policy/i }).first().click();
  await page.getByText(/chilled bays with temperature logging/i).first().waitFor({ timeout: 20_000 });
  await page.waitForTimeout(600);
  await page.screenshot({ path: path.join(outDir, captures[1][0]) });

  await nav(page, "Agent Runs");
  await page.locator(".operations-drawer").waitFor({ timeout: 20_000 });
  await page.screenshot({ path: path.join(outDir, captures[2][0]) });
  await page.getByRole("complementary").getByRole("button", { name: "Close run details" }).click();
  await page.locator(".operations-drawer").waitFor({ state: "hidden", timeout: 10_000 });

  await nav(page, "Automation Studio");
  await page.getByRole("heading", { name: "Run monitor" }).waitFor({ timeout: 25_000 });
  await page.locator(".studio-run-row").first().click();
  await page.waitForTimeout(500);
  await page.screenshot({ path: path.join(outDir, captures[3][0]) });

  await nav(page, "Approvals");
  await page.getByRole("heading", { name: "Approvals" }).waitFor({ timeout: 15_000 });
  await page.screenshot({ path: path.join(outDir, captures[4][0]) });

  await nav(page, "CRM");
  await page.getByRole("heading", { name: "Companies" }).waitFor({ timeout: 15_000 });
  await page.screenshot({ path: path.join(outDir, captures[5][0]) });

  await nav(page, "Knowledge");
  await page.locator(".knowledge-row").first().click();
  await page.waitForTimeout(400);
  await page.screenshot({ path: path.join(outDir, captures[6][0]) });

  await nav(page, "Intelligence");
  await page.getByRole("heading", { name: "Intelligence" }).waitFor({ timeout: 15_000 });
  await page.screenshot({ path: path.join(outDir, captures[7][0]) });

  await browser.close();
  fs.writeFileSync(
    path.join(outDir, "manifest.json"),
    `${JSON.stringify({ captured_at: new Date().toISOString(), files: captures.map(([f]) => f) }, null, 2)}\n`,
  );
  console.log(`portfolio loom screenshots: ${outDir}`);
} finally {
  if (server?.pid) {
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