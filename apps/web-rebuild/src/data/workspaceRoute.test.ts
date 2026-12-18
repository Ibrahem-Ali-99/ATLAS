import assert from "node:assert/strict";
import { test } from "node:test";
import { parseWorkspaceSearch, workspaceSearch } from "./workspaceRoute.ts";

test("workspace URLs round-trip module and CRM section", () => {
  assert.deepEqual(parseWorkspaceSearch(""), { view: "Overview", crmSection: "Companies" });
  assert.deepEqual(parseWorkspaceSearch("?view=crm&section=leads"), { view: "CRM", crmSection: "Leads" });
  assert.equal(workspaceSearch({ view: "Intelligence", crmSection: "Companies" }), "?view=intelligence");
  assert.equal(workspaceSearch({ view: "CRM", crmSection: "Tasks" }), "?view=crm&section=tasks");
});

test("unknown workspace views fall back to Overview", () => {
  assert.equal(parseWorkspaceSearch("?view=unknown").view, "Overview");
});
