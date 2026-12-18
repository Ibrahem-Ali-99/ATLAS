import assert from "node:assert/strict";
import { test } from "node:test";
import { buildAttention, buildPipeline, chartAxis, describeAgentActivity, formatMoney, groupInsights, leadWinRate, mergeActivity, relativeTime } from "./overviewModel.ts";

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
  assert.deepEqual(summary.openByCurrency.map((item) => item.currency), ["EUR", "USD"]);
  assert.equal(summary.closed.wonValues[0]?.amount, 999);
  assert.equal(summary.closed.lostValues[0]?.amount, 5);
});

test("weighted pipeline covers only valued deals with a readable probability", () => {
  const summary = buildPipeline([
    { stage: "new", value: 100, currency: "USD", probability: 0.5 },
    { stage: "proposal", value: 80, currency: "USD", probability: 40 },
    { stage: "new", value: 50, currency: "EUR" },
  ]);
  const usd = summary.openByCurrency.find((item) => item.currency === "USD");
  const eur = summary.openByCurrency.find((item) => item.currency === "EUR");
  assert.equal(usd?.weighted, 82);
  assert.equal(usd?.weightedCount, 2);
  assert.equal(eur?.weighted, null);
  assert.equal(eur?.count, 1);
});

test("chart axis uses a readable maximum for the selected currency", () => {
  assert.deepEqual(chartAxis(183469), { max: 200000, ticks: [200000, 150000, 100000, 50000, 0] });
  assert.deepEqual(chartAxis(76170), { max: 80000, ticks: [80000, 60000, 40000, 20000, 0] });
});

test("lead win rate is won leads over won plus lost leads", () => {
  assert.deepEqual(leadWinRate(12, 12), { won: 12, lost: 12, closed: 24, rate: 0.5 });
  assert.equal(leadWinRate(0, 0).rate, null);
});

test("an awaiting-approval run is expired after its approval deadline", () => {
  const now = Date.parse("2026-12-17T12:00:00Z");
  const expired = describeAgentActivity("awaiting_approval", [{ status: "pending", expires_at: "2026-12-16T12:00:00Z" }], now);
  assert.equal(expired.category, "Agent · expired");
  assert.match(expired.detail, /16 Dec 2026/);
  const waiting = describeAgentActivity("awaiting_approval", [{ status: "pending", expires_at: "2026-12-18T12:00:00Z" }], now);
  assert.equal(waiting.category, "Agent · awaiting approval");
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
