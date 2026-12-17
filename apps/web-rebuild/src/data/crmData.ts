// CRM data access. Every list is fetched from the server's purpose-built views, so filtering,
// sorting and pagination cover the complete matching dataset. Requests are bound to the
// organization that was active when they were issued; the caller discards stale responses.

import { apiFetch } from "./client.ts";
import { evaluateLocally, toSearchParams, type CrmQuery, type CrmSection, type LooseRow } from "./crmQuery.ts";
import { orgPath } from "./resources.ts";

export type CompanyRow = {
  id: string; name: string; website: string | null; industry: string | null; notes: string | null;
  created_at: string; updated_at: string; archived_at: string | null;
  contact_count: number; active_lead_count: number; open_opportunity_count: number;
};
export type ContactRow = {
  id: string; full_name: string; email: string | null; phone: string | null; title: string | null;
  company_id: string | null; company_name: string | null; created_at: string; updated_at: string; archived_at: string | null;
};
export type LeadRow = {
  id: string; title: string; status: string; source: string | null; notes: string | null;
  company_id: string | null; company_name: string | null; contact_id: string | null; contact_name: string | null;
  owner_user_id: string | null; owner_name: string | null; created_at: string; updated_at: string; archived_at: string | null;
  last_activity_at: string | null; interaction_count: number; opportunity_count: number;
};
export type OpportunityRow = {
  id: string; title: string; stage: string; value: number | null; currency: string; expected_close_date: string | null;
  loss_reason: string | null; owner_user_id: string; owner_name: string | null;
  company_id: string | null; company_name: string | null; contact_id: string | null; contact_name: string | null;
  lead_id: string | null; lead_title: string | null; created_at: string; updated_at: string; archived_at: string | null;
};
export type TaskRow = {
  id: string; title: string; description: string | null; status: string; priority: string; source: string | null;
  due_at: string | null; overdue: boolean; assignee_user_id: string | null; assignee_name: string | null;
  lead_id: string | null; lead_title: string | null; contact_id: string | null; contact_name: string | null;
  opportunity_id: string | null; opportunity_title: string | null; created_at: string; updated_at: string;
};
export type InquiryRow = {
  id: string; subject: string; body: string; company_id: string | null; company_name: string | null;
  lead_id: string | null; lead_title: string | null; created_at: string; archived_at: string | null;
};
export type InteractionRow = {
  id: string; kind: string; body: string; lead_id: string; lead_title: string | null;
  company_id: string | null; company_name: string | null; author_user_id: string; author_name: string | null; created_at: string;
};

export type CrmRow = CompanyRow | ContactRow | LeadRow | OpportunityRow | TaskRow | InquiryRow | InteractionRow;

export type StageTotal = { stage: string; currency: string; count: number; value: number; valued: number };
export type CrmPage = {
  items: CrmRow[];
  total: number;
  page: number;
  pageSize: number;
  summary?: { by_stage?: StageTotal[]; overdue?: number } | null;
};

const SEGMENT: Record<CrmSection, string> = {
  Companies: "companies",
  Contacts: "contacts",
  Leads: "leads",
  Opportunities: "opportunities",
  Tasks: "tasks",
  "Customer inquiries": "inquiries",
  "Customer interactions": "interactions",
};

function showcase(): boolean {
  return process.env.NEXT_PUBLIC_SHOWCASE_MODE === "1";
}

type Wire = { items: CrmRow[]; total: number; page: number; page_size: number; summary?: CrmPage["summary"] };

export async function fetchCrmPage(query: CrmQuery): Promise<CrmPage> {
  if (showcase()) return showcasePage(query);
  const path = orgPath(`/crm/${SEGMENT[query.section]}?${toSearchParams(query).toString()}`);
  const wire = await apiFetch<Wire>(path);
  return { items: wire.items, total: wire.total, page: wire.page, pageSize: wire.page_size, summary: wire.summary ?? null };
}

/** One record by id (archived included) for related-record navigation. Null if it is gone. */
export async function fetchRecord(section: CrmSection, id: string): Promise<CrmRow | null> {
  if (showcase()) {
    const rows = await showcaseRows(section);
    return (rows.find((row) => row.id === id) as CrmRow | undefined) ?? null;
  }
  const params = new URLSearchParams({ id, page_size: "1", archived: "include" });
  const wire = await apiFetch<Wire>(orgPath(`/crm/${SEGMENT[section]}?${params.toString()}`));
  return wire.items[0] ?? null;
}

export type EntityKind = "company" | "contact" | "lead" | "opportunity";
export type EntityOption = { id: string; label: string; hint: string };

const KIND_SECTION: Record<EntityKind, CrmSection> = {
  company: "Companies",
  contact: "Contacts",
  lead: "Leads",
  opportunity: "Opportunities",
};

/** Searchable relationship selection. Contacts can be limited to one company. */
export async function searchEntities(kind: EntityKind, term: string, scope: { companyId?: string | null } = {}): Promise<EntityOption[]> {
  const section = KIND_SECTION[kind];
  const params = new URLSearchParams({ page_size: "8", sort: kind === "company" || kind === "contact" ? "name" : "updated" });
  if (term.trim()) params.set("q", term.trim());
  if (scope.companyId) params.set("company_id", scope.companyId);
  const query = `/crm/${SEGMENT[section]}?${params.toString()}`;
  const wire = showcase()
    ? await showcasePage({ section, search: term, filters: { ...emptyForSearch(scope.companyId) }, sort: kind === "lead" ? "updated" : "name", direction: kind === "lead" ? "desc" : "asc", page: 1, pageSize: 8 })
    : await apiFetch<Wire>(orgPath(query));
  return (wire.items as unknown as Record<string, unknown>[]).map((row) => ({
    id: String(row.id),
    label: String(row.name ?? row.full_name ?? row.title ?? ""),
    hint: String(row.company_name ?? row.industry ?? row.title ?? row.status ?? ""),
  }));
}

function emptyForSearch(companyId?: string | null): CrmQuery["filters"] {
  return {
    archived: "exclude", status: [], active: null, incomplete: null, stage: [], open: null, ownerId: null, unassigned: false,
    company: companyId ? { id: companyId, label: "" } : null, contact: null, lead: null, priority: [], overdue: false,
    pastClose: false, currency: null, kind: [], industry: null, linked: null, dateFrom: null, dateTo: null,
  };
}

// --- Related records ----------------------------------------------------------------------

export type RelatedGroup = { section: CrmSection; label: string; total: number; items: CrmRow[]; filterKey: "company" | "contact" | "lead" | "opportunity" };

function relatedQuery(section: CrmSection, key: "company" | "contact" | "lead" | "opportunity", id: string, label: string): CrmQuery {
  const filters = emptyForSearch();
  const ref = { id, label };
  if (key === "company") filters.company = ref;
  if (key === "contact") filters.contact = ref;
  if (key === "lead") filters.lead = ref;
  const sort = section === "Tasks" ? "due" : section === "Customer interactions" || section === "Customer inquiries" ? "created" : "updated";
  const direction = section === "Tasks" ? "asc" : "desc";
  return { section, search: "", filters, sort, direction, page: 1, pageSize: 5 };
}

/** Connected records for a detail view, fetched on demand and limited to a few rows each. */
export async function loadRelated(section: CrmSection, row: CrmRow): Promise<RelatedGroup[]> {
  const plan: { section: CrmSection; label: string; filterKey: RelatedGroup["filterKey"]; id: string; refLabel: string; extra?: (q: CrmQuery) => CrmQuery }[] = [];
  const id = row.id;
  const labelOf = (value: unknown) => String(value ?? "");
  if (section === "Companies") {
    const name = labelOf((row as CompanyRow).name);
    plan.push(
      { section: "Contacts", label: "Contacts", filterKey: "company", id, refLabel: name },
      { section: "Leads", label: "Leads", filterKey: "company", id, refLabel: name },
      { section: "Opportunities", label: "Opportunities", filterKey: "company", id, refLabel: name },
      { section: "Customer inquiries", label: "Inquiries", filterKey: "company", id, refLabel: name },
      { section: "Customer interactions", label: "Recent interactions", filterKey: "company", id, refLabel: name },
    );
  } else if (section === "Contacts") {
    const name = labelOf((row as ContactRow).full_name);
    plan.push(
      { section: "Leads", label: "Leads", filterKey: "contact", id, refLabel: name },
      { section: "Opportunities", label: "Opportunities", filterKey: "contact", id, refLabel: name },
      { section: "Tasks", label: "Tasks", filterKey: "contact", id, refLabel: name },
    );
  } else if (section === "Leads") {
    const name = labelOf((row as LeadRow).title);
    plan.push(
      { section: "Opportunities", label: "Opportunities", filterKey: "lead", id, refLabel: name },
      { section: "Tasks", label: "Tasks", filterKey: "lead", id, refLabel: name },
      { section: "Customer inquiries", label: "Inquiries", filterKey: "lead", id, refLabel: name },
      { section: "Customer interactions", label: "Interactions", filterKey: "lead", id, refLabel: name },
    );
  } else if (section === "Opportunities") {
    plan.push({ section: "Tasks", label: "Tasks", filterKey: "opportunity", id, refLabel: labelOf((row as OpportunityRow).title) });
  }
  const results = await Promise.all(
    plan.map(async (item) => {
      if (item.filterKey === "opportunity") {
        const params = new URLSearchParams({ opportunity_id: item.id, page_size: "5" });
        const wire = showcase()
          ? { items: [], total: 0 }
          : await apiFetch<Wire>(orgPath(`/crm/tasks?${params.toString()}`));
        return { ...item, page: { items: wire.items, total: wire.total } };
      }
      const page = await fetchCrmPage(relatedQuery(item.section, item.filterKey, item.id, item.refLabel));
      return { ...item, page };
    }),
  );
  return results.map((item) => ({ section: item.section, label: item.label, total: item.page.total, items: item.page.items, filterKey: item.filterKey }));
}

// --- Mutations ----------------------------------------------------------------------------

const WRITE_PATH: Record<CrmSection, string> = {
  Companies: "/companies",
  Contacts: "/contacts",
  Leads: "/leads",
  Opportunities: "/opportunities",
  Tasks: "/workflow-tasks",
  "Customer inquiries": "/inquiries",
  "Customer interactions": "/interactions",
};

/** Creates or updates one record. The server validates relationships; errors carry field names. */
export async function saveRecord(section: CrmSection, id: string | null, body: Record<string, unknown>): Promise<void> {
  if (section === "Customer interactions") {
    const leadId = String(body.lead_id ?? "");
    await apiFetch(orgPath(`/leads/${leadId}/interactions`), { method: "POST", body: JSON.stringify({ kind: body.kind, body: body.body }) });
    return;
  }
  await apiFetch(orgPath(id ? `${WRITE_PATH[section]}/${id}` : WRITE_PATH[section]), {
    method: id ? "PATCH" : "POST",
    body: JSON.stringify(body),
  });
}

export async function moveOpportunity(id: string, stage: string, lossReason?: string | null): Promise<void> {
  const body: Record<string, unknown> = { stage };
  if (lossReason !== undefined) body.loss_reason = lossReason;
  await apiFetch(orgPath(`/opportunities/${id}`), { method: "PATCH", body: JSON.stringify(body) });
}

export async function setTaskState(id: string, patch: { status: string; priority?: string }): Promise<void> {
  await apiFetch(orgPath(`/workflow-tasks/${id}`), { method: "PATCH", body: JSON.stringify(patch) });
}

// --- Showcase (static fixtures) -----------------------------------------------------------
// The static demonstration replays recorded responses and has no server-side views. Rows are
// rebuilt from the recorded list endpoints and evaluated with the same semantics in memory.

type Pg = { items: Record<string, unknown>[] };

async function showcaseRows(section: CrmSection): Promise<LooseRow[]> {
  const get = async (path: string): Promise<Record<string, unknown>[]> => {
    const result = await apiFetch<Pg | Record<string, unknown>[]>(orgPath(path));
    return Array.isArray(result) ? result : result.items;
  };
  const [companies, contacts, leads, members] = await Promise.all([
    get("/companies?page=1&page_size=100&include_archived=true"),
    get("/contacts?page=1&page_size=100&include_archived=true"),
    get("/leads?page=1&page_size=100&include_archived=true"),
    get("/members"),
  ]);
  const company = new Map(companies.map((row) => [String(row.id), String(row.name)]));
  const contact = new Map(contacts.map((row) => [String(row.id), String(row.full_name)]));
  const lead = new Map(leads.map((row) => [String(row.id), String(row.title)]));
  const member = new Map(members.map((row) => [String(row.user_id), String(row.full_name)]));
  const name = (map: Map<string, string>, value: unknown) => (value ? map.get(String(value)) ?? null : null);
  if (section === "Companies") return companies.map((row) => ({ ...row, contact_count: contacts.filter((c) => c.company_id === row.id).length, active_lead_count: leads.filter((l) => l.company_id === row.id && ["new", "contacted", "qualified"].includes(String(l.status))).length, open_opportunity_count: 0 }));
  if (section === "Contacts") return contacts.map((row) => ({ ...row, company_name: name(company, row.company_id) }));
  if (section === "Leads") return leads.map((row) => ({ ...row, company_name: name(company, row.company_id), contact_name: name(contact, row.contact_id), owner_name: name(member, row.owner_user_id), last_activity_at: null, interaction_count: 0, opportunity_count: 0 }));
  if (section === "Opportunities") {
    const rows = await get("/opportunities?include_archived=true");
    return rows.map((row) => ({ ...row, company_name: name(company, row.company_id), contact_name: name(contact, row.contact_id), lead_title: name(lead, row.lead_id), owner_name: name(member, row.owner_user_id) }));
  }
  if (section === "Tasks") {
    const rows = await get("/workflow-tasks");
    return rows.map((row) => ({ ...row, assignee_name: name(member, row.assignee_user_id), lead_title: name(lead, row.lead_id), overdue: row.status !== "completed" && Boolean(row.due_at) && new Date(String(row.due_at)).getTime() < Date.now() }));
  }
  if (section === "Customer inquiries") {
    const rows = await get("/inquiries?page=1&page_size=100&include_archived=true");
    return rows.map((row) => ({ ...row, company_name: name(company, row.company_id), lead_title: name(lead, row.lead_id) }));
  }
  return [];
}

async function showcasePage(query: CrmQuery): Promise<CrmPage> {
  const rows = await showcaseRows(query.section);
  const result = evaluateLocally(rows, query);
  const summary =
    query.section === "Opportunities"
      ? { by_stage: stageTotals(evaluateLocally(rows, { ...query, page: 1, pageSize: Number.MAX_SAFE_INTEGER }).items) }
      : null;
  return { items: result.items as unknown as CrmRow[], total: result.total, page: query.page, pageSize: query.pageSize, summary };
}

function stageTotals(rows: LooseRow[]): StageTotal[] {
  const map = new Map<string, StageTotal>();
  for (const row of rows) {
    const key = `${String(row.stage).toLowerCase()}|${String(row.currency)}`;
    const current = map.get(key) ?? { stage: String(row.stage).toLowerCase(), currency: String(row.currency), count: 0, value: 0, valued: 0 };
    current.count += 1;
    if (typeof row.value === "number") {
      current.value += row.value;
      current.valued += 1;
    }
    map.set(key, current);
  }
  return [...map.values()];
}
