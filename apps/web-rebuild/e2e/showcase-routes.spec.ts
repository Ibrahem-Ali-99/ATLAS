import { expect, test, type Page } from "@playwright/test";

/** Every workspace route of the recorded showcase renders from the recording alone. */
const problems = new WeakMap<Page, string[]>();

test.beforeEach(async ({ page }) => {
  const found: string[] = [];
  problems.set(page, found);
  page.on("pageerror", (error) => found.push(`pageerror: ${error.message}`));
  page.on("console", (message) => {
    if (message.type() === "error" && !/favicon|404/.test(message.text())) found.push(`console: ${message.text()}`);
  });
  page.on("request", (request) => {
    if (request.url().includes("/api/v1/")) found.push(`live request: ${request.method()} ${request.url()}`);
  });
  await page.goto("workspace/");
  await expect(page.getByRole("heading", { level: 1, name: "Overview" })).toBeVisible();
});

test.afterEach(async ({ page }) => {
  const misses = await page.evaluate(() => globalThis.window.__ATLAS_SHOWCASE_UNRESOLVED__ ?? []);
  expect({ misses, problems: problems.get(page) }).toEqual({ misses: [], problems: [] });
});

async function open(page: Page, name: string) {
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: new RegExp(`^${name}`) }).first().click();
}

async function healthy(page: Page) {
  await expect(page.getByText(/This page couldn|Something went wrong|No showcase fixture/i)).toHaveCount(0);
  await expect(page.getByText(/Nothing was saved/)).toHaveCount(0);
}

test("every navigation route renders", async ({ page }) => {
  const nav = page.getByRole("navigation", { name: "Primary navigation" });
  const labels = (await nav.getByRole("button").allInnerTexts()).map((text) => text.split("\n")[0].trim()).filter(Boolean);
  expect(labels.length).toBeGreaterThanOrEqual(14);
  for (const label of labels) {
    // Agent Runs opens its detail drawer on arrival; close it before moving on.
    const close = page.locator(".run-drawer").getByRole("button", { name: "Close run details" });
    if (await close.isVisible()) await close.click();
    await open(page, label);
    await expect(page.locator("main h1").first(), label).toBeVisible();
    await page.waitForLoadState("networkidle");
    await healthy(page);
  }
});

test("a CRM record opens and offers no live change", async ({ page }) => {
  await open(page, "CRM");
  await page.getByRole("table").getByText("Harborline Holdings", { exact: true }).click();
  await expect(page.getByRole("heading", { level: 2, name: "Harborline Holdings" })).toBeVisible();
  await healthy(page);
});

test("an inbox conversation renders its messages", async ({ page }) => {
  await open(page, "Inbox");
  await page.locator(".conv-row").first().click();
  await expect(page.locator(".inbox-thread")).not.toContainText("Select a conversation");
  await healthy(page);
});

test("a recorded answer citation opens the cited passage", async ({ page }) => {
  await open(page, "Assistant");
  await page.locator('.turn-assistant, article[aria-label="ATLAS Assistant"]').first().waitFor({ timeout: 20_000 });
  await page.locator(".cite-chip").first().waitFor({ timeout: 20_000 });
  await page.locator(".cite-chip").first().click();
  const context = page.getByRole("complementary", { name: "Context" });
  await context.getByRole("button", { name: "Open document in Knowledge" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Knowledge" })).toBeVisible();
  await expect(page.locator(".passage-list article.cited")).toBeVisible();
  await healthy(page);
});

test("a finding, an approval and a run can be inspected", async ({ page }) => {
  await open(page, "Intelligence");
  await page.locator(".ic-row").first().click();
  await expect(page.getByRole("complementary", { name: "Finding details" })).toBeVisible();
  await open(page, "Approvals");
  await expect(page.getByRole("heading", { level: 1, name: "Approvals" })).toBeVisible();
  await page.waitForLoadState("networkidle");
  await open(page, "Executions");
  await page.getByRole("region", { name: "Execution history" }).getByRole("button").first().click();
  await expect(page.getByRole("complementary", { name: "Execution details" })).toBeVisible();
  await healthy(page);
});

test("analytics and monitoring show recorded figures", async ({ page }) => {
  await open(page, "Analytics");
  await expect(page.getByRole("region", { name: "Activity in the period" })).toBeVisible();
  // Export would need the live service, so the recording offers none.
  await expect(page.getByRole("button", { name: /^Export/ })).toHaveCount(0);
  await open(page, "Monitoring");
  await expect(page.locator("main")).not.toContainText("Healthy");
  await healthy(page);
});

test("the theme choice applies and survives navigation", async ({ page }) => {
  const toggle = page.getByRole("button", { name: /^Theme:/ });
  const before = await page.locator("html").getAttribute("data-theme");
  for (let step = 0; step < 3 && (await page.locator("html").getAttribute("data-theme")) === before; step += 1) await toggle.click();
  const after = await page.locator("html").getAttribute("data-theme");
  expect(after).not.toBe(before);
  await open(page, "CRM");
  await expect(page.locator("html")).toHaveAttribute("data-theme", String(after));
});

test("intelligence counts match the recorded findings", async ({ page }) => {
  await open(page, "Intelligence");
  const rows = page.getByRole("region", { name: "Finding lifecycle" }).getByRole("button", { name: /^Active/ });
  await expect(rows.locator("strong")).toHaveText("48");
  await expect(page.getByText("Detection has not run yet")).toHaveCount(0);
  await healthy(page);
});

test("detection rules say they were not recorded and offer nothing to change", async ({ page }) => {
  await open(page, "Intelligence");
  await page.getByRole("tab", { name: "Detection rules" }).click();
  const panel = page.getByRole("status").filter({ hasText: "not part of this recording" });
  await expect(panel).toBeVisible();
  await expect(panel.getByRole("button")).toHaveCount(0);
  await expect(page.getByRole("alert").filter({ hasText: "demonstration" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Save settings" })).toHaveCount(0);
});

test("detection is labelled read-only instead of offering a run", async ({ page }) => {
  await open(page, "Intelligence");
  await expect(page.getByRole("heading", { level: 1, name: "Intelligence Center" })).toBeVisible();
  await expect(page.getByText("Read-only demonstration · detection does not run")).toBeVisible();
  await expect(page.getByRole("button", { name: "Run detection" })).toHaveCount(0);
});

test("answers written for the demonstration say so and claim no timings", async ({ page }) => {
  await open(page, "Assistant");
  const label = "Prepared workspace scenario — not a live model transcript.";
  for (const title of [/Cold-chain/, /refusal/i]) {
    await page.locator(".assistant-history-list li").filter({ hasText: title }).getByRole("button").first().click();
    const answer = page.getByRole("article", { name: "ATLAS Assistant" }).first();
    await expect(answer.getByText(label)).toBeVisible();
    await answer.locator("button[aria-expanded]").first().click();
    await expect(answer).not.toContainText(/\d+ ms\b/);
  }
  // The fallback replies the showcase writes itself appear in a new conversation.
  await page.getByRole("button", { name: "New conversation", exact: true }).click();
  await page.getByRole("textbox", { name: "Ask ATLAS Assistant" }).fill("What is our Glacier-class satellite uplink policy?");
  await page.getByRole("button", { name: "Send question" }).click();
  await expect(page.getByText(/not part of the recorded Summit Lane showcase/i).last()).toBeVisible();
  await expect(page.getByRole("article", { name: "ATLAS Assistant" }).last().getByText(label)).toBeVisible();
  await healthy(page);

});

test("a typed question and its reply stay in a recorded conversation", async ({ page }) => {
  await open(page, "Assistant");
  await page.locator(".assistant-history-list li").filter({ hasText: /Cold-chain/ }).getByRole("button").first().click();
  const answers = page.getByRole("article", { name: "ATLAS Assistant" });
  await expect(answers.first()).toBeVisible();
  const before = await answers.count();
  const box = page.getByRole("textbox", { name: "Ask ATLAS Assistant" });
  for (const question of ["Do you ship to the moon?", "And to Mars?"]) {
    await box.fill(question);
    await page.getByRole("button", { name: "Send question" }).click();
    await expect(page.getByText(question, { exact: true })).toBeVisible();
  }
  await expect(answers).toHaveCount(before + 2);
  await expect(page.getByText("Do you ship to the moon?", { exact: true })).toBeVisible();

  // Free-typed questions are logged as outside the recording; nothing else may be.
  const misses = await page.evaluate(() => globalThis.window.__ATLAS_SHOWCASE_UNRESOLVED__?.splice(0) ?? []);
  expect(misses.filter((miss) => !miss.includes("/messages/stream"))).toEqual([]);
});

test("an action the recording cannot perform says nothing was saved", async ({ page }) => {
  await open(page, "Intelligence");
  const notice = page.getByRole("status").filter({ hasText: "Nothing was saved" });
  await expect(notice).toHaveCount(0);
  await page.locator(".ic-row").first().click();
  await page.getByRole("button", { name: "Acknowledge", exact: true }).click();
  await expect(notice).toBeVisible();
  await expect(page.getByText("Acknowledged. The condition is not marked as fixed.")).toHaveCount(0);
});
