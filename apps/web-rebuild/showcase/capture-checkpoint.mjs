// Checkpoint captures: landing, assistant (populated), automation studio (readable graph).
import { execSync, spawn } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "@playwright/test";

const here = path.dirname(fileURLToPath(import.meta.url));
const appDir = path.resolve(here, "..");
const repoRoot = path.resolve(appDir, "../..");
const pagesRoot = path.join(appDir, ".showcase", "pages-root");
const outDir = path.join(repoRoot, "docs", "evidence", "checkpoint");
const portfolioAssistant = path.join(appDir, "public", "portfolio", "04-assistant.png");
const port = process.env.ATLAS_SHOWCASE_SERVE_PORT ?? "4179";
const base = `http://127.0.0.1:${port}/ATLAS/`;

if (!fs.existsSync(pagesRoot)) {
  console.error("Missing pages-root. Run npm run build:showcase first.");
  process.exit(1);
}

let server = null;

function stopServer() {
  if (!server?.pid) return;
  try {
    process.kill(-server.pid);
  } catch {
    // ignore
  }
  server = null;
}

function startServer() {
  stopServer();
  server = spawn(`npx --yes serve "${pagesRoot.replace(/\\/g, "/")}" -l ${port}`, {
    shell: true,
    stdio: "ignore",
    detached: true,
  });
  server.unref();
}

startServer();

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

async function assertInViewport(page, locator, label) {
  const viewport = page.viewportSize();
  if (!viewport) throw new Error("Missing viewport");
  const box = await locator.boundingBox();
  if (!box) throw new Error(`${label}: element missing`);
  const bottom = box.y + box.height;
  const right = box.x + box.width;
  if (box.y < -1 || box.x < -1 || bottom > viewport.height + 1 || right > viewport.width + 1) {
    throw new Error(`${label} outside viewport (${Math.round(box.x)},${Math.round(box.y)} ${Math.round(box.width)}x${Math.round(box.height)})`);
  }
}

async function assertLandingSans(page) {
  const family = await page.locator(".site-landing h1").evaluate((node) => getComputedStyle(node).fontFamily);
  if (!/Inter|Segoe UI|system-ui/i.test(family)) {
    throw new Error(`Landing hero font-family not sans-serif: ${family}`);
  }
}

async function assertSingleActiveNav(page, label) {
  const active = page.locator(".nav-item-active");
  await expectCount(active, 1, "sidebar active nav items");
  const text = (await active.innerText()).trim();
  if (!text.includes(label)) throw new Error(`Expected nav "${label}", got "${text}"`);
}

async function assertNavMatchesBreadcrumb(page) {
  const crumb = (await page.locator(".breadcrumbs strong").innerText()).trim();
  const activeText = (await page.locator(".nav-item-active span:not(.nav-count)").innerText()).trim();
  if (crumb !== activeText) {
    throw new Error(`Breadcrumb "${crumb}" does not match active nav "${activeText}"`);
  }
}

async function assertApprovalCounts(page) {
  const approvalsNav = page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: /^Approvals\b/ });
  const navCount = Number.parseInt(/\b(\d+)\b/.exec((await approvalsNav.innerText()).trim())?.[1] ?? "0", 10);
  const badgeText = await page.locator(".module-heading").getByText(/\d+ pending/).innerText();
  const pageCount = Number.parseInt(/(\d+)\s+pending/.exec(badgeText)?.[1] ?? "NaN", 10);
  if (Number.isNaN(pageCount)) throw new Error(`Could not parse approvals badge: ${badgeText}`);
  if (pageCount < 1) throw new Error(`Expected at least one pending approval on page, got ${pageCount}`);
  if (navCount !== pageCount) throw new Error(`Sidebar approvals count ${navCount} != page ${pageCount}`);
  const pendingRows = page.locator('.approvals-table .operations-row:not(.head)[data-approval-status="Pending"]');
  const rowCount = await pendingRows.count();
  if (rowCount !== pageCount) {
    throw new Error(`Visible pending approval rows ${rowCount} != canonical pending ${pageCount}`);
  }
}

async function expectCount(locator, count, label) {
  const n = await locator.count();
  if (n !== count) throw new Error(`${label}: expected ${count}, got ${n}`);
}

async function assertHealthy(page) {
  const missText = await page.getByText(/No showcase fixture/i).count();
  if (missText > 0) throw new Error("Fixture miss visible in DOM");
  const misses = await page.evaluate(() => globalThis.window.__ATLAS_SHOWCASE_UNRESOLVED__ ?? []);
  if (misses.length) throw new Error(`Unresolved fixtures: ${misses.join(", ")}`);
}

async function assertStudioGraphReadable(page) {
  const main = page.locator(".automation-studio-main");
  const canvas = page.locator(".studio-canvas");
  const mainBox = await main.boundingBox();
  const canvasBox = await canvas.boundingBox();
  if (!mainBox || !canvasBox) throw new Error("Studio layout boxes missing");
  if (canvasBox.width < mainBox.width * 0.62) {
    throw new Error(`Canvas too narrow (${Math.round(canvasBox.width)}px vs main ${Math.round(mainBox.width)}px)`);
  }
  const nodes = page.locator(".studio-node");
  const count = await nodes.count();
  if (!count) throw new Error("Studio graph has no nodes");
  const viewport = page.viewportSize();
  if (!viewport) throw new Error("Missing viewport");
  for (let index = 0; index < count; index += 1) {
    const node = nodes.nth(index);
    if (!(await node.isVisible())) throw new Error(`Studio node ${index} not visible`);
    const title = await node.locator("strong").innerText();
    if (title.length < 3) throw new Error("Studio node title unreadable");
    const metrics = await node.locator("strong").evaluate((el) => {
      const rect = el.getBoundingClientRect();
      const parent = el.closest(".react-flow__node");
      const transform = parent ? getComputedStyle(parent).transform : "none";
      return { height: rect.height, width: rect.width, fontSize: Number.parseFloat(getComputedStyle(el).fontSize), transform };
    });
    if (metrics.height < 14 || metrics.width < 48) {
      throw new Error(`Studio node ${index} title too small after layout (${metrics.width}x${metrics.height})`);
    }
    if (metrics.fontSize < 13.5) throw new Error(`Studio node title CSS too small (${metrics.fontSize}px)`);
    const box = await node.boundingBox();
    if (!box) throw new Error(`Studio node ${index} missing layout box`);
    const margin = 6;
    if (box.x < canvasBox.x - margin || box.x + box.width > canvasBox.x + canvasBox.width + margin) {
      throw new Error(`Studio node ${index} clipped horizontally`);
    }
    if (box.y + box.height > viewport.height - 8) throw new Error(`Studio node ${index} below viewport`);
  }
}

async function blurNavHover(page) {
  await page.mouse.move(8, 8);
  await page.locator(".breadcrumbs").hover({ force: true });
}

try {
  await waitForHttp(`${base}site/`);
  fs.mkdirSync(outDir, { recursive: true });

  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });

  await page.goto(`${base}site/`);
  await page.getByRole("button", { name: "Open interactive showcase" }).first().click();
  await page.getByRole("heading", { level: 1, name: /Good (morning|afternoon|evening)/ }).waitFor({ timeout: 45_000 });
  await assertHealthy(page);

  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Assistant" }).click();
  await page.getByText(/cold-chain|Cold-chain policy/i).first().waitFor({ timeout: 20_000 });
  await page.getByText(/consultation policy/i).count().then((n) => {
    if (n > 0) throw new Error("Wrong consultation-policy answer visible in assistant");
  });
  await expectColdChainAnswer(page);
  await assertSingleActiveNav(page, "Assistant");
  await assertInViewport(page, page.locator(".assistant-composer"), "Assistant composer");
  await assertInViewport(page, page.locator(".assistant-capability-trigger"), "Capability prompt control");
  await assertInViewport(page, page.getByRole("button", { name: "Send question" }), "Send control");
  await assertHealthy(page);
  await page.screenshot({ path: path.join(outDir, "02-assistant-recorded-1440x900.png") });

  fs.copyFileSync(path.join(outDir, "02-assistant-recorded-1440x900.png"), portfolioAssistant);
  execSync("npm run build:showcase", { cwd: appDir, stdio: "inherit" });
  startServer();
  await waitForHttp(`${base}site/`);

  await page.goto(`${base}site/`);
  await page.getByRole("heading", { level: 1, name: /AI agents for business operations/ }).waitFor();
  await page.getByAltText(/assistant answering/i).waitFor();
  await assertLandingSans(page);
  await assertHealthy(page);
  await page.screenshot({ path: path.join(outDir, "01-landing-1440x900.png") });

  await page.goto(`${base}site/`);
  await page.getByRole("button", { name: "Open interactive showcase" }).first().click();
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Automation Studio" }).click();
  await page.getByRole("heading", { name: "Run monitor" }).waitFor({ timeout: 20_000 });
  await page.locator(".studio-node strong").first().waitFor({ timeout: 20_000 });
  await page.locator(".studio-canvas-actions").getByRole("button", { name: "Fit view" }).click();
  await page.waitForTimeout(900);
  await page.locator(".studio-canvas-actions").getByRole("button", { name: "Fit view" }).click();
  await page.waitForTimeout(500);
  await assertHealthy(page);
  await assertStudioGraphReadable(page);
  await assertInViewport(page, page.locator(".studio-canvas-actions").getByRole("button", { name: "Fit view" }), "Fit view control");
  await assertInViewport(page, page.locator(".react-flow__controls"), "Canvas zoom controls");
  await assertSingleActiveNav(page, "Automation Studio");
  await assertNavMatchesBreadcrumb(page);
  await blurNavHover(page);
  await page.screenshot({ path: path.join(outDir, "03-automation-studio-1440x900.png") });

  const modules = [
    ["CRM", "Companies", "04-crm-1440x900.png"],
    ["Knowledge", "Knowledge", "05-knowledge-1440x900.png"],
    ["Approvals", "Approvals", "06-approvals-1440x900.png"],
    ["Intelligence", "Intelligence", "07-intelligence-1440x900.png"],
    ["Agent Runs", "Agent Runs", "08-agent-runs-1440x900.png"],
  ];
  for (const [nav, heading, file] of modules) {
    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: nav }).click();
    await page.getByRole("heading", { level: 1, name: heading }).waitFor({ timeout: 20_000 });
    await assertHealthy(page);
    await assertSingleActiveNav(page, nav);
    await assertNavMatchesBreadcrumb(page);
    if (nav === "Approvals") await assertApprovalCounts(page);
    if (nav === "Agent Runs") {
      await page.locator(".run-drawer").waitFor({ timeout: 20_000 });
      await page.getByRole("heading", { name: "Execution timeline" }).waitFor();
    }
    await blurNavHover(page);
    await page.screenshot({ path: path.join(outDir, file) });
  }

  await page.goto(`${base}case-study/`);
  await page.getByRole("heading", { level: 1, name: /Summit Lane Logistics/i }).waitFor({ timeout: 20_000 });
  await page.screenshot({ path: path.join(outDir, "09-case-study-1440x900.png") });

  const mobile = await browser.newPage({ viewport: { width: 390, height: 844 } });
  await mobile.goto(`${base}site/`);
  await mobile.getByRole("button", { name: "Open interactive showcase" }).first().click();
  await mobile.getByRole("button", { name: "Open navigation" }).click();
  await mobile.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Automation Studio" }).click();
  await mobile.getByRole("tab", { name: "Canvas" }).waitFor({ timeout: 25_000 });
  await mobile.locator(".studio-node strong").first().waitFor({ timeout: 25_000 });
  const mobileCanvas = await mobile.locator(".studio-canvas").boundingBox();
  if (!mobileCanvas || mobileCanvas.height < 180) throw new Error("Mobile studio canvas not visible");
  await mobile.screenshot({ path: path.join(outDir, "03-automation-studio-390x844.png") });
  await mobile.getByRole("tab", { name: "Runs" }).click();
  await mobile.getByRole("heading", { name: "Run monitor" }).waitFor();
  await mobile.screenshot({ path: path.join(outDir, "03-automation-studio-runs-390x844.png") });
  await mobile.getByRole("button", { name: "Open navigation" }).click();
  await mobile.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Approvals" }).click();
  await mobile.getByRole("heading", { level: 1, name: "Approvals" }).waitFor();
  await mobile.screenshot({ path: path.join(outDir, "06-approvals-390x844.png") });

  await browser.close();
  console.log(`Checkpoint screenshots written to ${outDir}`);
} catch (error) {
  console.error(error);
  process.exit(1);
} finally {
  stopServer();
}

async function expectColdChainAnswer(page) {
  await page.getByText(/chilled bays with temperature logging/i).first().waitFor({ timeout: 25_000 });
  await page.getByText(/temperature logging/i).nth(1).waitFor({ timeout: 25_000 });
  await page.getByText(/Warehouse service overview/i).first().waitFor({ timeout: 25_000 });
  await page.locator('.turn-assistant, article[aria-label="ATLAS Assistant"]').first().waitFor({ timeout: 25_000 });
}