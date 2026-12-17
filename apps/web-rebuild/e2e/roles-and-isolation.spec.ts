import { createHmac, randomUUID } from "node:crypto";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { api, ask, openNav, signIn, uploadCorpus } from "./phase33-support";

/** Role-limited views and workspace switching, on records this spec creates for itself. */
const staff = { email: "operator@example.com", password: "change-me-operator" };
const out = process.env.ATLAS_P71_OUT;
const inboundSecret = process.env.ATLAS_INBOX_WEBHOOK_SECRET;

async function shot(page: Page, name: string): Promise<void> {
  if (!out) return;
  mkdirSync(path.join(out, "screenshots"), { recursive: true });
  await page.screenshot({ path: path.join(out, "screenshots", `${name}.png`) });
}

async function context(page: Page) {
  const session = await (await page.request.get("/api/v1/auth/me")).json();
  const orgId: string = session.memberships[0].organization_id;
  return { orgId, userId: session.user.id as string, base: `/api/v1/organizations/${orgId}`, headers: { "X-CSRF-Token": session.csrf_token as string } };
}

/** A published Studio workflow with one completed run, retired again to respect the plan limit. */
async function studioRun(page: Page, ctx: Awaited<ReturnType<typeof context>>, name: string): Promise<string> {
  const graph = {
    schema_version: 1,
    nodes: [
      { id: "trigger", type: "manual_trigger", label: null, config: {}, ui: { x: 60, y: 140 } },
      { id: "end", type: "end", label: null, config: {}, ui: { x: 330, y: 140 } },
    ],
    edges: [{ id: "e0", source: "trigger", target: "end", source_handle: null, target_handle: null, label: null }],
  };
  const workflow = await api<{ id: string }>(page, ctx, "post", "/automation-studio/workflows", { name, slug: `${name.toLowerCase().replaceAll(" ", "-")}`, description: "Qualification workflow", graph });
  await api(page, ctx, "post", `/automation-studio/workflows/${workflow.id}/publish`);
  await api(page, ctx, "post", `/automation-studio/workflows/${workflow.id}/activate`);
  await api(page, ctx, "post", `/automation-studio/workflows/${workflow.id}/runs`, { input: {}, idempotency_key: name });
  await expect(async () => {
    const runs = await api<{ items: { state: string }[] }>(page, ctx, "get", `/executions?workflow_id=${workflow.id}`);
    expect(runs.items[0]?.state).toBe("succeeded");
  }).toPass();
  await api(page, ctx, "post", `/automation-studio/workflows/${workflow.id}/deactivate`);
  return workflow.id;
}

test("a staff account sees no administrator-only Studio execution information", async ({ page, browser }) => {
  await signIn(page);
  const ctx = await context(page);
  const name = `Admin only flow ${Date.now().toString(36)}`;
  await studioRun(page, ctx, name);
  type Summary = { total: number; items: { source: string; title: string }[] };
  const adminRuns = await api<Summary>(page, ctx, "get", "/executions?source=studio_run");
  expect(adminRuns.total).toBeGreaterThan(0);

  const staffContext = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const staffPage = await staffContext.newPage();
  try {
    await staffPage.goto("/login");
    await staffPage.getByLabel("Email address").fill(staff.email);
    await staffPage.getByLabel("Password").fill(staff.password);
    await staffPage.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(staffPage.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
    await expect(staffPage.locator("body")).not.toContainText(name);
    const staffCtx = await context(staffPage);
    expect(staffCtx.orgId).toBe(ctx.orgId);

    await openNav(staffPage, "Executions");
    await expect(staffPage.getByRole("heading", { level: 1, name: "Executions" })).toBeVisible();
    await expect(staffPage.getByText(/^\d+ executions?$/)).toBeVisible();
    await expect(staffPage.locator("main")).not.toContainText(name);
    await shot(staffPage, "staff-executions");

    for (const screen of ["Analytics", "Monitoring"]) {
      await openNav(staffPage, screen);
      await expect(staffPage.getByText("Studio workflow runs are visible to administrators only", { exact: false })).toBeVisible();
      await expect(staffPage.locator("main")).not.toContainText(name);
      await shot(staffPage, `staff-${screen.toLowerCase()}`);
    }

    // The interface is not the only guard: the same requests made directly are limited too.
    const listed = await api<Summary>(staffPage, staffCtx, "get", "/executions");
    expect(listed.items.filter((item) => item.source === "studio_run")).toHaveLength(0);
    for (const url of ["/automation-studio/workflows", "/executions?source=studio_run"]) {
      const response = await staffPage.request.get(`${staffCtx.base}${url}`);
      const body = await response.text();
      expect([200, 403], url).toContain(response.status());
      expect(body, url).not.toContain(name);
    }
  } finally {
    await staffContext.close();
  }
});

test("switching workspace never leaves the previous workspace's records on screen", async ({ page }) => {
  test.skip(!inboundSecret, "Set ATLAS_INBOX_WEBHOOK_SECRET to a test value for this run.");
  await signIn(page);
  const ctx = await context(page);
  const run = Date.now().toString(36);
  const marker = `Isolation ${run}`;
  const company = await api<{ id: string }>(page, ctx, "post", "/companies", { name: `${marker} company` });
  const contact = await api<{ id: string }>(page, ctx, "post", "/contacts", { full_name: `${marker} contact`, email: `iso.${run}@example.com`, company_id: company.id });
  const lead = await api<{ id: string }>(page, ctx, "post", "/leads", { title: `${marker} lead`, status: "qualified", source: "website", owner_user_id: ctx.userId, company_id: company.id, contact_id: contact.id });
  const opportunity = await api<{ id: string }>(page, ctx, "post", "/opportunities", { title: `${marker} opportunity`, value: 1000, currency: "USD", stage: "new", owner_user_id: ctx.userId, company_id: company.id, lead_id: lead.id });
  await api(page, ctx, "post", "/workflow-tasks", { title: `${marker} task`, opportunity_id: opportunity.id, lead_id: lead.id, assignee_user_id: ctx.userId, due_at: new Date(Date.now() - 2 * 86_400_000).toISOString(), priority: "high" });
  const subject = `${marker} message`;
  const inbound = JSON.stringify({ message_id: `<${randomUUID()}@example.com>`, sender: `iso.${run}@example.com`, recipient: "support@example.com", subject, body: `${marker} body`, channel: "email" });
  const timestamp = String(Math.floor(Date.now() / 1000));
  const signature = createHmac("sha256", inboundSecret!).update(`v1.${ctx.orgId}.${timestamp}.${inbound}`).digest("hex");
  const delivered = await page.request.post(`${ctx.base}/inbox/webhooks/inbound`, { headers: { "content-type": "application/json", "x-atlas-inbox-timestamp": timestamp, "x-atlas-inbox-signature": signature }, data: inbound });
  expect(delivered.ok(), await delivered.text()).toBe(true);
  const threads = await api<{ items: { id: string; subject: string }[] }>(page, ctx, "get", `/inbox/directory?search=${encodeURIComponent(subject)}`);
  const conversationId = threads.items.find((item) => item.subject === subject)!.id;
  await api(page, ctx, "patch", `/inbox/${conversationId}/contact`, { contact_id: contact.id });
  await api(page, ctx, "patch", `/inbox/${conversationId}/lead`, { lead_id: lead.id });
  await api(page, ctx, "post", `/inbox/${conversationId}/crm-intake`, { title: `${marker} lead` });
  await api(page, ctx, "post", `/inbox/${conversationId}/submit-for-approval`, { body: `${marker} reply`, recipient: `iso.${run}@example.com` });
  await uploadCorpus(page, ctx, ["dock-operations-procedure.txt"]);
  await studioRun(page, ctx, `${marker} flow`);
  await api(page, ctx, "post", "/insights/refresh");
  const second = await page.request.post("/api/v1/organizations", {
    headers: { ...ctx.headers, "Idempotency-Key": `iso-${run}` },
    data: { name: `Second ${run}`, industry: "Retail", team_size_range: "1-5", goals: ["business_knowledge"] },
  });
  expect(second.ok(), await second.text()).toBe(true);
  await page.reload();
  await openNav(page, "Assistant");
  await ask(page, `What do you know about ${marker} company?`);

  // Text that the surface shows for the first workspace, so the absence check is not vacuous.
  const surfaces: [string, string | RegExp][] = [
    ["Overview", marker],
    ["CRM", marker],
    ["Inbox", marker],
    ["Assistant", marker],
    ["Knowledge", "dock-operations-procedure"],
    ["Intelligence", marker],
    ["Approvals", marker],
    ["Workflows", marker],
    ["Executions", marker],
    ["Analytics", ""],
    ["Monitoring", ""],
  ];
  // Matched on the exact workspace name: other specs create names that start the same way.
  const switchTo = async (target: string) => {
    await page.getByRole("button", { name: /Switch workspace/ }).click();
    await page.locator(".org-menu").getByRole("button", { name: new RegExp(`^\\S+ ${target} ?(admin|Current organization)$`) }).click();
  };
  const results: { surface: string; shownBefore: boolean; leakedAfter: boolean }[] = [];
  const firstName = (await (await page.request.get("/api/v1/auth/me")).json()).memberships.find((item: { organization_id: string }) => item.organization_id === ctx.orgId).organization_name as string;
  const main = page.locator("main");
  const open = async (surface: string) => {
    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: new RegExp(`^${surface}`) }).click();
    if (surface === "Workflows") await page.getByRole("button", { name: "Open Automation Studio" }).click();
  };

  for (const [surface, expected] of surfaces) {
    await open(surface);
    if (expected) await expect(main, `${surface} shows the first workspace`).toContainText(expected);
    // Hold the first workspace's answers so requests are still in flight at the moment of switching.
    const hold = async (route: import("@playwright/test").Route) => {
      await new Promise((resolve) => setTimeout(resolve, 1500));
      await route.continue().catch(() => undefined);
    };
    await openNav(page, "Settings");
    await page.route(`**/api/v1/organizations/${ctx.orgId}/**`, hold);
    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: new RegExp(`^${surface}`) }).click();
    await switchTo(`Second ${run}`);
    await page.waitForTimeout(2500);
    await open(surface).catch(() => undefined);
    await expect(page.locator("body"), `${surface} after switching`).not.toContainText(marker);
    await expect(page.locator("body"), `${surface} after switching`).not.toContainText("dock-operations-procedure");
    results.push({ surface, shownBefore: Boolean(expected), leakedAfter: false });
    await page.unroute(`**/api/v1/organizations/${ctx.orgId}/**`, hold);
    await openNav(page, "Overview");
    await switchTo(firstName);
    await expect(page.getByRole("button", { name: new RegExp(`^${firstName} admin\\s*Switch workspace$`) })).toBeVisible();
  }
  if (out) writeFileSync(path.join(out, "workspace-isolation-evidence.json"), `${JSON.stringify({ heldResponseMs: 1500, results }, null, 2)}\n`);
});
