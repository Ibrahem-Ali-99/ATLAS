import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

async function openWorkspace(page: import("@playwright/test").Page) {
  await page.goto("site/");
  await page.getByRole("button", { name: "Open interactive showcase" }).first().click();
  await expect(page).toHaveURL(/\/workspace\/?$/);
}

async function analyze(page: import("@playwright/test").Page, label: string) {
  const results = await new AxeBuilder({ page }).analyze();
  const blockers = results.violations.filter(
    (v) => v.impact === "critical" || v.impact === "serious",
  );
  if (blockers.length) {
    const summary = blockers.map((v) => `${v.id} (${v.impact}): ${v.nodes.length} nodes`).join("; ");
    throw new Error(`${label}: ${summary}`);
  }
}

test.describe("Showcase accessibility (axe, incl. color-contrast)", () => {
  test("marketing and case study", async ({ page }) => {
    await page.goto("site/");
    await analyze(page, "site");
    await page.goto("demo/");
    await analyze(page, "demo");
    await page.goto("case-study/");
    await analyze(page, "case-study");
  });

  test("workspace modules and populated states", async ({ page }) => {
    await openWorkspace(page);
    await analyze(page, "overview");

    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Assistant" }).click();
    await page.locator('.turn-assistant, article[aria-label="ATLAS Assistant"]').first().waitFor({ timeout: 20_000 });
    await analyze(page, "assistant");

    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Agent Runs" }).click();
    await page.getByRole("heading", { level: 1, name: "Agent Runs" }).waitFor();
    await page.locator(".run-drawer").waitFor({ timeout: 20_000 });
    await analyze(page, "agent-runs");
    await page.locator(".run-drawer").getByRole("button", { name: "Close run details" }).click();
    await page.locator(".run-drawer").waitFor({ state: "detached" });

    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Automation Studio" }).click();
    await page.getByRole("heading", { name: "Visual workflow builder" }).waitFor();
    await page.locator(".studio-node strong").first().waitFor();
    await analyze(page, "automation-studio");

    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Executions" }).click();
    await page.getByRole("region", { name: "Execution history" }).getByRole("button").first().waitFor();
    await analyze(page, "executions");

    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "CRM" }).click();
    await analyze(page, "crm");

    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Knowledge" }).click();
    await analyze(page, "knowledge");

    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Approvals" }).click();
    await analyze(page, "approvals");

    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Intelligence" }).click();
    await analyze(page, "intelligence");

    for (const name of ["Inbox", "Analytics", "Monitoring"]) {
      await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: new RegExp(`^${name}`) }).click();
      await page.getByRole("heading", { level: 1, name: new RegExp(`^${name}`) }).waitFor();
      await analyze(page, name.toLowerCase());
    }
  });
});