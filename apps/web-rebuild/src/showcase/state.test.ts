import assert from "node:assert/strict";
import test from "node:test";

import { ShowcaseState, requestKey } from "./state.ts";
import type { ShowcaseSnapshot } from "./types.ts";

const snapshot = {
  version: 1,
  organization_id: "org-1",
  session: {
    csrf_token: "showcase-recorded-csrf-not-valid",
    memberships: [],
    user: { id: "u1", email: "a@example.com", full_name: "A", email_verified: true },
  },
  responses: {
    [requestKey(
      "GET",
      "/api/v1/organizations/org-1/approvals?page=1&status=pending&page_size=100",
    )]: {
      status: 200,
      body: { items: [{ id: "ap-1", status: "pending", action_type: "crm_update" }] },
    },
    [requestKey("GET", "/api/v1/organizations/org-1/approvals?page=1&page_size=20")]: {
      status: 200,
      body: { items: [] },
    },
  },
  scenarios: {},
  stream_replays: {},
} satisfies ShowcaseSnapshot;

test("simulate approval removes pending item", () => {
  const state = new ShowcaseState(snapshot);
  const response = state.applyMutation(
    "POST",
    "/api/v1/organizations/org-1/approvals/ap-1/approve",
    JSON.stringify({ note: "ok" }),
  );
  assert.equal(response.status, 200);
  const pending = state.get(
    "GET",
    "/api/v1/organizations/org-1/approvals?page=1&status=pending&page_size=100",
  );
  assert.deepEqual(pending?.body, { items: [], total: 0 });
});

test("reset restores snapshot", () => {
  const state = new ShowcaseState(snapshot);
  state.applyMutation("POST", "/api/v1/organizations/org-1/approvals/ap-1/reject", "{}");
  state.reset();
  const pending = state.get(
    "GET",
    "/api/v1/organizations/org-1/approvals?page=1&status=pending&page_size=100",
  );
  assert.equal((pending?.body as { items: unknown[] }).items.length, 1);
});