import assert from "node:assert/strict";
import { test } from "node:test";
import { connectionLabel, workerSignal } from "./monitoringModel.ts";

test("missing telemetry is never reported as healthy", () => {
  assert.equal(workerSignal([], true, false).label, "No heartbeat");
  assert.equal(workerSignal([], false, false).label, "Not shown");
  assert.equal(workerSignal([{ kind: "automation", status: "stopped", last_error_code: null }], true, false).tone, "amber");
  assert.equal(workerSignal([{ kind: "automation", status: "idle", last_error_code: null }], true, false).label, "Heartbeat current");
  assert.equal(connectionLabel("configured").label, "Configured, not verified");
});
