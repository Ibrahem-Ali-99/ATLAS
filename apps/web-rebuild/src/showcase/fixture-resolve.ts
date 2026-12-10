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
    const status = params.get("status");
    if (status) items = items.filter((item) => String(item.status ?? "") === status);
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

export function resolveShowcaseGet(
  responses: Record<string, ShowcaseResponse>,
  method: string,
  path: string,
): ShowcaseResponse | undefined {
  const upper = method.toUpperCase();
  if (upper !== "GET" && upper !== "HEAD") return undefined;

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