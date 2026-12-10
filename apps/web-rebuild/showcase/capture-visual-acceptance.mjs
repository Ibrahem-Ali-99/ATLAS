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

async function openWorkspace(page) {
  await page.goto(`${base}site/`);
  await page.getByRole("button", { name: "Open interactive showcase" }).first().click();
  await page.getByRole("heading", { level: 1, name: /Good (morning|afternoon|evening)/ }).waitFor({
    timeout: 45_000,
  });
}

async function ensureNavVisible(page) {
  const menu = page.getByRole("button", { name: "Open navigation" });
  if (await menu.isVisible().catch(() => false)) {
    await menu.click();
    await page.waitForTimeout(300);
  }
}

async function nav(page, label) {
  await ensureNavVisible(page);
  const btn = page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: label });
  await btn.scrollIntoViewIfNeeded();
  await btn.click();
  await page.waitForTimeout(600);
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
    await page.goto(`${base}site/`);
    await page.waitForTimeout(500);
    shots.push(await shot(page, dir, "01-landing", { fullPage: tag === "mobile" }));

    await page.goto(`${base}case-study/`);
    await page.waitForTimeout(500);
    shots.push(await shot(page, dir, "11-case-study", { fullPage: tag === "mobile" }));

    await openWorkspace(page);
    shots.push(await shot(page, dir, "02-workspace-overview"));

    await nav(page, "Assistant");
    await page.getByRole("button", { name: /cold-chain handling/i }).click();
    await page.waitForTimeout(2500);
    shots.push(await shot(page, dir, "03-assistant-recorded"));

    await nav(page, "Agent Runs");
    await page.getByRole("button").filter({ hasText: /awaiting approval|completed|running/i }).first().click();
    await page.waitForTimeout(500);
    shots.push(await shot(page, dir, "04-agent-execution"));
    await page.getByRole("complementary").getByRole("button", { name: "Close run details" }).click();

    await nav(page, "Automation Studio");
    await page.getByRole("heading", { name: "Run monitor" }).waitFor({ timeout: 20_000 });
    const runRow = page.locator(".studio-run-row").first();
    if (await runRow.isVisible()) await runRow.click();
    await page.waitForTimeout(400);
    shots.push(await shot(page, dir, "05-automation-studio-canvas"));
    if (await page.locator(".studio-step-list .studio-step-row").first().isVisible()) {
      await page.locator(".studio-step-list .studio-step-row").first().click();
      await page.waitForTimeout(300);
    }
    shots.push(await shot(page, dir, "06-workflow-run-detail"));

    await nav(page, "Approvals");
    await page.waitForTimeout(400);
    shots.push(await shot(page, dir, "07-approvals"));

    await nav(page, "CRM");
    await page.waitForTimeout(400);
    shots.push(await shot(page, dir, "08-crm"));

    await nav(page, "Knowledge");
    await page.locator(".knowledge-row").first().click({ timeout: 8000 }).catch(() => undefined);
    await page.waitForTimeout(400);
    shots.push(await shot(page, dir, "09-knowledge"));

    await nav(page, "Intelligence");
    await page.waitForTimeout(400);
    shots.push(await shot(page, dir, "10-intelligence"));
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