import { expect, test, type Page } from "@playwright/test";

const admin = { email: "admin@example.com", password: "change-me-admin" };

async function signIn(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(admin.email);
  await page.getByLabel("Password").fill(admin.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /^Overview$/ })).toBeVisible();
}

test.describe.configure({ mode: "serial" });

test("a CRM inquiry can create a follow-up task", async ({ page }) => {
  await signIn(page);
  const navigation = page.getByRole("navigation", { name: "Primary navigation" });
  await navigation.getByRole("button", { name: "CRM" }).click();
  await page.getByRole("button", { name: "Inquiries", exact: true }).click();
  await page.getByRole("button", { name: /^Request for warehousing rates/ }).click();
  const created = page.waitForResponse((response) => response.url().includes("/workflow-tasks") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Create follow-up" }).click();
  expect((await created).status()).toBe(201);
  await page.reload();
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Overview" }).click();
  await expect(page.getByRole("heading", { level: 1, name: /^Overview$/ })).toBeVisible();
  await navigation.getByRole("button", { name: "CRM" }).click();
  await page.getByRole("button", { name: "Tasks", exact: true }).click();
  await expect(page.getByText("Follow up: Request for warehousing rates", { exact: true })).toBeVisible();
});

test("integration and paid-delivery safeguards are visible in the product", async ({ page }) => {
  await signIn(page);
  const navigation = page.getByRole("navigation", { name: "Primary navigation" });
  await navigation.getByRole("button", { name: "Integrations" }).click();
  await expect(page.getByRole("heading", { name: "Integrations" })).toBeVisible();
  await expect(page.getByText("The API returned an unreadable response.")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Language model/ })).toBeVisible();

  await navigation.getByRole("button", { name: "Billing" }).click();
  await expect(page.getByRole("heading", { name: "Billing" })).toBeVisible();
  await expect(page.getByText("Live customer messaging")).toBeVisible();
  await expect(page.getByText("Disabled", { exact: true })).toBeVisible();

  await navigation.getByRole("button", { name: "Campaigns" }).click();
  await expect(page.getByText(/sandbox · ready\. Live customer delivery stays disabled/)).toBeVisible();
  // The permanently disabled control was removed: there is no live scheduling to configure.
  await expect(page.getByRole("button", { name: "Configure live schedule" })).toHaveCount(0);
});

test("overview and analytics expose reconciled seeded totals", async ({ page }) => {
  await signIn(page);
  const navigation = page.getByRole("navigation", { name: "Primary navigation" });
  // Totals are reconciled against the records themselves; other specs add to the same database.
  const session = await (await page.request.get("/api/v1/auth/me")).json();
  const base = `/api/v1/organizations/${session.memberships[0].organization_id}`;
  const total = async (resource: string) => (await (await page.request.get(`${base}/${resource}`)).json()).total as number;
  const [companies, inquiries] = [await total("companies"), await total("inquiries")];
  expect(companies).toBeGreaterThan(0);
  expect(inquiries).toBeGreaterThan(0);
  await expect(page.getByRole("button", { name: new RegExp(`^Companies ${companies} Total accounts`) })).toBeVisible();
  await expect(page.getByRole("button", { name: new RegExp(`^Inquiries ${inquiries} Recorded in this workspace`) })).toBeVisible();
  await navigation.getByRole("button", { name: "Analytics" }).click();
  // Analytics reports period activity; the company total stays on Overview, checked above.
  const activity = page.getByRole("region", { name: "Activity in the period" });
  await expect(activity.locator(".an-figure", { hasText: "Inquiries received" }).locator("dd > strong")).toHaveText(String(inquiries));
});

test("the narrow CRM layout retains accessible navigation and search", async ({ page }) => {
  await signIn(page);
  await page.setViewportSize({ width: 390, height: 844 });
  const navigation = page.getByRole("navigation", { name: "Primary navigation" });
  await page.getByRole("button", { name: "Open navigation" }).click();
  await navigation.getByRole("button", { name: "CRM" }).click();
  await expect(page.getByRole("heading", { name: "Companies" })).toBeVisible();
  await expect(page.getByLabel("Search companies")).toBeVisible();
  await expect(page.getByRole("button", { name: "Interactions", exact: true })).toBeVisible();
});
