import { expect, test, type Page } from "@playwright/test";

const admin = { email: "admin@example.com", password: "change-me-admin" };

async function signIn(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(admin.email);
  await page.getByLabel("Password").fill(admin.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible();
}

test("creates, configures, saves, and reloads a persisted Automation Studio graph", async ({ page }, testInfo) => {
  await signIn(page);
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Workflows" }).click();
  await page.getByRole("button", { name: "Open Automation Studio" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Visual workflow builder" })).toBeVisible();
  await page.getByRole("button", { name: /Inquiry review/ }).click();
  await page.getByRole("button", { name: "Create workflow" }).click();
  await page.getByRole("button", { name: "Nodes" }).click();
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
  await page.screenshot({ path: testInfo.outputPath("automation-studio-draft.png"), fullPage: true });
});

test("filters governed templates and inspects a durable run", async ({ page }, testInfo) => {
  await signIn(page);
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Workflows" }).click();
  await page.getByRole("button", { name: "Open Automation Studio" }).click();
  await page.getByRole("button", { name: "New from template" }).click();
  await page.getByLabel("Search templates").fill("scheduled");
  await expect(page.getByRole("button", { name: /Scheduled pipeline review/ })).toBeVisible();
  await expect(page.getByText(/Executable/)).toBeVisible();
  await page.getByRole("button", { name: /Scheduled pipeline review/ }).click();
  await page.getByRole("button", { name: "Create workflow" }).click();
  await page.getByRole("button", { name: "Publish" }).click();
  await expect(page.getByText("Immutable version published. Activate it when ready to execute.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Activate", exact: true }).click();
  await expect(page.getByText("Workflow activated. New events can now create durable runs.", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Run monitor" }).click();
  await page.locator(".studio-runs-side").getByRole("button", { name: "Run now" }).click();
  await expect(page.getByText("succeeded", { exact: true }).last()).toBeVisible();
  await expect(page.getByText(/Version 1/)).toBeVisible();
  await page.getByRole("button", { name: /create_task/ }).click();
  await expect(page.getByText("Step inspector", { exact: true })).toBeVisible();
  await expect(page.getByText('"task_id"')).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("automation-studio-run-inspector.png"), fullPage: true });
});
