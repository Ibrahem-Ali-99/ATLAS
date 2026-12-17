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
const ORG = "/api/v1/organizations/org-1";

test("an unsupported write is refused and changes nothing", () => {
  const state = new ShowcaseState(snapshot);
  const before = JSON.stringify(state.allResponses());
  for (const [method, path] of [
    ["POST", `${ORG}/insights/i-1/acknowledge`],
    ["POST", `${ORG}/approvals/ap-1/execute`],
    ["PATCH", `${ORG}/opportunities/o-1`],
  ]) {
    const response = state.applyMutation(method, path);
    assert.equal(response.status, 409, path);
    assert.equal((response.body as { error: { code: string } }).error.code, "showcase_read_only");
  }
  assert.equal(JSON.stringify(state.allResponses()), before);
});

test("writes the app makes on its own are accepted quietly", () => {
  const state = new ShowcaseState(snapshot);
  assert.equal(state.applyMutation("PATCH", `${ORG}/inbox/c-1/read`).status, 200);
  assert.equal(state.applyMutation("POST", "/api/v1/auth/logout").status, 200);
});

test("a conversation started in the session keeps its turns", () => {
  const state = new ShowcaseState(snapshot);
  const created = state.applyMutation("POST", `${ORG}/conversations`).body as { id: string };
  assert.ok(created.id);
  const reply = { id: "showcase-unsupported", role: "assistant", content: "Guided examples only." };
  const first = state.appendTurn(created.id, "First question", reply);
  const second = state.appendTurn(created.id, "Second question", reply);
  assert.notEqual(first.id, second.id);
  const detail = state.get("GET", `${ORG}/conversations/${created.id}`)?.body as {
    title: string;
    messages: { content: string }[];
  };
  assert.equal(detail.title, "First question");
  assert.deepEqual(
    detail.messages.map((message) => message.content),
    ["First question", "Guided examples only.", "Second question", "Guided examples only."],
  );
  state.reset();
  assert.equal(state.get("GET", `${ORG}/conversations/${created.id}`), undefined);
});
