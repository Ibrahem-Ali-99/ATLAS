import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { resolveShowcaseGet } from "./fixture-resolve.ts";
import { requestKey } from "./state.ts";
import type { ShowcaseResponse } from "./types.ts";

const org = "73f4c222-15c5-453a-8106-c70e972fb403";
const fixturePath = fileURLToPath(new URL("../../../../showcase/fixtures/snapshot.json", import.meta.url));

function loadResponses(): Record<string, ShowcaseResponse> {
  const snapshot = JSON.parse(readFileSync(fixturePath, "utf8")) as {
    responses: Record<string, ShowcaseResponse>;
  };
  return snapshot.responses;
}

test("resolves conversations retention=active from recorded scope=active", () => {
  const responses = loadResponses();
  const path = `/api/v1/organizations/${org}/conversations?retention=active`;
  const resolved = resolveShowcaseGet(responses, "GET", path);
  assert.ok(resolved);
  const rows = resolved!.body as { title: string }[];
  assert.ok(Array.isArray(rows));
  assert.ok(rows.length >= 3);
});

test("resolves CRM companies with include_archived=true", () => {
  const responses = loadResponses();
  const path = `/api/v1/organizations/${org}/companies?page=1&page_size=100&include_archived=true`;
  const resolved = resolveShowcaseGet(responses, "GET", path);
  assert.ok(resolved);
  const page = resolved!.body as { items: unknown[]; total: number };
  assert.ok(page.items.length > 0);
  assert.equal(page.total, page.items.length);
});

test("resolves knowledge documents with include_archived=false", () => {
  const responses = loadResponses();
  const path = `/api/v1/organizations/${org}/documents?page=1&page_size=100&include_archived=false`;
  const resolved = resolveShowcaseGet(responses, "GET", path);
  assert.ok(resolved);
  const page = resolved!.body as { items: unknown[] };
  assert.ok(page.items.length > 0);
});

test("resolves insights with state=active and sort=priority", () => {
  const responses = loadResponses();
  const path = `/api/v1/organizations/${org}/insights?page=1&page_size=100&sort=priority&state=active`;
  const resolved = resolveShowcaseGet(responses, "GET", path);
  assert.ok(resolved);
  const page = resolved!.body as { items: { lifecycle_state: string }[]; total: number };
  assert.ok(page.items.length > 0);
  assert.ok(page.items.every((item) => item.lifecycle_state === "active" || item.lifecycle_state === "acknowledged"));
});

test("resolves automation studio runs with pagination query", () => {
  const responses = loadResponses();
  const recorded = requestKey(
    "GET",
    `/api/v1/organizations/${org}/automation-studio/workflows/85a4157f-913b-4e94-8b22-14d1dd5d8958/runs`,
  );
  assert.ok(responses[recorded]);
  const path = `/api/v1/organizations/${org}/automation-studio/workflows/85a4157f-913b-4e94-8b22-14d1dd5d8958/runs?page=1&page_size=50`;
  const resolved = resolveShowcaseGet(responses, "GET", path);
  assert.ok(resolved);
  const envelope = resolved!.body as { items: unknown[]; total: number };
  assert.ok(envelope.items.length > 0);
});

test("resolves pending approvals without page_size for navigation badge", () => {
  const responses = loadResponses();
  const path = `/api/v1/organizations/${org}/approvals?page=1&status=pending`;
  const resolved = resolveShowcaseGet(responses, "GET", path);
  assert.ok(resolved);
  const page = resolved!.body as { items: unknown[]; total: number };
  assert.equal(page.items.length, page.total);
});