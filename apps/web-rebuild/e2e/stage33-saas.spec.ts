import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

const admin = { email: "admin@example.com", password: "change-me-admin" };
const operator = { email: "operator@example.com", password: "change-me-operator" };
const evidenceDir = path.resolve(__dirname, "../../../docs/evidence/stage-3-3");

async function signIn(page: Page, account = admin): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(account.email);
  await page.getByLabel("Password").fill(account.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible();
}

async function latestMailToken(page: Page, email: string, marker: string): Promise<string> {
  const apiOrigin = new URL(page.url()).origin.replace(/:\d+$/, `:${process.env.ATLAS_E2E_API_PORT ?? "8012"}`);
  await expect.poll(async () => {
    const response = await page.request.get(`${apiOrigin}/_acceptance/mail?recipient=${encodeURIComponent(email)}`);
    const messages = await response.json() as Array<{ body: string }>;
    return messages.at(-1)?.body ?? "";
  }, { timeout: 20_000 }).toContain(marker);
  const messages = await (await page.request.get(`${apiOrigin}/_acceptance/mail?recipient=${encodeURIComponent(email)}`)).json() as Array<{ body: string }>;
  const body = messages.at(-1)?.body ?? "";
  const token = body.match(/token=([A-Za-z0-9_-]+)/)?.[1];
  expect(token).toBeTruthy();
  return token as string;
}

async function provisionFreeWorkspace(page: Page): Promise<string> {
  const email = `stage33-${Date.now()}@example.com`;
  const password = "Correct-Horse-Stage33";
  await page.goto("/register");
  await page.getByLabel("Full name").fill("Stage 3.3 Owner");
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByLabel("Confirm password").fill(password);
  await page.getByLabel(/I acknowledge/).check();
  await page.getByRole("button", { name: "Create account" }).click();
  await expect(page.getByRole("heading", { name: "Check your inbox" })).toBeVisible();
  const token = await latestMailToken(page, email, "/verify-email#token=");
  await page.goto(`/verify-email#token=${token}`);
  await expect(page.getByRole("heading", { name: "Email verified" })).toBeVisible();
  await page.getByRole("link", { name: "Continue to sign in" }).click();
  await page.getByLabel("Email address").fill(email);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Set up your workspace" })).toBeVisible();
  await page.getByLabel("Company or workspace name").fill("Stage 3.3 Quota Workspace");
  await page.getByLabel("Industry").fill("Software");
  await page.getByRole("button", { name: "Continue" }).click();
  await page.getByLabel("Default timezone").fill("Africa/Cairo");
  await page.getByLabel("Grow customers and sales").check();
  await page.getByRole("button", { name: "Review workspace" }).click();
  await page.getByRole("button", { name: "Create workspace" }).click();
  await expect(page.getByRole("heading", { level: 1, name: /Good morning/ })).toBeVisible({ timeout: 30_000 });
  return email;
}

async function sessionHeaders(page: Page): Promise<{ base: string; headers: Record<string, string> }> {
  const session = await page.request.get("/api/v1/auth/me").then((response) => response.json());
  const membership = session.memberships[0];
  return {
    base: `/api/v1/organizations/${membership.organization_id}`,
    headers: { "X-CSRF-Token": session.csrf_token },
  };
}

test("resource limit, sandbox upgrade, and retry persist after reload", async ({ page }) => {
  await provisionFreeWorkspace(page);
  const { base, headers } = await sessionHeaders(page);
  const billing = await page.request.get(`${base}/billing`).then((response) => response.json());
  expect(billing.subscription.entitled_plan_code).toBe("free");
  const definition = {
    trigger: "manual",
    actions: [
      { type: "require_approval", note: "Quota" },
      { type: "create_task", title: "Quota follow-up", priority: "normal" },
    ],
  };
  let blockedId = "";
  for (let index = 0; index < 4; index += 1) {
    const created = await page.request.post(`${base}/workflow-definitions`, {
      headers,
      data: { name: `Quota workflow ${index}`, slug: `quota-flow-${Date.now()}-${index}`, definition },
    });
    expect(created.ok(), await created.text()).toBeTruthy();
    const row = await created.json();
    const activate = await page.request.post(`${base}/workflow-definitions/${row.id}/activate`, { headers });
    if (activate.status() === 402) {
      blockedId = row.id;
      const body = await activate.json();
      expect(body.error.code).toBe("entitlement_limit_reached");
      break;
    }
    expect(activate.ok(), await activate.text()).toBeTruthy();
  }
  expect(blockedId).not.toBe("");
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Billing" }).click();
  await expect(page.getByRole("heading", { name: "Billing" })).toBeVisible();
  await expect(page.getByText("Usage dashboard")).toBeVisible();
  await expect(page.getByText("0 remaining", { exact: true })).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "resource-limit-feedback.png"), fullPage: true });
  await page.locator(".plan-grid").getByRole("button", { name: "Select plan" }).first().click();
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByRole("main").getByText("Sandbox plan recorded as active.", { exact: true })).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "sandbox-upgrade.png"), fullPage: true });
  const retried = await page.request.post(`${base}/workflow-definitions/${blockedId}/activate`, { headers });
  expect(retried.ok(), await retried.text()).toBeTruthy();
  await page.reload();
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Billing" }).click();
  await expect(page.getByText("starter", { exact: true }).first()).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "billing-usage.png"), fullPage: true });
});

test("workspace administration shows members and activity", async ({ page }) => {
  await signIn(page);
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Settings" }).click();
  await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "workspace-settings.png"), fullPage: true });
  await page.getByRole("navigation", { name: "Settings sections" }).getByRole("button", { name: "Members" }).click();
  await expect(page.getByText("Members and invitations")).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "team-administration.png"), fullPage: true });
  await page.getByRole("navigation", { name: "Settings sections" }).getByRole("button", { name: "Activity" }).click();
  await expect(page.getByText("Administrative activity")).toBeVisible();
});

test("membership invitation can be accepted from sandbox mail", async ({ page }) => {
  await signIn(page);
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Settings" }).click();
  await page.getByRole("navigation", { name: "Settings sections" }).getByRole("button", { name: "Members" }).click();
  await page.getByRole("button", { name: "Invite member" }).click();
  const invitee = `invitee-${Date.now()}@example.com`;
  await page.getByLabel("Email address").fill(invitee);
  await page.getByRole("button", { name: "Create invitation" }).click();
  await expect(page.getByText("Invitation created")).toBeVisible();
  const token = await latestMailToken(page, invitee, "/invite/accept");
  await page.goto(`/invite/accept#token=${token}`);
  await expect(page.getByRole("heading", { name: "Accept invitation" })).toBeVisible();
  await expect(page.getByLabel("Token")).toHaveValue(token);
  await page.getByLabel("Full name").fill("Invited Staff");
  await page.getByLabel("Password").fill("Invitee-Pass-33");
  await page.getByRole("button", { name: "Accept invitation" }).click();
  await expect(page.getByText(/is ready. Sign in with the new account/)).toBeVisible();
});

test("ordinary administrators cannot open platform operations", async ({ page }) => {
  await signIn(page);
  await expect(page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Platform" })).toHaveCount(0);
  const denied = await page.request.get("/api/v1/platform/overview");
  expect(denied.status()).toBe(403);
});

test("a platform operator can inspect and restore a disposable workspace", async ({ page }) => {
  await signIn(page, operator);
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Platform" }).click();
  await expect(page.getByRole("heading", { name: "Platform" })).toBeVisible();
  await expect(page.getByText("Organization directory")).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "platform-overview.png"), fullPage: true });
  const directory = page.waitForResponse((response) => response.url().includes("/platform/organizations") && response.url().includes("northwind") && response.ok());
  await page.getByLabel("Search organizations").fill("northwind");
  await directory;
  await expect(page.getByRole("button", { name: /Northwind workspace/ }).first()).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "organization-directory.png"), fullPage: true });
  await page.getByRole("button", { name: /Northwind workspace/ }).first().click();
  await expect(page.getByRole("button", { name: "Suspend workspace" })).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "organization-details.png"), fullPage: true });
  await page.getByRole("button", { name: "Suspend workspace" }).click();
  await expect(page.getByText("Workspace suspended")).toBeVisible();
  await page.getByRole("button", { name: "Restore workspace" }).click();
  await expect(page.getByText("Workspace restored")).toBeVisible();
  await page.screenshot({ path: path.join(evidenceDir, "lifecycle-audit.png"), fullPage: true });
});
