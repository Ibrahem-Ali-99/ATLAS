import assert from "node:assert/strict";
import { test } from "node:test";
import { coverageNotice, entityActions, findingDistinctionLine, relativeAge, thresholdText } from "./intelligenceModel.ts";

const record = { type: "opportunity", id: "o1", label: "Renewal", available: true } as never;

test("only records the server confirmed get next actions", () => {
  assert.deepEqual(entityActions({ ...(record as object), available: false } as never), []);
  const actions = entityActions(record);
  assert.deepEqual(actions.map((a) => a.kind), ["crm", "assistant"]);
});

test("coverage notices separate truncated, stale and unsupported detectors", () => {
  const base = { detector_id: "d", label: "Stalled", enabled: true, qualifying: 5, limit: 1000, truncated: false, recorded: 5, limitation: null };
  assert.deepEqual(coverageNotice([base]), { partial: [], stale: [], unsupported: [] });
  const notice = coverageNotice([{ ...base, qualifying: 2000, truncated: true, recorded: 1000 }, { ...base, label: "Runs", qualifying: 3, recorded: 1, limitation: "Studio runs excluded" }]);
  assert.equal(notice.partial.length, 1);
  assert.deepEqual(notice.stale, ["Runs"]);
  assert.equal(notice.unsupported.length, 1);
});

test("thresholds read with units", () => {
  assert.equal(thresholdText(0.5, "share of open pipeline"), "50% of the open pipeline");
  assert.equal(thresholdText("high", "severity"), "high or higher");
  assert.equal(thresholdText(14, "days"), "14 days");
});

test("relative age tolerates missing times", () => {
  assert.equal(typeof relativeAge(null), "string");
});

test("workflow findings show run and record distinction", () => {
  const line = findingDistinctionLine({
    detector_id: "workflow_failure",
    deduplication_key: "workflow-failure:abc",
    affected_entities: [{ type: "lead", id: "l1", label: "Summit inquiry" }],
    evidence: [{ record_type: "workflow_run", record_id: "12345678-abcd", fields: {} }],
  });
  assert.match(line ?? "", /Summit inquiry/);
  assert.match(line ?? "", /Run 12345678/);
});
