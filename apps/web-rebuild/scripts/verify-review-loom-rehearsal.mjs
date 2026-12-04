import { execSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { reviewOwnerCredentials } from "./review-env.mjs";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const outDir = path.join(repoRoot, "var", "review");
const base = process.env.ATLAS_REVIEW_WEB_URL ?? "http://127.0.0.1:3020";
const { email, password } = reviewOwnerCredentials();

mkdirSync(path.join(outDir, "screenshots"), { recursive: true });
execSync("uv run python -m app.scripts.prepare_review_recording", {
  cwd: path.join(repoRoot, "apps", "api"),
  stdio: "inherit",
});

const evidence = { steps: [], failed: [] };
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const nav = page.getByRole("navigation", { name: "Primary navigation" });

async function step(name, fn) {
  try {
    await fn();
    evidence.steps.push({ name, status: "ok" });
  } catch (error) {
    evidence.failed.push({ name, error: String(error) });
    writeFileSync(
      path.join(outDir, "loom-rehearsal-evidence.json"),
      JSON.stringify(evidence, null, 2),
    );
    await browser.close();
    throw error;
  }
}

try {
  await page.goto(`${base}/login`);
  await page.evaluate(() => {
    localStorage.setItem("atlas.rebuild.preferFlagship", "1");
  });
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await nav.waitFor({ timeout: 60_000 });

  await step("workspace Summit Lane", async () => {
    await page.getByText("Summit Lane Group", { exact: false }).first().waitFor({ timeout: 30_000 });
  });

  await step("Overview", async () => {
    await nav.getByRole("button", { name: "Overview" }).click();
    await page.getByRole("heading", { level: 1, name: /Good morning/ }).waitFor({ timeout: 30_000 });
  });

  await step("CRM", async () => {
    await nav.getByRole("button", { name: "CRM" }).click();
    await page.getByRole("heading", { level: 1 }).first().waitFor({ timeout: 30_000 });
  });

  await step("Inbox", async () => {
    await nav.getByRole("button", { name: "Inbox" }).click();
    await page.getByRole("heading", { level: 1, name: "Inbox" }).waitFor({ timeout: 30_000 });
  });

  await step("Knowledge", async () => {
    await nav.getByRole("button", { name: "Knowledge" }).click();
    await page.getByRole("heading", { level: 1, name: "Knowledge" }).waitFor({ timeout: 30_000 });
  });

  await step("Assistant", async () => {
    await nav.getByRole("button", { name: "Assistant" }).click();
    await page.getByText("ATLAS Assistant", { exact: true }).waitFor({ timeout: 30_000 });
  });

  await step("Approvals", async () => {
    await nav.getByRole("button", { name: "Approvals" }).click();
    await page.getByRole("heading", { level: 1, name: "Approvals" }).waitFor({ timeout: 30_000 });
  });

  await step("Workflows", async () => {
    await nav.getByRole("button", { name: "Workflows" }).click();
    await page.getByRole("heading", { level: 1, name: "Workflows" }).waitFor({ timeout: 30_000 });
  });

  await step("Agent Runs", async () => {
    await nav.getByRole("button", { name: "Agent Runs" }).click();
    await page.getByRole("heading", { level: 1, name: "Agent Runs" }).waitFor({ timeout: 30_000 });
  });

  await step("Intelligence", async () => {
    await nav.getByRole("button", { name: "Intelligence" }).click();
    await page.getByRole("heading", { level: 1, name: "Intelligence Center" }).waitFor({ timeout: 30_000 });
  });

  await step("Analytics", async () => {
    await nav.getByRole("button", { name: "Analytics" }).click();
    await page.getByRole("heading", { level: 1, name: "Analytics" }).waitFor({ timeout: 30_000 });
  });

  await step("Billing", async () => {
    await nav.getByRole("button", { name: "Billing" }).click();
    await page.getByRole("heading", { level: 1, name: "Billing" }).waitFor({ timeout: 30_000 });
  });

  await step("Integrations", async () => {
    await nav.getByRole("button", { name: "Integrations" }).click();
    await page.getByRole("heading", { level: 1, name: "Integrations" }).waitFor({ timeout: 30_000 });
  });

  await step("Settings", async () => {
    await nav.getByRole("button", { name: "Settings" }).click();
    await page.getByRole("heading", { level: 1, name: "Settings" }).waitFor({ timeout: 30_000 });
  });

  await page.screenshot({
    path: path.join(outDir, "screenshots", "loom-rehearsal-navigation.png"),
    fullPage: true,
  });

  writeFileSync(path.join(outDir, "loom-rehearsal-evidence.json"), JSON.stringify(evidence, null, 2));
  await browser.close();
  console.log(`loom_rehearsal_evidence=${path.join(outDir, "loom-rehearsal-evidence.json")}`);
} catch (error) {
  console.error(error);
  process.exit(1);
}