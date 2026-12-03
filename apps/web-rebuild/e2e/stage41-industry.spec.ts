import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

const evidenceDir = path.resolve(__dirname, "../../../docs/evidence/stage-4-1");

async function latestMailToken(page: Page, email: string): Promise<string> {
  const apiOrigin = new URL(page.url()).origin.replace(/:\d+$/, `:${process.env.ATLAS_E2E_API_PORT ?? "8012"}`);
  await expect.poll(async () => {
    const response = await page.request.get(`${apiOrigin}/_acceptance/mail?recipient=${encodeURIComponent(email)}`);
    const messages = await response.json() as Array<{ body: string }>;
    return messages.at(-1)?.body ?? "";
  }, { timeout: 20_000 }).toContain("/verify-email#token=");
  const messages = await (await page.request.get(`${apiOrigin}/_acceptance/mail?recipient=${encodeURIComponent(email)}`)).json() as Array<{ body: string }>;
  const token = messages.at(-1)?.body.match(/token=([A-Za-z0-9_-]+)/)?.[1];
  expect(token).toBeTruthy();
  return token as string;
}

test("professional services pack selection persists into CRM and dashboard", async ({ page }) => {
  const email = `stage41-${Date.now()}@example.com`;
  const password = "Correct-Horse-Stage41";
  await page.goto("/register");
  await page.getByLabel("Full name").fill("Stage 4.1 Owner");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password").fill(password);
  await page.getByLabel(/I acknowledge/).check();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Check your inbox" })).toBeVisible();
  const token = await latestMailToken(page, email);
  await page.goto(`/verify-email#token=${token}`);
  await expect(page.getByRole("heading", { name: "Email verified" })).toBeVisible();
  await page.getByRole("link", { name: "Continue to sign in" }).click();
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Set up your workspace" })).toBeVisible();
  await page.getByLabel("Company or workspace name").fill("Meridian Qualification");
  await page.getByLabel("Industry").fill("Professional services");
  await page.getByRole("radio", { name: /Professional Services/ }).check();
  await page.screenshot({ path: path.join(evidenceDir, "industry-selection.png"), fullPage: true });
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Default timezone").fill("Africa/Cairo");
  await page.getByLabel("Grow customers and sales").check();
  await page.getByRole("button", { name: "Review workspace" }).click();
  await expect(page.getByText("Professional Services", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Create workspace" }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible({ timeout: 30_000 });
  await page.screenshot({ path: path.join(evidenceDir, "configured-dashboard.png"), fullPage: true });
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "CRM" }).click();
  await page.getByRole("navigation", { name: "CRM sections" }).getByRole("button", { name: "Opportunities" }).click();
  await page.getByRole("button", { name: "Kanban view" }).click();
  await expect(page.getByText("Proposal sent")).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "crm-pipeline.png"), fullPage: true });
  await page.getByRole("navigation", { name: "CRM sections" }).getByRole("button", { name: "Companies" }).click();
  await page.getByRole("button", { name: "New company" }).click();
  await page.getByRole("dialog").getByLabel("Name").fill("Northbridge Logistics");
  await page.getByRole("dialog").getByRole("button", { name: "Create record" }).click();
  await expect(page.getByRole("table", { name: "Companies records" }).getByText("Northbridge Logistics")).toBeVisible();
  await page.getByRole("table", { name: "Companies records" }).getByText("Northbridge Logistics").click();
  await expect(page.getByRole("heading", { name: "Industry fields" })).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "industry-fields.png"), fullPage: true });
  await page.getByRole("button", { name: "Close record details" }).first().click();
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Workflows" }).click();
  await page.getByRole("button", { name: "Open Automation Studio" }).click();
  await expect(page.getByRole("heading", { name: "Visual workflow builder" })).toBeVisible();
  await page.getByLabel("Search templates").fill("onboarding");
  await expect(page.getByRole("button", { name: /Client onboarding checklist/ })).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "automation-template.png"), fullPage: true });
  const session = await page.request.get("/api/v1/auth/me").then((response) => response.json());
  const organizationId = session.memberships[0].organization_id;
  const industry = await page.request.get(`/api/v1/organizations/${organizationId}/industry`).then((response) => response.json());
  expect(industry.state.pack_id).toBe("professional-services");
  await page.reload();
  const again = await page.request.get(`/api/v1/organizations/${organizationId}/industry`).then((response) => response.json());
  expect(again.state.pack_id).toBe("professional-services");
});
