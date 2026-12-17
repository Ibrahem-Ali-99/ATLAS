import { captureApprovedEvidence } from "./historical-evidence";
import { expect, test, type Page } from "@playwright/test";

const admin = { email: "admin@example.com", password: "change-me-admin" };

async function signIn(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(admin.email);
  await page.getByLabel("Password").fill(admin.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /^Overview$/ })).toBeVisible();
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
  await expect(page.getByRole("heading", { level: 2, name: "Findings" })).toBeVisible();
  const refresh = page.waitForResponse((response) => response.url().includes("/insights/refresh") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Run detection" }).first().click();
  expect((await refresh).status()).toBe(202);
  await expect(page.getByText(/Detection finished/)).toBeVisible();
  // Other specs leave their own findings in this database; open the one this test created.
  const row = page.locator(".ic-row", { hasText: "Stage 1.6 Website Renewal Opportunity" }).first();
  await expect(row).toBeVisible();
  await row.click();
  const inspector = page.getByRole("complementary", { name: "Finding details" });
  await expect(inspector).toBeVisible();
  await expect(inspector.getByRole("region", { name: "Severity rationale" })).toBeVisible();
  await expect(inspector.getByRole("region", { name: "Affected records" })).toBeVisible();
  await expect(inspector.getByRole("region", { name: "Evidence" })).toBeVisible();
  await captureApprovedEvidence(page, "docs/atlas-2-intelligence/insight-evidence.png");
  await inspector.getByRole("button", { name: "Prepare follow-up draft" }).click();
  await expect(page.getByRole("complementary", { name: "Proposed action" })).toBeVisible();
  await expect(page.getByText("Proposing only. Nothing has been created, sent or executed.")).toBeVisible();
  await captureApprovedEvidence(page, "docs/atlas-2-intelligence/approval-proposal.png");
  await page.getByRole("complementary", { name: "Proposed action" }).getByRole("button", { name: "Close proposal" }).click();
  await page.getByRole("complementary", { name: "Finding details" }).getByRole("button", { name: /Investigate in Assistant/ }).first().click();
  await expect(page.getByLabel("Ask ATLAS Assistant")).toBeVisible();
  await captureApprovedEvidence(page, "docs/atlas-2-intelligence/investigation-assistant.png");
    await captureApprovedEvidence(page, "docs/atlas-2-intelligence/intelligence-center.png");
  } finally {
    await page.request.patch(`${seeded.base}/workflow-tasks/${seeded.taskId}`, { data: { status: "completed" }, headers: seeded.headers });
    await page.request.delete(`${seeded.base}/opportunities/${seeded.opportunityId}`, { headers: seeded.headers });
    await page.request.delete(`${seeded.base}/leads/${seeded.leadId}`, { headers: seeded.headers });
    await page.request.delete(`${seeded.base}/companies/${seeded.companyId}`, { headers: seeded.headers });
  }
});
