import { mkdirSync, copyFileSync, existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { reviewOwnerCredentials } from "./review-env.mjs";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const outDir = path.join(repoRoot, "var", "review", "screenshots");
const base = process.env.ATLAS_REVIEW_WEB_URL ?? "http://127.0.0.1:3020";
const { email, password } = reviewOwnerCredentials();

mkdirSync(outDir, { recursive: true });

for (const name of ["settings.png", "settings-dark.png"]) {
  const source = path.join(outDir, name);
  const target = path.join(outDir, name.replace(".png", "-before.png"));
  if (existsSync(source) && !existsSync(target)) copyFileSync(source, target);
}

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const nav = page.getByRole("navigation", { name: "Primary navigation" });

await page.goto(`${base}/login`);
await page.getByLabel("Email address").fill(email);
await page.getByLabel("Password").fill(password);
await page.getByRole("button", { name: "Sign in", exact: true }).click();
await nav.waitFor({ timeout: 60_000 });

// Prefer Summit Lane Group when the org switcher is present.
const switcher = page.getByRole("button", { name: /Organization|Summit|workspace/i }).first();
if (await switcher.count()) {
  await switcher.click().catch(() => undefined);
  const summit = page.getByRole("button", { name: /Summit Lane Group/i });
  if (await summit.count()) await summit.click();
}

await nav.getByRole("button", { name: "Integrations" }).click();
await page.getByRole("heading", { level: 1, name: "Integrations" }).waitFor({ timeout: 60_000 });
await page.getByText(/Language model|Email|Embeddings/i).first().waitFor({ timeout: 60_000 });
await page.waitForTimeout(800);
await page.screenshot({ path: path.join(outDir, "integrations-after.png"), fullPage: true });

await page.getByRole("button", { name: /Language model/i }).click();
await page.getByRole("heading", { level: 2, name: "Language model" }).waitFor({ timeout: 30_000 });
await page.waitForTimeout(400);
await page.screenshot({ path: path.join(outDir, "integrations-llm-drawer.png"), fullPage: true });
await page.getByRole("button", { name: "Close integration settings" }).first().click().catch(() => undefined);

await nav.getByRole("button", { name: "Settings" }).click();
await page.getByRole("heading", { level: 1, name: "Settings" }).waitFor({ timeout: 60_000 });
const settingsNav = page.getByRole("navigation", { name: "Settings sections" });
await settingsNav.getByRole("button", { name: "General", exact: true }).click();
await page.waitForTimeout(500);
await page.screenshot({ path: path.join(outDir, "settings-after.png"), fullPage: true });

await settingsNav.getByRole("button", { name: "Business configuration", exact: true }).click();
await page.waitForTimeout(400);
await page.screenshot({ path: path.join(outDir, "settings-business.png"), fullPage: true });

await settingsNav.getByRole("button", { name: "Appearance", exact: true }).click();
const dark = page.getByRole("button", { name: "Dark", exact: true });
if (await dark.count()) await dark.click();
await page.waitForTimeout(400);
await page.screenshot({ path: path.join(outDir, "settings-dark-after.png"), fullPage: true });

await browser.close();
console.log(`screenshots=${outDir}`);
