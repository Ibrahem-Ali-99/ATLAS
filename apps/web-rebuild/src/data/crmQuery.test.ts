import assert from "node:assert/strict";
import { test } from "node:test";
import {
  activePreset,
  createRequestGate,
  crmTargets,
  defaultQuery,
  evaluateLocally,
  filterChips,
  queryFromTarget,
  toSearchParams,
} from "./crmQuery.ts";

test("deep-link targets build the filtered queries the Overview promises", () => {
  const unassigned = queryFromTarget(crmTargets.unassignedActiveLeads());
  const params = toSearchParams(unassigned);
  assert.equal(params.get("active"), "true");
  assert.equal(params.get("unassigned"), "true");
  assert.equal(unassigned.section, "Leads");

  const stage = toSearchParams(queryFromTarget(crmTargets.opportunitiesInStage("proposal")));
  assert.deepEqual(stage.getAll("stage"), ["proposal"]);

  const overdue = toSearchParams(queryFromTarget(crmTargets.overdueTasks()));
  assert.equal(overdue.get("overdue"), "true");
  assert.equal(toSearchParams(queryFromTarget(crmTargets.openOpportunities())).get("open"), "true");
});

test("filters that do not apply to an entity are never sent", () => {
  const query = queryFromTarget({ section: "Companies", filters: { active: true, unassigned: true, industry: "Retail" } });
  const params = toSearchParams(query);
  assert.equal(params.has("active"), false);
  assert.equal(params.has("unassigned"), false);
  assert.equal(params.get("industry"), "Retail");
  assert.deepEqual(filterChips("Companies", query.filters).map((chip) => chip.label), ["Industry: Retail"]);
});

test("tasks send the assignee, dates use entity-specific names and sort is validated", () => {
  const query = queryFromTarget({ section: "Tasks", filters: { ownerId: "u1", dateFrom: "2026-01-01" }, sort: "nonsense" });
  const params = toSearchParams(query);
  assert.equal(params.get("assignee_user_id"), "u1");
  assert.equal(params.get("due_from"), "2026-01-01");
  assert.equal(query.sort, "due");
  const deals = toSearchParams({ ...defaultQuery("Opportunities"), filters: { ...defaultQuery("Opportunities").filters, dateTo: "2026-02-01" } });
  assert.equal(deals.get("close_to"), "2026-02-01");
});

test("chips remove one filter at a time and presets recognise exact matches", () => {
  const query = queryFromTarget({ section: "Leads", filters: { active: true, unassigned: true, status: ["new"] } });
  const chips = filterChips("Leads", query.filters);
  assert.equal(chips.length, 3);
  const withoutOwner = chips.find((chip) => chip.label === "No owner")!.clear(query.filters);
  assert.equal(withoutOwner.unassigned, false);
  assert.equal(withoutOwner.active, true);
  assert.equal(activePreset("Leads", queryFromTarget(crmTargets.unassignedActiveLeads()).filters), "unassigned");
  assert.equal(activePreset("Leads", queryFromTarget(crmTargets.activeLeads()).filters), "active");
  assert.equal(activePreset("Leads", query.filters), null);
});

test("search, page and size are serialised", () => {
  const params = toSearchParams({ ...defaultQuery("Leads"), search: " ridge ", page: 3, pageSize: 50 });
  assert.equal(params.get("q"), "ridge");
  assert.equal(params.get("page"), "3");
  assert.equal(params.get("page_size"), "50");
});

test("local evaluation matches the server semantics over the complete dataset", () => {
  const rows = [
    { id: "1", title: "Alpha", status: "new", owner_user_id: null, company_name: "Harbor", updated_at: "2026-01-03T00:00:00Z" },
    { id: "2", title: "Bravo", status: "won", owner_user_id: "u1", company_name: "Harbor", updated_at: "2026-01-02T00:00:00Z" },
    { id: "3", title: "Charlie", status: "qualified", owner_user_id: null, company_name: "Pier", updated_at: "2026-01-01T00:00:00Z" },
    { id: "4", title: "Gone", status: "new", owner_user_id: null, company_name: "Pier", updated_at: "2026-01-04T00:00:00Z", archived_at: "2026-01-05" },
  ];
  const active = evaluateLocally(rows, queryFromTarget(crmTargets.unassignedActiveLeads()));
  assert.deepEqual(active.items.map((row) => row.id), ["1", "3"]);
  assert.equal(active.total, 2);
  const searched = evaluateLocally(rows, { ...defaultQuery("Leads"), search: "pier" });
  assert.deepEqual(searched.items.map((row) => row.id), ["3"]);
  const paged = evaluateLocally(rows, { ...defaultQuery("Leads"), sort: "title", direction: "asc", pageSize: 2, page: 2 });
  assert.deepEqual(paged.items.map((row) => row.id), ["3"]);
  assert.equal(paged.total, 3);
  const archived = evaluateLocally(rows, queryFromTarget({ section: "Leads", filters: { archived: "only" } }));
  assert.deepEqual(archived.items.map((row) => row.id), ["4"]);
});

test("overdue and past-close evaluation uses the same definitions as the server", () => {
  const now = Date.parse("2026-06-10T12:00:00Z");
  const tasks = [
    { id: "a", title: "late", status: "open", due_at: "2026-06-01T00:00:00Z", priority: "high" },
    { id: "b", title: "done", status: "completed", due_at: "2026-06-01T00:00:00Z", priority: "low" },
    { id: "c", title: "later", status: "open", due_at: "2026-07-01T00:00:00Z", priority: "urgent" },
    { id: "d", title: "no date", status: "open", due_at: null, priority: "normal" },
  ];
  assert.deepEqual(evaluateLocally(tasks, queryFromTarget(crmTargets.overdueTasks()), now).items.map((row) => row.id), ["a"]);
  const byPriority = evaluateLocally(tasks, { ...defaultQuery("Tasks"), sort: "priority", direction: "desc" }, now);
  assert.deepEqual(byPriority.items.map((row) => row.id), ["c", "a", "d", "b"]);
  const deals = [
    { id: "1", stage: "new", expected_close_date: "2026-05-01T00:00:00Z" },
    { id: "2", stage: "won", expected_close_date: "2026-05-01T00:00:00Z" },
    { id: "3", stage: "new", expected_close_date: "2026-08-01T00:00:00Z" },
  ];
  const past = evaluateLocally(deals, queryFromTarget({ section: "Opportunities", filters: { pastClose: true } }), now);
  assert.deepEqual(past.items.map((row) => row.id), ["1"]);
  const open = evaluateLocally(deals, queryFromTarget(crmTargets.openOpportunities()), now);
  assert.equal(open.total, 2);
});

test("the request gate rejects stale responses from earlier queries or another workspace", () => {
  const gate = createRequestGate();
  const first = gate.begin("org-a:leads");
  const second = gate.begin("org-b:leads");
  assert.equal(gate.accepts(first, "org-a:leads"), false);
  assert.equal(gate.accepts(second, "org-b:leads"), true);
  assert.equal(gate.accepts(second, "org-a:leads"), false);
  gate.invalidate();
  assert.equal(gate.accepts(second, "org-b:leads"), false);
});
