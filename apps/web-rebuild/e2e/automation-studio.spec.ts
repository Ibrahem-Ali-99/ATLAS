import { expect, test, type Page } from "@playwright/test";

const admin = { email: "admin@example.com", password: "change-me-admin" };

async function signIn(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(admin.email);
  await page.getByLabel("Password").fill(admin.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible();
}

test("creates, configures, saves, and reloads a persisted Automation Studio graph", async ({ page }) => {
  await signIn(page);
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Workflows" }).click();
  await page.getByRole("button", { name: "Open Automation Studio" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Visual workflow builder" })).toBeVisible();
  await page.getByRole("button", { name: /Inquiry review/ }).click();
  await expect(page.getByRole("heading", { level: 2, name: "Node registry" })).toBeVisible();
  await expect(page.getByText("Create review task", { exact: true })).toBeVisible();
  await page.getByText("Create review task", { exact: true }).click();
  await expect(page.getByRole("heading", { level: 2, name: "Inspector" })).toBeVisible();
  const titleField = page.getByLabel("title");
  await expect(titleField).toBeVisible();
  await titleField.fill("Review inquiry carefully");
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("Automation Studio draft saved.", { exact: true })).toBeVisible();
  await page.reload();
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Workflows" }).click();
  await page.getByRole("button", { name: "Open Automation Studio" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Visual workflow builder" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Automation Studio workflow" })).toContainText("Inquiry review");
  await page.getByText("Create review task", { exact: true }).click();
  await expect(page.getByLabel("title")).toHaveValue("Review inquiry carefully");
});
