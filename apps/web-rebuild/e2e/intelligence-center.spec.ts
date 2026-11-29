import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

const admin = { email: "admin@example.com", password: "change-me-admin" };

async function signIn(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(admin.email);
  await page.getByLabel("Password").fill(admin.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible();
}

async function seedOverdueFollowUp(page: Page): Promise<{ base: string; headers: Record<string, string>; companyId: string; leadId: string; opportunityId: string; taskId: string }> {
  const session = await page.request.get("/api/v1/auth/me").then((response) => response.json());
  const membership = session.memberships[0];
  const base = `/api/v1/organizations/${membership.organization_id}`;
  const headers = { "X-CSRF-Token": session.csrf_token };
  const company = await page.request.post(`${base}/companies`, {
    data: { name: `Stage 1.6 Evidence Company ${Date.now()}` },
    headers,
  });
  expect(company.ok()).toBe(true);
  const companyRow = await company.json();
  const lead = await page.request.post(`${base}/leads`, {
    data: {
      title: `Stage 1.6 Website Renewal ${Date.now()}`,
      status: "qualified",
      source: "website",
      owner_user_id: session.user.id,
      company_id: companyRow.id,
    },
    headers,
  });
  expect(lead.ok()).toBe(true);
  const leadRow = await lead.json();
  const opportunity = await page.request.post(`${base}/opportunities`, {
    data: {
      title: "Stage 1.6 Website Renewal Opportunity",
      value: 90000,
      currency: "USD",
      stage: "new",
      owner_user_id: session.user.id,
      company_id: companyRow.id,
      lead_id: leadRow.id,
    },
    headers,
  });
  expect(opportunity.ok()).toBe(true);
  const opportunityRow = await opportunity.json();
  const task = await page.request.post(`${base}/workflow-tasks`, {
    data: {
      title: "Stage 1.6 overdue website follow-up",
      opportunity_id: opportunityRow.id,
      lead_id: leadRow.id,
      assignee_user_id: session.user.id,
      due_at: new Date(Date.now() - 7 * 24 * 60 * 60 * 1000).toISOString(),
      priority: "high",
    },
    headers,
  });
  expect(task.ok()).toBe(true);
  const taskRow = await task.json();
  return { base, headers, companyId: companyRow.id, leadId: leadRow.id, opportunityId: opportunityRow.id, taskId: taskRow.id };
}

test("Intelligence Center refreshes deterministic findings and preserves review controls", async ({ page }) => {
  await signIn(page);
  const seeded = await seedOverdueFollowUp(page);
  try {
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Intelligence" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Intelligence Center" })).toBeVisible();
  await expect(page.getByText("Deterministic registry")).toBeVisible();
  const refresh = page.waitForResponse((response) => response.url().includes("/insights/refresh") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Refresh detection" }).click();
  expect((await refresh).status()).toBe(202);
  await expect(page.getByText(/Detection completed/)).toBeVisible();
  await expect(page.getByText("No workspace mutation has been performed.")).toHaveCount(0);
  const firstInsight = page.locator(".intelligence-card-button").first();
  await expect(firstInsight).toBeVisible();
  await firstInsight.click();
  await expect(page.getByRole("complementary", { name: "Insight details" })).toBeVisible();
  await page.screenshot({ path: path.resolve(__dirname, "../../../docs/atlas-2-intelligence/insight-evidence.png"), fullPage: true });
  await page.getByRole("complementary", { name: "Insight details" }).getByRole("button", { name: "Close insight details" }).click();
  await page.getByRole("button", { name: "Prepare draft" }).first().click();
  await expect(page.getByRole("complementary", { name: "Proposed action" })).toBeVisible();
  await expect(page.getByText("Approval-controlled proposal")).toBeVisible();
  await page.screenshot({ path: path.resolve(__dirname, "../../../docs/atlas-2-intelligence/approval-proposal.png"), fullPage: true });
  await page.getByRole("complementary", { name: "Proposed action" }).getByRole("button", { name: "Close proposal" }).click();
  await page.getByRole("button", { name: "Investigate" }).first().click();
  await expect(page.getByLabel("Ask ATLAS Assistant")).toBeVisible();
  await expect(page.getByText("ATLAS Assistant").first()).toBeVisible();
  await page.screenshot({ path: path.resolve(__dirname, "../../../docs/atlas-2-intelligence/investigation-assistant.png"), fullPage: true });
    await page.screenshot({ path: path.resolve(__dirname, "../../../docs/atlas-2-intelligence/intelligence-center.png"), fullPage: true });
  } finally {
    await page.request.patch(`${seeded.base}/workflow-tasks/${seeded.taskId}`, { data: { status: "completed" }, headers: seeded.headers });
    await page.request.delete(`${seeded.base}/opportunities/${seeded.opportunityId}`, { headers: seeded.headers });
    await page.request.delete(`${seeded.base}/leads/${seeded.leadId}`, { headers: seeded.headers });
    await page.request.delete(`${seeded.base}/companies/${seeded.companyId}`, { headers: seeded.headers });
  }
});
