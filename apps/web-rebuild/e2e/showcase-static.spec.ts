import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const forbiddenHosts = ["/api/v1/", "localhost:8012", "127.0.0.1:8012"];

function trackApi(page: import("@playwright/test").Page) {
  const calls: string[] = [];
  page.on("request", (request) => {
    const url = request.url();
    if (forbiddenHosts.some((host) => url.includes(host))) {
      calls.push(url);
    }
  });
  return calls;
}

async function assertShowcaseHealthy(page: import("@playwright/test").Page) {
  await expect(page.getByText(/No showcase fixture/i)).toHaveCount(0);
  const misses = await page.evaluate(() => globalThis.window.__ATLAS_SHOWCASE_UNRESOLVED__ ?? []);
  expect(misses).toEqual([]);
}

async function openWorkspace(page: import("@playwright/test").Page) {
  await page.goto("site/");
  await page.getByRole("button", { name: "Open interactive showcase" }).first().click();
  await expect(page).toHaveURL(/\/workspace\/?$/);
  await expect(page.getByRole("heading", { level: 1, name: /^Overview$/ })).toBeVisible();
  await assertShowcaseHealthy(page);
}

test.describe("GitHub Pages showcase static export", () => {
  test("root redirects to marketing site", async ({ page }) => {
    const api = trackApi(page);
    await page.goto("./");
    await expect(page).toHaveURL(/\/site\/?$/, { timeout: 45_000 });
    await expect(page.getByRole("heading", { level: 1, name: /AI agents for business operations/ })).toBeVisible();
    expect(api).toEqual([]);
  });

  test("landing shows product preview beside headline", async ({ page }) => {
    const api = trackApi(page);
    await page.goto("site/");
    await expect(page.getByRole("heading", { level: 1, name: /AI agents for business operations/ })).toBeVisible();
    await expect(page.getByAltText(/assistant answering/i)).toBeVisible();
    await expect(page.getByRole("button", { name: "Reset demonstration" })).toHaveCount(0);
    expect(api).toEqual([]);
  });

  test("every internal link, image and icon on the public pages resolves", async ({ page }) => {
    const broken: string[] = [];
    for (const route of ["site/", "demo/", "case-study/"]) {
      await page.goto(route);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      const links = await page.locator('a[href], link[rel*="icon"], img[src]').evaluateAll((elements) =>
        elements.map((element) => {
          const { href, src } = element as { href?: string; src?: string };
          return href ?? src ?? "";
        }));
      const internal = links.filter((link) => new URL(link).origin === new URL(page.url()).origin);
      for (const link of new Set(internal)) {
        const status = (await page.request.get(link)).status();
        if (status >= 400) broken.push(`${route} -> ${new URL(link).pathname} (${status})`);
      }
    }
    expect(broken).toEqual([]);
  });

  test("direct workspace navigation loads overview", async ({ page }) => {
    const api = trackApi(page);
    await page.goto("workspace/");
    await expect(page.getByRole("heading", { level: 1, name: /^Overview$/ })).toBeVisible();
    await assertShowcaseHealthy(page);
    expect(api).toEqual([]);
  });

  test("assistant loads conversations and recorded reply", async ({ page }) => {
    await openWorkspace(page);
    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Assistant" }).click();
    await expect(page.getByText(/cold-chain|Cold-chain policy/i).first()).toBeVisible({
      timeout: 15_000,
    });
    await expect(page.getByText(/chilled bays with temperature logging/i).first()).toBeVisible({
      timeout: 20_000,
    });
    await expect(page.getByText(/temperature logging/i).nth(1)).toBeVisible({ timeout: 20_000 });
    await expect(page.locator('.turn-assistant, article[aria-label="ATLAS Assistant"]').first()).toBeVisible({
      timeout: 20_000,
    });
    await assertShowcaseHealthy(page);
  });

  test("CRM navigation lists recorded companies", async ({ page }) => {
    await openWorkspace(page);
    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "CRM" }).click();
    await expect(page.getByRole("heading", { name: "Companies" })).toBeVisible();
    await expect(page.getByText("Atlas Co.", { exact: true })).toBeVisible({ timeout: 15_000 });
    await assertShowcaseHealthy(page);
  });

  test("knowledge lists recorded documents", async ({ page }) => {
    await openWorkspace(page);
    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Knowledge" }).click();
    await expect(page.getByRole("heading", { name: "Knowledge" })).toBeVisible();
    await expect(page.locator(".knowledge-row").first()).toBeVisible({ timeout: 15_000 });
    await assertShowcaseHealthy(page);
  });

  test("automation studio loads workflow graph and runs", async ({ page }) => {
    // Enters without the shared Overview heading check, which covers a different screen.
    await page.goto("site/");
    await page.getByRole("button", { name: "Open interactive showcase" }).first().click();
    await expect(page).toHaveURL(/\/workspace\/?$/);
    const nav = page.getByRole("navigation", { name: "Primary navigation" });
    await nav.getByRole("button", { name: "Automation Studio" }).click();
    await expect(page.getByRole("heading", { name: "Visual workflow builder" })).toBeVisible();
    await expect(page.locator(".studio-node strong").first()).toBeVisible({ timeout: 15_000 });
    await nav.getByRole("button", { name: "Executions" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Executions" })).toBeVisible();
    await page.getByLabel("Source").selectOption("studio_run");
    await page.getByRole("region", { name: "Execution history" }).getByRole("button").first().click();
    const inspector = page.getByRole("complementary", { name: "Execution details" });
    await expect(inspector.getByRole("heading", { name: "Step timeline" })).toBeVisible();
    await expect(inspector.getByRole("button", { name: /Retry|Cancel/ })).toHaveCount(0);
    await page.screenshot({ path: "../../var/product-audit/implementation/phase-5/screenshots/after/showcase-executions.png" });
    await assertShowcaseHealthy(page);
  });

  test("intelligence lists recorded findings", async ({ page }) => {
    await openWorkspace(page);
    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Intelligence" }).click();
    await expect(page.getByRole("heading", { name: "Intelligence" })).toBeVisible();
    await expect(page.getByText(/overdue|insight|operations/i).first()).toBeVisible({ timeout: 15_000 });
    await assertShowcaseHealthy(page);
  });

  test("primary routes pass axe accessibility scan", async ({ page }) => {
    for (const route of ["site/", "workspace/", "case-study/"]) {
      await page.goto(route);
      await page.waitForTimeout(400);
      const results = await new AxeBuilder({ page }).analyze();
      expect(
        results.violations.filter((v) => v.impact === "critical" || v.impact === "serious"),
      ).toEqual([]);
    }
  });

  test("no console errors on primary routes", async ({ page }) => {
    const errors: string[] = [];
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    for (const route of ["site/", "case-study/", "workspace/"]) {
      await page.goto(route);
      await page.waitForTimeout(800);
      await assertShowcaseHealthy(page);
    }
    expect(errors.filter((line) => !line.includes("favicon") && !line.includes("404"))).toEqual([]);
  });
});