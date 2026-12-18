import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { api, openNav, setTheme, signIn } from "./phase33-support";

// Screenshots and persisted-outcome evidence are written only when a folder is supplied.
const out = process.env.ATLAS_P5_OUT;

type Ctx = { base: string; headers: Record<string, string>; orgId: string };
type Workflow = { id: string; name: string };
type Execution = { id: string; source: string; state: string; steps_done: number | null; steps_total: number | null; records: { type: string; id: string }[]; failure_code: string | null; version: number | null };
type Run = { id: string; state: string; approval_id: string | null };
type Node = { id: string; type: string; label?: string; config?: Record<string, unknown> };

async function shot(page: Page, name: string): Promise<void> {
  if (!out) return;
  await page.waitForTimeout(500);
  mkdirSync(path.join(out, "screenshots", "after"), { recursive: true });
  await page.screenshot({ path: path.join(out, "screenshots", "after", `${name}.png`) });
}

function evidence(folder: string, name: string, value: unknown): void {
  if (!out) return;
  mkdirSync(path.join(out, folder), { recursive: true });
  writeFileSync(path.join(out, folder, `${name}.json`), `${JSON.stringify(value, null, 2)}\n`);
}

async function context(page: Page): Promise<Ctx> {
  const session = await page.request.get("/api/v1/auth/me").then((response) => response.json());
  const orgId = session.memberships[0].organization_id as string;
  return { base: `/api/v1/organizations/${orgId}`, headers: { "X-CSRF-Token": session.csrf_token }, orgId };
}

function graph(nodes: Node[], links: [string, string, string?][]) {
  return {
    schema_version: 1,
    nodes: nodes.map((node, index) => ({ label: null, config: {}, ...node, ui: { x: 60 + index * 270, y: 140 } })),
    edges: links.map(([source, target, handle], index) => ({ id: `e${index}`, source, target, source_handle: handle ?? null, target_handle: null, label: null })),
  };
}

async function publishWorkflow(page: Page, ctx: Ctx, name: string, definition: ReturnType<typeof graph>): Promise<Workflow> {
  const slug = `${name.toLowerCase().replaceAll(" ", "-")}-${Date.now().toString(36)}`;
  const created = await api<Workflow>(page, ctx, "post", "/automation-studio/workflows", { name, slug, description: `Phase 5 representative workflow: ${name}`, graph: definition });
  await api(page, ctx, "post", `/automation-studio/workflows/${created.id}/publish`);
  await api(page, ctx, "post", `/automation-studio/workflows/${created.id}/activate`);
  evidence("workflows", name.toLowerCase().replaceAll(" ", "-"), definition);
  return created;
}

// The test plan allows two active workflows, so each is retired once verified.
const retire = (page: Page, ctx: Ctx, workflow: Workflow) => api(page, ctx, "post", `/automation-studio/workflows/${workflow.id}/deactivate`);

// A run is committed as queued before the request executes it, so the background worker may claim
// it first. The response then says "queued" or "running"; wait, bounded, for where it settles.
const unsettled = ["queued", "running"];

async function executionsFor(page: Page, ctx: Ctx, workflowId: string): Promise<{ total: number; items: Execution[] }> {
  const read = () => api<{ total: number; items: Execution[] }>(page, ctx, "get", `/executions?workflow_id=${workflowId}`);
  await expect.poll(async () => (await read()).items.filter((item) => unsettled.includes(item.state)).length).toBe(0);
  return read();
}

async function startRun(page: Page, ctx: Ctx, workflowId: string, body: unknown): Promise<Run> {
  const started = await api<Run>(page, ctx, "post", `/automation-studio/workflows/${workflowId}/runs`, body);
  const read = () => api<Run>(page, ctx, "get", `/automation-studio/workflows/${workflowId}/runs/${started.id}`);
  await expect.poll(async () => unsettled.includes((await read()).state)).toBe(false);
  return read();
}

async function expectAccessible(page: Page, label: string): Promise<void> {
  // Scoped to the module; shared-shell findings are recorded separately.
  const results = await new AxeBuilder({ page }).include("main").exclude(".react-flow__attribution").analyze();
  const blockers = results.violations.filter((violation) => violation.impact === "critical" || violation.impact === "serious");
  expect(blockers.map((violation) => `${violation.id}: ${violation.nodes.map((node) => node.target.join(" ")).join(", ")}`), label).toEqual([]);
}

const inspector = (page: Page) => page.getByRole("complementary", { name: "Execution details" });

test("authoring: edit, validate, protect unsaved changes, publish, activate and run", async ({ page }) => {
  await signIn(page);
  await openNav(page, "Workflows");
  // Hold back the second of the development build's two initial loads, so that it lands after the
  // new workflow exists: its older list must not replace the newer one.
  let loads = 0;
  let released = false;
  await page.route("**/automation-studio/registry", async (route) => {
    const response = await route.fetch();
    if (++loads === 2) {
      await new Promise((resolve) => setTimeout(resolve, 4000));
      released = true;
    }
    await route.fulfill({ response });
  });
  await page.getByRole("button", { name: "Open Automation Studio" }).click();
  await page.getByRole("button", { name: "New from template" }).click();
  await page.getByLabel("Search templates").fill("scheduled");
  await page.getByRole("button", { name: /Scheduled pipeline review/ }).click();
  await page.getByRole("button", { name: "Create workflow" }).click();

  const canvas = page.getByRole("region", { name: "Automation Studio canvas" });
  await expect(canvas.locator(".studio-node")).toHaveCount(3);
  await expect.poll(() => released).toBe(true);
  await page.waitForTimeout(500);
  await expect(canvas.locator(".studio-node")).toHaveCount(3);
  await page.unroute("**/automation-studio/registry");
  await canvas.locator(".studio-node").nth(1).click();
  await expect(canvas.locator(".studio-node-selected")).toHaveCount(1);
  const settings = page.getByRole("complementary", { name: "Step settings" });
  await settings.getByLabel("title").fill("");
  await expect(page.getByRole("status").filter({ hasText: "Unsaved changes" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Publish" })).toBeDisabled();

  // Leaving with unsaved edits asks first, and staying keeps them.
  page.once("dialog", (dialog) => void dialog.dismiss());
  await openNav(page, "Overview");
  await expect(page.getByRole("heading", { level: 1, name: /Scheduled pipeline review/i })).toBeVisible();

  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("'title' is required for Create task.", { exact: false }).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Publish" })).toBeDisabled();
  await shot(page, "validation");

  await canvas.locator(".studio-node").nth(1).click();
  await settings.getByLabel("title").fill("Review the open pipeline");
  await shot(page, "node-configuration");
  await page.getByRole("button", { name: "Save draft" }).click();
  await page.getByRole("button", { name: "Publish" }).click();
  await page.getByRole("button", { name: "Activate", exact: true }).click();
  await expect(page.getByRole("button", { name: "Deactivate" })).toBeVisible();
  await expectAccessible(page, "editor");
  await shot(page, "editor");

  await page.getByRole("button", { name: "Run now" }).click();
  await expect(page.getByRole("dialog", { name: "Run workflow" })).toBeVisible();
  await shot(page, "run-dialog");
  await page.getByRole("button", { name: "Start run" }).click();
  await expect(inspector(page).locator(".ex-inspector-body > .badge")).toHaveText("Succeeded");
  await expect(inspector(page).getByRole("heading", { name: "Step timeline" })).toBeVisible();
  await expectAccessible(page, "run inspector");
  await shot(page, "run-inspector");
  // Leave the plan's active-workflow allowance free for later specs.
  const ctx = await context(page);
  for (const workflow of await api<(Workflow & { status: string })[]>(page, ctx, "get", "/automation-studio/workflows")) {
    if (workflow.status === "active") await retire(page, ctx, workflow);
  }
});

test("representative workflows persist real outcomes through approval and failure", async ({ page }) => {
  await signIn(page);
  const ctx = await context(page);
  const stamp = Date.now().toString(36);

  // 1. A created lead produces a linked task.
  const triage = await publishWorkflow(page, ctx, `New lead triage ${stamp}`, graph(
    [{ id: "trigger", type: "new_lead" }, { id: "task", type: "create_task", label: "Create triage task", config: { title: "Triage the new lead", lead_id: "$trigger.lead_id", due_in_seconds: 86400 } }, { id: "end", type: "end" }],
    [["trigger", "task"], ["task", "end"]]));
  const lead = await api<{ id: string }>(page, ctx, "post", "/leads", { title: `Fictional referral ${stamp}`, status: "new", source: "referral" });
  const triaged = await executionsFor(page, ctx, triage.id);
  expect(triaged.total).toBe(1);
  expect(triaged.items[0].state).toBe("succeeded");
  expect(triaged.items[0].records.map((record) => record.type).sort()).toEqual(["lead", "task"]);
  const tasks = await api<{ lead_id: string | null; title: string; due_at: string | null }[]>(page, ctx, "get", "/workflow-tasks");
  const task = tasks.filter((item) => item.lead_id === lead.id && item.title === "Triage the new lead");
  expect(task).toHaveLength(1);
  expect(task[0].due_at).not.toBeNull();
  evidence("evidence", "lead-triage", { execution: triaged.items[0], task: task[0] });
  await retire(page, ctx, triage);

  // 2. A conditional CRM update that must be approved, then resumes.
  const qualify = await publishWorkflow(page, ctx, `Qualify referral ${stamp}`, graph(
    [
      { id: "trigger", type: "manual_trigger" },
      { id: "check", type: "condition", label: "Came from a referral?", config: { field: "lead.source", operator: "equals", value: "referral" } },
      { id: "approve", type: "human_approval", label: "Approve qualification", config: { note: "Confirm the referral is genuine." } },
      { id: "update", type: "update_lead", label: "Mark lead qualified", config: { field: "status", value: "qualified" } },
      { id: "end", type: "end", label: "Done" },
      { id: "skip", type: "end", label: "Not a referral" },
    ],
    [["trigger", "check"], ["check", "approve", "true"], ["check", "skip", "false"], ["approve", "update"], ["update", "end"]]));
  const key = `p5-${stamp}-qualify`;
  const body = { input: { lead_id: lead.id }, idempotency_key: key };
  const run = await startRun(page, ctx, qualify.id, body);
  expect(run.state).toBe("awaiting_approval");
  const replay = await api<Run>(page, ctx, "post", `/automation-studio/workflows/${qualify.id}/runs`, body);
  expect(replay.id).toBe(run.id);
  const before = await api<{ status: string }>(page, ctx, "get", `/leads/${lead.id}`);
  expect(before.status).toBe("new");

  await openNav(page, "Executions");
  await page.getByLabel("State").selectOption("awaiting_approval");
  await page.getByRole("button", { name: new RegExp(`Qualify referral ${stamp}`) }).click();
  await expect(inspector(page).getByText("Approving resumes this workflow automatically.")).toBeVisible();
  await expect(inspector(page).locator(".ex-graph .studio-node-awaiting_approval")).toHaveCount(1);
  await shot(page, "approval-paused");
  await inspector(page).locator(".ex-graph").scrollIntoViewIfNeeded();
  await expect(inspector(page).locator(".ex-graph .studio-node-awaiting_approval")).toBeInViewport();
  await shot(page, "approval-paused-graph");
  await inspector(page).getByRole("heading", { name: "Step timeline" }).scrollIntoViewIfNeeded();
  await shot(page, "approval-paused-timeline");
  await inspector(page).getByRole("button", { name: "Review in Approvals" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Approvals" })).toBeVisible();

  await api(page, ctx, "post", `/approvals/${run.approval_id}/approve`, { note: "Referral confirmed (fictional)." });
  const again = await page.request.post(`${ctx.base}/approvals/${run.approval_id}/approve`, { headers: ctx.headers, data: {} });
  expect(again.ok()).toBe(false);
  const resumed = await executionsFor(page, ctx, qualify.id);
  const after = await api<{ status: string }>(page, ctx, "get", `/leads/${lead.id}`);
  expect(after.status).toBe("qualified");
  expect(resumed.total).toBe(1);
  expect(resumed.items[0].state).toBe("succeeded");
  evidence("evidence", "approval-gated-qualification", { replayedRunIsSame: replay.id === run.id, leadStatusBefore: before.status, leadStatusAfter: after.status, secondApprovalStatus: again.status(), execution: resumed.items[0] });
  await openNav(page, "Executions");
  await page.getByRole("button", { name: new RegExp(`Qualify referral ${stamp}`) }).click();
  await expect(inspector(page).locator(".ex-inspector-body > .badge")).toHaveText("Succeeded");
  await shot(page, "approval-resumed");

  await retire(page, ctx, qualify);

  // 3. A failing run becomes an Intelligence finding that opens the same execution.
  const broken = await publishWorkflow(page, ctx, `Follow up a missing lead ${stamp}`, graph(
    [{ id: "trigger", type: "manual_trigger" }, { id: "task", type: "create_task", label: "Create follow-up", config: { title: "Follow up", lead_id: "$input.lead_id" } }, { id: "end", type: "end" }],
    [["trigger", "task"], ["task", "end"]]));
  const failedRun = await startRun(page, ctx, broken.id, { input: { lead_id: "00000000-0000-4000-8000-000000000000" }, idempotency_key: `p5-${stamp}-broken` });
  expect(failedRun.state).toBe("failed");

  await openNav(page, "Intelligence");
  await page.getByRole("button", { name: "Run detection" }).first().click();
  const finding = page.getByText(`Automation run failed: Follow up a missing lead ${stamp}`).first();
  await expect(finding).toBeVisible({ timeout: 30_000 });
  await finding.click();
  await shot(page, "failure-finding");
  await page.getByRole("complementary", { name: "Finding details" }).getByRole("button", { name: "Open execution" }).click();
  await expect(inspector(page).locator(".ex-inspector-body > .badge")).toHaveText("Failed");
  await expect(inspector(page).getByRole("button", { name: "Retry failed step" })).toBeVisible();
  await shot(page, "failure-investigation");
  const failure = await executionsFor(page, ctx, broken.id);
  evidence("evidence", "failure-to-finding", { execution: failure.items[0] });
  await retire(page, ctx, broken);

  // Directory, then each width and theme.
  await openNav(page, "Workflows");
  await page.getByRole("button", { name: "Open Automation Studio" }).click();
  await expect(page.getByRole("button", { name: `Runs of ${triage.name}` })).toBeVisible();
  for (const theme of ["light", "dark"] as const) {
    await setTheme(page, theme);
    for (const [width, height] of [[1440, 900], [1280, 800], [768, 1024], [390, 844]] as const) {
      await page.setViewportSize({ width, height });
      const menu = page.getByRole("button", { name: "Open navigation" });
      if (await menu.isVisible()) await menu.click();
      await openNav(page, "Workflows");
      const studio = page.getByRole("button", { name: "Open Automation Studio" });
      if (await studio.isVisible()) await studio.click();
      const list = page.getByRole("button", { name: "All workflows" });
      if (await list.isVisible()) await list.click();
      await expect(page.getByRole("button", { name: `Runs of ${triage.name}` })).toBeVisible();
      await shot(page, `directory-${theme}-${width}`);
      if (width === 1280 || width === 390) await expectAccessible(page, `directory ${theme} ${width}`);
      await page.getByRole("button", { name: new RegExp(`^Qualify referral ${stamp}`) }).click();
      await expect(page.locator(".studio-node").first()).toBeVisible();
      await shot(page, `editor-${theme}-${width}`);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1), `${theme} ${width} overflow`).toBe(true);
      await page.getByRole("button", { name: "Runs", exact: true }).click();
      await page.getByRole("button", { name: new RegExp(`Qualify referral ${stamp}`) }).first().click();
      await expect(inspector(page)).toBeVisible();
      await shot(page, `executions-${theme}-${width}`);
      if (width === 1280 || width === 390) await expectAccessible(page, `executions ${theme} ${width}`);
    }
  }
});

test("switching workspace clears executions and Studio workflows", async ({ page }) => {
  await signIn(page);
  const ctx = await context(page);
  const name = `Switch check ${Date.now().toString(36)}`;
  const workflow = await publishWorkflow(page, ctx, name, graph(
    [{ id: "trigger", type: "manual_trigger" }, { id: "end", type: "end" }], [["trigger", "end"]]));
  await api(page, ctx, "post", `/automation-studio/workflows/${workflow.id}/runs`, { input: {}, idempotency_key: name });
  await retire(page, ctx, workflow);
  const created = await page.request.post("/api/v1/organizations", {
    headers: { ...ctx.headers, "Idempotency-Key": `p5-${Date.now()}` },
    data: { name: "Northwind Third", industry: "Retail", team_size_range: "1-5", goals: ["business_knowledge"] },
  });
  expect(created.ok(), await created.text()).toBe(true);
  await page.reload();
  await openNav(page, "Executions");
  await page.getByRole("button", { name: new RegExp(name) }).click();
  await expect(inspector(page)).toBeVisible();

  await page.getByRole("button", { name: /Switch workspace/ }).click();
  await page.getByRole("menuitem", { name: /Northwind Third/ }).or(page.getByRole("button", { name: /Northwind Third/ })).first().click();
  await openNav(page, "Executions");
  await expect(page.getByText("0 executions")).toBeVisible();
  await expect(page.getByText(name)).toHaveCount(0);
  await expect(inspector(page)).toHaveCount(0);
  await shot(page, "executions-empty-second-workspace");
  await openNav(page, "Workflows");
  await page.getByRole("button", { name: "Open Automation Studio" }).click();
  await expect(page.getByLabel("Search templates")).toBeVisible();
  await expect(page.getByText(name)).toHaveCount(0);
});
