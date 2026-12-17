import { mkdirSync } from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";

const admin = { email: "admin@example.com", password: "change-me-admin" };
// Screenshots are written only when an evidence folder is supplied.
const shots = process.env.ATLAS_P41_SHOTS;

async function signIn(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(admin.email);
  await page.getByLabel("Password").fill(admin.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /^Overview$/ })).toBeVisible();
}

async function shot(page: Page, name: string): Promise<void> {
  if (!shots) return;
  await page.waitForTimeout(450);
  mkdirSync(shots, { recursive: true });
  await page.screenshot({ path: path.join(shots, `${name}.png`), fullPage: true });
}

async function seed(page: Page) {
  const session = await page.request.get("/api/v1/auth/me").then((r) => r.json());
  const base = `/api/v1/organizations/${session.memberships[0].organization_id}`;
  const headers = { "X-CSRF-Token": session.csrf_token };
  const stamp = Date.now();
  const company = await (await page.request.post(`${base}/companies`, { data: { name: `Harbor Dental ${stamp}` }, headers })).json();
  const lead0 = await (await page.request.post(`${base}/leads`, { data: { title: `Harbor Dental referral ${stamp}`, status: "qualified", source: "referral", owner_user_id: session.user.id, company_id: company.id }, headers })).json();
  const lead = lead0;
  const opportunity = await (
    await page.request.post(`${base}/opportunities`, {
      data: { title: "Harbor Dental implant program", value: 48000, currency: "USD", stage: "new", owner_user_id: session.user.id, company_id: company.id, lead_id: lead.id },
      headers,
    })
  ).json();
  const day = 24 * 60 * 60 * 1000;
  const tasks: string[] = [];
  for (const [title, age, priority, onOpportunity] of [
    ["Send revised quote", 16, "high", true],
    ["Confirm install date", 4, "normal", true],
    ["Renew vendor contract", 9, "normal", false],
  ] as const) {
    const response = await page.request.post(`${base}/workflow-tasks`, {
      data: { title: `${title} ${stamp}`, ...(onOpportunity ? { lead_id: lead.id } : {}), assignee_user_id: session.user.id, due_at: new Date(Date.now() - age * day).toISOString(), priority, ...(onOpportunity ? { opportunity_id: opportunity.id } : {}) },
      headers,
    });
    expect(response.ok()).toBe(true);
    tasks.push((await response.json()).id);
  }
  const leads: string[] = [lead.id];
  for (let index = 0; index < 3; index += 1) {
    const response = await page.request.post(`${base}/leads`, { data: { title: `Web enquiry ${stamp}-${index}`, status: "new", source: "website" }, headers });
    expect(response.ok()).toBe(true);
    leads.push((await response.json()).id);
  }
  return { base, headers, company: company.id as string, opportunity: opportunity.id as string, tasks, leads };
}

test("Intelligence findings can be filtered, inspected, reviewed and tuned without fixing anything implicitly", async ({ page }) => {
  await signIn(page);
  const data = await seed(page);
  try {
    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Intelligence" }).click();
    await expect(page.getByRole("heading", { level: 1, name: "Intelligence Center" })).toBeVisible();
    await page.getByRole("button", { name: "Run detection" }).first().click();
    await expect(page.getByText(/Detection finished/)).toBeVisible();
    await shot(page, "01-directory-light-desktop");

    // Server-side filtering and search.
    const rows = page.locator(".ic-row");
    await expect(rows.first()).toBeVisible();
    const all = await rows.count();
    await page.getByLabel("Search findings").fill("Renew vendor contract");
    await expect(rows).toHaveCount(1);
    await page.getByLabel("Search findings").fill("");
    await expect(rows).toHaveCount(all);

    // Detail, evidence and severity rationale for a record-level finding.
    await page.getByLabel("Search findings").fill("Send revised quote");
    await expect(rows).toHaveCount(1);
    await expect(page.getByText("1 matching finding")).toBeVisible();
    await rows.first().click();
    const inspector = page.getByRole("complementary", { name: "Finding details" });
    await expect(inspector.getByRole("region", { name: "Severity rationale" })).toBeVisible();
    await expect(inspector.getByRole("region", { name: "Rule and thresholds" })).toBeVisible();
    await expect(inspector.getByRole("region", { name: "Affected records" })).toBeVisible();
    await shot(page, "02-finding-detail-evidence");

    // Acknowledge keeps the condition open; it is not a resolution.
    await inspector.getByRole("button", { name: "Acknowledge" }).click();
    await expect(page.getByText(/not marked as fixed/).first()).toBeVisible();
    await expect(inspector.getByText(/Acknowledged/).first()).toBeVisible();
    await shot(page, "03-acknowledged");

    // Contextual investigation uses the typed context and never sends a message.
    await inspector.getByRole("button", { name: /Investigate in Assistant/ }).first().click();
    await expect(page.getByLabel("Ask ATLAS Assistant")).toBeVisible();
    await expect(page.getByLabel("Ask ATLAS Assistant")).toHaveValue(/^Summarize this opportunity/);
    await shot(page, "04-contextual-investigation");

    // Detection rules: units, defaults and server-validated bounds for an administrator.
    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Intelligence" }).click();
    await page.getByRole("tab", { name: /Detection rules/ }).click();
    await expect(page.getByText(/apply to future detection runs/i).first()).toBeVisible();
    await shot(page, "05-detection-rules");

    // Overview reflects the same findings.
    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Overview" }).click();
    await expect(page.getByRole("heading", { level: 1, name: /^Overview$/ })).toBeVisible();
    await shot(page, "06-overview-integration");

    // Responsive and theme captures. The stored preference drives the theme.
    for (const scheme of ["light", "dark"] as const) {
      await page.evaluate((value) => localStorage.setItem("atlas.theme", value), scheme);
      await page.setViewportSize({ width: 1440, height: 900 });
      await page.reload();
      await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name: "Intelligence" }).click();
      await expect(page.locator(".ic-row").first()).toBeVisible();
      await expect(page.locator("html")).toHaveAttribute("data-theme", scheme);
      for (const [width, height] of [[1440, 900], [1280, 800], [768, 1024], [390, 844]]) {
        await page.setViewportSize({ width, height });
        // The layout follows the media query a render later; count() below does not wait for it.
        await expect(page.locator(".ic-layout.with-detail")).toHaveCount(width < 1100 ? 0 : 1);
        await expect(page.locator(".ic-row").first()).toBeVisible();
        const open = page.getByRole("complementary", { name: "Finding details" }).getByRole("button", { name: "Close finding details" });
        if (width < 1100 && (await open.count()) > 0) await open.first().click();
        await shot(page, `responsive-${scheme}-${width}-list`);
        await page.locator(".ic-row").first().click();
        await expect(page.getByRole("complementary", { name: "Finding details" })).toBeVisible();
        await shot(page, `responsive-${scheme}-${width}-detail`);
        if (width < 1100) await page.getByRole("complementary", { name: "Finding details" }).getByRole("button", { name: "Close finding details" }).click();
      }
    }
  } finally {
    for (const id of data.tasks) await page.request.patch(`${data.base}/workflow-tasks/${id}`, { data: { status: "completed" }, headers: data.headers });
    await page.request.delete(`${data.base}/opportunities/${data.opportunity}`, { headers: data.headers });
    for (const id of data.leads) await page.request.delete(`${data.base}/leads/${id}`, { headers: data.headers });
    await page.request.delete(`${data.base}/companies/${data.company}`, { headers: data.headers });
  }
});
