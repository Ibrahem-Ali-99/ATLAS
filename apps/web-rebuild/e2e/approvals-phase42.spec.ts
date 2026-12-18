import { createHmac, randomUUID } from "node:crypto";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { api, e2ePrimaryMembership, openNav, signIn, settled } from "./phase33-support";

// Screenshots and evidence are written only when a folder is supplied.
const shots = process.env.ATLAS_P42_SHOTS;
// Inbound mail is signed with a test value supplied to the disposable server for this run.
const inboundSecret = process.env.ATLAS_INBOX_WEBHOOK_SECRET ?? "";
const apiOrigin = `http://127.0.0.1:${process.env.ATLAS_E2E_API_PORT ?? "8012"}`;
// The disposable database already contains this account with the staff role.
const staff = { email: "operator@example.com", password: "change-me-operator" };

type Ctx = { base: string; headers: Record<string, string>; orgId: string; userId: string };
type Mail = { subject: string; body: string };
type Listed = { total: number; items: { id: string; status: string; action_type: string; context: { effective_status: string; execution: Record<string, unknown> } }[] };

async function shot(page: Page, name: string): Promise<void> {
  if (!shots) return;
  await page.waitForTimeout(450);
  mkdirSync(shots, { recursive: true });
  await page.screenshot({ path: path.join(shots, `${name}.png`) });
}

async function context(page: Page): Promise<Ctx> {
  const session = await page.request.get("/api/v1/auth/me").then((response) => response.json());
  const orgId = e2ePrimaryMembership(session).organization_id as string;
  return { base: `/api/v1/organizations/${orgId}`, headers: { "X-CSRF-Token": session.csrf_token }, orgId, userId: session.user.id };
}

async function mailFor(page: Page, recipient: string): Promise<Mail[]> {
  const response = await page.request.get(`${apiOrigin}/_acceptance/mail?recipient=${encodeURIComponent(recipient)}`);
  expect(response.ok()).toBe(true);
  return response.json();
}

async function customer(page: Page, ctx: Ctx, key: string) {
  const email = `${key}-${Date.now()}@harbor.example`;
  const company = await api<{ id: string }>(page, ctx, "post", "/companies", { name: `Harbor Dental ${key}` });
  const contact = await api<{ id: string }>(page, ctx, "post", "/contacts", { full_name: `Dana ${key}`, email, company_id: company.id });
  const lead = await api<{ id: string }>(page, ctx, "post", "/leads", { title: `Implant programme ${key}`, status: "new", source: "website", owner_user_id: ctx.userId, company_id: company.id, contact_id: contact.id });
  const inquiry = await api<{ id: string }>(page, ctx, "post", "/inquiries", { subject: `Implant pricing ${key}`, body: "Could you share pricing and a time to talk?", lead_id: lead.id, company_id: company.id, contact_id: contact.id });
  return { email, companyId: company.id, contactId: contact.id, leadId: lead.id, inquiryId: inquiry.id };
}

async function conversation(page: Page, ctx: Ctx, who: Awaited<ReturnType<typeof customer>>, subject: string): Promise<string> {
  const body = JSON.stringify({ message_id: `<${randomUUID()}@harbor.example>`, sender: who.email, recipient: "support@example.com", subject, body: "Hello, can you confirm when we can come in?", channel: "email" });
  const timestamp = String(Math.floor(Date.now() / 1000));
  const signature = createHmac("sha256", inboundSecret).update(`v1.${ctx.orgId}.${timestamp}.${body}`).digest("hex");
  const delivered = await page.request.post(`${ctx.base}/inbox/webhooks/inbound`, { headers: { "content-type": "application/json", "x-atlas-inbox-timestamp": timestamp, "x-atlas-inbox-signature": signature }, data: body });
  expect(delivered.ok(), await delivered.text()).toBe(true);
  const listed = await api<{ items: { id: string; subject: string }[] }>(page, ctx, "get", `/inbox/directory?search=${encodeURIComponent(subject)}`);
  const id = listed.items.find((item) => item.subject === subject)!.id;
  await api(page, ctx, "patch", `/inbox/${id}/contact`, { contact_id: who.contactId });
  await api(page, ctx, "patch", `/inbox/${id}/lead`, { lead_id: who.leadId });
  return id;
}

async function expectAccessible(page: Page, label: string): Promise<void> {
  // Scoped to this module. The shared header has its own label finding, recorded in the report.
  await settled(page);
  const results = await new AxeBuilder({ page }).include("main.ap").analyze();
  const blockers = results.violations.filter((violation) => violation.impact === "critical" || violation.impact === "serious");
  expect(blockers.map((violation) => `${violation.id}: ${violation.nodes.map((node) => node.target.join(" ")).join(", ")}`), label).toEqual([]);
}

const inspector = (page: Page) => page.getByRole("complementary", { name: "Approval details" });
const rows = (page: Page) => page.getByRole("list", { name: "Approval requests" }).getByRole("button");

async function openApprovals(page: Page): Promise<void> {
  await openNav(page, "Approvals");
  await expect(page.getByRole("heading", { level: 1, name: "Approvals" })).toBeVisible();
}

async function find(page: Page, text: string): Promise<void> {
  await page.getByLabel("Search approval requests").fill(text);
  // The search is debounced; wait until the directory reflects it before using a row.
  await page.waitForTimeout(600);
  await expect(page.getByRole("list", { name: "Approval requests" }).or(page.getByRole("button", { name: "Reset filters" })).first()).toBeVisible();
}

test("an Inbox reply is requested, reviewed, approved, executed and delivered exactly as shown", async ({ page, browser }) => {
  test.skip(!inboundSecret, "Set ATLAS_INBOX_WEBHOOK_SECRET to a test value for this run.");
  await signIn(page);
  const ctx = await context(page);
  const who = await customer(page, ctx, "Inbox");
  const subject = `Visit time ${Date.now()}`;
  const conversationId = await conversation(page, ctx, who, subject);
  const reply = "Thursday at 10:00 works. Please arrive ten minutes early.";

  // Compose in the Inbox and request approval. Nothing is sent.
  await openNav(page, "Inbox");
  await page.getByLabel("Search conversations").fill(subject);
  await page.getByRole("button", { name: new RegExp(subject) }).first().click();
  await page.getByLabel("Reply message").fill(reply);
  await shot(page, "inbox-01-compose");
  await page.getByRole("form", { name: "Reply" }).getByRole("button", { name: /approval/i }).click();
  await expect(page.getByText(/Approval requested/)).toBeVisible();
  expect(await mailFor(page, who.email)).toHaveLength(0);

  // The request shows the real recipient, content and records.
  await openApprovals(page);
  await find(page, who.email);
  await expect(rows(page)).toHaveCount(1);
  await rows(page).first().click();
  const panel = inspector(page);
  await expect(panel.getByRole("region", { name: "Requested operation" })).toContainText(who.email);
  await expect(panel.getByRole("figure", { name: "Proposed message" })).toContainText(reply);
  await expect(panel.getByRole("region", { name: "Affected records" })).toContainText("Dana Inbox");
  await shot(page, "inbox-02-review");

  // A staff member can read it but cannot decide or execute it.
  const staffContext = await browser.newContext();
  const staffPage = await staffContext.newPage();
  await staffPage.goto("/login");
  await staffPage.getByLabel("Email address").fill(staff.email);
  await staffPage.getByLabel("Password").fill(staff.password);
  await staffPage.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(staffPage.getByRole("heading", { level: 1, name: /^Overview$/ })).toBeVisible();
  await openApprovals(staffPage);
  await find(staffPage, who.email);
  await rows(staffPage).first().click();
  await expect(inspector(staffPage).getByText(/Only an administrator/)).toBeVisible();
  await expect(inspector(staffPage).getByRole("button", { name: /Approve/ })).toHaveCount(0);
  await shot(staffPage, "permissions-staff-read-only");
  const listed = await api<Listed>(page, ctx, "get", `/approvals?q=${encodeURIComponent(who.email)}`);
  const approvalId = listed.items[0].id;
  const staffSession = await staffPage.request.get("/api/v1/auth/me").then((response) => response.json());
  for (const action of ["approve", "execute"]) {
    const refused = await staffPage.request.post(`${ctx.base}/approvals/${approvalId}/${action}`, { headers: { "X-CSRF-Token": staffSession.csrf_token }, data: {} });
    expect(refused.status()).toBe(403);
  }
  await staffContext.close();

  // Approve, then execute as a separate step.
  await panel.getByRole("button", { name: /Approve/ }).click();
  await expect(page.getByRole("dialog")).toContainText(who.email);
  await expect(page.getByRole("dialog")).toContainText(reply);
  await shot(page, "inbox-03-confirm");
  await page.getByRole("dialog").getByRole("button", { name: "Approve message" }).click();
  await expect(page.getByText(/Nothing has run yet/)).toBeVisible();
  expect(await mailFor(page, who.email)).toHaveLength(0);
  await page.getByRole("button", { name: "All states" }).click();
  await expect(panel.getByRole("region", { name: "Execution" })).toContainText("Not run yet");
  await shot(page, "inbox-04-approved-not-executed");

  await panel.getByRole("region", { name: "Decision" }).getByRole("button").filter({ hasText: "Execute and deliver" }).click();
  await expect(panel.getByRole("region", { name: "Decision" })).toContainText("Executed", { timeout: 30_000 });
  await shot(page, "inbox-05-executed");

  const delivered = await mailFor(page, who.email);
  expect(delivered).toHaveLength(1);
  expect(delivered[0].body).toContain(reply);
  const repeated = await page.request.post(`${ctx.base}/approvals/${approvalId}/execute`, { headers: ctx.headers });
  expect(repeated.status()).toBe(409);
  expect(await mailFor(page, who.email)).toHaveLength(1);
  const thread = await api<{ messages: { direction: string; body: string; delivery_status: string }[] }>(page, ctx, "get", `/inbox/${conversationId}`);
  const outbound = thread.messages.filter((message) => message.direction === "outbound" && message.body.includes(reply));
  expect(outbound).toHaveLength(1);

  // Connected navigation returns to the conversation and to the CRM record.
  await panel.getByRole("button", { name: /^Open conversation/ }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Inbox" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Conversation", exact: true })).toContainText(reply);
  await shot(page, "inbox-06-conversation-after");

  if (shots) {
    const after = await api<Listed>(page, ctx, "get", `/approvals?status=executed&q=${encodeURIComponent(who.email)}`);
    writeFileSync(
      path.join(shots, "..", "inbox-delivery-evidence.json"),
      JSON.stringify(
        {
          transport: "Local SMTP sink started by the disposable e2e API (tests/smtp_sink.py). Not Mailpit, not an external provider.",
          approval: { status: after.items[0].status, execution: after.items[0].context.execution },
          sink_messages_to_recipient: delivered.length,
          repeat_execute_http_status: repeated.status(),
          outbound_inbox_messages: outbound.map((message) => ({ delivery_status: message.delivery_status })),
        },
        null,
        2,
      ),
    );
  }
});

test("the directory filters and pages, and inspection, rejection, conflicts and invalid targets behave", async ({ page }) => {
  await signIn(page);
  const ctx = await context(page);
  const who = await customer(page, ctx, "Review");
  const other = await customer(page, ctx, "Drift");
  await api(page, ctx, "post", "/agent-runs", { inquiry_id: who.inquiryId });
  await api(page, ctx, "post", "/agent-runs", { inquiry_id: other.inquiryId });
  const start = new Date(Date.now() + 5 * 24 * 3600 * 1000);
  start.setUTCHours(10, 0, 0, 0);
  await api(page, ctx, "post", "/calendar/requests", { lead_id: who.leadId, starts_at: start.toISOString(), ends_at: new Date(start.getTime() + 30 * 60_000).toISOString() });
  for (let index = 0; index < 6; index += 1) {
    const extra = await customer(page, ctx, `Queue${index}`);
    await api(page, ctx, "post", "/agent-runs", { inquiry_id: extra.inquiryId });
  }

  await openApprovals(page);
  await expect(rows(page)).toHaveCount(12);
  await shot(page, "01-directory");
  await page.getByRole("navigation", { name: "Approval pages" }).getByRole("button", { name: "Next" }).click();
  await expect(page.getByText(/Page 2 of/)).toBeVisible();
  await page.getByRole("navigation", { name: "Approval pages" }).getByRole("button", { name: "Previous" }).click();
  await page.getByRole("group", { name: "Origin" }).getByRole("button", { name: /Calendar/ }).click();
  await expect(rows(page)).toHaveCount(1);
  await rows(page).first().click();
  const panel = inspector(page);
  await expect(panel.getByRole("region", { name: "Requested operation" })).toContainText(/Start/);
  await shot(page, "02-inspector-appointment");
  await page.getByRole("group", { name: "Origin" }).getByRole("button", { name: /Calendar/ }).click();

  // An empty search has its own state.
  await find(page, "no-such-request-anywhere");
  await expect(page.getByRole("button", { name: "Reset filters" })).toBeVisible();
  await shot(page, "03-empty-filtered");
  await page.getByRole("button", { name: "Reset filters" }).click();

  // A CRM change proposal: current and proposed values, then a typed link to the record.
  await find(page, "programme Review");
  await page.getByLabel("Filter by operation").selectOption("update_lead");
  await expect(rows(page)).toHaveCount(1);
  await rows(page).first().click();
  await expect(panel.getByRole("region", { name: "Proposed changes" })).toContainText("Current value");
  await shot(page, "04-inspector-lead-change");
  await panel.getByRole("region", { name: "Affected records" }).getByRole("button", { name: /Implant programme Review/ }).click();
  await expect(page.getByText("Implant programme Review").first()).toBeVisible();
  await shot(page, "05-crm-record-link");
  await page.getByRole("button", { name: "Close record details" }).last().click();

  // Internal write: approve, execute, linked result.
  await openApprovals(page);
  await find(page, "programme Review");
  await page.getByLabel("Filter by operation").selectOption("update_lead");
  await expect(rows(page)).toHaveCount(1);
  await rows(page).first().click();
  await panel.getByRole("button", { name: /Approve/ }).click();
  await shot(page, "06-confirm-internal");
  await page.getByRole("dialog").getByRole("button", { name: "Approve request" }).click();
  await expect(page.getByText(/Nothing has run yet/)).toBeVisible();
  await page.getByRole("button", { name: "All states" }).click();
  await panel.getByRole("region", { name: "Decision" }).getByRole("button").first().click();
  await expect(panel.getByRole("region", { name: "Decision" })).toContainText("Executed", { timeout: 30_000 });
  await shot(page, "07-executed-internal");

  // Rejection keeps a reason and changes nothing.
  await openNav(page, "Overview");
  await openApprovals(page);
  await find(page, "programme Drift");
  await page.getByLabel("Filter by operation").selectOption("update_lead");
  await expect(rows(page)).toHaveCount(1);
  await rows(page).first().click();
  await panel.getByRole("button", { name: /Reject/ }).click();
  await page.getByRole("dialog").getByLabel("Reason for the requester").fill("Qualification call has not happened yet.");
  await shot(page, "08-reject-dialog");
  await page.getByRole("dialog").getByRole("button", { name: "Reject request" }).click();
  await expect(page.getByText(/Nothing was changed/).first()).toBeVisible();
  await page.getByRole("button", { name: "All states" }).click();
  await expect(panel.getByRole("region", { name: "Decision" })).toContainText("Qualification call");
  await shot(page, "09-rejected");

  // A target archived after the proposal blocks approval.
  await api(page, ctx, "delete", `/leads/${other.leadId}`);
  await page.getByLabel("Filter by operation").selectOption("request_appointment");
  await find(page, "");
  await page.getByLabel("Filter by operation").selectOption("prepare_customer_response");
  await find(page, "programme Drift");
  await expect(rows(page)).toHaveCount(1);
  await rows(page).first().click();
  await expect(panel.getByRole("region", { name: "Decision" })).toContainText("Cannot run as proposed");
  await expect(panel.getByRole("button", { name: /Approve/ })).toBeDisabled();
  await shot(page, "10-invalid-target");

  // Someone else decides while the confirmation is open.
  await find(page, "programme Queue0");
  await page.getByLabel("Filter by operation").selectOption("update_lead");
  // The previous filter also showed one row, so wait for the row to be the lead update itself.
  await expect(rows(page)).toHaveCount(1);
  await expect(rows(page).first()).toContainText("Update lead");
  await rows(page).first().click();
  await panel.getByRole("button", { name: /Approve/ }).click();
  const pending = await api<Listed>(page, ctx, "get", "/approvals?q=programme%20Queue0&operation=update_lead");
  await api(page, ctx, "post", `/approvals/${pending.items[0].id}/reject`, { note: "Decided in another session." });
  await page.getByRole("dialog").getByRole("button", { name: "Approve request" }).click();
  await expect(page.getByRole("dialog")).toContainText("already decided");
  await shot(page, "11-decision-conflict");
  await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();

  // A load failure is stated and can be retried.
  await page.route("**/approvals?*", (route) => route.fulfill({ status: 500, contentType: "application/json", body: "{}" }));
  await openNav(page, "Overview");
  await openApprovals(page);
  await expect(page.locator(".ap").getByRole("alert")).toContainText("Could not load approvals");
  await shot(page, "12-load-error");
  await page.unroute("**/approvals?*");
  await page.locator(".ap").getByRole("alert").getByRole("button", { name: "Retry" }).click();
  await expect(rows(page).first()).toBeVisible();

  // Both themes, four widths, list and inspector.
  for (const scheme of ["light", "dark"] as const) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.evaluate((value) => localStorage.setItem("atlas.theme", value), scheme);
    await page.reload();
    await openApprovals(page);
    await expect(rows(page).first()).toBeVisible();
    await expect(page.locator("html")).toHaveAttribute("data-theme", scheme);
    for (const [width, height] of [[1440, 900], [1280, 800], [768, 1024], [390, 844]] as const) {
      await page.setViewportSize({ width, height });
      // The layout follows the media query a render later; count() below does not wait for it.
      await expect(page.locator(".ic-layout.with-detail")).toHaveCount(width < 1100 ? 0 : 1);
      // A selection made at a wider size stays open as a drawer on narrow screens.
      const open = inspector(page).getByRole("button", { name: "Close approval details" });
      if (width < 1100 && (await open.count()) > 0) await open.click();
      if (width < 1100) await expect(inspector(page)).toHaveCount(0);
      await expect(rows(page).first()).toBeVisible();
      await shot(page, `responsive-${scheme}-${width}-list`);
      await rows(page).first().click();
      await expect(inspector(page).getByRole("region", { name: "Decision" })).toBeVisible();
      await shot(page, `responsive-${scheme}-${width}-detail`);
      if (width === 1280 || width === 390) await expectAccessible(page, `${scheme} ${width}px`);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow, `no horizontal overflow at ${width}px`).toBeLessThanOrEqual(1);
      const close = inspector(page).getByRole("button", { name: "Close approval details" });
      if (width < 1100) await close.click();
    }
  }
});

test("switching workspace clears the directory, selection, search and inspector", async ({ page }) => {
  await signIn(page);
  const ctx = await context(page);
  const who = await customer(page, ctx, "Switch");
  await api(page, ctx, "post", "/agent-runs", { inquiry_id: who.inquiryId });
  const created = await page.request.post("/api/v1/organizations", {
    headers: { ...ctx.headers, "Idempotency-Key": `p42-${Date.now()}` },
    data: { name: "Northwind Second", industry: "Retail", team_size_range: "1-5", goals: ["business_knowledge"] },
  });
  expect(created.ok(), await created.text()).toBe(true);
  await page.reload();
  await openApprovals(page);
  await find(page, "programme Switch");
  await rows(page).first().click();
  await expect(inspector(page).getByRole("region", { name: "Decision" })).toBeVisible();

  await page.getByRole("button", { name: /Switch workspace/ }).click();
  await page.getByRole("menuitem", { name: /Northwind Second/ }).or(page.getByRole("button", { name: /Northwind Second/ })).first().click();
  await openApprovals(page);
  await expect(page.getByText("Nothing to review")).toBeVisible();
  await expect(page.getByLabel("Search approval requests")).toHaveValue("");
  await expect(page.getByText("Implant programme Switch")).toHaveCount(0);
  await expect(inspector(page).getByText("Select a request")).toBeVisible();
  await shot(page, "13-second-workspace-empty");
});
