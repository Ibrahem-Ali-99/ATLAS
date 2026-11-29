import { expect, test, type Page } from "@playwright/test";
import path from "node:path";

const admin = { email: "admin@example.com", password: "change-me-admin" };

async function signIn(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(admin.email);
  await page.getByLabel("Password").fill(admin.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible();
}

test("Intelligence Center refreshes deterministic findings and preserves review controls", async ({ page }) => {
  await signIn(page);
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Intelligence" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Intelligence Center" })).toBeVisible();
  await expect(page.getByText("Deterministic registry")).toBeVisible();
  const refresh = page.waitForResponse((response) => response.url().includes("/insights/refresh") && response.request().method() === "POST");
  await page.getByRole("button", { name: "Refresh detection" }).click();
  expect((await refresh).status()).toBe(202);
  await expect(page.getByText(/Detection completed/)).toBeVisible();
  await expect(page.getByText("No workspace mutation has been performed.")).toHaveCount(0);
  await page.screenshot({ path: path.resolve(__dirname, "../../../docs/atlas-2-intelligence/intelligence-center.png"), fullPage: true });
});
