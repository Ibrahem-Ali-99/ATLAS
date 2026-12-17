import assert from "node:assert/strict";
import { test } from "node:test";
import { executionPath, formatDuration, stateLabel, stateTone } from "./executions.ts";

test("sends only the filters that are set", () => {
  assert.equal(executionPath({}), "/executions?page=1&page_size=20");
  assert.equal(
    executionPath({ source: "studio_run", state: "failed", needsAction: true, runId: "r1", page: 2 }),
    "/executions?page=2&page_size=20&source=studio_run&state=failed&needs_action=true&run_id=r1",
  );
});

test("never presents approval, delegation or uncertainty as success", () => {
  for (const state of ["awaiting_execution", "delegated", "needs_attention", "awaiting_approval"]) {
    assert.notEqual(stateTone(state), "green");
    assert.doesNotMatch(stateLabel(state), /succe/i);
  }
});

test("formats durations without inventing one", () => {
  assert.equal(formatDuration(null), "—");
  assert.equal(formatDuration(0.2), "under 1 s");
  assert.equal(formatDuration(125), "2 min 5 s");
});
