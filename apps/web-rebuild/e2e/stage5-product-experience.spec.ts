import path from "node:path";

import { expect, test } from "@playwright/test";

const evidenceDir = path.resolve(__dirname, "../../../docs/evidence/stage-5");

test("product website, industry walkthroughs, and case study stay coherent", async ({ page }) => {
  const started = Date.now();
  await page.goto("/site");
  const siteMs = Date.now() - started;
  await expect(page.getByRole("heading", { name: /Intelligent operations/ })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Industries" })).toBeVisible();
  await page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Industries" }).click();
  await expect(page.getByRole("heading", { name: /One product, four packs/ })).toBeVisible();
  await expect(page.getByText("Real Estate", { exact: true }).first()).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "product-landing.png"), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByRole("navigation", { name: "Primary" }).getByRole("link", { name: "Demo" })).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 800 });

  const demoStarted = Date.now();
  await page.goto("/demo");
  const demoMs = Date.now() - demoStarted;
  await expect(page.getByRole("heading", { name: /One live visitor workspace/ })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Real Estate" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Digital Agency" })).toBeVisible();
  await expect(page.getByText(/viewing-coordination task is not a confirmed calendar booking/i)).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "demo-walkthroughs.png"), fullPage: true });

  await page.goto("/case-study");
  await expect(page.getByRole("heading", { name: "Industry configuration" })).toBeVisible();
  await expect(page.getByText(/independently developed product/i)).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "case-study.png"), fullPage: true });

  const loginStarted = Date.now();
  await page.goto("/login");
  const loginMs = Date.now() - loginStarted;
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "sign-in.png"), fullPage: true });
  await page.getByLabel("Email address").fill("admin@example.com");
  await page.getByLabel("Password").fill("change-me-admin");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible({ timeout: 30_000 });
  await page.screenshot({ path: path.join(evidenceDir, "workspace-dashboard.png"), fullPage: true });
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Intelligence" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Intelligence Center" })).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "intelligence-center.png"), fullPage: true });
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Workflows" }).click();
  await page.getByRole("button", { name: "Open Automation Studio" }).click();
  await expect(page.getByRole("heading", { name: "Visual workflow builder" })).toBeVisible();
  await expect(page.getByRole("button", { name: /Inquiry review/ }).or(page.getByRole("button", { name: "New from template" }))).toBeVisible();
  if (await page.getByRole("button", { name: "New from template" }).isVisible()) {
    await page.getByRole("button", { name: "New from template" }).click();
  }
  await expect(page.getByRole("button", { name: /Inquiry review/ })).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "automation-studio.png"), fullPage: true });
  await page.getByRole("button", { name: /Inquiry review/ }).click();
  await expect(page.getByText(/Configure Inquiry review/)).toBeVisible();
  await page.getByRole("button", { name: "Create workflow" }).click();
  await expect(page.getByRole("heading", { name: "Node registry" })).toBeVisible();
  await expect(page.getByText("Create task", { exact: true }).first()).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "automation-studio-editor.png"), fullPage: true });

  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "CRM" }).click();
  await page.getByRole("navigation", { name: "CRM sections" }).getByRole("button", { name: "Leads" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Leads" })).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "crm-pipeline.png"), fullPage: true });
  await page.getByRole("navigation", { name: "CRM sections" }).getByRole("button", { name: "Opportunities" }).click();
  await page.getByRole("button", { name: "Kanban view" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Opportunities" })).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "crm-opportunities-empty.png"), fullPage: true });

  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Assistant" }).click();
  await page.getByLabel("Ask ATLAS Assistant").fill("What companies are in this workspace?");
  const reply = page.waitForResponse((response) => response.url().includes("/messages/stream") && response.ok());
  await page.getByRole("button", { name: "Send question" }).click();
  await reply;
  await expect(page.getByRole("article", { name: "ATLAS Assistant" }).last()).not.toHaveText("");
  await expect(page.getByText(/Preparing your answer/)).toHaveCount(0);
  await page.screenshot({ path: path.join(evidenceDir, "assistant.png"), fullPage: true });

  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Approvals" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Approvals" })).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "approvals.png"), fullPage: true });

  await page.getByRole("button", { name: "Open profile menu" }).click();
  await page.getByRole("button", { name: "Workspace settings" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Settings" })).toBeVisible();
  await expect(page.getByText("Industry configuration")).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "workspace-settings.png"), fullPage: true });

  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Billing" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Billing" })).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "billing-usage.png"), fullPage: true });

  await page.getByRole("button", { name: "Open profile menu" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.goto("/login");
  await page.getByLabel("Email address").fill("operator@example.com");
  await page.getByLabel("Password").fill("change-me-operator");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Platform" }).click();
  await expect(page.getByRole("heading", { name: "Platform" })).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "platform-administration.png"), fullPage: true });
  console.log(`stage5_route_load site_ms=${siteMs} demo_ms=${demoMs} login_ms=${loginMs} n=1 method=playwright_goto`);
});
