import { expect, test, type Page } from "@playwright/test";

const admin = { email: "admin@example.com", password: "change-me-admin" };

async function signIn(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(admin.email);
  await page.getByLabel("Password").fill(admin.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible();
}

test("billing catalog, usage state, and sandbox lifecycle survive reload", async ({ page }) => {
  await signIn(page);
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Billing" }).click();

  await expect(page.getByRole("heading", { name: "Billing" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Plan comparison" })).toBeVisible();
  await expect(page.getByText("Usage dashboard")).toBeVisible();
  await expect(page.locator(".usage-list").getByText("Intelligence requests", { exact: false })).toBeVisible();
  await expect(page.getByText("Live customer messaging")).toBeVisible();
  await expect(page.getByText("Public inference")).toBeVisible();
  await expect(page.getByText("Disabled", { exact: true })).toBeVisible();

  await page.getByLabel("Billing interval").selectOption("yearly");
  await page.getByRole("button", { name: "Select plan" }).first().click();
  await expect(page.getByRole("heading", { name: "Update starter" })).toBeVisible();
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByRole("main").getByText("Sandbox plan recorded as active.", { exact: true })).toBeVisible();

  await page.reload();
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Billing" }).click();
  await expect(page.getByText("starter", { exact: true }).first()).toBeVisible();
  await page.getByRole("button", { name: "Select plan" }).first().click();
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByRole("main").getByText("The free change is scheduled for the current billing period end.", { exact: true })).toBeVisible();

  await expect(page.getByRole("button", { name: "Cancel at period end" })).toBeVisible();
  await page.getByRole("button", { name: "Cancel at period end" }).click();
  await expect(page.getByRole("main").getByText("Cancellation is scheduled for the current period end. Existing data remains available.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Resume" }).click();
  await expect(page.getByText("Scheduled cancellation reversed.")).toBeVisible();
});
