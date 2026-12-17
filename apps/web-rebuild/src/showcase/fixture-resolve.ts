import type { ShowcaseResponse } from "./types.ts";
import { requestKey } from "./state.ts";

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function splitPath(path: string): { base: string; params: URLSearchParams } {
  const [base, query = ""] = path.split("?");
  return { base, params: new URLSearchParams(query) };
}

function canonicalQuery(params: URLSearchParams): string {
  const entries = [...params.entries()].sort(([a], [b]) => a.localeCompare(b));
  const normalized = new URLSearchParams();
  for (const [key, value] of entries) {
    normalized.append(key, value);
  }
  const text = normalized.toString();
  return text;
}

function keyWithSortedQuery(method: string, path: string): string {
  const { base, params } = splitPath(path);
  const query = canonicalQuery(params);
  return requestKey(method, query ? `${base}?${query}` : base);
}

type ConversationRow = {
  id: string;
  title: string;
  archived_at?: string | null;
  updated_at?: string;
};

type PageBody<T> = {
  items: T[];
  page?: number;
  page_size?: number;
  total?: number;
};

function isArchived(record: { archived_at?: string | null }): boolean {
  return Boolean(record.archived_at);
}

function paginate<T>(items: T[], page: number, pageSize: number): PageBody<T> {
  const start = Math.max(0, (page - 1) * pageSize);
  const slice = items.slice(start, start + pageSize);
  return { items: slice, page, page_size: pageSize, total: items.length };
}

function insightPriority(item: Record<string, unknown>): number {
  const severity = String(item.severity ?? "");
  const rank =
    severity === "critical" ? 4 : severity === "high" ? 3 : severity === "medium" ? 2 : severity === "low" ? 1 : 0;
  const score = typeof item.priority_score === "number" ? item.priority_score : 0;
  return rank * 1000 + score;
}

function matchesInsightFilters(
  item: Record<string, unknown>,
  params: URLSearchParams,
): boolean {
  const state = params.get("state") ?? params.get("status");
  if (state && state !== "all") {
    const lifecycle = String(item.lifecycle_state ?? "");
    if (state === "active" || state === "open") {
      if (lifecycle !== "active" && lifecycle !== "acknowledged") return false;
    } else if (lifecycle !== state) {
      return false;
    }
  }
  const category = params.get("category");
  if (category && category !== "all" && String(item.category ?? "") !== category) return false;
  const severity = params.get("severity");
  if (severity && severity !== "all" && String(item.severity ?? "") !== severity) return false;
  return true;
}

function filterAgentRuns(
  items: Record<string, unknown>[],
  params: URLSearchParams,
): Record<string, unknown>[] {
  const status = params.get("status");
  if (!status) return items;
  return items.filter((item) => String(item.status ?? "") === status);
}

function filterStudioRuns(
  items: Record<string, unknown>[],
  params: URLSearchParams,
): Record<string, unknown>[] {
  let out = items;
  const state = params.get("state");
  if (state) out = out.filter((item) => String(item.state ?? "") === state);
  const trigger = params.get("trigger_type");
  if (trigger) out = out.filter((item) => String(item.trigger_type ?? "") === trigger);
  return out;
}

function filterArchivable<T extends { archived_at?: string | null }>(
  items: T[],
  includeArchived: boolean,
): T[] {
  if (includeArchived) return items;
  return items.filter((item) => !isArchived(item));
}

function filterConversations(rows: ConversationRow[], params: URLSearchParams): ConversationRow[] {
  let items = rows;
  const retention = params.get("retention") ?? params.get("scope") ?? "active";
  if (retention === "archived") items = items.filter((row) => isArchived(row));
  else items = items.filter((row) => !isArchived(row));
  const q = params.get("q")?.trim().toLowerCase();
  if (q) items = items.filter((row) => row.title.toLowerCase().includes(q));
  return items;
}

/** The snapshot predates the unread total, so it is added up from the recorded conversation list. */
function recordedUnreadCount(responses: Record<string, ShowcaseResponse>, path: string): ShowcaseResponse | undefined {
  const list = responses[requestKey("GET", splitPath(path).base.replace(/\/unread-count$/, ""))];
  if (!list || !Array.isArray(list.body)) return undefined;
  const rows = list.body as { unread_count?: number; archived_at?: string | null }[];
  const unread = rows.filter((row) => !row.archived_at).reduce((sum, row) => sum + (row.unread_count ?? 0), 0);
  return { status: 200, body: { unread_messages: unread } };
}

function findCandidateKeys(
  responses: Record<string, ShowcaseResponse>,
  method: string,
  base: string,
): string[] {
  const prefix = `${method.toUpperCase()} ${base}`;
  return Object.keys(responses).filter((key) => key === prefix || key.startsWith(`${prefix}?`));
}

function candidateScore(candidateKey: string, requested: URLSearchParams): number {
  const query = candidateKey.includes("?") ? candidateKey.split("?")[1] : "";
  const candidate = new URLSearchParams(query);
  let score = 0;
  for (const [key, value] of requested.entries()) {
    if (candidate.get(key) === value) score += 3;
    else if (!candidate.has(key)) score -= 1;
    else score -= 2;
  }
  for (const key of new Set([...candidate.keys()])) {
    if (!requested.has(key)) score -= 1;
  }
  return score;
}

function transformBody(
  path: string,
  params: URLSearchParams,
  body: unknown,
): unknown {
  const { base } = splitPath(path);

  if (base.includes("/conversations") && !base.match(/\/conversations\/[^/]+$/)) {
    const rows = Array.isArray(body) ? (body as ConversationRow[]) : [];
    return filterConversations(rows, params);
  }

  if (base.includes("/insights")) {
    const page = body as PageBody<Record<string, unknown>>;
    if (!page?.items) return body;
    let items = page.items.filter((item) => matchesInsightFilters(item, params));
    if (params.get("sort") === "priority") {
      items = [...items].sort((a, b) => insightPriority(b) - insightPriority(a));
    }
    const pageNum = Number(params.get("page") ?? "1");
    const pageSize = Number(params.get("page_size") ?? String(page.page_size ?? 50));
    return paginate(items, pageNum, pageSize);
  }

  if (base.includes("/agent-runs")) {
    const page = body as PageBody<Record<string, unknown>>;
    if (!page?.items) return body;
    const pageNum = Number(params.get("page") ?? "1");
    const pageSize = Number(params.get("page_size") ?? String(page.page_size ?? 20));
    const items = filterAgentRuns(page.items, params);
    return paginate(items, pageNum, pageSize);
  }

  if (base.includes("/automation-studio/workflows/") && base.endsWith("/runs")) {
    const envelope = body as { items?: Record<string, unknown>[]; total?: number };
    const items = envelope.items ?? [];
    const filtered = filterStudioRuns(items, params);
    const pageNum = Number(params.get("page") ?? "1");
    const pageSize = Number(params.get("page_size") ?? "50");
    const page = paginate(filtered, pageNum, pageSize);
    return { items: page.items, total: filtered.length };
  }

  if (
    base.endsWith("/companies") ||
    base.endsWith("/contacts") ||
    base.endsWith("/leads") ||
    base.endsWith("/inquiries") ||
    base.endsWith("/documents")
  ) {
    const page = body as PageBody<{ archived_at?: string | null }>;
    if (!page?.items) return body;
    const includeArchived = params.get("include_archived") !== "false";
    const pageNum = Number(params.get("page") ?? "1");
    const pageSize = Number(params.get("page_size") ?? String(page.page_size ?? 100));
    const items = filterArchivable(page.items, includeArchived);
    return paginate(items, pageNum, pageSize);
  }

  if (base.endsWith("/approvals")) {
    const page = body as PageBody<Record<string, unknown>>;
    if (!page?.items) return body;
    let items = page.items;
    const statuses = params.getAll("status");
    if (statuses.length) items = items.filter((item) => statuses.includes(String(item.status ?? "")));
    const operations = params.getAll("operation");
    if (operations.length) items = items.filter((item) => operations.includes(String(item.action_type ?? "")));
    const needle = (params.get("q") ?? "").trim().toLowerCase();
    if (needle) items = items.filter((item) => JSON.stringify(item.payload ?? {}).toLowerCase().includes(needle));
    const pageNum = Number(params.get("page") ?? "1");
    const pageSize = Number(params.get("page_size") ?? String(page.page_size ?? 100));
    return paginate(items, pageNum, pageSize);
  }

  if (base.endsWith("/leads") && params.get("status")) {
    const page = body as PageBody<Record<string, unknown>>;
    if (!page?.items) return body;
    const status = params.get("status");
    const items = page.items.filter((item) => !status || String(item.status ?? "") === status);
    const pageNum = Number(params.get("page") ?? "1");
    const pageSize = Number(params.get("page_size") ?? "100");
    return paginate(items, pageNum, pageSize);
  }

  return body;
}

function alternateLookupParams(path: string): string[] {
  const { base, params } = splitPath(path);
  const alternates: string[] = [];
  const push = (next: URLSearchParams) => {
    const q = canonicalQuery(next);
    alternates.push(q ? `${base}?${q}` : base);
  };

  if (base.endsWith("/conversations")) {
    const retention = params.get("retention");
    if (retention) {
      const scoped = new URLSearchParams(params);
      scoped.delete("retention");
      scoped.set("scope", retention);
      push(scoped);
    }
    const scope = params.get("scope");
    if (scope) {
      const retained = new URLSearchParams(params);
      retained.delete("scope");
      retained.set("retention", scope);
      push(retained);
    }
  }

  if (base.includes("/insights")) {
    const next = new URLSearchParams(params);
    if (next.get("state") && !next.get("status")) {
      const statusVal = next.get("state") === "active" ? "open" : next.get("state");
      if (statusVal) {
        const statusParams = new URLSearchParams(next);
        statusParams.delete("state");
        statusParams.set("status", statusVal);
        statusParams.set("page_size", statusParams.get("page_size") ?? "50");
        push(statusParams);
      }
    }
    if (!next.get("status") && !next.get("state")) {
      const open = new URLSearchParams(next);
      open.set("status", "open");
      open.set("page_size", open.get("page_size") ?? "50");
      push(open);
    }
    const all = new URLSearchParams(params);
    all.set("status", "all");
    all.set("page_size", "50");
    push(all);
  }

  if (base.endsWith("/approvals") && !params.get("page_size")) {
    const withSize = new URLSearchParams(params);
    withSize.set("page_size", params.get("status") === "pending" ? "100" : "20");
    push(withSize);
  }

  return alternates;
}

type Recorded = Record<string, unknown>;

/** The unified run view, derived only from the recorded Studio and agent runs. */
function recordedExecutions(responses: Record<string, ShowcaseResponse>, path: string): ShowcaseResponse {
  const { params } = splitPath(path);
  const rows = new Map<string, Recorded>();
  const names = new Map<string, string>();
  for (const [key, entry] of Object.entries(responses)) {
    const [base] = key.replace(/^GET /, "").split("?");
    if (base.endsWith("/automation-studio/workflows") && Array.isArray(entry.body)) {
      for (const workflow of entry.body as Recorded[]) names.set(String(workflow.id), String(workflow.name));
    }
  }
  for (const [key, entry] of Object.entries(responses)) {
    const [base] = key.replace(/^GET /, "").split("?");
    const items = (entry.body as PageBody<Recorded> | null)?.items;
    if (!items) continue;
    if (base.includes("/automation-studio/workflows/") && base.endsWith("/runs")) {
      for (const run of items) rows.set(String(run.id), studioExecution(run, names));
    } else if (base.endsWith("/agent-runs")) {
      for (const run of items) rows.set(String(run.id), agentExecution(run));
    }
  }
  let items = [...rows.values()].sort((a, b) => String(b.started_at).localeCompare(String(a.started_at)));
  for (const [param, field] of [["source", "source"], ["workflow_id", "workflow_id"], ["run_id", "id"]]) {
    const wanted = params.get(param);
    if (wanted) items = items.filter((item) => item[field] === wanted);
  }
  const after = params.get("started_after");
  if (after) items = items.filter((item) => Date.parse(String(item.started_at)) >= Date.parse(after));
  const counts: Record<string, number> = {};
  for (const item of items) counts[String(item.state)] = (counts[String(item.state)] ?? 0) + 1;
  const state = params.get("state");
  if (state) items = items.filter((item) => item.state === state);
  if (params.get("needs_action") === "true") {
    items = items.filter((item) => ["awaiting_approval", "awaiting_execution", "failed", "needs_attention"].includes(String(item.state)));
  }
  const page = paginate(items, Number(params.get("page") ?? "1"), Number(params.get("page_size") ?? "20"));
  return { status: 200, body: { ...page, state_counts: counts } };
}

function elapsed(start: unknown, end: unknown): number | null {
  return start && end ? Math.max(0, (Date.parse(String(end)) - Date.parse(String(start))) / 1000) : null;
}

function studioExecution(run: Recorded, names: Map<string, string>): Recorded {
  const steps = (run.steps as Recorded[] | undefined) ?? [];
  return {
    source: "studio_run",
    id: run.id,
    title: names.get(String(run.workflow_id)) ?? "Recorded workflow",
    trigger: run.trigger_type,
    state: run.state,
    source_state: run.state,
    started_at: run.started_at ?? run.created_at,
    finished_at: run.finished_at ?? null,
    duration_seconds: elapsed(run.started_at, run.finished_at),
    current_step: null,
    steps_done: steps.filter((step) => step.state === "succeeded").length,
    steps_total: steps.length,
    attempts: steps.reduce((total, step) => total + Number(step.attempts ?? 0), 0),
    approval_ids: steps.map((step) => step.approval_id).filter(Boolean),
    failure_code: run.state === "failed" ? run.error_code : null,
    failure_message: run.state === "failed" ? run.error_message : null,
    records: [],
    // A recording cannot be cancelled or retried.
    recovery: [],
    workflow_id: run.workflow_id,
    version: run.version ?? null,
  };
}

function agentExecution(run: Recorded): Recorded {
  const state = run.status === "completed" ? "succeeded" : run.status;
  return {
    source: "agent_run",
    id: run.id,
    title: `Inquiry agent: ${String(run.inquiry_subject ?? "recorded inquiry")}`,
    trigger: "inquiry",
    state,
    source_state: run.status,
    started_at: run.started_at,
    finished_at: run.finished_at ?? null,
    duration_seconds: elapsed(run.started_at, run.finished_at),
    current_step: null,
    steps_done: null,
    steps_total: null,
    attempts: 0,
    approval_ids: [],
    failure_code: null,
    failure_message: run.error_message ?? null,
    records: [],
    recovery: [],
    workflow_id: null,
    version: null,
  };
}

const PROBLEM_STATES = ["failed", "needs_attention"];
const WAITING_STATES = ["awaiting_approval", "awaiting_execution", "queued", "running", "retry_scheduled"];

function tally(rows: Recorded[]): Record<string, number> {
  const counts: Record<string, number> = {};
  for (const row of rows) counts[String(row.state)] = (counts[String(row.state)] ?? 0) + 1;
  return counts;
}

function allRuns(responses: Record<string, ShowcaseResponse>): Recorded[] {
  const body = recordedExecutions(responses, "/executions?page_size=10000").body;
  return (body as PageBody<Recorded>).items;
}

function executionSummary(runs: Recorded[]): Recorded {
  const counts = tally(runs);
  const completed = (counts.succeeded ?? 0) + (counts.failed ?? 0);
  const times = runs
    .filter((run) => (run.state === "succeeded" || run.state === "failed") && typeof run.duration_seconds === "number")
    .map((run) => Number(run.duration_seconds))
    .sort((a, b) => a - b);
  const middle = Math.floor(times.length / 2);
  const days = [...new Set(runs.map((run) => String(run.started_at).slice(0, 10)))].sort();
  return {
    studio_included: true,
    total: runs.length,
    by_state: counts,
    by_source: [...new Set(runs.map((run) => String(run.source)))].sort().map((source) => {
      const mine = runs.filter((run) => run.source === source);
      const own = tally(mine);
      return {
        source,
        total: mine.length,
        succeeded: own.succeeded ?? 0,
        failed: own.failed ?? 0,
        needs_attention: own.needs_attention ?? 0,
        waiting: WAITING_STATES.reduce((sum, state) => sum + (own[state] ?? 0), 0),
      };
    }),
    success_rate: completed ? (counts.succeeded ?? 0) / completed : null,
    completed_sample: completed,
    durations: {
      sample: times.length,
      median_seconds: times.length ? (times.length % 2 ? times[middle] : (times[middle - 1] + times[middle]) / 2) : null,
      average_seconds: times.length ? times.reduce((a, b) => a + b, 0) / times.length : null,
    },
    trend: days.map((day) => {
      const own = tally(runs.filter((run) => String(run.started_at).startsWith(day)));
      const total = Object.values(own).reduce((a, b) => a + b, 0);
      const known = (own.succeeded ?? 0) + (own.failed ?? 0) + (own.needs_attention ?? 0);
      return { day, succeeded: own.succeeded ?? 0, failed: own.failed ?? 0, needs_attention: own.needs_attention ?? 0, other: total - known };
    }),
  };
}

/** Recorded probabilities may be fractions or percentages; anything else is left out. */
function fraction(value: unknown): number | null {
  if (typeof value !== "number" || value < 0 || value > 100) return null;
  return value <= 1 ? value : value / 100;
}

function pipelineSnapshot(responses: Record<string, ShowcaseResponse>, asOf: string): Recorded | undefined {
  const all = recordedRows(responses, "/opportunities");
  if (!all.length) return undefined;
  const sum = (values: number[]) => (values.length ? values.reduce((a, b) => a + b, 0) : null);
  const group = (items: Recorded[], by: (row: Recorded) => string) => {
    const groups = new Map<string, Recorded[]>();
    for (const item of items) groups.set(by(item), [...(groups.get(by(item)) ?? []), item]);
    return [...groups.values()];
  };
  const closed = (row: Recorded) => row.stage === "won" || row.stage === "lost";
  const amounts = (items: Recorded[]) => items.filter((row) => typeof row.value === "number").map((row) => Number(row.value));
  return {
    as_of: asOf,
    open: group(all.filter((row) => !closed(row)), (row) => String(row.currency)).map((items) => {
      const weighted = items.flatMap((row) => {
        const chance = fraction(row.probability);
        return typeof row.value === "number" && chance !== null ? [row.value * chance] : [];
      });
      return { currency: items[0].currency, count: items.length, valued_count: amounts(items).length, value: sum(amounts(items)), weighted_count: weighted.length, weighted_value: sum(weighted) };
    }),
    by_stage: group(all, (row) => `${row.stage}|${row.currency}`).map((items) => ({
      stage: items[0].stage,
      currency: items[0].currency,
      count: items.length,
      value: sum(amounts(items)),
      terminal: closed(items[0]),
    })),
  };
}

function recordedRows(responses: Record<string, ShowcaseResponse>, collection: string): Recorded[] {
  const rows = new Map<string, Recorded>();
  for (const [key, entry] of Object.entries(responses)) {
    const [base] = key.replace(/^GET /, "").split("?");
    if (!base.endsWith(collection)) continue;
    const items = Array.isArray(entry.body) ? (entry.body as Recorded[]) : ((entry.body as PageBody<Recorded> | null)?.items ?? []);
    for (const row of items) if (!row.archived_at) rows.set(String(row.id), row);
  }
  return [...rows.values()];
}

/** Lead counts from the recorded status breakdown; the status sets match the server contract. */
function leadMetrics(responses: Record<string, ShowcaseResponse>, body: Recorded): Recorded | undefined {
  const statuses = body.lead_status as { status: string; count: number }[] | undefined;
  if (!statuses) return undefined;
  const total = (...names: string[]) => statuses.filter((row) => names.includes(row.status)).reduce((sum, row) => sum + row.count, 0);
  const metrics: Recorded = {
    total: statuses.reduce((sum, row) => sum + row.count, 0),
    active: total("new", "contacted", "qualified"),
    won: total("won"),
    lost: total("lost"),
    unqualified: total("unqualified"),
    converted: new Set(recordedRows(responses, "/opportunities").map((row) => row.lead_id).filter(Boolean)).size,
  };
  // Ownership is only known when every lead is in the recording.
  const leads = recordedRows(responses, "/leads");
  if (leads.length === metrics.total) {
    metrics.unassigned_active = leads.filter((lead) => !lead.owner_user_id && ["new", "contacted", "qualified"].includes(String(lead.status))).length;
  }
  return metrics;
}

/** Filter counts as the API gives them: each applies every other active filter, not its own. */
function insightFacets(responses: Record<string, ShowcaseResponse>, params: URLSearchParams): Recorded {
  const rows = recordedRows(responses, "/insights");
  const columns = { state: "lifecycle_state", severity: "severity", category: "category", detector: "detector_id" };
  return Object.fromEntries(Object.entries(columns).map(([name, column]) => {
    const others = new URLSearchParams(params);
    others.delete(name);
    if (name === "state") others.delete("status");
    const counts: Record<string, number> = {};
    for (const row of rows.filter((item) => matchesInsightFilters(item, others))) {
      const value = String(row[column]);
      counts[value] = (counts[value] ?? 0) + 1;
    }
    return [name, counts];
  }));
}

/** Adds the figures the recording predates, computed only from records inside the same recording. */
function withDerivedFigures(responses: Record<string, ShowcaseResponse>, path: string, response: ShowcaseResponse): ShowcaseResponse {
  const { base } = splitPath(path);
  const body = response.body as Recorded | null;
  if (!body || response.status !== 200) return response;
  if (base.endsWith("/insights")) {
    body.facets ??= insightFacets(responses, splitPath(path).params);
  } else if (base.endsWith("/analytics")) {
    const period = body.period as { start: string; end: string } | undefined;
    const runs = allRuns(responses);
    const inPeriod = period
      ? runs.filter((run) => String(run.started_at).slice(0, 10) >= period.start && String(run.started_at).slice(0, 10) <= period.end)
      : runs;
    body.lead_metrics ??= leadMetrics(responses, body);
    body.pipeline ??= pipelineSnapshot(responses, period?.end ?? "");
    body.executions ??= { period: executionSummary(inPeriod), current_by_state: tally(runs) };
  } else if (base.endsWith("/diagnostics")) {
    const runs = allRuns(responses);
    const problems = runs.filter((run) => PROBLEM_STATES.includes(String(run.state)));
    body.executions ??= { studio_included: true, by_state: tally(runs), problems_total: problems.length, recent_problems: problems.slice(0, 10) };
  }
  return response;
}

/**
 * Views the recording did not capture. A document record and the passages an answer cited are
 * already in the recording; anything else is reported as absent rather than filled in.
 */
function uncapturedView(responses: Record<string, ShowcaseResponse>, path: string): ShowcaseResponse | undefined {
  const { base } = splitPath(path);
  if (/\/documents\/[^/]+\/job$/.test(base)) return { status: 200, body: { status: "unavailable" } };
  if (base.endsWith("/insights/coverage")) return { status: 200, body: { detectors: [] } };
  if (/\/insight-(config|detectors)$/.test(base) && !responses[requestKey("GET", path)]) {
    return notRecorded("Detection rules are not part of this recording.");
  }
  if (base.endsWith("/crm-fields")) return { status: 200, body: { items: [] } };
  if (/\/(company|contact|lead|opportunity)\/[^/]+\/fields$/.test(base)) return { status: 200, body: { values: {} } };

  if (/\/(invitations|administration|onboarding|integrations\/webhook-keys|industry\/catalog)$/.test(base) && !responses[requestKey("GET", path)]) {
    return notRecorded("This part of the workspace is not part of the recording.");
  }

  const match = /\/documents\/([0-9a-f-]{36})(\/chunks|\/preview)?$/.exec(base);
  if (!match || responses[requestKey("GET", path)]) return undefined;
  const [, documentId, view] = match;
  if (!view) {
    for (const [key, entry] of Object.entries(responses)) {
      if (!/\/documents(\?|$)/.test(key)) continue;
      const found = (entry.body as PageBody<Recorded>).items?.find((item) => item.id === documentId);
      if (found) return { status: 200, body: clone(found) };
    }
    return undefined;
  }
  const cited = view === "/chunks" ? citedPassages(responses, documentId) : [];
  if (cited.length) return { status: 200, body: { items: cited } };
  return notRecorded("This document's text is not part of the recording.");
}

function notRecorded(message: string): ShowcaseResponse {
  return { status: 404, body: { error: { code: "not_recorded", message } } };
}

function citedPassages(responses: Record<string, ShowcaseResponse>, documentId: string): Recorded[] {
  const passages = new Map<string, Recorded>();
  for (const [key, entry] of Object.entries(responses)) {
    if (!key.includes("/conversations/")) continue;
    const body = entry.body as Recorded | Recorded[];
    const messages = (Array.isArray(body) ? body : (body.messages ?? [])) as { sources?: Recorded[] }[];
    for (const source of messages.flatMap((message) => message.sources ?? [])) {
      if (source.document_id !== documentId || !source.chunk_id) continue;
      passages.set(String(source.chunk_id), {
        id: source.chunk_id, document_id: documentId, document_title: source.title, content: source.excerpt,
        page_number: source.page_number ?? null, chunk_index: passages.size, score: 0, section_path: null, source_locator: null,
      });
    }
  }
  return [...passages.values()];
}

export function resolveShowcaseGet(
  responses: Record<string, ShowcaseResponse>,
  method: string,
  path: string,
): ShowcaseResponse | undefined {
  const response = recordedResponse(responses, method, path);
  return response && withDerivedFigures(responses, path, response);
}

function recordedResponse(
  responses: Record<string, ShowcaseResponse>,
  method: string,
  path: string,
): ShowcaseResponse | undefined {
  const upper = method.toUpperCase();
  if (upper !== "GET" && upper !== "HEAD") return undefined;

  if (splitPath(path).base.endsWith("/executions")) return recordedExecutions(responses, path);
  if (splitPath(path).base.endsWith("/inbox/unread-count")) return recordedUnreadCount(responses, path);

  const uncaptured = uncapturedView(responses, path);
  if (uncaptured) return uncaptured;

  const direct = responses[requestKey(upper, path)];
  if (direct) return { status: direct.status, body: clone(direct.body) };

  const sortedKey = keyWithSortedQuery(upper, path);
  const sorted = responses[sortedKey];
  if (sorted) return { status: sorted.status, body: clone(sorted.body) };

  for (const altPath of alternateLookupParams(path)) {
    const alt = responses[requestKey(upper, altPath)];
    if (alt) {
      const { params } = splitPath(path);
      return { status: alt.status, body: transformBody(path, params, clone(alt.body)) };
    }
  }

  const { base, params } = splitPath(path);
  const candidates = findCandidateKeys(responses, upper, base).sort(
    (a, b) => candidateScore(b, params) - candidateScore(a, params),
  );
  for (const candidateKey of candidates) {
    const entry = responses[candidateKey];
    if (!entry) continue;
    const transformed = transformBody(path, params, clone(entry.body));
    return { status: entry.status, body: transformed };
  }

  return undefined;
}