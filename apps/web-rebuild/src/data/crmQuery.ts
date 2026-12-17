// Typed CRM query contract: the one place that defines which filters exist for each entity, how
// they serialise to the server's query parameters, how they appear as removable chips, and how
// other screens (Overview, global search, related records) deep-link into a filtered view.
// Pure module: no application imports, so it is unit tested directly.

export type CrmSection =
  | "Companies"
  | "Contacts"
  | "Leads"
  | "Customer inquiries"
  | "Opportunities"
  | "Tasks"
  | "Customer interactions";

export const CRM_SECTIONS: CrmSection[] = [
  "Companies",
  "Contacts",
  "Leads",
  "Opportunities",
  "Tasks",
  "Customer inquiries",
  "Customer interactions",
];

export type EntityRef = { id: string; label: string };
export type ArchivedMode = "exclude" | "only" | "include";
export type Direction = "asc" | "desc";

export type CrmFilters = {
  archived: ArchivedMode;
  /** Lead statuses, or task statuses. */
  status: string[];
  /** Leads: true = new/contacted/qualified, false = every other status. */
  active: boolean | null;
  /** Tasks: true = not completed, false = completed. */
  incomplete: boolean | null;
  /** Opportunities: stage keys. */
  stage: string[];
  /** Opportunities: true = open stages, false = won or lost. */
  open: boolean | null;
  ownerId: string | null;
  unassigned: boolean;
  company: EntityRef | null;
  contact: EntityRef | null;
  lead: EntityRef | null;
  priority: string[];
  overdue: boolean;
  pastClose: boolean;
  currency: string | null;
  kind: string[];
  industry: string | null;
  linked: boolean | null;
  dateFrom: string | null;
  dateTo: string | null;
};

export type CrmQuery = {
  section: CrmSection;
  search: string;
  filters: CrmFilters;
  sort: string;
  direction: Direction;
  page: number;
  pageSize: number;
};

/** Typed deep link. `recordId` opens that record's detail alongside the list. */
export type CrmTarget = {
  section: CrmSection;
  search?: string;
  filters?: Partial<CrmFilters>;
  sort?: string;
  direction?: Direction;
  recordId?: string;
};

export const EMPTY_FILTERS: CrmFilters = {
  archived: "exclude",
  status: [],
  active: null,
  incomplete: null,
  stage: [],
  open: null,
  ownerId: null,
  unassigned: false,
  company: null,
  contact: null,
  lead: null,
  priority: [],
  overdue: false,
  pastClose: false,
  currency: null,
  kind: [],
  industry: null,
  linked: null,
  dateFrom: null,
  dateTo: null,
};

type FilterKey = keyof CrmFilters;

/** Filters that make business sense for each entity. Anything else is never sent or shown. */
export const FILTERS_BY_SECTION: Record<CrmSection, FilterKey[]> = {
  Companies: ["archived", "industry"],
  Contacts: ["archived", "company"],
  Leads: ["archived", "status", "active", "ownerId", "unassigned", "company", "contact", "dateFrom", "dateTo"],
  Opportunities: ["archived", "stage", "open", "ownerId", "company", "contact", "lead", "currency", "pastClose", "dateFrom", "dateTo"],
  Tasks: ["status", "incomplete", "priority", "ownerId", "unassigned", "overdue", "lead", "contact", "dateFrom", "dateTo"],
  "Customer inquiries": ["archived", "company", "lead", "linked", "dateFrom", "dateTo"],
  "Customer interactions": ["kind", "lead", "company", "dateFrom", "dateTo"],
};

export const SORTS: Record<CrmSection, { key: string; label: string; defaultDirection: Direction }[]> = {
  Companies: [
    { key: "name", label: "Name", defaultDirection: "asc" },
    { key: "industry", label: "Industry", defaultDirection: "asc" },
    { key: "contacts", label: "Contacts", defaultDirection: "desc" },
    { key: "opportunities", label: "Open opportunities", defaultDirection: "desc" },
    { key: "updated", label: "Updated", defaultDirection: "desc" },
  ],
  Contacts: [
    { key: "name", label: "Name", defaultDirection: "asc" },
    { key: "company", label: "Company", defaultDirection: "asc" },
    { key: "title", label: "Role", defaultDirection: "asc" },
    { key: "updated", label: "Updated", defaultDirection: "desc" },
  ],
  Leads: [
    { key: "title", label: "Lead", defaultDirection: "asc" },
    { key: "status", label: "Status", defaultDirection: "asc" },
    { key: "company", label: "Company", defaultDirection: "asc" },
    { key: "owner", label: "Owner", defaultDirection: "asc" },
    { key: "activity", label: "Last activity", defaultDirection: "desc" },
    { key: "updated", label: "Updated", defaultDirection: "desc" },
    { key: "created", label: "Created", defaultDirection: "desc" },
  ],
  Opportunities: [
    { key: "title", label: "Deal", defaultDirection: "asc" },
    { key: "stage", label: "Stage", defaultDirection: "asc" },
    { key: "value", label: "Value", defaultDirection: "desc" },
    { key: "company", label: "Company", defaultDirection: "asc" },
    { key: "close", label: "Expected close", defaultDirection: "asc" },
    { key: "updated", label: "Updated", defaultDirection: "desc" },
  ],
  Tasks: [
    { key: "title", label: "Task", defaultDirection: "asc" },
    { key: "priority", label: "Priority", defaultDirection: "desc" },
    { key: "status", label: "Status", defaultDirection: "asc" },
    { key: "due", label: "Due", defaultDirection: "asc" },
    { key: "updated", label: "Updated", defaultDirection: "desc" },
  ],
  "Customer inquiries": [
    { key: "subject", label: "Subject", defaultDirection: "asc" },
    { key: "company", label: "Company", defaultDirection: "asc" },
    { key: "created", label: "Received", defaultDirection: "desc" },
  ],
  "Customer interactions": [
    { key: "created", label: "When", defaultDirection: "desc" },
    { key: "kind", label: "Type", defaultDirection: "asc" },
  ],
};

export const DEFAULT_SORT: Record<CrmSection, { sort: string; direction: Direction }> = {
  Companies: { sort: "name", direction: "asc" },
  Contacts: { sort: "name", direction: "asc" },
  Leads: { sort: "updated", direction: "desc" },
  Opportunities: { sort: "updated", direction: "desc" },
  Tasks: { sort: "due", direction: "asc" },
  "Customer inquiries": { sort: "created", direction: "desc" },
  "Customer interactions": { sort: "created", direction: "desc" },
};

export const PAGE_SIZES = [25, 50, 100] as const;
export const DEFAULT_PAGE_SIZE = 25;

export const LEAD_STATUSES = ["new", "contacted", "qualified", "unqualified", "won", "lost"] as const;
export const TASK_STATUSES = ["open", "in_progress", "completed"] as const;
export const TASK_PRIORITIES = ["low", "normal", "high", "urgent"] as const;
export const INTERACTION_KINDS = ["note", "call", "email"] as const;
export const ACTIVE_LEAD_STATUSES: readonly string[] = ["new", "contacted", "qualified"];
export const TERMINAL_STAGES: readonly string[] = ["won", "lost"];

export function defaultQuery(section: CrmSection): CrmQuery {
  const { sort, direction } = DEFAULT_SORT[section];
  return { section, search: "", filters: { ...EMPTY_FILTERS }, sort, direction, page: 1, pageSize: DEFAULT_PAGE_SIZE };
}

/** Builds a query from a typed target. Filters the entity does not support are dropped. */
export function queryFromTarget(target: CrmTarget): CrmQuery {
  const base = defaultQuery(target.section);
  const allowed = new Set<FilterKey>(FILTERS_BY_SECTION[target.section]);
  const filters: CrmFilters = { ...base.filters };
  for (const [key, value] of Object.entries(target.filters ?? {}) as [FilterKey, never][]) {
    if (allowed.has(key)) (filters[key] as unknown) = value;
  }
  const sortKnown = target.sort && SORTS[target.section].some((item) => item.key === target.sort);
  return {
    ...base,
    search: (target.search ?? "").trim(),
    filters,
    sort: sortKnown ? (target.sort as string) : base.sort,
    direction: sortKnown ? (target.direction ?? base.direction) : base.direction,
  };
}

/** Named, typed destinations used by the Overview and other screens. */
export const crmTargets = {
  companies: (): CrmTarget => ({ section: "Companies" }),
  contacts: (): CrmTarget => ({ section: "Contacts" }),
  inquiries: (): CrmTarget => ({ section: "Customer inquiries" }),
  activeLeads: (): CrmTarget => ({ section: "Leads", filters: { active: true } }),
  unassignedActiveLeads: (): CrmTarget => ({ section: "Leads", filters: { active: true, unassigned: true } }),
  openOpportunities: (): CrmTarget => ({ section: "Opportunities", filters: { open: true } }),
  opportunitiesInStage: (stage: string): CrmTarget => ({ section: "Opportunities", filters: { stage: [stage] } }),
  overdueTasks: (): CrmTarget => ({ section: "Tasks", filters: { overdue: true } }),
  search: (section: CrmSection, search: string): CrmTarget => ({ section, search }),
  record: (section: CrmSection, recordId: string): CrmTarget => ({ section, recordId }),
};

// --- Serialisation ------------------------------------------------------------------------

function set(params: URLSearchParams, key: string, value: string | null | undefined) {
  if (value !== null && value !== undefined && value !== "") params.set(key, value);
}

export function toSearchParams(query: CrmQuery): URLSearchParams {
  const f = query.filters;
  const params = new URLSearchParams();
  const allowed = new Set<FilterKey>(FILTERS_BY_SECTION[query.section]);
  const has = (key: FilterKey) => allowed.has(key);
  set(params, "q", query.search.trim());
  set(params, "sort", query.sort);
  set(params, "direction", query.direction);
  params.set("page", String(Math.max(1, query.page)));
  params.set("page_size", String(query.pageSize));
  if (has("archived") && f.archived !== "exclude") params.set("archived", f.archived);
  if (has("status")) f.status.forEach((value) => params.append("status", value));
  if (has("active") && f.active !== null) params.set("active", String(f.active));
  if (has("incomplete") && f.incomplete !== null) params.set("incomplete", String(f.incomplete));
  if (has("stage")) f.stage.forEach((value) => params.append("stage", value));
  if (has("open") && f.open !== null) params.set("open", String(f.open));
  if (has("ownerId")) set(params, query.section === "Tasks" ? "assignee_user_id" : "owner_user_id", f.ownerId);
  if (has("unassigned") && f.unassigned) params.set("unassigned", "true");
  if (has("company")) set(params, "company_id", f.company?.id);
  if (has("contact")) set(params, "contact_id", f.contact?.id);
  if (has("lead")) set(params, "lead_id", f.lead?.id);
  if (has("priority")) f.priority.forEach((value) => params.append("priority", value));
  if (has("overdue") && f.overdue) params.set("overdue", "true");
  if (has("pastClose") && f.pastClose) params.set("past_expected_close", "true");
  if (has("currency")) set(params, "currency", f.currency);
  if (has("kind")) f.kind.forEach((value) => params.append("kind", value));
  if (has("industry")) set(params, "industry", f.industry);
  if (has("linked") && f.linked !== null) params.set("linked", String(f.linked));
  const [fromKey, toKey] = dateKeys(query.section);
  if (has("dateFrom")) set(params, fromKey, f.dateFrom);
  if (has("dateTo")) set(params, toKey, f.dateTo);
  return params;
}

export function dateKeys(section: CrmSection): [string, string] {
  if (section === "Opportunities") return ["close_from", "close_to"];
  if (section === "Tasks") return ["due_from", "due_to"];
  return ["created_from", "created_to"];
}

export function dateLabel(section: CrmSection): string {
  if (section === "Opportunities") return "Expected close";
  if (section === "Tasks") return "Due";
  if (section === "Customer inquiries") return "Received";
  if (section === "Customer interactions") return "Recorded";
  return "Created";
}

export function humanize(value: string): string {
  const spaced = value.replaceAll(/[_-]+/g, " ").trim();
  return spaced ? spaced.charAt(0).toUpperCase() + spaced.slice(1) : "";
}

// --- Chips --------------------------------------------------------------------------------

export type FilterChip = { id: string; label: string; clear: (filters: CrmFilters) => CrmFilters };

export type ChipContext = { memberName?: (id: string) => string | undefined; stageLabel?: (key: string) => string | undefined };

/** One removable chip per active filter. Archived "exclude" is the default and has no chip. */
export function filterChips(section: CrmSection, filters: CrmFilters, context: ChipContext = {}): FilterChip[] {
  const allowed = new Set<FilterKey>(FILTERS_BY_SECTION[section]);
  const chips: FilterChip[] = [];
  const add = (key: FilterKey, label: string, reset: Partial<CrmFilters>) => {
    if (allowed.has(key)) chips.push({ id: `${key}:${label}`, label, clear: (current) => ({ ...current, ...reset }) });
  };
  if (filters.archived === "only") add("archived", "Archived only", { archived: "exclude" });
  if (filters.archived === "include") add("archived", "Including archived", { archived: "exclude" });
  filters.status.forEach((value) =>
    add("status", `Status: ${humanize(value)}`, { status: filters.status.filter((item) => item !== value) }),
  );
  if (filters.active === true) add("active", "Active leads", { active: null });
  if (filters.active === false) add("active", "Closed or unqualified leads", { active: null });
  if (filters.incomplete === true) add("incomplete", "Incomplete", { incomplete: null });
  if (filters.incomplete === false) add("incomplete", "Completed", { incomplete: null });
  filters.stage.forEach((value) =>
    add("stage", `Stage: ${context.stageLabel?.(value) ?? humanize(value)}`, { stage: filters.stage.filter((item) => item !== value) }),
  );
  if (filters.open === true) add("open", "Open stages", { open: null });
  if (filters.open === false) add("open", "Won or lost", { open: null });
  if (filters.ownerId) {
    const who = context.memberName?.(filters.ownerId) ?? "selected member";
    add("ownerId", `${section === "Tasks" ? "Assignee" : "Owner"}: ${who}`, { ownerId: null });
  }
  if (filters.unassigned) add("unassigned", section === "Tasks" ? "Unassigned" : "No owner", { unassigned: false });
  if (filters.company) add("company", `Company: ${filters.company.label}`, { company: null });
  if (filters.contact) add("contact", `Contact: ${filters.contact.label}`, { contact: null });
  if (filters.lead) add("lead", `Lead: ${filters.lead.label}`, { lead: null });
  filters.priority.forEach((value) =>
    add("priority", `Priority: ${humanize(value)}`, { priority: filters.priority.filter((item) => item !== value) }),
  );
  if (filters.overdue) add("overdue", "Overdue", { overdue: false });
  if (filters.pastClose) add("pastClose", "Past expected close", { pastClose: false });
  if (filters.currency) add("currency", `Currency: ${filters.currency}`, { currency: null });
  filters.kind.forEach((value) =>
    add("kind", `Type: ${humanize(value)}`, { kind: filters.kind.filter((item) => item !== value) }),
  );
  if (filters.industry) add("industry", `Industry: ${filters.industry}`, { industry: null });
  if (filters.linked === true) add("linked", "Linked to a lead", { linked: null });
  if (filters.linked === false) add("linked", "Not linked to a lead", { linked: null });
  if (filters.dateFrom) add("dateFrom", `${dateLabel(section)} from ${filters.dateFrom}`, { dateFrom: null });
  if (filters.dateTo) add("dateTo", `${dateLabel(section)} to ${filters.dateTo}`, { dateTo: null });
  return chips;
}

export function hasActiveFilters(query: CrmQuery): boolean {
  return query.search.trim() !== "" || filterChips(query.section, query.filters).length > 0;
}

// --- Presets ------------------------------------------------------------------------------

export type Preset = { id: string; label: string; filters: Partial<CrmFilters> };

export const PRESETS: Record<CrmSection, Preset[]> = {
  Companies: [{ id: "all", label: "All", filters: {} }, { id: "archived", label: "Archived", filters: { archived: "only" } }],
  Contacts: [{ id: "all", label: "All", filters: {} }, { id: "archived", label: "Archived", filters: { archived: "only" } }],
  Leads: [
    { id: "all", label: "All", filters: {} },
    { id: "active", label: "Active", filters: { active: true } },
    { id: "unassigned", label: "Unassigned", filters: { active: true, unassigned: true } },
    { id: "closed", label: "Closed", filters: { active: false } },
  ],
  Opportunities: [
    { id: "all", label: "All", filters: {} },
    { id: "open", label: "Open", filters: { open: true } },
    { id: "past", label: "Past expected close", filters: { pastClose: true } },
    { id: "closed", label: "Won or lost", filters: { open: false } },
  ],
  Tasks: [
    { id: "all", label: "All", filters: {} },
    { id: "open", label: "Open", filters: { incomplete: true } },
    { id: "overdue", label: "Overdue", filters: { overdue: true } },
    { id: "done", label: "Completed", filters: { incomplete: false } },
  ],
  "Customer inquiries": [
    { id: "all", label: "All", filters: {} },
    { id: "unlinked", label: "Not linked", filters: { linked: false } },
    { id: "archived", label: "Archived", filters: { archived: "only" } },
  ],
  "Customer interactions": [
    { id: "all", label: "All", filters: {} },
    { id: "call", label: "Calls", filters: { kind: ["call"] } },
    { id: "email", label: "Emails", filters: { kind: ["email"] } },
    { id: "note", label: "Notes", filters: { kind: ["note"] } },
  ],
};

function sameFilters(a: CrmFilters, b: CrmFilters): boolean {
  return JSON.stringify(a) === JSON.stringify(b);
}

/** The preset whose filters exactly equal the current ones, if any (search is independent). */
export function activePreset(section: CrmSection, filters: CrmFilters): string | null {
  for (const preset of PRESETS[section]) {
    if (sameFilters(filters, { ...EMPTY_FILTERS, ...preset.filters })) return preset.id;
  }
  return null;
}

// --- Stale-response guard -----------------------------------------------------------------

/**
 * Issues a ticket per request. Only the newest ticket of the current scope is accepted, so a
 * slow response for an earlier query or another organization can never replace newer data.
 */
export function createRequestGate() {
  let latest = 0;
  let scope = "";
  return {
    begin(nextScope: string): number {
      scope = nextScope;
      latest += 1;
      return latest;
    },
    accepts(ticket: number, ticketScope: string): boolean {
      return ticket === latest && ticketScope === scope;
    },
    invalidate() {
      latest += 1;
    },
  };
}

// --- Local evaluation (showcase fixtures only) --------------------------------------------

export type LooseRow = Record<string, unknown>;

function text(value: unknown): string {
  return typeof value === "string" ? value.toLowerCase() : "";
}

const SEARCH_FIELDS: Record<CrmSection, string[]> = {
  Companies: ["name", "industry", "website"],
  Contacts: ["full_name", "email", "title", "company_name"],
  Leads: ["title", "source", "notes", "company_name", "contact_name"],
  Opportunities: ["title", "company_name", "contact_name"],
  Tasks: ["title", "description", "lead_title"],
  "Customer inquiries": ["subject", "body", "company_name"],
  "Customer interactions": ["body", "lead_title", "company_name"],
};

const SORT_FIELD: Record<CrmSection, Record<string, string>> = {
  Companies: { name: "name", industry: "industry", contacts: "contact_count", opportunities: "open_opportunity_count", updated: "updated_at" },
  Contacts: { name: "full_name", company: "company_name", title: "title", updated: "updated_at" },
  Leads: { title: "title", status: "status", company: "company_name", owner: "owner_name", activity: "last_activity_at", updated: "updated_at", created: "created_at" },
  Opportunities: { title: "title", stage: "stage", value: "value", company: "company_name", close: "expected_close_date", updated: "updated_at" },
  Tasks: { title: "title", priority: "priority", status: "status", due: "due_at", updated: "updated_at" },
  "Customer inquiries": { subject: "subject", company: "company_name", created: "created_at" },
  "Customer interactions": { created: "created_at", kind: "kind" },
};

const PRIORITY_RANK: Record<string, number> = { low: 1, normal: 2, high: 3, urgent: 4 };

/** Mirrors the server's filter semantics over a complete in-memory row set. */
export function evaluateLocally(rows: LooseRow[], query: CrmQuery, now = Date.now()): { items: LooseRow[]; total: number } {
  const f = query.filters;
  const allowed = new Set<FilterKey>(FILTERS_BY_SECTION[query.section]);
  const has = (key: FilterKey) => allowed.has(key);
  const needle = query.search.trim().toLowerCase();
  const dateField = { Opportunities: "expected_close_date", Tasks: "due_at" }[query.section as "Tasks"] ?? "created_at";
  const startOfDay = (value: string) => new Date(`${value}T00:00:00Z`).getTime();
  const endOfDay = (value: string) => new Date(`${value}T23:59:59.999Z`).getTime();
  const isOpen = (row: LooseRow) => !TERMINAL_STAGES.includes(text(row.stage));
  const filtered = rows.filter((row) => {
    if (has("archived")) {
      const archived = Boolean(row.archived_at);
      if (f.archived === "exclude" && archived) return false;
      if (f.archived === "only" && !archived) return false;
    }
    if (needle && !SEARCH_FIELDS[query.section].some((key) => text(row[key]).includes(needle))) return false;
    if (has("status") && f.status.length && !f.status.includes(String(row.status))) return false;
    if (has("active") && f.active !== null && ACTIVE_LEAD_STATUSES.includes(String(row.status)) !== f.active) return false;
    if (has("incomplete") && f.incomplete !== null && (row.status !== "completed") !== f.incomplete) return false;
    if (has("stage") && f.stage.length && !f.stage.includes(text(row.stage))) return false;
    if (has("open") && f.open !== null && isOpen(row) !== f.open) return false;
    if (has("ownerId") && f.ownerId && (row.owner_user_id ?? row.assignee_user_id) !== f.ownerId) return false;
    if (has("unassigned") && f.unassigned && (row.owner_user_id ?? row.assignee_user_id) != null) return false;
    if (has("company") && f.company && row.company_id !== f.company.id) return false;
    if (has("contact") && f.contact && row.contact_id !== f.contact.id) return false;
    if (has("lead") && f.lead && row.lead_id !== f.lead.id) return false;
    if (has("priority") && f.priority.length && !f.priority.includes(String(row.priority))) return false;
    if (has("overdue") && f.overdue && !(row.status !== "completed" && row.due_at && new Date(String(row.due_at)).getTime() < now)) return false;
    if (has("pastClose") && f.pastClose) {
      const close = row.expected_close_date ? new Date(String(row.expected_close_date)).getTime() : null;
      const today = new Date(now).setUTCHours(0, 0, 0, 0);
      if (!(isOpen(row) && close !== null && close < today)) return false;
    }
    if (has("currency") && f.currency && String(row.currency).toUpperCase() !== f.currency.toUpperCase()) return false;
    if (has("kind") && f.kind.length && !f.kind.includes(String(row.kind))) return false;
    if (has("industry") && f.industry && text(row.industry) !== f.industry.toLowerCase()) return false;
    if (has("linked") && f.linked !== null && Boolean(row.lead_id) !== f.linked) return false;
    const stamp = row[dateField] ? new Date(String(row[dateField])).getTime() : null;
    if (has("dateFrom") && f.dateFrom && (stamp === null || stamp < startOfDay(f.dateFrom))) return false;
    if (has("dateTo") && f.dateTo && (stamp === null || stamp > endOfDay(f.dateTo))) return false;
    return true;
  });
  const field = SORT_FIELD[query.section][query.sort] ?? "updated_at";
  const sign = query.direction === "asc" ? 1 : -1;
  const sorted = [...filtered].sort((a, b) => {
    const av = field === "priority" ? PRIORITY_RANK[String(a.priority)] : a[field];
    const bv = field === "priority" ? PRIORITY_RANK[String(b.priority)] : b[field];
    if (av == null && bv == null) return 0;
    if (av == null) return 1;
    if (bv == null) return -1;
    if (typeof av === "number" && typeof bv === "number") return (av - bv) * sign;
    return String(av).localeCompare(String(bv), undefined, { sensitivity: "base" }) * sign;
  });
  const start = (Math.max(1, query.page) - 1) * query.pageSize;
  return { items: sorted.slice(start, start + query.pageSize), total: sorted.length };
}
