import { captureApprovedEvidence } from "./historical-evidence";
import { expect, test } from "@playwright/test";

test("product website, industry walkthroughs, and case study stay coherent", async ({ page }) => {
  const started = Date.now();
  await page.goto("/site");
  const siteMs = Date.now() - started;
  await expect(page.getByRole("heading", { name: /AI agents for business operations/ })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Industries" })).toBeVisible();
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Industries" }).click();
  await expect(page.getByRole("heading", { name: /One product, four packs/ })).toBeVisible();
  await expect(page.getByText("Real Estate", { exact: true }).first()).toBeVisible();
  await captureApprovedEvidence(page, "docs/evidence/stage-5/product-landing.png");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Demo" })).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 800 });

  const demoStarted = Date.now();
  await page.goto("/demo");
  const demoMs = Date.now() - demoStarted;
  await expect(page.getByRole("heading", { name: /Interactive showcase and documented industry journeys/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Real Estate" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Digital Agency" })).toBeVisible();
  await expect(page.getByText(/viewing-coordination task is not a confirmed calendar booking/i)).toBeVisible();
  await captureApprovedEvidence(page, "docs/evidence/stage-5/demo-walkthroughs.png");

  await page.goto("/case-study");
  await expect(page.getByRole("heading", { name: /Summit Lane Logistics/ })).toBeVisible();
  await expect(page.getByText(/independently developed product/i)).toBeVisible();
  await captureApprovedEvidence(page, "docs/evidence/stage-5/case-study.png");

  const loginStarted = Date.now();
  await page.goto("/login");
  const loginMs = Date.now() - loginStarted;
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
  await captureApprovedEvidence(page, "docs/evidence/stage-5/sign-in.png");
  await page.getByLabel("Email address").fill("admin@example.com");
  await page.getByLabel("Password").fill("change-me-admin");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible({ timeout: 30_000 });
  await captureApprovedEvidence(page, "docs/evidence/stage-5/workspace-dashboard.png");
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Intelligence" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Intelligence Center" })).toBeVisible();
  await captureApprovedEvidence(page, "docs/evidence/stage-5/intelligence-center.png");
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Workflows" }).click();
  await page.getByRole("button", { name: "Open Automation Studio" }).click();
  await expect(page.getByRole("heading", { name: "Visual workflow builder" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Inquiry review/ }).or(page.getByRole("button", { name: "New from template" }))).toBeVisible();
  if (await page.getByRole("button", { name: "New from template" }).isVisible()) {
    await page.getByRole("button", { name: "New from template" }).click();
  }
  await expect(page.getByRole("button", { name: /Inquiry review/ })).toBeVisible();
  await captureApprovedEvidence(page, "docs/evidence/stage-5/automation-studio.png");
  await page.getByRole("button", { name: /Inquiry review/ }).click();
  await expect(page.getByText(/Configure Inquiry review/)).toBeVisible();
  await page.getByRole("button", { name: "Create workflow" }).click();
  await page.getByRole("button", { name: "Nodes" }).click();
  await expect(page.getByRole("heading", { name: "Node registry" })).toBeVisible();
  await expect(page.getByText("Create task", { exact: true }).first()).toBeVisible();
  await captureApprovedEvidence(page, "docs/evidence/stage-5/automation-studio-editor.png");

  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "CRM" }).click();
  await page.getByRole("navigation", { name: "CRM sections" }).getByRole("button", { name: "Leads" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Leads" })).toBeVisible();
  await captureApprovedEvidence(page, "docs/evidence/stage-5/crm-pipeline.png");
  await page.getByRole("navigation", { name: "CRM sections" }).getByRole("button", { name: "Opportunities" }).click();
  await page.getByRole("button", { name: "Kanban view" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Opportunities" })).toBeVisible();
  await captureApprovedEvidence(page, "docs/evidence/stage-5/crm-opportunities-empty.png");

  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Assistant" }).click();
  await page.getByLabel("Ask ATLAS Assistant").fill("What companies are in this workspace?");
  const reply = page.waitForResponse((response) => response.url().includes("/messages/stream") && response.ok());
  await page.getByRole("button", { name: "Send question" }).click();
  await reply;
  await expect(page.getByRole("article", { name: "ATLAS Assistant" }).last()).not.toHaveText("");
  await expect(page.getByText(/Preparing your answer/)).toHaveCount(0);
  await captureApprovedEvidence(page, "docs/evidence/stage-5/assistant.png");

  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Approvals" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Approvals" })).toBeVisible();
  await captureApprovedEvidence(page, "docs/evidence/stage-5/approvals.png");

  await page.getByRole("button", { name: "Open profile menu" }).click();
  await page.getByRole("button", { name: "Workspace settings" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
  await page.getByRole("navigation", { name: "Settings sections" }).getByRole("button", { name: "Business configuration" }).click();
  await expect(page.getByRole("heading", { name: "Business configuration" })).toBeVisible();
  await expect(page.getByRole("strong").filter({ hasText: "Industry pack" })).toBeVisible();
  await captureApprovedEvidence(page, "docs/evidence/stage-5/workspace-settings.png");

  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Billing" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Billing" })).toBeVisible();
  await captureApprovedEvidence(page, "docs/evidence/stage-5/billing-usage.png");

  await page.getByRole("button", { name: "Open profile menu" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.goto("/login");
  await page.getByLabel("Email address").fill("operator@example.com");
  await page.getByLabel("Password").fill("change-me-operator");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Platform" }).click();
  await expect(page.getByRole("heading", { name: "Platform" })).toBeVisible();
  await captureApprovedEvidence(page, "docs/evidence/stage-5/platform-administration.png");
  console.log(`stage5_route_load site_ms=${siteMs} demo_ms=${demoMs} login_ms=${loginMs} n=1 method=playwright_goto`);
});
