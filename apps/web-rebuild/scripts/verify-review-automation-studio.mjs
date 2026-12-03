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

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const nav = page.getByRole("navigation", { name: "Primary navigation" });

await page.goto(`${base}/login`);
await page.getByLabel("Email address").fill(email);
await page.getByLabel("Password").fill(password);
await page.getByRole("button", { name: "Sign in", exact: true }).click();
await nav.waitFor({ timeout: 60_000 });

await nav.getByRole("button", { name: "Workflows" }).click();
await page.getByRole("button", { name: "Open Automation Studio" }).click();
await page.getByRole("button", { name: "New from template" }).click();
await page.getByLabel("Search templates").fill("scheduled");
await page.getByRole("button", { name: /Scheduled pipeline review/ }).click();
await page.getByRole("button", { name: "Create workflow" }).click();
await page.getByRole("heading", { level: 2, name: "Node registry" }).waitFor({ timeout: 60_000 });
await page.getByRole("button", { name: "Publish" }).click();
await page
  .getByText("Immutable version published", { exact: false })
  .first()
  .waitFor({ timeout: 30_000 });
const activate = page.getByRole("button", { name: "Activate", exact: true });
await activate.waitFor({ state: "visible", timeout: 30_000 });
let enabled = false;
for (let attempt = 0; attempt < 30; attempt += 1) {
  enabled = await activate.isEnabled();
  if (enabled) break;
  await page.waitForTimeout(1_000);
}
if (!enabled) {
  throw new Error("Activate remained disabled after publish");
}
await activate.click();
const statusBadge = page.locator(".studio-toolbar-status").getByText(/^active$/i);
await statusBadge.waitFor({ timeout: 60_000 });
await page.getByRole("button", { name: "Run now" }).click();
await page.getByText("succeeded", { exact: true }).last().waitFor({ timeout: 90_000 });

await page.screenshot({
  path: path.join(outDir, "screenshots", "automation-studio-run.png"),
  fullPage: true,
});

const evidence = { workflow: "Scheduled pipeline review", outcome: "succeeded" };
writeFileSync(
  path.join(outDir, "automation-studio-evidence.json"),
  JSON.stringify(evidence, null, 2),
  "utf-8",
);
await browser.close();
console.log(`automation_evidence=${path.join(outDir, "automation-studio-evidence.json")}`);