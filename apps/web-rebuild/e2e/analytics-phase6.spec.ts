import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { api, e2ePrimaryMembership, openNav, setTheme, signIn, type Seed, settled } from "./phase33-support";

// Screenshots and reconciliation evidence are written only when a folder is supplied.
const out = process.env.ATLAS_P6_OUT;

type Analytics = {
  lead_metrics: { active: number; unassigned_active: number };
  pipeline: { open: { currency: string; count: number; value: number }[] };
  executions: { period: { total: number; by_state: Record<string, number>; success_rate: number | null }; current_by_state: Record<string, number> };
};
type Diagnostics = { executions: { by_state: Record<string, number>; problems_total: number } };
type ExecutionPage = { total: number; items: { id: string; state: string }[] };

// Own record names: specs that share one database must not collide with each other.
async function seedRecords(page: Page): Promise<Seed> {
  const session = await page.request.get("/api/v1/auth/me").then((response) => response.json());
  const orgId = e2ePrimaryMembership(session).organization_id as string;
  const ctx = { base: `/api/v1/organizations/${orgId}`, headers: { "X-CSRF-Token": session.csrf_token as string } };
  const company = await api<{ id: string }>(page, ctx, "post", "/companies", { name: "Meridian Cold Chain", industry: "Food distribution" });
  const lead = await api<{ id: string }>(page, ctx, "post", "/leads", { title: "Meridian onboarding", status: "qualified", source: "website", owner_user_id: session.user.id, company_id: company.id });
  await api(page, ctx, "post", "/opportunities", { title: "Meridian ambient hub", value: 84000, currency: "USD", stage: "new", owner_user_id: session.user.id, company_id: company.id, lead_id: lead.id });
  return { ...ctx, orgId, userId: session.user.id, companyId: company.id, leadId: lead.id } as Seed;
}

async function shot(page: Page, name: string, fullPage = true): Promise<void> {
  if (!out) return;
  await page.waitForTimeout(400);
  mkdirSync(path.join(out, "screenshots", "after"), { recursive: true });
  await page.screenshot({ path: path.join(out, "screenshots", "after", `${name}.png`), fullPage });
}

async function expectAccessible(page: Page, label: string): Promise<void> {
  // Scoped to the module; shared-shell findings are recorded separately.
  await settled(page);
  const results = await new AxeBuilder({ page }).include("main").analyze();
  const blockers = results.violations.filter((violation) => violation.impact === "critical" || violation.impact === "serious");
  for (const violation of blockers) for (const node of violation.nodes) console.log("AXE", label, node.failureSummary);
  expect(blockers.map((violation) => `${violation.id}: ${violation.nodes.map((node) => node.target.join(" ")).join(", ")}`), label).toEqual([]);
}

async function expectNoOverflow(page: Page, label: string): Promise<void> {
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(overflow, label).toBeLessThanOrEqual(1);
}

async function runWorkflow(page: Page, seed: Seed, name: string, nodes: Record<string, unknown>[], input: Record<string, unknown> = {}): Promise<void> {
  const links = nodes.slice(1).map((node, index) => ({ id: `e${index}`, source: nodes[index].id, target: node.id }));
  const created = await api<{ id: string }>(page, seed, "post", "/automation-studio/workflows", {
    name,
    slug: `${name.toLowerCase().replaceAll(" ", "-")}-${Date.now().toString(36)}`,
    description: name,
    graph: { schema_version: 1, nodes: nodes.map((node, index) => ({ config: {}, ui: { x: 60 + index * 270, y: 140 }, ...node })), edges: links },
  });
  await api(page, seed, "post", `/automation-studio/workflows/${created.id}/publish`);
  await api(page, seed, "post", `/automation-studio/workflows/${created.id}/activate`);
  const started = await page.request.post(`${seed.base}/automation-studio/workflows/${created.id}/runs`, { headers: seed.headers, data: { input, idempotency_key: `${name}-${Date.now()}` } });
  expect(started.status(), await started.text()).toBeLessThan(500);
  // The test plan allows two active workflows.
  await api(page, seed, "post", `/automation-studio/workflows/${created.id}/deactivate`);
}

test("analytics, monitoring and remaining screens report recorded data only", async ({ page }) => {
  await signIn(page);
  const seed = await seedRecords(page);
  await api(page, seed, "post", "/opportunities", { title: "Meridian EU lane", value: 12000, currency: "EUR", stage: "qualified", owner_user_id: seed.userId, company_id: seed.companyId, lead_id: seed.leadId });
  await api(page, seed, "post", "/leads", { title: "Unowned enquiry", status: "new", source: "website", company_id: seed.companyId });

  const trigger = { id: "trigger", type: "manual_trigger" };
  const end = { id: "end", type: "end" };
  await runWorkflow(page, seed, "Follow up task", [trigger, { id: "task", type: "create_task", config: { title: "Call Meridian", description: "Confirm the chilled dock slot." } }, end]);
  await runWorkflow(page, seed, "Approval check", [trigger, { id: "gate", type: "human_approval", config: { note: "Review" } }, { id: "owner", type: "assign_owner", config: { owner_id: seed.userId, lead_id: seed.leadId } }, end]);
  await runWorkflow(page, seed, "Broken lookup", [trigger, { id: "task", type: "create_task", config: { title: "Never created", lead_id: "$trigger.lead_id" } }, end], { lead_id: "00000000-0000-4000-8000-000000000000" });

  const tasks = await api<{ title: string; description: string | null }[]>(page, seed, "get", "/workflow-tasks");
  expect(tasks.find((task) => task.title === "Call Meridian")?.description).toBe("Confirm the chilled dock slot.");

  const analytics = await api<Analytics>(page, seed, "get", "/analytics?scope=all&period=30d");
  const diagnostics = await api<Diagnostics>(page, seed, "get", "/diagnostics?scope=all");
  const failedRuns = await api<ExecutionPage>(page, seed, "get", "/executions?state=failed");
  const allRuns = await api<ExecutionPage>(page, seed, "get", "/executions");
  const current = analytics.executions.current_by_state;
  expect(diagnostics.executions.by_state).toEqual(current);
  expect(failedRuns.total).toBe(current.failed ?? 0);
  expect(analytics.executions.period.total).toBe(allRuns.total);
  if (out) {
    mkdirSync(path.join(out, "evidence"), { recursive: true });
    writeFileSync(path.join(out, "evidence", "browser-reconciliation.json"), `${JSON.stringify({ analytics, diagnostics: diagnostics.executions, executions: allRuns }, null, 2)}\n`);
  }

  await test.step("analytics figures and drill-downs", async () => {
    await openNav(page, "Analytics");
    const pipeline = page.getByRole("region", { name: "Pipeline now" });
    for (const row of analytics.pipeline.open) {
      await expect(pipeline.getByRole("row", { name: new RegExp(`^${row.currency} ${row.count} `) })).toBeVisible();
    }
    const waiting = page.getByRole("region", { name: "Waiting on the team now" });
    await expect(waiting.getByRole("button", { name: `Active leads without an owner: ${analytics.lead_metrics.unassigned_active}. Open` })).toBeVisible();
    const runs = page.getByRole("region", { name: "Runs started in the period" });
    await expect(runs.getByText(`${analytics.executions.period.by_state.succeeded ?? 0} of`, { exact: false })).toBeVisible();
    await page.setViewportSize({ width: 1280, height: 2400 });
    await shot(page, "analytics");
    await page.setViewportSize({ width: 1280, height: 800 });

    await runs.getByRole("button", { name: `Failed: ${current.failed ?? 0}. Open` }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Executions" })).toBeVisible();
    await expect(page.getByText(`${failedRuns.total} execution${failedRuns.total === 1 ? "" : "s"}`)).toBeVisible();
    await expect(page.getByRole("button", { name: "Show any time" })).toBeVisible();
    await shot(page, "executions-from-analytics", false);

    await openNav(page, "Analytics");
    await page.getByRole("region", { name: "Pipeline now" }).getByRole("button", { name: /Qualified/ }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Opportunities" })).toBeVisible();
    await expect(page.getByText("Stage: Qualified")).toBeVisible();
    await expect(page.getByText("Meridian EU lane")).toBeVisible();
  });

  await test.step("date range filtering", async () => {
    await openNav(page, "Analytics");
    await page.getByLabel("Period").selectOption("custom");
    await page.getByLabel("Start date").fill("2020-01-02");
    await page.getByLabel("End date").fill("2020-01-01");
    await expect(page.getByRole("main").getByRole("alert")).toContainText("The end date is before the start date.");
    await page.getByLabel("End date").fill("2020-01-31");
    await expect(page.getByText("Nothing ran in this period.")).toBeVisible();
    // Current figures do not follow the date range.
    await expect(page.getByRole("region", { name: "Pipeline now" }).getByRole("row", { name: /^EUR 1 / })).toBeVisible();
    await shot(page, "analytics-empty-range");
    await page.getByRole("button", { name: "Reset" }).click();
  });

  await test.step("monitoring", async () => {
    await openNav(page, "Monitoring");
    await expect(page.getByRole("region", { name: "Signals" })).toContainText("Background worker");
    await expect(page.getByRole("main")).not.toContainText("Operational");
    await page.setViewportSize({ width: 1280, height: 2400 });
    await shot(page, "monitoring");
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.getByRole("region", { name: "Recent failures and unknown outcomes" }).getByRole("button", { name: /Broken lookup/ }).click();
    await expect(page.getByRole("complementary", { name: "Execution details" })).toBeVisible();
  });

  await test.step("overview opens the runs that need a person", async () => {
    await openNav(page, "Overview");
    await page.getByRole("button", { name: /Open runs that need a person/ }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Executions" })).toBeVisible();
    await expect(page.getByText("Broken lookup")).toBeVisible();
  });

  await test.step("remaining screens offer no dead controls", async () => {
    await openNav(page, "Campaigns");
    await expect(page.getByText("No campaign selected")).toBeVisible();
    await expect(page.getByRole("button", { name: "Duplicate" })).toHaveCount(0);
    await shot(page, "campaigns-empty", false);
    await openNav(page, "Workflows");
    await expect(page.getByText("No workflow selected")).toBeVisible();
    await expect(page.getByRole("button", { name: "Test in sandbox" })).toHaveCount(0);
    await shot(page, "workflows-empty", false);
    await openNav(page, "Billing");
    await expect(page.getByText("No billing action is needed")).toBeVisible();
    await shot(page, "billing", false);
    await openNav(page, "Integrations");
    await expect(page.getByText(/\d+ connected · \d+ sandbox/)).toBeVisible();
    await shot(page, "integrations", false);
    await openNav(page, "Agent Runs");
    await shot(page, "agent-runs", false);
    await page.getByRole("button", { name: "Workflow and action runs are in Executions" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Executions" })).toBeVisible();
  });

  await test.step("themes, widths and accessibility", async () => {
    for (const screen of ["Analytics", "Monitoring"]) {
      await page.setViewportSize({ width: 1440, height: 900 });
      await openNav(page, screen);
      await expect(page.getByRole("region").first()).toBeVisible();
      for (const theme of ["light", "dark"] as const) {
        await setTheme(page, theme);
        for (const width of [1440, 1280, 768, 390]) {
          await page.setViewportSize({ width, height: 900 });
          await expectNoOverflow(page, `${screen} ${theme} ${width}`);
          await shot(page, `${screen.toLowerCase()}-${theme}-${width}`);
        }
        await expectAccessible(page, `${screen} ${theme} 390`);
        await page.setViewportSize({ width: 1440, height: 900 });
        await expectAccessible(page, `${screen} ${theme} 1440`);
      }
      await setTheme(page, "light");
    }
  });

  await test.step("switching workspace clears the previous figures", async () => {
    const created = await page.request.post("/api/v1/organizations", {
      headers: { ...seed.headers, "Idempotency-Key": `p6-${Date.now()}` },
      data: { name: "Northwind Analytics", industry: "Retail", team_size_range: "1-5", goals: ["business_knowledge"] },
    });
    expect(created.ok(), await created.text()).toBe(true);
    await page.reload();
    await openNav(page, "Analytics");
    await expect(page.getByRole("region", { name: "Pipeline now" })).toBeVisible();
    await page.getByRole("button", { name: /Switch workspace/ }).click();
    await page.getByRole("menuitem", { name: /Northwind Analytics/ }).or(page.getByRole("button", { name: /Northwind Analytics/ })).first().click();
    await openNav(page, "Analytics");
    await expect(page.getByText("No open opportunities.")).toBeVisible();
    await expect(page.getByText("Meridian", { exact: false })).toHaveCount(0);
    await openNav(page, "Monitoring");
    await expect(page.getByText("No failed or uncertain runs are recorded.")).toBeVisible();
    await expect(page.getByText("Broken lookup")).toHaveCount(0);
  });
});
