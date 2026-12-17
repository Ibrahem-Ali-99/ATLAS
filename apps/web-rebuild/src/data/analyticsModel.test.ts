import assert from "node:assert/strict";
import { test } from "node:test";
import { daysBetween, money, percent, rangeError, rangeInstants, stageRows } from "./analyticsModel.ts";

test("date ranges are whole UTC days with an exclusive upper bound", () => {
  assert.deepEqual(daysBetween("2025-12-31", "2026-01-01"), ["2025-12-31", "2026-01-01"]);
  assert.deepEqual(daysBetween("2026-03-08", "2026-03-08"), ["2026-03-08"]);
  assert.deepEqual(rangeInstants("2026-02-28", "2026-02-28"), { startedAfter: "2026-02-28T00:00:00.000Z", startedBefore: "2026-03-01T00:00:00.000Z" });
  assert.equal(rangeError("2026-03-02", "2026-03-01"), "The end date is before the start date.");
  assert.equal(rangeError("2024-01-01", "2026-03-01"), "Choose a range of one year or less.");
  assert.equal(rangeError("2026-03-01", "2026-03-01"), "");
});

test("missing values stay unavailable and currencies stay apart", () => {
  assert.equal(percent(null), "Unavailable");
  assert.equal(percent(2 / 3), "66.7%");
  assert.equal(money(null, "USD"), "No amount");
  const rows = stageRows([
    { stage: "won", currency: "USD", count: 1, value: 10, terminal: true },
    { stage: "new", currency: "EUR", count: 1, value: 5, terminal: false },
    { stage: "new", currency: "USD", count: 2, value: null, terminal: false },
  ]);
  assert.deepEqual(rows.map((row) => [row.stage, row.count, row.amounts.length]), [["new", 3, 2], ["won", 1, 1]]);
});
