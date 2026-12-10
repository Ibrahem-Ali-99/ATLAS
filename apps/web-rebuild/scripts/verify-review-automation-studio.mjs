import { execSync } from "node:child_process";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
import { reviewOwnerCredentials } from "./review-env.mjs";

const repoRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");
const outDir = path.join(repoRoot, "var", "review");

const base = process.env.ATLAS_REVIEW_WEB_URL ?? "http://127.0.0.1:3020";
const apiBase = process.env.ATLAS_API_URL ?? "http://127.0.0.1:8020";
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

const cookies = await page.context().cookies();
const sessionName =
  cookies.find((item) => item.name === "atlas_review_session")?.name ??
  cookies.find((item) => item.name === "session")?.name ??
  "session";
const sessionCookie = cookies.find((item) => item.name === sessionName)?.value ?? "";
const csrfCookie = cookies.find((item) => item.name === "csrf_token")?.value ?? "";
const authHeaders = {
  Cookie: `${sessionName}=${sessionCookie}`,
  "X-CSRF-Token": csrfCookie,
};
const me = await page.request.get(`${apiBase}/api/v1/auth/me`, { headers: authHeaders });
const memberships = (await me.json()).memberships ?? [];
const flagshipMembership = memberships.find((item) => item.organization_slug === "atlas-demo");
if (flagshipMembership) {
  await page.evaluate((organizationId) => {
    localStorage.setItem("atlas.rebuild.preferFlagship", "1");
    localStorage.setItem("atlas.rebuild.organization", organizationId);
  }, flagshipMembership.organization_id);
  await page.reload();
  await nav.waitFor({ timeout: 60_000 });
  await page.getByText("Summit Lane Group", { exact: false }).first().waitFor({ timeout: 30_000 });
}

execSync("uv run python -m app.scripts.prepare_review_recording", {
  cwd: path.join(repoRoot, "apps", "api"),
  stdio: "inherit",
});

await nav.getByRole("button", { name: "Workflows" }).click();
await page.getByRole("button", { name: "Open Automation Studio" }).click();
await page.getByRole("button", { name: "New from template" }).click();
await page.getByLabel("Search templates").fill("scheduled");
await page.getByRole("button", { name: /Scheduled pipeline review/ }).click();
await page.getByRole("button", { name: "Create workflow" }).click();
await page.getByRole("heading", { level: 2, name: "Node registry" }).waitFor({ timeout: 60_000 });
await page.getByRole("button", { name: "Publish" }).click();
await page
  .getByText("Immutable version published. Activate it when ready to execute.", {
    exact: true,
  })
  .waitFor({ timeout: 60_000 });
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
const studioWorkflow = await page
  .getByLabel("Automation Studio workflow")
  .inputValue()
  .catch(() => "");
const activateResponse = page.waitForResponse(
  (response) =>
    response.url().includes("/activate") &&
    response.request().method() === "POST" &&
    response.status() !== 0,
  { timeout: 60_000 },
);
await activate.click();
const response = await activateResponse;
const body = await response.json().catch(() => ({}));
if (!response.ok()) {
  await page.screenshot({
    path: path.join(outDir, "screenshots", "automation-studio-activate-failed.png"),
    fullPage: true,
  });
  throw new Error(
    `Activate API ${response.status()}: ${JSON.stringify(body).slice(0, 400)}`,
  );
}
await page
  .getByText("Workflow activated. New events can now create durable runs.", { exact: true })
  .waitFor({ timeout: 30_000 })
  .catch(() => page.getByText("Durable execution enabled", { exact: true }).waitFor({ timeout: 30_000 }));
const runResponse = page.waitForResponse(
  (response) =>
    response.url().includes("/runs") &&
    response.request().method() === "POST" &&
    response.status() !== 0,
  { timeout: 90_000 },
);
await page.getByRole("button", { name: "Run now" }).click();
const createdRun = await runResponse;
const runBody = await createdRun.json().catch(() => ({}));
await page.getByText("succeeded", { exact: true }).last().waitFor({ timeout: 90_000 });

await page.screenshot({
  path: path.join(outDir, "screenshots", "automation-studio-run.png"),
  fullPage: true,
});

let persisted = null;
const organizationId = flagshipMembership?.organization_id;
if (studioWorkflow && runBody.id && organizationId) {
  const detail = await page.request.get(
    `${apiBase}/api/v1/organizations/${organizationId}/automation-studio/workflows/${studioWorkflow}/runs/${runBody.id}`,
    { headers: authHeaders },
  );
  if (detail.ok()) {
    const payload = await detail.json();
    persisted = {
      run_id: payload.id,
      state: payload.state,
      durable_table: "automation_studio_runs",
    };
  }
}

const evidence = {
  workflow: "Scheduled pipeline review",
  workflow_id: studioWorkflow || null,
  outcome: "succeeded",
  activate_status: response.status(),
  persisted,
};
writeFileSync(
  path.join(outDir, "automation-studio-evidence.json"),
  JSON.stringify(evidence, null, 2),
  "utf-8",
);
await browser.close();
console.log(`automation_evidence=${path.join(outDir, "automation-studio-evidence.json")}`);