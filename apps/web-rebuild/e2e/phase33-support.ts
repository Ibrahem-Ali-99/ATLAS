import { mkdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { expect, type Page } from "@playwright/test";

export const admin = { email: "admin@example.com", password: "change-me-admin" };
const E2E_WORKSPACE_SLUG = "northwind";

/** Disposable browser databases seed Northwind for isolated CRM; atlas-demo exists for portfolio review. */
export function e2ePrimaryMembership(session: {
  memberships: { organization_id: string; organization_slug: string }[];
}) {
  return session.memberships.find((item) => item.organization_slug === E2E_WORKSPACE_SLUG) ?? session.memberships[0];
}
const repoRoot = path.resolve(__dirname, "../../..");
const corpus = path.join(repoRoot, "apps/api/tests/data/knowledge_corpus");
export const shotRoot = path.join(repoRoot, "var/product-audit/implementation/phase-3-3/screenshots");
export const CORPUS = [
  "returns-and-claims-policy.md",
  "onboarding-requirements.txt",
  "service-catalog.md",
  "vehicle-and-driver-requirements.txt",
  "incident-escalation-matrix.md",
  "dock-operations-procedure.txt",
];

export type Seed = {
  base: string;
  headers: Record<string, string>;
  orgId: string;
  userId: string;
  companyId: string;
  contactId: string;
  leadId: string;
  opportunityId: string;
  conversationId: string;
};

export async function signIn(page: Page): Promise<void> {
  await page.goto("/login");
  await page.getByLabel("Email address").fill(admin.email);
  await page.getByLabel("Password").fill(admin.password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { level: 1, name: /^Overview$/ })).toBeVisible({ timeout: 30_000 });
}

/** Waits for entrance animations and theme transitions, so a scan reads final colours. */
export async function settled(page: Page): Promise<void> {
  await page.evaluate(() =>
    Promise.all(
      document
        .getAnimations()
        .filter((animation) => animation.effect?.getComputedTiming().iterations !== Infinity)
        .map((animation) => animation.finished.catch(() => undefined)),
    ),
  );
}

export async function openNav(page: Page, name: string): Promise<void> {
  await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("button", { name }).click();
}

export async function setTheme(page: Page, theme: "light" | "dark"): Promise<void> {
  await page.evaluate((value) => {
    localStorage.setItem("atlas.theme", value);
    document.documentElement.dataset.theme = value;
  }, theme);
}

export async function shot(page: Page, phase: string, name: string): Promise<void> {
  const dir = path.join(shotRoot, phase);
  mkdirSync(dir, { recursive: true });
  await page.screenshot({ path: path.join(dir, `${name}.png`) });
}

export async function api<T = unknown>(page: Page, seed: Pick<Seed, "base" | "headers">, method: "get" | "post" | "patch" | "put" | "delete", url: string, data?: unknown): Promise<T> {
  const response = await page.request[method](`${seed.base}${url}`, { headers: seed.headers, ...(data === undefined ? {} : { data }) });
  expect(response.ok(), `${method} ${url} -> ${response.status()} ${await response.text()}`).toBe(true);
  return (response.status() === 204 ? null : await response.json()) as T;
}

export async function uploadCorpus(page: Page, seed: Pick<Seed, "base" | "headers">, names = CORPUS): Promise<void> {
  for (const name of names) {
    const response = await page.request.post(`${seed.base}/documents`, {
      headers: seed.headers,
      multipart: { origin: "operational", file: { name, mimeType: name.endsWith(".md") ? "text/markdown" : "text/plain", buffer: readFileSync(path.join(corpus, name)) } },
    });
    // Another spec may already have added this exact file; the library then already holds it.
    expect(response.ok() || response.status() === 409, `upload ${name}: ${response.status()} ${await response.text()}`).toBe(true);
  }
  await expect(async () => {
    const rows = await api<{ items: { status: string }[] }>(page, seed, "get", "/documents?page=1&page_size=100");
    expect(rows.items.length).toBeGreaterThanOrEqual(names.length);
    expect(rows.items.every((row) => row.status === "ready")).toBe(true);
  }).toPass({ timeout: 120_000 });
}

export async function seedWorkspace(page: Page): Promise<Seed> {
  const session = await page.request.get("/api/v1/auth/me").then((response) => response.json());
  const membership = e2ePrimaryMembership(session);
  const base = `/api/v1/organizations/${membership.organization_id}`;
  const headers = { "X-CSRF-Token": session.csrf_token };
  const ctx = { base, headers };
  const company = await api<{ id: string }>(page, ctx, "post", "/companies", { name: "Aldwych Foods", industry: "Food distribution" });
  const contact = await api<{ id: string }>(page, ctx, "post", "/contacts", { full_name: "Mira Calder", email: "mira@aldwych.example", title: "Operations lead", company_id: company.id });
  const lead = await api<{ id: string }>(page, ctx, "post", "/leads", { title: "Aldwych chilled onboarding", status: "qualified", source: "website", owner_user_id: session.user.id, company_id: company.id, contact_id: contact.id });
  const harbor = await api<{ id: string }>(page, ctx, "post", "/leads", { title: "Harbor Desk", status: "qualified", source: "website", owner_user_id: session.user.id, contact_id: contact.id });
  await api(page, ctx, "post", "/inquiries", { subject: "Harbor Desk storage question", body: "We would like to know how chilled storage onboarding works.", lead_id: harbor.id });
  const opportunity = await api<{ id: string }>(page, ctx, "post", "/opportunities", { title: "Aldwych ambient hub", value: 84000, currency: "USD", stage: "new", owner_user_id: session.user.id, company_id: company.id, lead_id: lead.id });
  await api(page, ctx, "put", "/inbox/widget", { welcome_message: "How can we help?", operating_mode: "human_review", allowed_domains: [] });
  const widget = await api<{ public_id: string }>(page, ctx, "get", "/inbox/widget");
  const started = await page.request.post(`/api/v1/widget/${widget.public_id}/sessions`);
  expect(started.ok()).toBe(true);
  const chat = (await started.json()) as { session_token: string; conversation_id: string };
  const said = await page.request.post(`/api/v1/widget/${widget.public_id}/sessions/${chat.session_token}/messages`, { data: { message: "Hello, we need chilled storage onboarding for Aldwych Foods." } });
  expect(said.ok()).toBe(true);
  await api(page, ctx, "patch", `/inbox/${chat.conversation_id}/contact`, { contact_id: contact.id });
  await api(page, ctx, "patch", `/inbox/${chat.conversation_id}/lead`, { lead_id: lead.id });
  return { ...ctx, orgId: membership.organization_id, userId: session.user.id, companyId: company.id, contactId: contact.id, leadId: lead.id, opportunityId: opportunity.id, conversationId: chat.conversation_id };
}

export async function ask(page: Page, question: string): Promise<void> {
  const answers = page.getByRole("article", { name: "ATLAS Assistant" });
  const before = await answers.count();
  await page.getByLabel("Ask ATLAS Assistant").fill(question);
  await page.getByRole("button", { name: "Send question" }).click();
  await expect(page.getByRole("button", { name: "Stop generation" })).toHaveCount(0, { timeout: 90_000 });
  await expect(answers).toHaveCount(before + 1, { timeout: 30_000 });
}
