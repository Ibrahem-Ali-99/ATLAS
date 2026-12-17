import assert from "node:assert/strict";
import { test } from "node:test";
import { contextFor, deadlineText, decisionCopy, emptyMessage, nextAction, recordAction, rowSummary, statusTone, STATUS_LABEL } from "./approvalsModel.ts";
import type { ApprovalRecord, ApprovalRow } from "./resources.ts";

const record = (over: Partial<ApprovalRecord>): ApprovalRecord => ({ role: "lead", type: "lead", id: "l1", label: "Lead", detail: null, state: "available", status: null, ...over });

test("approved and executed stay distinct states", () => {
  assert.notEqual(STATUS_LABEL.approved, STATUS_LABEL.executed);
  assert.equal(statusTone("executed"), "green");
  assert.equal(statusTone("approved"), "blue");
  assert.equal(statusTone("needs_attention"), "amber");
});

test("only available records get a destination, and unsupported ones are labelled honestly", () => {
  assert.equal(recordAction(record({ state: "archived" })), null);
  assert.equal(recordAction(record({ state: "unavailable" })), null);
  assert.deepEqual(recordAction(record({ type: "lead" })), { kind: "crm", label: "Open lead", section: "Leads", id: "l1" });
  assert.equal(recordAction(record({ type: "inbox_conversation" }))?.kind, "inbox");
  const run = recordAction(record({ type: "agent_run" }));
  assert.ok(run && run.kind === "navigate" && /run list/.test(run.label));
  assert.equal(recordAction(record({ type: "email" })), null);
});

test("decision copy never describes approval as execution", () => {
  const row: ApprovalRow = { id: "a", status: "pending", action_type: "prepare_customer_response", payload: { to: "x@example.com", body: "Hi" }, created_at: "2026-01-01T00:00:00Z", decision_note: null, execution_error: null, requested_by: "u" };
  const context = { ...contextFor(row), operation_key: "prepare_customer_response", consequence: { kind: "external_message" as const, irreversible: true, summary: "x" } };
  const copy = decisionCopy("approve", context);
  assert.match(copy.description, /cannot be recalled/);
  assert.match(copy.description, /does not run until you execute/);
  assert.equal(decisionCopy("reject", context).tone, "danger");
});

test("deadlines only apply to open requests", () => {
  const now = Date.parse("2026-01-01T00:00:00Z");
  assert.equal(deadlineText("executed", "2026-01-02T00:00:00Z", now), null);
  assert.equal(deadlineText("pending", "2026-01-01T05:00:00Z", now), "Expires in 5 h");
  assert.equal(deadlineText("pending", "2025-12-31T00:00:00Z", now), "Deadline passed");
});

test("rows without server context fall back to what the row actually stores", () => {
  const context = contextFor({ id: "a", status: "pending", action_type: "update_lead", payload: { status: "qualified", unknown: 1 }, created_at: "2026-01-01T00:00:00Z", decision_note: null, execution_error: null, requested_by: "u" });
  assert.deepEqual(context.records, []);
  assert.deepEqual(context.fields.map((f) => f.key), ["status"]);
});

test("empty states distinguish filters from an empty queue", () => {
  assert.match(emptyMessage(true, true).title, /match/);
  assert.match(emptyMessage(false, false).title, /Nothing/);
});

test("directory summary names the target and the real detail", () => {
  const base = contextFor({ id: "a", status: "pending", action_type: "update_lead", payload: {}, created_at: "2026-01-01T00:00:00Z", decision_note: null, execution_error: null, requested_by: "u" });
  const context = {
    ...base,
    records: [{ role: "lead", type: "lead", id: "l", label: "Implant programme", detail: null, state: "available" as const, status: "new" }],
    changes: [{ field: "status", label: "Status", proposed: "qualified", current: "new", changed: true }],
  };
  const summary = rowSummary(context);
  assert.equal(summary.title, "Update lead · Implant programme");
  assert.equal(summary.detail, "Status: new → qualified");
  assert.equal(nextAction({ ...context, can_decide: true }), "Review");
});
