import assert from "node:assert/strict";
import { test } from "node:test";
import { bindWorkspace } from "../presentation/appConfig.ts";
import { fetchCrmPage, saveRecord } from "./crmData.ts";
import { defaultQuery } from "./crmQuery.ts";

test("CRM requests follow the workspace that is bound when they are made", async () => {
  const originalFetch = globalThis.fetch;
  const urls: string[] = [];
  globalThis.fetch = async (input, init) => {
    const request = new Request(new URL(String(input), "http://localhost").toString(), init);
    urls.push(`${request.method} ${request.url}`);
    return Response.json({ page: 1, page_size: 25, total: 0, items: [], summary: {} });
  };
  try {
    bindWorkspace({ organizationId: "org-a", organizationName: "A", userName: "P", email: "p@example.com" });
    await fetchCrmPage({ ...defaultQuery("Leads"), filters: { ...defaultQuery("Leads").filters, active: true, unassigned: true } });
    bindWorkspace({ organizationId: "org-b", organizationName: "B", userName: "P", email: "p@example.com" });
    await fetchCrmPage(defaultQuery("Opportunities"));
    await saveRecord("Customer interactions", null, { lead_id: "lead-1", kind: "note", body: "Called back" });
    assert.match(urls[0] ?? "", /\/organizations\/org-a\/crm\/leads\?.*active=true.*unassigned=true/);
    assert.match(urls[1] ?? "", /\/organizations\/org-b\/crm\/opportunities\?/);
    assert.equal(urls[2], "POST http://localhost/api/v1/organizations/org-b/leads/lead-1/interactions");
    assert.ok(urls.every((url) => !url.includes("org-a") || url.includes("/crm/leads")), "no request after the switch may target the previous workspace");
  } finally {
    globalThis.fetch = originalFetch;
  }
});
