import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { resolveShowcaseGet } from "./fixture-resolve.ts";
import { requestKey } from "./state.ts";
import type { ShowcaseResponse } from "./types.ts";

const fixturePath = fileURLToPath(new URL("../../../../showcase/fixtures/snapshot.json", import.meta.url));

function loadSnapshot(): {
  organization_id: string;
  responses: Record<string, ShowcaseResponse>;
} {
  return JSON.parse(readFileSync(fixturePath, "utf8")) as {
    organization_id: string;
    responses: Record<string, ShowcaseResponse>;
  };
}

function loadResponses(): Record<string, ShowcaseResponse> {
  return loadSnapshot().responses;
}

function summitOrgId(): string {
  return loadSnapshot().organization_id;
}

const summitOrg = summitOrgId();

test("resolves conversations retention=active from recorded scope=active", () => {
  const responses = loadResponses();
  const path = `/api/v1/organizations/${summitOrg}/conversations?retention=active`;
  const resolved = resolveShowcaseGet(responses, "GET", path);
  assert.ok(resolved);
  const rows = resolved!.body as { title: string }[];
  assert.ok(Array.isArray(rows));
  assert.ok(rows.length >= 3);
});

test("resolves CRM companies with include_archived=true", () => {
  const responses = loadResponses();
  const path = `/api/v1/organizations/${summitOrg}/companies?page=1&page_size=100&include_archived=true`;
  const resolved = resolveShowcaseGet(responses, "GET", path);
  assert.ok(resolved);
  const page = resolved!.body as { items: unknown[]; total: number };
  assert.ok(page.items.length > 0);
  assert.equal(page.total, page.items.length);
});

test("resolves knowledge documents with include_archived=false", () => {
  const responses = loadResponses();
  const path = `/api/v1/organizations/${summitOrg}/documents?page=1&page_size=100&include_archived=false`;
  const resolved = resolveShowcaseGet(responses, "GET", path);
  assert.ok(resolved);
  const page = resolved!.body as { items: unknown[] };
  assert.ok(page.items.length > 0);
});

test("resolves insights with state=active and sort=priority", () => {
  const responses = loadResponses();
  const path = `/api/v1/organizations/${summitOrg}/insights?page=1&page_size=100&sort=priority&state=active`;
  const resolved = resolveShowcaseGet(responses, "GET", path);
  assert.ok(resolved);
  const page = resolved!.body as { items: { lifecycle_state: string }[]; total: number };
  assert.ok(page.items.length > 0);
  assert.ok(page.items.every((item) => item.lifecycle_state === "active" || item.lifecycle_state === "acknowledged"));
});

test("resolves automation studio runs with pagination query", () => {
  const responses = loadResponses();
  const workflowId = "8c79c645-e208-4d95-900a-658b0ed194d0";
  const recorded = requestKey(
    "GET",
    `/api/v1/organizations/${summitOrg}/automation-studio/workflows/${workflowId}/runs`,
  );
  assert.ok(responses[recorded]);
  const path = `/api/v1/organizations/${summitOrg}/automation-studio/workflows/${workflowId}/runs?page=1&page_size=50`;
  const resolved = resolveShowcaseGet(responses, "GET", path);
  assert.ok(resolved);
  const envelope = resolved!.body as { items: unknown[]; total: number };
  assert.ok(envelope.items.length > 0);
});

test("resolves pending approvals without page_size for navigation badge", () => {
  const responses = loadResponses();
  const path = `/api/v1/organizations/${summitOrg}/approvals?page=1&status=pending`;
  const resolved = resolveShowcaseGet(responses, "GET", path);
  assert.ok(resolved);
  const page = resolved!.body as { items: unknown[]; total: number };
  assert.equal(page.items.length, page.total);
});
test("the execution view is derived only from recorded runs", () => {
  const org = "/api/v1/organizations/o";
  const result = resolveShowcaseGet(
    {
      [`GET ${org}/automation-studio/workflows/w/runs?page=1`]: {
        status: 200,
        body: { items: [{ id: "r1", workflow_id: "w", state: "failed", created_at: "2026-01-02T00:00:00Z", steps: [] }] },
      },
      [`GET ${org}/agent-runs?page=1`]: {
        status: 200,
        body: { items: [{ id: "a1", status: "completed", started_at: "2026-01-01T00:00:00Z", inquiry_subject: "Quote" }] },
      },
    },
    "GET",
    `${org}/executions?page=1&page_size=20&state=failed`,
  );
  const body = result?.body as { total: number; items: { id: string; recovery: string[] }[]; state_counts: Record<string, number> };
  assert.equal(body.total, 1);
  assert.deepEqual([body.items[0].id, body.items[0].recovery], ["r1", []]);
  assert.deepEqual(body.state_counts, { failed: 1, succeeded: 1 });
});

test("derives analytics and monitoring figures from recorded records only", () => {
  const responses = loadResponses();
  const analytics = resolveShowcaseGet(responses, "GET", `/api/v1/organizations/${summitOrg}/analytics?scope=all&period=30d`)!.body as {
    pipeline: { open: { count: number }[]; by_stage: { count: number }[] };
    executions: { current_by_state: Record<string, number> };
  };
  const recorded = resolveShowcaseGet(responses, "GET", `/api/v1/organizations/${summitOrg}/executions`)!.body as { total: number };
  const diagnostics = resolveShowcaseGet(responses, "GET", `/api/v1/organizations/${summitOrg}/diagnostics?scope=all`)!.body as {
    executions: { by_state: Record<string, number> };
  };
  assert.equal(Object.values(analytics.executions.current_by_state).reduce((a, b) => a + b, 0), recorded.total);
  assert.deepEqual(diagnostics.executions.by_state, analytics.executions.current_by_state);
  const stages = analytics.pipeline.by_stage.reduce((sum, row) => sum + row.count, 0);
  assert.ok(stages >= analytics.pipeline.open.reduce((sum, row) => sum + row.count, 0));
  assert.ok(stages > 0);
});

test("derives lead counts the recording predates", () => {
  const responses = loadResponses();
  const body = resolveShowcaseGet(responses, "GET", `/api/v1/organizations/${summitOrg}/analytics?scope=all&period=30d`)!.body as {
    leads_total: number;
    lead_metrics: { total: number; active: number };
  };
  assert.equal(body.lead_metrics.total, body.leads_total);
  assert.ok(body.lead_metrics.active > 0 && body.lead_metrics.active <= body.lead_metrics.total);
});

test("answers views the recording predates without inventing results", () => {
  const responses = loadResponses();
  const job = resolveShowcaseGet(responses, "GET", `/api/v1/organizations/${summitOrg}/documents/any-document/job`);
  assert.deepEqual(job, { status: 200, body: { status: "unavailable" } });
  const coverage = resolveShowcaseGet(responses, "GET", `/api/v1/organizations/${summitOrg}/insights/coverage`);
  assert.deepEqual(coverage, { status: 200, body: { detectors: [] } });
});

test("derives a document and its cited passage from the recording, and nothing more", () => {
  const responses = loadResponses();
  const base = `/api/v1/organizations/${summitOrg}`;
  const listed = (resolveShowcaseGet(responses, "GET", `${base}/documents?page=1&page_size=100`)!.body as { items: { id: string; title: string }[] }).items;
  const cited = listed.find((item) => item.title === "Warehouse service overview")!;
  assert.deepEqual(resolveShowcaseGet(responses, "GET", `${base}/documents/${cited.id}`)!.body, cited);
  const chunks = resolveShowcaseGet(responses, "GET", `${base}/documents/${cited.id}/chunks`)!.body as { items: { id: string; content: string; document_id: string }[] };
  assert.equal(chunks.items.length, 1);
  assert.ok(chunks.items[0].content.includes("chilled bays with temperature logging"));
  assert.equal(cited.id, "aaf04a19-e079-499b-bd4c-147b0c8a2ec8");

  const uncited = listed.find((item) => item.id !== cited.id);
  assert.ok(uncited, "expected another document in the recording");
  const absent = resolveShowcaseGet(responses, "GET", `${base}/documents/${uncited.id}/chunks`)!;
  assert.equal(absent.status, 404);
  assert.match(JSON.stringify(absent.body), /not part of the recording/);
});

test("reports no industry fields when none were recorded", () => {
  const responses = loadResponses();
  const base = `/api/v1/organizations/${summitOrg}`;
  assert.deepEqual(resolveShowcaseGet(responses, "GET", `${base}/crm-fields?entity_type=company`)!.body, { items: [] });
  assert.deepEqual(resolveShowcaseGet(responses, "GET", `${base}/company/any/fields`)!.body, { values: {} });
});

test("says so when a settings view was not recorded", () => {
  const responses = loadResponses();
  const base = `/api/v1/organizations/${summitOrg}`;
  for (const path of [`${base}/invitations`, `${base}/administration`, `${base}/onboarding`, `${base}/integrations/webhook-keys`, "/api/v1/industry/catalog"]) {
    const response = resolveShowcaseGet(responses, "GET", path)!;
    assert.equal(response.status, 404, path);
    assert.match(JSON.stringify(response.body), /not part of the recording/);
  }
});

test("derives the inbox unread total from the recorded conversation list", () => {
  const responses = loadResponses();
  const list = resolveShowcaseGet(responses, "GET", `/api/v1/organizations/${summitOrg}/inbox`);
  const total = resolveShowcaseGet(responses, "GET", `/api/v1/organizations/${summitOrg}/inbox/unread-count`);
  const rows = list!.body as { unread_count: number }[];
  assert.deepEqual(total!.body, { unread_messages: rows.reduce((sum, row) => sum + row.unread_count, 0) });
});

test("counts intelligence filters from the recorded findings without inventing a detection run", () => {
  const responses = loadResponses();
  const base = `/api/v1/organizations/${summitOrg}/insights?page=1&page_size=50&sort=priority`;
  const load = (query: string) =>
    resolveShowcaseGet(responses, "GET", `${base}${query}`)!.body as {
      total: number;
      facets: Record<"state" | "severity" | "category" | "detector", Record<string, number>>;
      last_run?: unknown;
    };

  const page = load("&state=active");
  assert.ok(page.total > 0);
  assert.equal(page.facets.state.active, page.total);
  for (const [name, param] of [["severity", "severity"], ["category", "category"]] as const) {
    for (const [value, count] of Object.entries(page.facets[name])) {
      assert.equal(load(`&state=active&${param}=${value}`).total, count, `${name} ${value}`);
    }
  }
  assert.equal(Object.values(page.facets.detector).reduce((sum, count) => sum + count, 0), page.total);
  // A filter's own counts ignore that filter, as the API's do.
  assert.deepEqual(load("&state=active&severity=medium").facets.severity, page.facets.severity);
  assert.equal(page.last_run, undefined);
});

test("reports detection rules as not recorded instead of inventing them", () => {
  const responses = loadResponses();
  for (const path of ["insight-config", "insight-detectors"]) {
    const resolved = resolveShowcaseGet(responses, "GET", `/api/v1/organizations/${summitOrg}/${path}`);
    assert.equal(resolved?.status, 404, path);
    assert.equal((resolved!.body as { error: { code: string } }).error.code, "not_recorded", path);
  }
});
