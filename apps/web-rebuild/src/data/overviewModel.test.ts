import assert from "node:assert/strict";
import { test } from "node:test";
import { buildAttention, buildPipeline, formatMoney, groupInsights, mergeActivity, relativeTime } from "./overviewModel.ts";

const zero = { pendingApprovals: 0, overdueTasks: 0, unassignedActiveLeads: 0, unassignedPartial: false, failedRuns: 0, failedDeliveries: 0 };

test("attention items come only from non-zero conditions and are ordered by severity", () => {
  assert.deepEqual(buildAttention(zero), []);
  const items = buildAttention({ ...zero, pendingApprovals: 1, overdueTasks: 6, unassignedActiveLeads: 12, failedRuns: 2 });
  assert.deepEqual(items.map((item) => item.key), ["failed-runs", "overdue-tasks", "pending-approvals", "unassigned-leads"]);
  assert.equal(items[2].title, "1 approval waiting for review");
  assert.equal(items[1].title, "6 tasks are overdue");
  assert.deepEqual(items[3].destination, { kind: "crm", view: "unassignedLeads" });
});

test("a partial lead page is reported as a lower bound", () => {
  const [item] = buildAttention({ ...zero, unassignedActiveLeads: 100, unassignedPartial: true });
  assert.match(item.title, /^At least 100 active leads have no owner$/);
});

test("pipeline groups open stages, keeps currencies apart and leaves terminal stages unvalued", () => {
  const summary = buildPipeline([
    { stage: "proposal", value: 100, currency: "USD" },
    { stage: "new", value: 50, currency: "EUR" },
    { stage: "new", value: 25, currency: "USD" },
    { stage: "new", value: null, currency: "USD" },
    { stage: "negotiation", value: 10, currency: "USD" },
    { stage: "won", value: 999, currency: "USD" },
    { stage: "Lost", value: 5, currency: "USD" },
  ]);
  assert.deepEqual(summary.open.map((stage) => stage.stage), ["new", "proposal", "negotiation"]);
  assert.equal(summary.openCount, 5);
  assert.equal(summary.won, 1);
  assert.equal(summary.lost, 1);
  assert.deepEqual(summary.openValues, [{ currency: "EUR", amount: 50 }, { currency: "USD", amount: 135 }]);
  assert.equal(summary.open[0].unvalued, 1);
  assert.equal(formatMoney(summary.openValues[1]), "USD 135");
});

test("an empty pipeline has no stages and no totals", () => {
  const summary = buildPipeline([]);
  assert.deepEqual([summary.open, summary.openCount, summary.openValues, summary.won, summary.lost], [[], 0, [], 0, 0]);
});

test("findings are grouped per detector and duplicates of attention items are not repeated", () => {
  const items = [
    { id: "a", detector_id: "stalled_opportunity", severity: "critical" as const, title: "Stalled A", affected_entities: [{ label: "Ridgeway" }] },
    { id: "b", detector_id: "stalled_opportunity", severity: "critical" as const, title: "Stalled B", affected_entities: [{ label: "Pier" }, { label: "Ridgeway" }] },
    { id: "c", detector_id: "unassigned_lead", severity: "high" as const, title: "Lead without owner" },
    { id: "d", detector_id: "overdue_opportunity_follow_up", severity: "medium" as const, title: "Follow-up", suggested_investigation: "Contact the customer." },
  ];
  const plain = groupInsights(items);
  assert.equal(plain.total, 4);
  assert.equal(plain.groups.length, 3);
  assert.equal(plain.groups[0].detector, "stalled_opportunity");
  assert.equal(plain.groups[0].count, 2);
  assert.deepEqual(plain.groups[0].affected, ["Ridgeway", "Pier"]);
  const deduped = groupInsights(items, ["unassigned-leads"]);
  assert.equal(deduped.hiddenAsDuplicate, 1);
  assert.deepEqual(deduped.groups.map((group) => group.detector), ["stalled_opportunity", "overdue_opportunity_follow_up"]);
  assert.equal(deduped.groups[1].nextAction, "Contact the customer.");
});

test("no findings produce no groups", () => {
  assert.deepEqual(groupInsights([]), { groups: [], hiddenAsDuplicate: 0, total: 0 });
});

test("activity is newest first, limited, and drops events without a valid time", () => {
  const events = [
    { id: "1", kind: "interaction" as const, title: "a", detail: "", at: "2026-12-01T10:00:00Z", target: "lead" as const },
    { id: "2", kind: "approval" as const, title: "b", detail: "", at: "2026-12-03T10:00:00Z", target: "approvals" as const },
    { id: "3", kind: "agent_run" as const, title: "c", detail: "", at: "not a date", target: "agentRuns" as const },
  ];
  assert.deepEqual(mergeActivity(events, 5).map((event) => event.id), ["2", "1"]);
  assert.equal(mergeActivity(events, 1).length, 1);
});

test("relative time reads naturally", () => {
  const now = Date.parse("2026-12-15T12:00:00Z");
  assert.equal(relativeTime("2026-12-15T11:59:40Z", now), "Just now");
  assert.equal(relativeTime("2026-12-15T11:30:00Z", now), "30 min ago");
  assert.equal(relativeTime("2026-12-14T12:00:00Z", now), "1 day ago");
});
