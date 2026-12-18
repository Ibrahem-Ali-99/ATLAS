import AxeBuilder from "@axe-core/playwright";
import { appendFileSync, mkdirSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { api, ask, openNav, seedWorkspace, setTheme, shot, shotRoot, signIn, uploadCorpus, type Seed } from "./phase33-support";

const PHASE = process.env.P33_PHASE ?? "after";
const log = path.join(shotRoot, "..", "browser-answers.log");
mkdirSync(path.dirname(log), { recursive: true });

test.describe.configure({ mode: "serial" });

let page: Page;
let seed: Seed;

const lastAnswer = () => page.getByRole("article", { name: "ATLAS Assistant" }).last();
const composer = () => page.getByLabel("Ask ATLAS Assistant");
async function record(label: string): Promise<void> {
  appendFileSync(log, `\n=== ${label}\n${await lastAnswer().innerText()}\n`);
}
async function freshConversation(): Promise<void> {
  await openNav(page, "Assistant");
  const created = page.waitForResponse((response) => /\/conversations$/.test(response.url()) && response.request().method() === "POST");
  await page.getByRole("button", { name: "New conversation", exact: true }).click();
  await created;
  await expect(page.locator(".history-row.active")).toBeVisible();
  await expect(page.getByRole("article", { name: "ATLAS Assistant" })).toHaveCount(0);
}
async function openCrmRecord(section: "Companies" | "Leads", name: string): Promise<void> {
  await openNav(page, "CRM");
  await page.getByRole("navigation", { name: "CRM sections" }).getByRole("button", { name: section }).click();
  await page.getByRole("table").getByText(name, { exact: true }).first().click();
}

async function goto(surface: string): Promise<void> {
  const item = page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: surface });
  const onScreen = async (): Promise<boolean> => {
    // A closed drawer hides its items, so there is no box to wait for.
    if (!(await item.isVisible())) return false;
    const box = await item.boundingBox();
    return !!box && box.x >= 0 && box.x + box.width <= (page.viewportSize()?.width ?? 0) + 1;
  };
  if (!(await onScreen())) {
    await page.getByRole("button", { name: "Open navigation" }).click();
    await expect.poll(onScreen).toBe(true);
  }
  await item.click();
  if ((page.viewportSize()?.width ?? 9999) <= 820) await expect.poll(onScreen).toBe(false);
}

test.beforeAll(async ({ browser }) => {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  page = await context.newPage();
  await signIn(page);
  seed = await seedWorkspace(page);
  await uploadCorpus(page, seed);
});
test.afterAll(async () => { await page.close(); });

test("grounded answers cite a passage that opens in Knowledge with the passage highlighted", async () => {
  await openNav(page, "Assistant");
  // The Assistant reopens the last conversation, which another spec may have left behind.
  await freshConversation();
  await expect(page.getByRole("heading", { name: "How can I help?" })).toBeVisible();
  await shot(page, PHASE, "01-assistant-landing");
  await ask(page, "What is the cap on the payout for one pallet unless a higher value was declared?");
  await record("grounded");
  await shot(page, PHASE, "02-grounded-answer");
  await lastAnswer().locator(".cite-chip").first().click();
  const inspector = page.getByRole("complementary", { name: "Context" });
  await expect(inspector.getByText("Knowledge passage")).toBeVisible();
  await expect(inspector.getByText(/Snapshot|Passages the answer cited/)).toBeVisible();
  await shot(page, PHASE, "03-source-inspector");
  await inspector.getByRole("button", { name: "Open document in Knowledge" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Knowledge" })).toBeVisible();
  await expect(page.getByRole("tab", { name: /^Passages/ })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator(".passage-list article.cited")).toBeVisible();
  await shot(page, PHASE, "04-document-from-citation");
});

test("mixed answers separate stored records, quoted documents, missing information and rule-based steps", async () => {
  await freshConversation();
  await ask(page, "Which onboarding requirements apply to Aldwych Foods?");
  await record("mixed");
  const answer = lastAnswer();
  for (const kind of ["stored", "documents", "missing", "next"]) await expect(answer.locator(`.answer-section.kind-${kind}`)).toBeVisible();
  await expect(answer.locator(".answer-section.kind-stored")).toContainText("Current CRM data");
  await expect(answer.locator(".answer-section.kind-next")).toContainText("Rule-based");
  await shot(page, PHASE, "05-mixed-answer");
  // Each cited record opens itself, not merely some record of the same customer.
  for (const title of ["Aldwych ambient hub", "Aldwych Foods"]) {
    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Assistant" }).click();
    await lastAnswer().locator(".record-card, .cite-chip").filter({ has: page.getByText(title, { exact: true }) }).first().click();
    const inspector = page.getByRole("complementary", { name: "Context" });
    await expect(inspector.getByRole("heading", { level: 3, name: title, exact: true })).toBeVisible();
    await inspector.getByRole("button", { name: "Open record" }).click();
    await expect(page.getByRole("heading", { level: 2, name: title, exact: true })).toBeVisible();
    if (title === "Aldwych ambient hub") await shot(page, PHASE, "06-citation-opens-crm-record");
    await page.keyboard.press("Escape");
  }
});

test("weak related passages are labelled, not cited, and never listed as sources", async () => {
  await freshConversation();
  await ask(page, "How soon is a claim acknowledged and how soon is it decided?");
  await record("weak candidate");
  await shot(page, PHASE, "07-weak-or-limited-evidence");
  const weak = lastAnswer().locator(".answer-section.kind-weak");
  if (await weak.count()) {
    await expect(weak).toContainText("Not confirmed · not cited");
    await expect(weak).toContainText("do not establish the answer");
    await expect(weak.locator(".cite-chip, .record-card")).toHaveCount(0);
  }
  await expect(lastAnswer().locator(".source-block .cite-chip", { hasText: /weak|related/i })).toHaveCount(0);
});

test("an unsupported question yields no citation", async () => {
  await freshConversation();
  await ask(page, "What is the maximum number of pallets that can be claimed per month?");
  await record("unsupported");
  await expect(lastAnswer().locator(".cite-chip")).toHaveCount(0);
  await shot(page, PHASE, "08-unsupported-question");
});

test("proposals state operation, approval rule and next action, and approvals are never bypassed", async () => {
  await freshConversation();
  await ask(page, "Create a follow-up task for Harbor Desk");
  await record("task proposal");
  const task = lastAnswer().locator(".action-card").first();
  await expect(task).toBeVisible();
  await expect(task.locator(".action-facts")).toContainText("Not required");
  await shot(page, PHASE, "09-action-proposal-task");
  await task.getByRole("button", { name: "Create task" }).click();
  await expect(task).toContainText("Created");
  await expect(task.getByRole("button", { name: "Create task" })).toHaveCount(0);

  await freshConversation();
  await ask(page, "Draft a follow-up for Harbor Desk");
  await record("follow-up proposal");
  const draft = lastAnswer().locator(".action-card").first();
  await expect(draft).toBeVisible();
  await expect(draft.locator(".action-facts")).toContainText("nothing is sent until it is approved");
  await shot(page, PHASE, "09b-action-proposal-approval");
  await draft.getByRole("button", { name: "Submit follow-up" }).click();
  await expect(draft).toContainText("Waiting for approval");
  await expect(draft.getByRole("button", { name: /Open Approvals/ })).toBeVisible();
  await shot(page, PHASE, "09c-proposal-awaiting-approval");
});

test("CRM records open the Assistant with a typed reference and never auto-send", async () => {
  await openCrmRecord("Companies", "Aldwych Foods");
  await page.getByRole("button", { name: "Investigate this company" }).click();
  const tray = page.getByRole("group", { name: "Attached context" });
  await expect(tray).toContainText("Company");
  await expect(tray).toContainText("Aldwych Foods");
  await expect(composer()).toHaveValue(/Summarize this company/);
  await expect(page.getByRole("article", { name: "You" })).toHaveCount(0);
  await shot(page, PHASE, "10-crm-invocation");
  const sent = page.waitForRequest((request) => request.url().includes("/messages/stream"));
  await page.getByRole("button", { name: "Send question" }).click();
  const request = await sent;
  expect(request.postDataJSON().context).toEqual([{ type: "company", id: seed.companyId }]);
  await expect(page.getByRole("button", { name: "Stop generation" })).toHaveCount(0, { timeout: 90_000 });
  await record("crm invocation");
  await expect(lastAnswer()).toContainText("Aldwych");
  await shot(page, PHASE, "11-crm-invocation-answer");
  await tray.getByRole("button", { name: /Remove Aldwych Foods/ }).click();
  await expect(tray.getByText("No record is attached")).toBeVisible();
  await tray.getByRole("button", { name: /Back to CRM/ }).click();
  await expect(page.getByRole("button", { name: "Investigate this company" })).toBeVisible();
  await page.keyboard.press("Escape");
});

test("Inbox conversations open the Assistant with the inbox_conversation reference", async () => {
  await openNav(page, "Inbox");
  await page.getByText("Hello, we need chilled storage").first().click();
  await expect(page.getByRole("complementary", { name: "Customer context" })).toBeVisible();
  await shot(page, PHASE, "12-inbox-context");
  await page.getByRole("button", { name: "Investigate this conversation" }).click();
  const tray = page.getByRole("group", { name: "Attached context" });
  await expect(tray).toContainText("Inbox conversation");
  const sent = page.waitForRequest((request) => request.url().includes("/messages/stream"));
  await page.getByRole("button", { name: "Send question" }).click();
  expect((await sent).postDataJSON().context).toEqual([{ type: "inbox_conversation", id: seed.conversationId }]);
  await expect(page.getByRole("button", { name: "Stop generation" })).toHaveCount(0, { timeout: 90_000 });
  await record("inbox invocation");
  await shot(page, PHASE, "13-inbox-invocation-answer");
  await tray.getByRole("button", { name: /Back to Inbox/ }).click();
  await expect(page.getByRole("complementary", { name: "Customer context" }).or(page.getByRole("heading", { name: "Inbox" }))).toBeVisible();
});

test("an archived attached record is refused by the server and can be removed", async () => {
  const stray = await api<{ id: string }>(page, seed, "post", "/companies", { name: "Temporary Archive Co" });
  await openCrmRecord("Companies", "Temporary Archive Co");
  await page.getByRole("button", { name: "Investigate this company" }).click();
  await api(page, seed, "delete", `/companies/${stray.id}`);
  await page.getByRole("button", { name: "Send question" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "An attached record is unavailable" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Retry" })).toHaveCount(0);
  await expect(composer()).toHaveValue(/Summarize this company/);
  await shot(page, PHASE, "14-archived-context-error");
  await page.getByRole("button", { name: /Remove Temporary Archive Co/ }).click();
  await page.getByRole("button", { name: "Send question" }).click();
  await expect(page.getByRole("button", { name: "Stop generation" })).toHaveCount(0, { timeout: 90_000 });
  await expect(page.getByRole("article", { name: "ATLAS Assistant" }).last()).toBeVisible();
});

test("a provider error and a dropped stream are explained and recoverable", async () => {
  await freshConversation();
  await page.route("**/messages/stream", (route) => route.fulfill({ status: 502, contentType: "application/json", body: JSON.stringify({ error: { code: "llm_unavailable", message: "upstream down" } }) }));
  await composer().fill("Who are our customers?");
  await page.getByRole("button", { name: "Send question" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "The assistant is unavailable" })).toBeVisible();
  await shot(page, PHASE, "15-provider-error");
  await page.unroute("**/messages/stream");
  await page.getByRole("button", { name: "Retry" }).click();
  await expect(page.getByRole("button", { name: "Stop generation" })).toHaveCount(0, { timeout: 90_000 });
  await expect(page.getByRole("article", { name: "ATLAS Assistant" }).last()).toBeVisible();
  await page.route("**/messages/stream", (route) => route.abort("connectionreset"));
  await composer().fill("Who are our contacts?");
  await page.getByRole("button", { name: "Send question" }).click();
  // Next.js adds its own alert-role route announcer, so name the one meant.
  await expect(page.getByRole("alert").filter({ hasText: "The reply did not finish" })).toBeVisible();
  await page.unroute("**/messages/stream");
});

test("switching conversations during a reply never lets the late answer cross over", async () => {
  await freshConversation();
  await page.route("**/messages/stream", async (route) => { await new Promise((resolve) => setTimeout(resolve, 2500)); await route.continue(); });
  await composer().fill("What is the cap on the payout for one pallet unless a higher value was declared?");
  await page.getByRole("button", { name: "Send question" }).click();
  await expect(page.getByRole("button", { name: "Stop generation" })).toBeVisible();
  await page.getByRole("button", { name: "New conversation", exact: true }).click();
  await page.waitForTimeout(4000);
  await expect(page.getByRole("article", { name: "ATLAS Assistant" })).toHaveCount(0);
  await expect(page.getByRole("article", { name: "You" })).toHaveCount(0);
  await page.unroute("**/messages/stream");
});

test("switching workspace resets conversations, context, documents and search", async () => {
  const created = await page.request.post("/api/v1/organizations", {
    headers: { ...seed.headers, "Idempotency-Key": `p33-${Date.now()}` },
    data: { name: "Northwind Second", industry: "Retail", team_size_range: "1-5", goals: ["business_knowledge"] },
  });
  expect(created.ok(), await created.text()).toBe(true);
  await page.reload();
  await openNav(page, "Assistant");
  await expect(page.locator(".assistant-history-list li").first()).toBeVisible();
  await page.getByRole("button", { name: /Switch workspace/ }).click();
  await page.getByRole("menuitem", { name: /Northwind Second/ }).or(page.getByRole("button", { name: /Northwind Second/ })).first().click();
  await openNav(page, "Assistant");
  await expect(page.getByText("No conversations")).toBeVisible();
  await expect(page.getByRole("group", { name: "Attached context" })).toHaveCount(0);
  await openNav(page, "Knowledge");
  await expect(page.getByText("No knowledge files yet")).toBeVisible();
  await shot(page, PHASE, "16-second-workspace-empty");
  await page.getByRole("button", { name: /Switch workspace/ }).click();
  await page.getByRole("menuitem", { name: /Aldwych|Admin|Workspace/ }).or(page.locator(".org-menu button").first()).first().click();
});

test("knowledge upload validates, rejects duplicates and shows discrete processing states", async () => {
  await openNav(page, "Knowledge");
  await expect(page.getByLabel("Knowledge documents", { exact: true })).toBeVisible();
  await shot(page, PHASE, "17-knowledge-directory");
  await page.getByLabel("Knowledge documents", { exact: true }).getByRole("button", { name: /returns-and-claims/ }).click();
  const detail = page.getByRole("complementary", { name: /details/ });
  await expect(detail.getByText("Indexed passages")).toBeVisible();
  await expect(detail.getByText("Embedding model")).toBeVisible();
  await shot(page, PHASE, "18-document-detail");
  await detail.getByRole("tab", { name: /^Passages/ }).click();
  await shot(page, PHASE, "19-document-passages");

  await page.getByRole("button", { name: "Upload document" }).click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toContainText("up to");
  await shot(page, PHASE, "20-upload-dialog");
  await dialog.getByLabel("Choose a knowledge document").setInputFiles({ name: "notes.exe", mimeType: "application/octet-stream", buffer: Buffer.from("x") });
  await expect(dialog.getByRole("alert")).toContainText("not a supported type");
  await expect(dialog.getByRole("button", { name: "Upload and index" })).toBeDisabled();
  const note = `Quay gate token ${Date.now()}: the loading bay closes at 18:00 on Fridays.`;
  await dialog.getByLabel("Choose a knowledge document").setInputFiles({ name: "bay-hours.txt", mimeType: "text/plain", buffer: Buffer.from(note) });
  await dialog.getByRole("button", { name: "Upload and index" }).click();
  await expect(dialog).toHaveCount(0, { timeout: 30_000 });
  await expect(page.getByLabel("Knowledge documents", { exact: true }).getByRole("button", { name: /bay-hours/ })).toBeVisible();
  await expect(page.getByLabel("Knowledge documents", { exact: true }).getByRole("button", { name: /bay-hours/ })).toContainText("Indexed", { timeout: 90_000 });

  await page.getByRole("button", { name: "Upload document" }).click();
  await page.getByRole("dialog").getByLabel("Choose a knowledge document").setInputFiles({ name: "bay-hours-copy.txt", mimeType: "text/plain", buffer: Buffer.from(note) });
  await page.getByRole("dialog").getByRole("button", { name: "Upload and index" }).click();
  await expect(page.getByRole("dialog").getByRole("alert")).toContainText(/already in the library/i);
  await shot(page, PHASE, "21-duplicate-upload");
  await page.getByRole("dialog").getByRole("button", { name: "Cancel" }).click();
});

test("replacing a file queues re-indexing and keeps lifecycle actions available", async () => {
  await openNav(page, "Knowledge");
  const row = page.getByLabel("Knowledge documents", { exact: true }).getByRole("button", { name: /bay-hours/ });
  await row.click();
  await page.getByLabel(/Replace .* with a new file/).setInputFiles({ name: "bay-hours.txt", mimeType: "text/plain", buffer: Buffer.from(`Updated ${Date.now()}: the loading bay closes at 19:30 on Fridays.`) });
  await expect(row).toContainText(/version 2/, { timeout: 90_000 });
  await expect(row).toContainText("Indexed", { timeout: 90_000 });
  await page.getByRole("button", { name: "Archive", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Archive document" }).click();
  await expect(page.getByLabel("Knowledge documents", { exact: true }).getByRole("button", { name: /bay-hours/ })).toHaveCount(0);
  await page.getByRole("button", { name: "Filters" }).click();
  await page.getByLabel("Show archived").check();
  await page.getByLabel("Knowledge archived documents", { exact: true }).getByRole("button", { name: /bay-hours/ }).click();
  await page.getByRole("button", { name: "Restore" }).click();
  await page.getByLabel("Show archived").uncheck();
  await expect(page.getByLabel("Knowledge documents", { exact: true }).getByRole("button", { name: /bay-hours/ })).toBeVisible();
});

test("a failed replacement is shown as such, distinct from an unavailable document", async () => {
  await page.route("**/documents?*", async (route) => {
    const response = await route.fetch();
    const body = await response.json();
    body.items = body.items.map((item: { filename: string }, index: number) => index === 0
      ? { ...item, status: "ready", error_message: "Replacement not indexed: No text could be extracted from the document. The previous version is still searchable." }
      : index === 1 ? { ...item, status: "failed", error_message: "The embedding provider returned an unexpected response" }
      : index === 2 ? { ...item, status: "processing", source_metadata: { pending_replacement: { version: 2, filename: item.filename } } } : item);
    await route.fulfill({ response, json: body });
  });
  await page.reload();
  await openNav(page, "Knowledge");
  const rows = page.getByLabel("Knowledge documents", { exact: true }).locator("button.knowledge-row:not(.head)");
  await rows.nth(0).click();
  await expect(page.getByText("The replacement file could not be indexed.")).toBeVisible();
  await expect(page.getByText("previous version is unchanged and still searchable")).toBeVisible();
  await shot(page, PHASE, "22-replacement-failed");
  await rows.nth(1).click();
  await expect(page.getByText("Indexing failed. This document is not searchable.")).toBeVisible();
  await shot(page, PHASE, "23-indexing-failed");
  await rows.nth(2).click();
  await expect(page.getByRole("status").filter({ hasText: "Indexing the replacement file" })).toBeVisible();
  await shot(page, PHASE, "24-replacing-state");
  await page.unroute("**/documents?*");
});

test("both themes and four viewports stay usable without horizontal overflow or axe violations", async () => {
  await openNav(page, "Assistant");
  await freshConversation();
  await ask(page, "Which onboarding requirements apply to Aldwych Foods?");
  const sizes = [{ width: 1440, height: 900 }, { width: 1280, height: 800 }, { width: 768, height: 1024 }, { width: 390, height: 844 }];
  for (const theme of ["dark", "light"] as const) {
    await setTheme(page, theme);
    for (const size of sizes) {
      await page.setViewportSize(size);
      await page.waitForTimeout(600);
      for (const surface of ["Assistant", "Knowledge"] as const) {
        await goto(surface);
        await page.waitForTimeout(250);
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
        expect(overflow, `${surface} ${theme} ${size.width}`).toBeLessThanOrEqual(1);
        await shot(page, PHASE, `${surface.toLowerCase()}-${theme}-${size.width}`);
      }
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.waitForTimeout(600);
  for (const theme of ["dark", "light"] as const) {
    await setTheme(page, theme);
    for (const surface of ["Assistant", "Knowledge"] as const) {
      await goto(surface);
      const results = await new AxeBuilder({ page }).include("main").withTags(["wcag2a", "wcag2aa"]).analyze();
      const serious = results.violations.filter((item) => item.impact === "serious" || item.impact === "critical");
      appendFileSync(log, `\n=== axe ${surface} ${theme}: ${serious.map((item) => `${item.id}(${item.nodes.length})`).join(", ") || "none"}\n`);
      expect(serious.map((item) => item.id), `${surface} ${theme}`).toEqual([]);
    }
  }
});
