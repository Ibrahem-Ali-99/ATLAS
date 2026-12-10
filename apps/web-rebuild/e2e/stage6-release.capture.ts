import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";

import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const evidenceDir = path.resolve(__dirname, "../../../docs/evidence/stage-6");
const apiPort = process.env.ATLAS_E2E_API_PORT ?? "8012";

function summarize(samples: number[]): { samples: number; median_ms: number; p95_ms: number } {
  const sorted = [...samples].sort((left, right) => left - right);
  const middle = Math.floor(sorted.length / 2);
  const median = sorted.length % 2 === 0 ? (sorted[middle - 1] + sorted[middle]) / 2 : sorted[middle];
  const index = Math.min(sorted.length - 1, Math.ceil(sorted.length * 0.95) - 1);
  return { samples: sorted.length, median_ms: Math.round(median), p95_ms: Math.round(sorted[index]) };
}

async function timed(action: () => Promise<void>, times = 5): Promise<number[]> {
  const samples: number[] = [];
  for (let index = 0; index < times; index += 1) {
    const started = Date.now();
    await action();
    samples.push(Date.now() - started);
  }
  return samples;
}

async function shot(page: Page, name: string): Promise<void> {
  mkdirSync(evidenceDir, { recursive: true });
  await page.screenshot({ path: path.join(evidenceDir, name), animations: "disabled" });
}

async function sessionFor(request: APIRequestContext, organizationName: string) {
  const session = await request.get("/api/v1/auth/me").then((response) => response.json());
  const membership = session.memberships.find(
    (item: { organization_name: string }) => item.organization_name === organizationName,
  );
  expect(membership).toBeTruthy();
  return {
    session,
    base: `/api/v1/organizations/${membership.organization_id}`,
    headers: { "X-CSRF-Token": session.csrf_token as string },
  };
}

test("capture the Stage 6 portfolio package from a populated fictional workspace", async ({ page }) => {
  test.setTimeout(600_000);
  await page.setViewportSize({ width: 1440, height: 900 });
  const pageLoads: Record<string, ReturnType<typeof summarize>> = {};
  pageLoads.landing = summarize(await timed(async () => {
    await page.goto("/site");
    await expect(page.getByRole("heading", { name: /AI agents for business operations/ })).toBeVisible();
  }));
  await shot(page, "01-product-landing.png");
  pageLoads.demo = summarize(await timed(async () => {
    await page.goto("/demo");
    await expect(page.getByRole("heading", { name: /Interactive showcase and documented industry journeys/ })).toBeVisible();
  }));
  pageLoads.login = summarize(await timed(async () => {
    await page.goto("/login");
    await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible();
  }));
  await page.goto("/case-study");
  await expect(page.getByRole("heading", { name: "Industry configuration" })).toBeVisible();
  await shot(page, "10-case-study.png");

  const prepared = await page.request.post(
    `http://127.0.0.1:${apiPort}/_acceptance/sample-workspace/sample-e2e-6-1?operation=prepare`,
  );
  expect(prepared.ok()).toBeTruthy();

  await page.goto("/login");
  await page.getByLabel("Email address").fill("admin@example.com");
  await page.getByLabel("Password").fill("change-me-admin");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible();
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Billing" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Billing" })).toBeVisible();
  await expect(page.getByText("Loading billing status.")).toHaveCount(0);
  await expect(page.getByText("Unknown", { exact: true })).toHaveCount(0);
  await expect(page.getByText(/Sandbox billing/i).first()).toBeVisible();
  await shot(page, "09-billing-usage.png");
  const organizationSwitcher = page.getByRole("button", { name: "Organization", exact: true });
  await organizationSwitcher.click();
  await page.getByRole("button", { name: /ATLAS Sample Workspace/ }).click();
  await expect(organizationSwitcher).toContainText("ATLAS Sample Workspace");
  await shot(page, "02-workspace-overview.png");

  const { session, base, headers } = await sessionFor(page.request, "ATLAS Sample Workspace");
  const leads = await page.request.get(`${base}/leads?page=1&page_size=100`);
  expect(leads.ok()).toBeTruthy();
  const leadPage = await leads.json();
  expect(leadPage.items.length).toBeGreaterThan(0);
  const company = await page.request.get(`${base}/companies?page=1&page_size=100`);
  const companyId = (await company.json()).items[0].id as string;
  for (const [title, stage] of [
    ["Fictional north pier expansion", "qualified"],
    ["Fictional cold-chain discovery", "new"],
    ["Fictional inventory pilot", "contacted"],
  ] as const) {
    const created = await page.request.post(`${base}/opportunities`, {
      headers,
      data: { title, stage, value: 48000, currency: "USD", company_id: companyId, owner_user_id: session.user.id },
    });
    expect(created.ok()).toBeTruthy();
  }
  const task = await page.request.post(`${base}/workflow-tasks`, {
    headers,
    data: {
      title: "Fictional overdue follow-up",
      assignee_user_id: session.user.id,
      due_at: new Date(Date.now() - 5 * 24 * 60 * 60 * 1000).toISOString(),
      priority: "high",
    },
  });
  expect(task.ok()).toBeTruthy();

  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "CRM" }).click();
  await page.getByRole("navigation", { name: "CRM sections" }).getByRole("button", { name: "Opportunities" }).click();
  await page.getByRole("button", { name: "Kanban view" }).click();
  await expect(page.getByText("Fictional north pier expansion")).toBeVisible();
  await shot(page, "03-crm-pipeline.png");

  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Assistant" }).click();
  await page.getByLabel("Ask ATLAS Assistant").fill("Which fictional companies are in this sample workspace?");
  const reply = page.waitForResponse((response) => response.url().includes("/messages/stream") && response.ok());
  await page.getByRole("button", { name: "Send question" }).click();
  await reply;
  await expect(page.getByRole("article", { name: "ATLAS Assistant" }).last()).not.toHaveText("");
  await expect(page.getByText(/Preparing your answer/)).toHaveCount(0);
  await shot(page, "04-assistant-evidence.png");

  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Intelligence" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Intelligence Center" })).toBeVisible();
  const refresh = page.waitForResponse((response) => response.url().includes("/insights/refresh") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Refresh detection" }).click();
  expect((await refresh).ok()).toBeTruthy();
  await expect(page.locator(".intelligence-card-button").first()).toBeVisible();
  await shot(page, "05-intelligence-center.png");
  await page.getByText(/Detection completed/).waitFor({ state: "hidden", timeout: 8_000 }).catch(() => undefined);
  await page.getByRole("button", { name: "Open profile menu" }).click();
  await page.getByRole("button", { name: "Workspace settings" }).click();
  await page.getByRole("navigation", { name: "Settings sections" }).getByRole("button", { name: "Business configuration" }).click();
  const packs = page.getByRole("combobox", { name: "Available packs" });
  await packs.evaluate((element) => element.scrollIntoView({ block: "center" }));
  await expect(packs).toBeVisible();
  await expect(page.getByRole("strong").filter({ hasText: "Industry pack" })).toBeVisible();
  await shot(page, "08-industry-configuration.png");

  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Workflows" }).click();
  await page.getByRole("button", { name: "Open Automation Studio" }).click();
  await expect(page.getByRole("heading", { name: "Visual workflow builder" })).toBeVisible();
  const newFromTemplate = page.getByRole("button", { name: "New from template" });
  if (await newFromTemplate.isVisible()) {
    await newFromTemplate.click();
  }
  await page.getByRole("button", { name: /Scheduled pipeline review/ }).click();
  await page.getByRole("button", { name: "Create workflow" }).click();
  await expect(page.getByRole("heading", { name: "Node registry" })).toBeVisible();
  await expect(page.getByText("Preparing canvas...")).toHaveCount(0);
  await expect(page.getByLabel("Automation Studio canvas").locator(".react-flow__node").first()).toBeVisible();
  await shot(page, "06-automation-studio.png");
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText("Immutable version published. Activate it when ready to execute.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Activate" }).click();
  await expect(page.getByText("Workflow activated. New events can now create durable runs.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Run now" }).click();
  await expect(page.getByText("succeeded", { exact: true }).last()).toBeVisible();
  const step = page.getByRole("button", { name: /create_task/ });
  await step.click();
  const inspector = page.getByText("Step inspector", { exact: true });
  await inspector.scrollIntoViewIfNeeded();
  await expect(inspector).toBeVisible();
  await expect(page.getByText('"task_id"')).toBeVisible();
  await shot(page, "07-execution-inspector.png");

  const workflows = await page.request.get(`${base}/automation-studio/workflows`);
  expect(workflows.ok()).toBeTruthy();
  const workflowId = (await workflows.json())[0].id as string;
  const apiSamples: Record<string, number[]> = {
    readiness: [],
    analytics: [],
    crm_leads: [],
    intelligence: [],
    studio_runs: [],
    billing: [],
    industry: [],
  };
  for (let index = 0; index < 5; index += 1) {
    const readyStarted = Date.now();
    const ready = await page.request.get(`http://127.0.0.1:${apiPort}/api/v1/ready`);
    apiSamples.readiness.push(Date.now() - readyStarted);
    expect(ready.ok()).toBeTruthy();
    for (const [name, route] of [
      ["analytics", `${base}/analytics`],
      ["crm_leads", `${base}/leads?page=1&page_size=20`],
      ["intelligence", `${base}/insights?page=1&page_size=20`],
      ["studio_runs", `${base}/automation-studio/workflows/${workflowId}/runs`],
      ["billing", `${base}/billing`],
      ["industry", `${base}/industry`],
    ] as const) {
      const started = Date.now();
      const response = await page.request.get(route);
      apiSamples[name].push(Date.now() - started);
      expect(response.ok()).toBeTruthy();
    }
  }
  const visitorSamples: number[] = [];
  for (let index = 0; index < 3; index += 1) {
    const started = Date.now();
    const visitor = await page.request.post(`http://127.0.0.1:${apiPort}/api/v1/demo/sessions`);
    visitorSamples.push(Date.now() - started);
    expect(visitor.ok()).toBeTruthy();
  }
  const report = {
    environment: "isolated Playwright acceptance database on the local Windows host",
    method: "Date.now around Playwright navigation and direct API requests",
    page_load: pageLoads,
    api: Object.fromEntries(Object.entries(apiSamples).map(([name, samples]) => [name, summarize(samples)])),
    visitor_provisioning: summarize(visitorSamples),
    limitations: "Five samples for page and API operations and three for visitor provisioning. Page loads include the local Next.js dev server. API samples hit the disposable API directly. These are not hosted production capacity figures.",
  };
  writeFileSync(path.join(evidenceDir, "performance.json"), `${JSON.stringify(report, null, 2)}\n`, "utf8");
});
