import { expect, test, type Page } from "@playwright/test";

const admin = { email: "admin@example.com", password: "change-me-admin" };

async function signIn(page: Page): Promise<void> {
  const login = page.waitForResponse((response) => response.url().includes("/api/v1/auth/login"));
  await page.goto("/login");
  await page.getByLabel("Email address").fill(admin.email);
  await page.getByLabel("Password").fill(admin.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  const response = await login;
  expect(response.ok(), `login status ${response.status()}`).toBe(true);
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible();
}

async function dismissOverlays(page: Page) {
  await page.keyboard.press("Escape").catch(() => undefined);
}

async function openNav(page: Page, label: string) {
  await dismissOverlays(page);
  await page.locator("button.nav-item").filter({ hasText: label }).first().click({ force: true });
  await page.waitForTimeout(800);
}

test.describe("visual layout guards", () => {
  test("overview keeps compact metrics, approval previews, and independent card heights", async ({ page }) => {
    await signIn(page);
    await openNav(page, "Overview");

    const probe = await page.evaluate(() => {
      const metrics = [...document.querySelectorAll(".metric-card")];
      const approvals = [...document.querySelectorAll(".approval-item")];
      const pipeline = document.querySelector(".pipeline-panel");
      const attention = document.querySelector(".attention-panel");
      const overviewGrid = document.querySelector(".overview-grid");
      const gettingStarted = document.querySelector(".setup-checklist");
      const body = document.body.innerText;
      return {
        overflowX: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1,
        metricCount: metrics.length,
        approvalCount: approvals.length,
        pipelineHeight: pipeline ? Math.round(pipeline.getBoundingClientRect().height) : 0,
        attentionHeight: attention ? Math.round(attention.getBoundingClientRect().height) : 0,
        gridAlign: overviewGrid ? getComputedStyle(overviewGrid).alignItems : "",
        gettingStartedCompressed: gettingStarted
          ? [...gettingStarted.querySelectorAll(".setup-checklist-copy strong")].some(
              (el) => el.getBoundingClientRect().width < 120,
            )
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
    expect(probe.gridAlign).toBe("start");
    expect(probe.pipelineHeight).toBeLessThan(700);
    expect(probe.gettingStartedCompressed).toBe(false);
    expect(probe.hasStoredRequest).toBe(false);
    expect(probe.hasIso).toBe(false);
    expect(probe.hasRvw).toBe(false);
    expect(probe.scrollHeight).toBeLessThan(3200);
  });

  test("settings aligns to the normal workspace content boundary", async ({ page }) => {
    await signIn(page);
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
    await signIn(page);
    const themeButton = page.getByRole("button", { name: /Theme:/i });
    // Default preference is dark; cycle to an explicit light theme (dark → system → light).
    await themeButton.click();
    await themeButton.click();
    await expect(themeButton).toHaveAttribute("aria-label", /Theme: light/i);
    const before = await page.evaluate(
      () => document.documentElement.dataset.theme || document.documentElement.getAttribute("data-theme") || "",
    );
    expect(before).toBe("light");
    await page.reload();
    await expect(page.getByRole("heading", { level: 1, name: /Good morning|Settings|Companies/ })).toBeVisible();
    const after = await page.evaluate(
      () => document.documentElement.dataset.theme || document.documentElement.getAttribute("data-theme") || "",
    );
    expect(after).toBe(before);
  });
});
