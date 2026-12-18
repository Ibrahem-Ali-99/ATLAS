import { apiFetch } from "@/data/client";
import {
  buildAttention,
  buildPipeline,
  describeAgentActivity,
  leadWinRate,
  mergeActivity,
  type ActivityEvent,
  type AttentionItem,
  type OpportunityInput,
  type PipelineSummary,
} from "@/data/overviewModel";

type StatusCount = { status: string; count: number };
type Analytics = {
  companies_total: number;
  leads_total: number;
  lead_metrics: { total: number; active: number; won: number; lost: number; unqualified: number; converted: number; unassigned_active?: number };
  conversion?: { won: number; lost?: number; denominator: number; rate: number | null };
  pipeline?: { open: { currency: string; count: number; valued_count: number; value: number | null; weighted_count: number; weighted_value: number | null }[] };
  executions?: { current_by_state: Record<string, number> };
  inquiries_total: number;
  lead_status: StatusCount[];
  failed_runs: number;
  approvals: { pending: number };
  campaigns: { deliveries: { status: string; count: number }[] };
  comparison?: { leads_created?: { current: number }; opportunities_created?: { current: number } };
  sales: { open_opportunities: number; opportunities_total: number; tasks_overdue?: number };
  recent_interactions: { id: string; lead_id: string; kind: string; summary: string; created_at: string }[];
  recent_agent_activity?: { id: string; status: string; inquiry_id: string; updated_at: string }[];
};
type Page<T> = { items: T[]; total: number };
type Company = { id: string; name: string };
type Lead = { id: string; company_id: string | null; title: string; owner_user_id: string | null; status: string };
type Approval = {
  id: string;
  action_type: string;
  payload: Record<string, unknown>;
  created_at?: string;
  status?: string;
  expires_at?: string;
  run_id?: string | null;
  context?: { effective_status?: string; expired?: boolean };
};
type OpportunityRecord = OpportunityInput & { id: string };
type AgentRunRow = { id: string; status: string; inquiry_id: string; inquiry_subject?: string; updated_at: string };

export type ApprovalItem = {
  id: string;
  title: string;
  detail: string;
  request: string;
};

export type OverviewSnapshot = {
  companies: number;
  activeLeads: number;
  leadsTotal: number;
  inquiriesTotal: number;
  /** Leads and opportunities created in the selected period; null when the API did not report them. */
  leadsCreatedInPeriod: number | null;
  opportunitiesCreatedInPeriod: number | null;
  pendingApprovals: number;
  approvalsTotal: number;
  pipeline: PipelineSummary;
  leadOutcomes: { won: number; lost: number; closed: number; rate: number | null };
  attention: AttentionItem[];
  approvals: ApprovalItem[];
  events: ActivityEvent[];
  companyNames: string[];
};

const APPROVAL_PREVIEW_LIMIT = 4;

export type NavCounts = { inbox?: number; approvals?: number; runs?: number };

function org(id: string, path: string): string {
  return `/api/v1/organizations/${id}${path}`;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value.trim() ? value.trim() : null;
}

export function initials(name: string): string {
  const letters = name
    .trim()
    .split(/\s+/)
    .filter((part) => /[A-Za-z0-9]/.test(part[0] ?? ""))
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase() ?? "");
  return letters.join("") || "•";
}

function approvalTitle(action: string): string {
  if (action === "create_lead") return "Create lead";
  if (action === "update_lead") return "Update lead";
  if (action === "prepare_customer_response") return "Prepare customer response";
  if (action === "request_appointment") return "Request appointment";
  return action.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
}

function nested(payload: Record<string, unknown>, key: string): Record<string, unknown> | null {
  const value = payload[key];
  return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
}

function firstText(...values: unknown[]): string | null {
  for (const value of values) {
    const resolved = text(value);
    if (resolved) return resolved;
  }
  return null;
}

function isQualificationLabel(value: string): boolean {
  return (
    /^rvw[-_]|^qual[-_]/i.test(value) ||
    /\d{8}T\d{6}/.test(value) ||
    /evt-lead-approval/i.test(value) ||
    /lead approval trigger/i.test(value) ||
    /qualification (record|inquiry|of potential lead)/i.test(value) ||
    /n8n (loom demo|post-rotation|lead|recording lead)/i.test(value) ||
    /debug n8n|auto callback verify|recording lead/i.test(value) ||
    (/\b[0-9a-f]{8}\b/i.test(value) && /n8n|loom|post-rotation|rvw|evt-lead|callback|debug/i.test(value))
  );
}

function displayLabel(value: string | null | undefined, fallback: string): string {
  if (!value?.trim()) return fallback;
  return isQualificationLabel(value) ? fallback : value.trim();
}

function humanizeIsoTimestamps(value: string): string {
  return value
    .replace(/\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?/g, (match) => {
      const date = new Date(match);
      if (Number.isNaN(date.getTime())) return match;
      return date.toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "numeric",
        minute: "2-digit",
      });
    })
    .replace(/\b\d{1,2}:\d{2}\s?[AP]M\+[0-9:]+\b/gi, (match) => match.replace(/\+[0-9:]+$/, ""))
    .replace(/\brvw[-_][A-Za-z0-9_-]+\b/gi, "qualification record")
    .replace(/\s{2,}/g, " ")
    .trim();
}

function approvalLeadId(payload: Record<string, unknown>): string | null {
  const argumentsPayload = nested(payload, "arguments");
  return firstText(payload.lead_id, argumentsPayload?.lead_id, nested(payload, "lead")?.id);
}

function approvalDetail(
  payload: Record<string, unknown>,
  resolved?: { title?: string | null; company?: string | null },
): string {
  const lead = nested(payload, "lead") ?? nested(payload, "record") ?? nested(payload, "proposal");
  const argumentsPayload = nested(payload, "arguments");
  const operation = firstText(payload.operation, argumentsPayload?.operation);
  const company = firstText(
    resolved?.company,
    payload.company_name,
    payload.company,
    lead?.company_name,
    lead?.company,
    payload.organization_name,
  );
  const contact = firstText(payload.contact_name, payload.contact, payload.recipient_name, lead?.contact_name, lead?.contact);
  const title = firstText(
    resolved?.title,
    payload.title,
    payload.lead_title,
    payload.subject,
    lead?.title,
    payload.summary,
  );
  const recipient = firstText(payload.recipient, payload.to, payload.email);
  const companyLabel = company ? displayLabel(company, "Customer") : null;
  const titleLabel = title ? displayLabel(title, "Customer request") : null;
  if (operation === "assign_owner") {
    if (titleLabel && !isQualificationLabel(titleLabel) && companyLabel) return `Assign owner · ${titleLabel} · ${companyLabel}`;
    if (titleLabel && !isQualificationLabel(titleLabel)) return `Assign owner · ${titleLabel}`;
    if (companyLabel && !isQualificationLabel(companyLabel)) return `Assign owner · ${companyLabel}`;
    return "Assign an owner to this lead";
  }
  if (contact && companyLabel) return `${contact} · ${companyLabel}`;
  if (titleLabel && companyLabel) return `${titleLabel} · ${companyLabel}`;
  if (companyLabel) return companyLabel;
  if (titleLabel) return titleLabel;
  if (contact) return contact;
  if (recipient) return `To ${recipient}`;
  if (operation) return operation.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
  const status = text(payload.status);
  if (status) return `Status: ${status.replaceAll("_", " ")}`;
  const notes = firstText(payload.notes, payload.message, payload.body, payload.reason);
  if (notes) return humanizeIsoTimestamps(notes).slice(0, 120);
  return "Needs review";
}

function approvalRequest(action: string, payload: Record<string, unknown>, resolved?: { title?: string | null; company?: string | null }): string {
  const argumentsPayload = nested(payload, "arguments");
  const operation = firstText(payload.operation, argumentsPayload?.operation);
  const status = text(payload.status);
  const notes = firstText(payload.notes, payload.message, payload.body);
  if (operation === "assign_owner") {
    const label = firstText(resolved?.title, resolved?.company) || "this lead";
    return `Assign an owner to ${displayLabel(label, "this lead")}.`;
  }
  if (action === "update_lead" && status) {
    return `Set lead status to ${status.replaceAll("_", " ")}${notes ? ` and update its notes to “${humanizeIsoTimestamps(notes).slice(0, 160)}”` : ""}.`;
  }
  if (action === "create_lead") return `Create a new lead${status ? ` with status ${status.replaceAll("_", " ")}` : ""}.`;
  if (action === "prepare_customer_response") {
    const subject = firstText(payload.subject, payload.title);
    return subject ? `Prepare response: ${displayLabel(subject, "customer reply")}.` : "Prepare the proposed customer response for review.";
  }
  if (action === "request_appointment") {
    const when = firstText(payload.starts_at, payload.start_at, payload.proposed_start, argumentsPayload?.starts_at);
    return when
      ? `Prepare appointment for ${humanizeIsoTimestamps(when)}.`
      : "Prepare the proposed appointment for review.";
  }
  return "Apply the stored proposal.";
}

export async function loadOverview(organizationId: string, period: string): Promise<OverviewSnapshot> {
  const query = new URLSearchParams({ scope: "all", period });
  const [analytics, companies, leads, approvals, opportunities, runs, approvalHistory] = await Promise.all([
    apiFetch<Analytics>(org(organizationId, `/analytics?${query.toString()}`)),
    apiFetch<Page<Company>>(org(organizationId, "/companies?page=1&page_size=100")),
    apiFetch<Page<Lead>>(org(organizationId, "/leads?page=1&page_size=100")),
    apiFetch<Page<Approval>>(org(organizationId, "/approvals?page=1&status=pending&page_size=20")),
    apiFetch<OpportunityRecord[]>(org(organizationId, "/opportunities")),
    apiFetch<Page<AgentRunRow>>(org(organizationId, "/agent-runs?page=1&scope=all")).catch(() => ({ items: [], total: 0 })),
    apiFetch<Page<Approval>>(org(organizationId, "/approvals?page=1&page_size=20")).catch(() => ({ items: [], total: 0 })),
  ]);
  const companyName = new Map(companies.items.map((company) => [company.id, company.name]));
  const leadById = new Map(leads.items.map((lead) => [lead.id, lead]));
  const approvalsTotal = approvals.total ?? approvals.items.length;
  const activeStatuses = new Set(["new", "contacted", "qualified"]);
  const unassigned = leads.items.filter((lead) => lead.owner_user_id === null && activeStatuses.has(lead.status)).length;
  const failedDeliveries = analytics.campaigns.deliveries.filter((row) => row.status === "failed").reduce((sum, row) => sum + row.count, 0);
  function resolveLead(payload: Record<string, unknown>) {
    const leadId = approvalLeadId(payload);
    const lead = leadId ? leadById.get(leadId) : undefined;
    return {
      title: lead?.title ?? null,
      company: lead?.company_id ? companyName.get(lead.company_id) ?? null : null,
    };
  }
  const approvalItems = approvals.items.map((approval) => {
    const payload = approval.payload ?? {};
    const resolved = resolveLead(payload);
    const operation = firstText(payload.operation, nested(payload, "arguments")?.operation);
    const detail = approvalDetail(payload, resolved);
    return {
      id: approval.id,
      title: operation === "assign_owner" ? "Assign lead owner" : approvalTitle(approval.action_type),
      detail,
      request: approvalRequest(approval.action_type, payload, resolved),
    };
  });
  const runById = new Map(runs.items.map((run) => [run.id, run]));
  const approvalsByRun = new Map<string, Approval[]>();
  for (const approval of approvalHistory.items) {
    if (!approval.run_id) continue;
    approvalsByRun.set(approval.run_id, [...(approvalsByRun.get(approval.run_id) ?? []), approval]);
  }
  const events: ActivityEvent[] = [
    ...analytics.recent_interactions.map((item): ActivityEvent => {
      const lead = leadById.get(item.lead_id);
      const kind = item.kind.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
      return {
        id: `interaction-${item.id}`,
        kind: "interaction",
        title: lead?.title ?? kind,
        detail: item.summary ? humanizeIsoTimestamps(item.summary) : kind,
        at: item.created_at,
        target: "lead",
        leadId: item.lead_id,
        leadTitle: lead?.title,
        category: kind === "Note" ? "CRM note" : `CRM ${kind.toLowerCase()}`,
        tone: "accent",
      };
    }),
    ...(analytics.recent_agent_activity ?? []).map((item): ActivityEvent => {
      const run = runById.get(item.id);
      const described = describeAgentActivity(run?.status ?? item.status, (approvalsByRun.get(item.id) ?? []).map((approval) => ({
        run_id: approval.run_id,
        status: approval.status ?? "pending",
        expires_at: approval.expires_at,
        context: approval.context,
      })));
      return {
        id: `run-${item.id}`,
        kind: "agent_run",
        title: run?.inquiry_subject?.trim() || "Agent run",
        detail: described.detail,
        at: item.updated_at,
        target: "agentRuns",
        category: described.category,
        tone: described.tone,
      };
    }),
    ...approvals.items.flatMap((approval): ActivityEvent[] =>
      approval.created_at
        ? [{ id: `approval-${approval.id}`, kind: "approval", title: approvalTitle(approval.action_type), detail: "Approval requested", at: approval.created_at, target: "approvals", category: "Approval", tone: "warn" }]
        : [],
    ),
  ];
  return {
    companies: analytics.companies_total,
    activeLeads: analytics.lead_metrics.active,
    leadsTotal: analytics.lead_metrics.total,
    inquiriesTotal: analytics.inquiries_total,
    leadsCreatedInPeriod: analytics.comparison?.leads_created?.current ?? null,
    opportunitiesCreatedInPeriod: analytics.comparison?.opportunities_created?.current ?? null,
    pendingApprovals: analytics.approvals.pending,
    approvalsTotal,
    pipeline: buildPipeline(opportunities),
    leadOutcomes: leadWinRate(analytics.lead_metrics.won, analytics.lead_metrics.lost),
    attention: buildAttention({
      pendingApprovals: analytics.approvals.pending,
      overdueTasks: analytics.sales.tasks_overdue ?? 0,
      unassignedActiveLeads: analytics.lead_metrics.unassigned_active ?? unassigned,
      unassignedPartial: analytics.lead_metrics.unassigned_active === undefined && leads.total > leads.items.length,
      // Every run source, as it stands now; the older counter covered agent runs only.
      failedRuns: analytics.executions
        ? (analytics.executions.current_by_state.failed ?? 0) + (analytics.executions.current_by_state.needs_attention ?? 0)
        : analytics.failed_runs,
      failedDeliveries,
    }),
    approvals: approvalItems.slice(0, APPROVAL_PREVIEW_LIMIT),
    events: mergeActivity(events),
    companyNames: companies.items.map((company) => company.name).filter((name) => !isQualificationLabel(name)),
  };
}

export async function loadNavCounts(organizationId: string): Promise<NavCounts> {
  const [inbox, approvals, runs] = await Promise.allSettled([
    apiFetch<{ unread_messages: number }>(org(organizationId, "/inbox/unread-count")),
    apiFetch<Page<unknown>>(org(organizationId, "/approvals?page=1&status=pending")),
    apiFetch<Page<unknown>>(org(organizationId, "/agent-runs?page=1&scope=all&status=running")),
  ]);
  return {
    inbox: inbox.status === "fulfilled" ? inbox.value.unread_messages : undefined,
    approvals: approvals.status === "fulfilled" ? approvals.value.total : undefined,
    runs: runs.status === "fulfilled" ? runs.value.total : undefined,
  };
}

export function createOpportunity(organizationId: string, title: string, companyId: string, stage: string): Promise<{ id: string }> {
  return apiFetch(org(organizationId, "/opportunities"), {
    method: "POST",
    body: JSON.stringify({ title, company_id: companyId, stage, currency: "USD" }),
  });
}

export function decideApproval(organizationId: string, approvalId: string): Promise<unknown> {
  return apiFetch(org(organizationId, `/approvals/${approvalId}/approve`), {
    method: "POST",
    body: JSON.stringify({ note: null }),
  });
}

export async function companyIdByName(organizationId: string, name: string): Promise<string | null> {
  const page = await apiFetch<Page<Company>>(org(organizationId, "/companies?page=1&page_size=100"));
  const match = page.items.find((company) => company.name.toLowerCase() === name.trim().toLowerCase());
  return match?.id ?? null;
}
