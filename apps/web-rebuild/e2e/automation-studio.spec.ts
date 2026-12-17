import { expect, test, type Page } from "@playwright/test";

const admin = { email: "admin@example.com", password: "change-me-admin" };

async function signIn(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(admin.email);
  await page.getByLabel("Password").fill(admin.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /^Overview$/ })).toBeVisible();
}

test("creates, configures, saves, and reloads a persisted Automation Studio graph", async ({ page }, testInfo) => {
  await signIn(page);
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Workflows" }).click();
  await page.getByRole("button", { name: "Open Automation Studio" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Visual workflow builder" })).toBeVisible();
  await page.getByRole("button", { name: "New from template" }).click();
  await page.getByRole("button", { name: /Inquiry review/ }).click();
  await page.getByRole("button", { name: "Create workflow" }).click();
  await page.getByRole("button", { name: "Nodes" }).click();
  await expect(page.getByRole("heading", { level: 2, name: "Node registry" })).toBeVisible();
  await expect(page.getByText("Create review task", { exact: true })).toBeVisible();
  await page.getByText("Create review task", { exact: true }).click();
  await expect(page.getByRole("heading", { level: 2, name: "Inspector" })).toBeVisible();
  await expect(page.locator(".studio-node-selected")).toHaveCount(1);
  const titleField = page.getByLabel("title");
  await expect(titleField).toBeVisible();
  await titleField.fill("Review inquiry carefully");
  await page.getByRole("button", { name: "Save draft" }).click();
  await expect(page.getByText("Automation Studio draft saved.", { exact: true })).toBeVisible();
  await page.reload();
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Workflows" }).click();
  await page.getByRole("button", { name: "Open Automation Studio" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Visual workflow builder" })).toBeVisible();
  await page.getByRole("button", { name: /^Inquiry review/ }).click();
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
  await page.getByRole("button", { name: "Run now" }).click();
  await page.getByRole("button", { name: "Start run" }).click();
  const inspector = page.getByRole("complementary", { name: "Execution details" });
  await expect(inspector.locator(".ex-inspector-body > .badge")).toHaveText("Succeeded");
  await expect(inspector.getByText("Executed version")).toBeVisible();
  const taskStep = inspector.locator(".ex-timeline li").nth(1);
  await taskStep.getByText("Input and output").click();
  await expect(taskStep.locator("pre")).toContainText("task_id");
  await page.screenshot({ path: testInfo.outputPath("automation-studio-run-inspector.png"), fullPage: true });
  // The plan allows two active workflows; leave none behind for later specs.
  const session = await (await page.request.get("/api/v1/auth/me")).json();
  const studio = `/api/v1/organizations/${session.memberships[0].organization_id}/automation-studio/workflows`;
  const rows = (await (await page.request.get(studio)).json()) as { id: string; status: string }[];
  for (const row of rows.filter((item) => item.status === "active")) {
    expect((await page.request.post(`${studio}/${row.id}/deactivate`, { headers: { "X-CSRF-Token": session.csrf_token } })).ok()).toBe(true);
  }
});
