import { createHmac, randomUUID } from "node:crypto";
import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { api, ask, openNav, signIn, uploadCorpus } from "./phase33-support";

/**
 * One fictional customer followed through the connected product. Every business operation goes
 * through the application's own screens or public endpoints; nothing is written to the database.
 */
const inboundSecret = process.env.ATLAS_INBOX_WEBHOOK_SECRET;
const apiOrigin = `http://127.0.0.1:${process.env.ATLAS_E2E_API_PORT ?? "8012"}`;
const out = process.env.ATLAS_P71_OUT;

async function shot(page: Page, name: string): Promise<void> {
  if (!out) return;
  mkdirSync(path.join(out, "screenshots"), { recursive: true });
  await page.screenshot({ path: path.join(out, "screenshots", `flagship-${name}.png`) });
}

type Figures = { inquiries: number; executions: Record<string, number>; problems: number };

test("a customer inquiry is carried through to a delivered, recorded follow-up", async ({ page }) => {
  test.skip(!inboundSecret, "Set ATLAS_INBOX_WEBHOOK_SECRET to a test value for this run.");
  await signIn(page);
  const session = await (await page.request.get("/api/v1/auth/me")).json();
  const orgId: string = session.memberships[0].organization_id;
  const ctx = { base: `/api/v1/organizations/${orgId}`, headers: { "X-CSRF-Token": session.csrf_token } };
  const figures = async (): Promise<Figures> => {
    const analytics = await api<{ leads_total: number; executions: { current_by_state: Record<string, number> } }>(page, ctx, "get", "/analytics?scope=all&period=30d");
    const diagnostics = await api<{ executions: { problems_total: number } }>(page, ctx, "get", "/diagnostics?scope=all");
    const inquiries = await api<{ total: number }>(page, ctx, "get", "/inquiries");
    return { inquiries: inquiries.total, executions: analytics.executions.current_by_state, problems: diagnostics.executions.problems_total };
  };
  const before = await figures();

  const run = Date.now().toString(36);
  const companyName = `Kestrel Dairy ${run}`;
  const contactName = `Rhea Marlow ${run}`;
  const email = `rhea.${run}@kestrel.example`;
  const subject = `Chilled onboarding for ${companyName}`;
  const message = "We need chilled storage onboarding for 40 pallets next month. What do you need from us?";

  // 1. The inquiry arrives through the signed inbound email endpoint.
  const body = JSON.stringify({ message_id: `<${randomUUID()}@kestrel.example>`, sender: email, recipient: "support@example.com", subject, body: message, channel: "email" });
  const timestamp = String(Math.floor(Date.now() / 1000));
  const signature = createHmac("sha256", inboundSecret!).update(`v1.${orgId}.${timestamp}.${body}`).digest("hex");
  const delivered = await page.request.post(`${ctx.base}/inbox/webhooks/inbound`, { headers: { "content-type": "application/json", "x-atlas-inbox-timestamp": timestamp, "x-atlas-inbox-signature": signature }, data: body });
  expect(delivered.ok(), await delivered.text()).toBe(true);

  // 2. CRM records: the company and contact are created, linked, and the intake records lead and inquiry.
  const company = await api<{ id: string }>(page, ctx, "post", "/companies", { name: companyName, industry: "Dairy" });
  const contact = await api<{ id: string }>(page, ctx, "post", "/contacts", { full_name: contactName, email, company_id: company.id });
  const listed = await api<{ items: { id: string; subject: string }[] }>(page, ctx, "get", `/inbox/directory?search=${encodeURIComponent(subject)}`);
  const conversationId = listed.items.find((item) => item.subject === subject)!.id;
  await api(page, ctx, "patch", `/inbox/${conversationId}/contact`, { contact_id: contact.id });
  await openNav(page, "Inbox");
  await page.getByLabel("Search conversations").fill(subject);
  await page.getByRole("button", { name: new RegExp(subject) }).first().click();
  const intake = page.waitForResponse((response) => response.url().includes("/crm-intake"));
  await page.getByRole("button", { name: "record this request as a lead" }).click();
  const recorded = (await (await intake).json()) as { lead_id: string; inquiry_id: string };
  await shot(page, "01-inbox-intake");

  const opportunity = await api<{ id: string }>(page, ctx, "post", "/opportunities", { title: `${companyName} chilled contract`, value: 36000, currency: "USD", stage: "new", owner_user_id: session.user.id, company_id: company.id, lead_id: recorded.lead_id });
  const task = await api<{ id: string }>(page, ctx, "post", "/workflow-tasks", { title: `Call ${contactName} back`, opportunity_id: opportunity.id, lead_id: recorded.lead_id, assignee_user_id: session.user.id, due_at: new Date(Date.now() - 3 * 86_400_000).toISOString(), priority: "high" });

  // 3. Business knowledge is indexed.
  await uploadCorpus(page, ctx, ["onboarding-requirements.txt"]);

  // 4-6. The Assistant is opened from the lead, so it receives a typed reference.
  await openNav(page, "CRM");
  await page.getByRole("navigation", { name: "CRM sections" }).getByRole("button", { name: "Leads" }).click();
  await page.getByLabel("Search leads").fill(subject);
  await page.getByRole("table").getByText(subject, { exact: true }).first().click();
  await shot(page, "02-lead-record");
  await page.getByRole("button", { name: "Identify relevant knowledge and next steps" }).click();
  await expect(page.getByLabel("Ask ATLAS Assistant")).toBeVisible();
  await expect(page.locator("main")).toContainText(subject);
  await expect(page.getByLabel("Ask ATLAS Assistant")).toBeVisible();
  await ask(page, `Which onboarding requirements apply to ${companyName}?`);
  const answer = page.getByRole("article", { name: "ATLAS Assistant" }).last();
  await expect(answer.locator(".answer-section.kind-documents")).toContainText("certificate of insurance");
  await shot(page, "03-evidence");

  // 7. A finding is detected from the persisted overdue follow-up.
  await openNav(page, "Intelligence");
  await page.getByRole("button", { name: "Run detection" }).first().click();
  await expect(page.getByText(/Detection finished/)).toBeVisible();
  const finding = page.locator(".ic-row", { hasText: `${companyName} chilled contract` });
  await finding.first().click();
  const details = page.getByRole("complementary", { name: "Finding details" });
  await expect(details).toContainText("Overdue follow-up");
  await shot(page, "04-finding");
  await details.getByRole("button", { name: "Prepare follow-up draft" }).click();
  const draft = page.getByRole("complementary", { name: "Proposed action" });
  await expect(draft).toContainText("has not been submitted anywhere");
  await draft.getByRole("button", { name: "Continue in Assistant" }).click();

  // 8-9. A follow-up is proposed; requesting approval sends nothing.
  await expect(page.getByLabel("Ask ATLAS Assistant")).toBeVisible();
  await ask(page, `Draft a follow-up for ${subject}`);
  await shot(page, "05-proposal");
  await page.getByRole("article", { name: "ATLAS Assistant" }).last().getByRole("button", { name: "Submit follow-up" }).click();
  const mail = async () => (await (await page.request.get(`${apiOrigin}/_acceptance/mail?recipient=${encodeURIComponent(email)}`)).json()) as { subject: string; body: string }[];
  await expect(async () => {
    const pending = await api<{ total: number }>(page, ctx, "get", `/approvals?status=pending&q=${encodeURIComponent(email)}`);
    expect(pending.total).toBe(1);
  }).toPass();
  expect(await mail()).toHaveLength(0);

  // 10-11. An administrator inspects, approves and then executes.
  await openNav(page, "Approvals");
  await page.getByLabel("Search approval requests").fill(email);
  const requests = page.getByRole("list", { name: "Approval requests" }).getByRole("button");
  await expect(requests).toHaveCount(1);
  await requests.first().click();
  const panel = page.getByRole("complementary", { name: "Approval details" });
  await expect(panel.getByRole("region", { name: "Requested operation" })).toContainText(email);
  const proposed = await panel.getByRole("figure", { name: "Proposed message" }).innerText();
  await shot(page, "06-approval-review");
  await panel.getByRole("button", { name: /^Approve/ }).click();
  await page.getByRole("dialog").getByRole("button", { name: /^Approve/ }).click();
  await expect(page.getByText(/Nothing has run yet/)).toBeVisible();
  expect(await mail()).toHaveLength(0);
  await page.getByRole("button", { name: "All states" }).click();
  await panel.getByRole("region", { name: "Decision" }).getByRole("button").filter({ hasText: /Execute/ }).click();
  await expect(panel.getByRole("region", { name: "Decision" })).toContainText("Executed", { timeout: 30_000 });
  await shot(page, "07-executed");

  // 12. The communication is persisted and was delivered to the local sink exactly once.
  const sent = await mail();
  expect(sent).toHaveLength(1);
  expect(sent[0].body).toContain(message.slice(0, 60));
  expect(proposed).toContain(message.slice(0, 60));
  const approvals = await api<{ items: { id: string; status: string }[] }>(page, ctx, "get", `/approvals?status=executed&q=${encodeURIComponent(email)}`);
  expect(approvals.items).toHaveLength(1);
  const approvalId = approvals.items[0].id;
  expect((await page.request.post(`${ctx.base}/approvals/${approvalId}/execute`, { headers: ctx.headers })).status()).toBe(409);
  expect(await mail()).toHaveLength(1);

  // 13. Execution details are inspectable.
  await openNav(page, "Executions");
  await page.getByLabel("Source").selectOption("action_request");
  await page.getByRole("region", { name: "Execution history" }).getByRole("button").first().click();
  await expect(page.getByRole("complementary", { name: "Execution details" })).toContainText("Succeeded");
  await shot(page, "08-execution");

  // 14. Analytics and Monitoring reflect the outcome.
  const after = await figures();
  expect(after.inquiries).toBe(before.inquiries + 1);
  expect(after.executions.succeeded ?? 0).toBeGreaterThan(before.executions.succeeded ?? 0);
  expect(after.problems).toBe(before.problems);
  await openNav(page, "Analytics");
  await expect(page.getByRole("region", { name: "Activity in the period" })).toBeVisible();
  await shot(page, "09-analytics");
  await openNav(page, "Monitoring");
  await expect(page.getByText("Loading diagnostics")).toHaveCount(0);
  await expect(page.locator("main")).toContainText("Signals");
  await shot(page, "10-monitoring");

  // Closing the loop: completing the task resolves the finding on the next detection run.
  await api(page, ctx, "patch", `/workflow-tasks/${task.id}`, { status: "completed" });
  await openNav(page, "Intelligence");
  await page.getByRole("button", { name: "Run detection" }).first().click();
  await expect(page.getByText(/Detection finished/)).toBeVisible();
  await expect(page.locator(".ic-row", { hasText: `${companyName} chilled contract` })).toHaveCount(0);

  if (out) {
    mkdirSync(out, { recursive: true });
    writeFileSync(path.join(out, "flagship-evidence.json"), `${JSON.stringify({
      transport: "Local SMTP sink started by the disposable e2e API. No external provider.",
      records: { conversationId, companyId: company.id, contactId: contact.id, leadId: recorded.lead_id, inquiryId: recorded.inquiry_id, opportunityId: opportunity.id, taskId: task.id, approvalId },
      figuresBefore: before, figuresAfter: after,
      delivered: { count: sent.length, subject: sent[0].subject },
      repeatExecuteStatus: 409,
    }, null, 2)}\n`);
  }
});
