import { apiFetch } from "@/data/client";
import type { Tone } from "@/presentation/components";

type StatusCount = { status: string; count: number };
type Analytics = {
  companies_total: number;
  leads_total: number;
  open_inquiries: number;
  lead_status: StatusCount[];
  approvals: { pending: number };
  recent_interactions: { id: string; lead_id: string; kind: string; summary: string; created_at: string }[];
};
type Page<T> = { items: T[]; total: number };
type Company = { id: string; name: string };
type Lead = { id: string; company_id: string | null; title: string };
type Conversation = { unread_count: number };
type Approval = { id: string; action_type: string; payload: Record<string, unknown> };

export type ActivityItem = {
  id: string;
  company: string;
  initials: string;
  text: string;
  detail: string;
  time: string;
  tone: Tone;
};

export type ApprovalItem = {
  id: string;
  title: string;
  detail: string;
  request: string;
};

export type PipelineRow = { label: string; value: number; tone: Tone; width: string };

export type OverviewSnapshot = {
  companies: number;
  activeLeads: number;
  leadsTotal: number;
  qualifiedLeads: number;
  openInquiries: number;
  pendingApprovals: number;
  approvalsTotal: number;
  pipeline: PipelineRow[];
  approvals: ApprovalItem[];
  activities: ActivityItem[];
  companyNames: string[];
};

const APPROVAL_PREVIEW_LIMIT = 4;

export type NavCounts = { inbox?: number; approvals?: number; runs?: number };

const stages = [
  ["new", "New", "blue"],
  ["contacted", "Contacted", "purple"],
  ["qualified", "Qualified", "amber"],
  ["won", "Won", "green"],
  ["lost", "Lost", "red"],
] as const;

const tones: Tone[] = ["blue", "purple", "amber", "green"];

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

function relativeTime(iso: string): string {
  const minutes = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (minutes < 1) return "Just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return hours === 1 ? "1 hr ago" : `${hours} hr ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "1 day ago" : `${days} days ago`;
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
  const [analytics, companies, leads, approvals] = await Promise.all([
    apiFetch<Analytics>(org(organizationId, `/analytics?${query.toString()}`)),
    apiFetch<Page<Company>>(org(organizationId, "/companies?page=1&page_size=100")),
    apiFetch<Page<Lead>>(org(organizationId, "/leads?page=1&page_size=100")),
    apiFetch<Page<Approval>>(org(organizationId, "/approvals?page=1&status=pending&page_size=20")),
  ]);
  const companyName = new Map(companies.items.map((company) => [company.id, company.name]));
  const leadById = new Map(leads.items.map((lead) => [lead.id, lead]));
  const counts = stages.map(([status]) => analytics.lead_status.find((item) => item.status === status)?.count ?? 0);
  const largest = Math.max(1, ...counts);
  const activeLeads = analytics.lead_status
    .filter((item) => item.status === "new" || item.status === "contacted" || item.status === "qualified")
    .reduce((sum, item) => sum + item.count, 0);
  const qualifiedLeads = analytics.lead_status.find((item) => item.status === "qualified")?.count ?? 0;
  const approvalsTotal = approvals.total ?? approvals.items.length;
  function resolveLead(payload: Record<string, unknown>) {
    const leadId = approvalLeadId(payload);
    const lead = leadId ? leadById.get(leadId) : undefined;
    return {
      title: lead?.title ?? null,
      company: lead?.company_id ? companyName.get(lead.company_id) ?? null : null,
    };
  }
  return {
    companies: analytics.companies_total,
    activeLeads,
    leadsTotal: analytics.leads_total,
    qualifiedLeads,
    openInquiries: analytics.open_inquiries,
    pendingApprovals: analytics.approvals.pending,
    approvalsTotal,
    pipeline: stages.map(([, label, tone], index) => ({
      label,
      value: counts[index] ?? 0,
      tone,
      width: `${((counts[index] ?? 0) / largest) * 100}%`,
    })),
    approvals: (() => {
      const mapped = approvals.items.map((approval) => {
        const payload = approval.payload ?? {};
        const resolved = resolveLead(payload);
        const operation = firstText(payload.operation, nested(payload, "arguments")?.operation);
        const detail = approvalDetail(payload, resolved);
        const noisy =
          isQualificationLabel(resolved.title || "") ||
          isQualificationLabel(resolved.company || "") ||
          /this lead$/i.test(detail);
        return {
          id: approval.id,
          title: operation === "assign_owner" ? "Assign lead owner" : approvalTitle(approval.action_type),
          detail,
          request: approvalRequest(approval.action_type, payload, resolved),
          noisy,
        };
      });
      const preferred = mapped.filter((item) => !item.noisy);
      const selected = (preferred.length ? preferred : mapped).slice(0, APPROVAL_PREVIEW_LIMIT);
      return selected.map(({ noisy, ...item }) => {
        void noisy;
        return item;
      });
    })(),
    activities: (() => {
      const mapped = analytics.recent_interactions.map((item, index) => {
        const lead = leadById.get(item.lead_id);
        const rawCompany = (lead?.company_id ? companyName.get(lead.company_id) : undefined) ?? "Customer";
        const company = displayLabel(rawCompany, "Customer");
        const rawText = lead?.title ?? item.kind.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
        const detail = humanizeIsoTimestamps(item.summary || "");
        const qualificationNoise =
          isQualificationLabel(rawCompany) ||
          isQualificationLabel(rawText) ||
          isQualificationLabel(detail) ||
          company === "Customer" ||
          /rvw[-_]|qualification of potential lead|no message content provided|^unknown$/i.test(item.summary || "");
        return {
          id: item.id,
          company,
          initials: initials(company),
          text: displayLabel(rawText, item.kind.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase())),
          detail,
          time: relativeTime(item.created_at),
          tone: tones[index % tones.length] ?? "blue",
          qualificationNoise,
        };
      });
      return mapped
        .filter((item) => !item.qualificationNoise)
        .slice(0, 8)
        .map(({ qualificationNoise, ...item }) => {
          void qualificationNoise;
          return item;
        });
    })(),
    companyNames: companies.items.map((company) => company.name).filter((name) => !isQualificationLabel(name)),
  };
}

export async function loadNavCounts(organizationId: string): Promise<NavCounts> {
  const [inbox, approvals, runs] = await Promise.allSettled([
    apiFetch<Conversation[]>(org(organizationId, "/inbox")),
    apiFetch<Page<unknown>>(org(organizationId, "/approvals?page=1&status=pending")),
    apiFetch<Page<unknown>>(org(organizationId, "/agent-runs?page=1&scope=all&status=running")),
  ]);
  return {
    inbox: inbox.status === "fulfilled" ? inbox.value.reduce((sum, item) => sum + item.unread_count, 0) : undefined,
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
