import { expect, test, type Page } from "@playwright/test";

const admin = { email: "admin@example.com", password: "change-me-admin" };

async function signIn(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(admin.email);
  await page.getByLabel("Password").fill(admin.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible();
}

test.describe.configure({ mode: "serial" });

test("a CRM inquiry can create a follow-up task", async ({ page }) => {
  await signIn(page);
  const navigation = page.getByRole("navigation", { name: "Primary navigation" });
  await navigation.getByRole("button", { name: "CRM" }).click();
  await page.getByRole("button", { name: "Inquiries", exact: true }).click();
  await page.getByRole("button", { name: "Open Request for warehousing rates" }).click();
  const created = page.waitForResponse((response) => response.url().includes("/workflow-tasks") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Create follow-up" }).click();
  expect((await created).status()).toBe(201);
  await page.reload();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible();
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
  await expect(page.getByRole("button", { name: "Configure live schedule" })).toBeDisabled();
});

test("overview and analytics expose reconciled seeded totals", async ({ page }) => {
  await signIn(page);
  const navigation = page.getByRole("navigation", { name: "Primary navigation" });
  await expect(page.getByRole("button", { name: /Companies 1 Total accounts/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /Open inquiries 3 Awaiting response/ })).toBeVisible();
  await navigation.getByRole("button", { name: "Analytics" }).click();
  await expect(page.getByRole("button", { name: /Companies 1 Company records/ })).toBeVisible();
  await expect(page.getByRole("button", { name: /Open inquiries 3 3 inquiries/ })).toBeVisible();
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
