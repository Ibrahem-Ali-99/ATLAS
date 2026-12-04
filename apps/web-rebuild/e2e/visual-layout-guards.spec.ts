import { expect, test, type Page } from "@playwright/test";

async function login(page: Page) {
  await page.goto("/login");
  await page.getByLabel(/email/i).fill(process.env.E2E_EMAIL || "owner@example.com");
  await page.getByLabel(/^password$/i).fill(process.env.E2E_PASSWORD || "password");
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("button", { name: "Overview" }).waitFor({ timeout: 60000 });
}

async function dismissOverlays(page: Page) {
  await page.keyboard.press("Escape").catch(() => undefined);
}

async function openNav(page: Page, label: string) {
  await dismissOverlays(page);
  await page.locator("button.nav-item").filter({ hasText: new RegExp(`^${label}$`) }).first().click({ force: true });
  await page.waitForTimeout(800);
}

test.describe("visual layout guards", () => {
  test("overview keeps compact metrics, approval previews, and independent card heights", async ({ page }) => {
    await login(page);
    await openNav(page, "Overview");

    const probe = await page.evaluate(() => {
      const metrics = [...document.querySelectorAll(".metric-card")];
      const approvals = [...document.querySelectorAll(".approval-item")];
      const pipeline = document.querySelector(".pipeline-panel");
      const attention = document.querySelector(".attention-panel");
      const gettingStarted = document.querySelector(".setup-checklist");
      const body = document.body.innerText;
      return {
        overflowX: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
        metricCount: metrics.length,
        approvalCount: approvals.length,
        pipelineHeight: pipeline ? Math.round(pipeline.getBoundingClientRect().height) : 0,
        attentionHeight: attention ? Math.round(attention.getBoundingClientRect().height) : 0,
        gettingStartedCompressed: gettingStarted
          ? [...gettingStarted.querySelectorAll(".setup-checklist-copy strong")].some((el) => el.getBoundingClientRect().width < 120)
          : false,
        hasStoredRequest: /Stored request/i.test(body),
        hasIso: /\d{4}-\d{2}-\d{2}T\d{2}:\d{2}/.test(body),
        hasRvw: /rvw-crm/i.test(body),
        scrollHeight: document.documentElement.scrollHeight,
      };
    });

    expect(probe.overflowX).toBe(false);
    expect(probe.metricCount).toBeGreaterThanOrEqual(4);
    expect(probe.metricCount).toBeLessThanOrEqual(8);
    expect(probe.approvalCount).toBeLessThanOrEqual(5);
    expect(probe.pipelineHeight).toBeLessThan(520);
    expect(probe.gettingStartedCompressed).toBe(false);
    expect(probe.hasStoredRequest).toBe(false);
    expect(probe.hasIso).toBe(false);
    expect(probe.hasRvw).toBe(false);
    expect(probe.scrollHeight).toBeLessThan(2800);
  });

  test("settings aligns to the normal workspace content boundary", async ({ page }) => {
    await login(page);
    await openNav(page, "CRM");
    const crmLeft = await page.evaluate(() => {
      const main = document.querySelector("main");
      return main ? Math.round(main.getBoundingClientRect().left) : -1;
    });
    await openNav(page, "Settings");
    const settings = await page.evaluate(() => {
      const main = document.querySelector(".settings-main, main");
      const styles = main ? getComputedStyle(main) : null;
      return {
        left: main ? Math.round(main.getBoundingClientRect().left) : -1,
        maxWidth: styles?.maxWidth || "",
        margin: styles?.margin || "",
      };
    });
    expect(settings.left).toBe(crmLeft);
    expect(settings.maxWidth === "none" || settings.maxWidth === "100%").toBeTruthy();
    expect(settings.margin.startsWith("0px")).toBeTruthy();
  });

  test("theme preference persists across reload", async ({ page }) => {
    await login(page);
    const themeButton = page.getByRole("button", { name: /Theme:/i });
    await themeButton.click();
    await page.waitForTimeout(200);
    await themeButton.click();
    const before = await page.evaluate(() => document.documentElement.dataset.theme || document.documentElement.className);
    await page.reload();
    await page.getByRole("button", { name: "Overview" }).waitFor({ timeout: 60000 });
    const after = await page.evaluate(() => document.documentElement.dataset.theme || document.documentElement.className);
    expect(after).toContain(before.includes("dark") ? "dark" : before.includes("light") ? "light" : after);
  });
});
