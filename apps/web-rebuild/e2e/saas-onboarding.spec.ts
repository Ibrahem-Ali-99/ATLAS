import { expect, test } from "@playwright/test";

test("a new account verifies, provisions, and reaches its private workspace", async ({ page }, testInfo) => {
  const email = `stage31-${Date.now()}@example.com`;
  const registrationCredential = "Correct-Horse-Stage31";
  await page.goto("/register");
  await page.getByLabel("Full name").fill("Stage 3.1 Owner");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(registrationCredential);
  await page.getByLabel("Confirm password").fill(registrationCredential);
  await page.getByLabel(/I acknowledge/).check();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Check your inbox" })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("registration.png"), fullPage: true });

  const apiOrigin = new URL(page.url()).origin.replace(/:\d+$/, `:${process.env.ATLAS_E2E_API_PORT ?? "8012"}`);
  await expect.poll(async () => {
    const response = await page.request.get(`${apiOrigin}/_acceptance/mail?recipient=${encodeURIComponent(email)}`);
    const messages = await response.json() as Array<{ body: string }>;
    return messages.at(-1)?.body ?? "";
  }, { timeout: 20_000 }).toContain("/verify-email#token=");
  const messages = await (await page.request.get(`${apiOrigin}/_acceptance/mail?recipient=${encodeURIComponent(email)}`)).json() as Array<{ body: string }>;
  const verificationMessage = messages.at(-1)?.body ?? "";
  const token = verificationMessage.match(/\/verify-email#token=([A-Za-z0-9_-]+)/)?.[1];
  expect(token).toBeTruthy();

  await page.goto(`/verify-email#token=${token}`);
  await expect(page.getByRole("heading", { name: "Email verified" })).toBeVisible();
  await page.getByRole("link", { name: "Continue to sign in" }).click();
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(registrationCredential);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Set up your workspace" })).toBeVisible();
  await page.screenshot({ path: testInfo.outputPath("workspace-onboarding.png"), fullPage: true });

  await page.getByLabel("Company or workspace name").fill("Stage 3.1 Workspace");
  await page.getByLabel("Industry").fill("Software");
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Default timezone").fill("Africa/Cairo");
  await page.getByLabel("Grow customers and sales").check();
  await page.getByRole("button", { name: "Review workspace" }).click();
  await expect(page.getByText("Private workspace", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Create workspace" }).click();
  await expect(page.getByRole("heading", { name: /Good morning/ })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByLabel("Breadcrumb")).toContainText("Stage 3.1 Workspace");
  await page.screenshot({ path: testInfo.outputPath("initialized-workspace.png"), fullPage: true });
});
