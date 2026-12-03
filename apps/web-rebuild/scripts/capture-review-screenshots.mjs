import { mkdirSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { reviewOwnerCredentials } from "./review-env.mjs";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const outDir = path.join(repoRoot, "var", "review", "screenshots");
const base = process.env.ATLAS_REVIEW_WEB_URL ?? "http://127.0.0.1:3020";

const { email, password } = reviewOwnerCredentials();

mkdirSync(outDir, { recursive: true });

const views = [
  { name: "dashboard", button: "Overview", wait: /Good (morning|afternoon|evening)/i },
  { name: "inbox", button: "Inbox", wait: /Inbox/i },
  { name: "intelligence", button: "Intelligence", wait: /Intelligence/i },
  { name: "automation", button: "Workflows", wait: /Workflow/i },
  { name: "settings", button: "Settings", wait: /Settings/i },
];

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
const nav = page.getByRole("navigation", { name: "Primary navigation" });

await page.goto(`${base}/login`);
await page.getByLabel("Email address").fill(email);
await page.getByLabel("Password").fill(password);
await page.getByRole("button", { name: "Sign in", exact: true }).click();
await nav.waitFor({ timeout: 60_000 });

for (const view of views) {
  await nav.getByRole("button", { name: view.button }).click();
  await page.getByText(view.wait).first().waitFor({ timeout: 60_000 });
  await page.screenshot({ path: path.join(outDir, `${view.name}.png`), fullPage: true });
}

if (await nav.getByRole("button", { name: "Platform" }).count()) {
  await nav.getByRole("button", { name: "Platform" }).click();
  await page.getByRole("heading", { level: 1, name: /Platform/i }).waitFor({ timeout: 60_000 });
  await page.screenshot({ path: path.join(outDir, "platform.png"), fullPage: true });
}

await nav.getByRole("button", { name: "Settings" }).click();
await page.getByText(/Settings/i).first().waitFor({ timeout: 60_000 });
const dark = page.getByRole("button", { name: "Dark" });
if (await dark.count()) {
  await dark.click();
} else {
  await page.emulateMedia({ colorScheme: "dark" });
}
await page.waitForTimeout(400);
await page.screenshot({ path: path.join(outDir, "settings-dark.png"), fullPage: true });

await browser.close();
console.log(`screenshots=${outDir}`);