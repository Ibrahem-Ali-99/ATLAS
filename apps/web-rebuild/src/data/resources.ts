import { ApiError, apiFetch, apiStream } from "./client.ts";
import { workspace } from "../presentation/appConfig.ts";

export function orgPath(path: string): string {
  return `/api/v1/organizations/${workspace.organizationId}${path}`;
}

export function failureMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  return "The request failed.";
}

type Page<T> = { items: T[]; total: number };

async function page<T>(path: string): Promise<T[]> {
  const result = await apiFetch<Page<T>>(orgPath(path));
  return result.items;
}

export function relativeTime(value: string): string {
  const then = new Date(value).getTime();
  if (Number.isNaN(then)) return "";
  const minutes = Math.max(0, Math.round((Date.now() - then) / 60000));
  if (minutes < 1) return "Just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} hr ago`;
  const days = Math.round(hours / 24);
  if (days < 14) return `${days}d ago`;
  return new Date(value).toLocaleDateString();
}

function label(value: string): string {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export type CrmRecord = {
  id: string;
  name: string;
  detail: string;
  status: string;
  owner: string;
  updated: string;
  company?: string;
  contact?: string;
  stage?: string;
  stageKey?: string;
  value?: number | null;
  currency?: string;
  expectedCloseDate?: string | null;
  lossReason?: string | null;
  archived?: boolean;
  leadId?: string;
};

export type CrmSection =
  | "Companies"
  | "Contacts"
  | "Leads"
  | "Customer inquiries"
  | "Opportunities"
  | "Tasks"
  | "Customer interactions";

type Company = { id: string; name: string; industry: string | null; website: string | null; archived_at: string | null; updated_at: string };
type Contact = { id: string; full_name: string; email: string | null; title: string | null; company_id: string | null; archived_at: string | null; updated_at: string };
type Lead = { id: string; title: string; status: string; source: string | null; company_id: string | null; contact_id: string | null; owner_user_id: string; archived_at: string | null; updated_at: string };
type Inquiry = { id: string; subject: string; body: string; company_id: string | null; archived_at: string | null; created_at: string };
type Opportunity = { id: string; title: string; stage: string; company_id: string | null; archived_at?: string | null; owner_user_id: string; value?: number | null; currency?: string; expected_close_date?: string | null; loss_reason?: string | null };
export type PipelineStage = { key: string; label: string; position: number; probability: number | null; active: boolean };
type Task = { id: string; title: string; description: string | null; status: string; lead_id: string | null; assignee_user_id: string | null; updated_at: string };
type Interaction = { id: string; lead_id: string; kind: string; body: string; created_at: string };
type Member = { user_id: string; full_name: string; email: string; role: "admin" | "staff"; is_active: boolean; membership_id: string };

export async function loadCrm(): Promise<Record<CrmSection, CrmRecord[]>> {
  const [companies, contacts, leads, inquiries, opportunities, tasks, members] = await Promise.all([
    page<Company>("/companies?page=1&page_size=100&include_archived=true"),
    page<Contact>("/contacts?page=1&page_size=100&include_archived=true"),
    page<Lead>("/leads?page=1&page_size=100&include_archived=true"),
    page<Inquiry>("/inquiries?page=1&page_size=100&include_archived=true"),
    apiFetch<Opportunity[]>(orgPath("/opportunities?include_archived=true")),
    apiFetch<Task[]>(orgPath("/workflow-tasks")),
    apiFetch<Member[]>(orgPath("/members")),
  ]);
  const companyName = new Map(companies.map((item) => [item.id, item.name]));
  const contactName = new Map(contacts.map((item) => [item.id, item.full_name]));
  const ownerName = new Map(members.map((item) => [item.user_id, item.full_name]));
  const interactions = (await Promise.all(leads.slice(0, 40).map(async (lead) => {
    try {
      return await apiFetch<Interaction[]>(orgPath(`/leads/${lead.id}/interactions`));
    } catch {
      return [];
    }
  }))).flat();

  return {
    Companies: companies.map((item) => ({
      id: item.id,
      name: item.name,
      detail: [item.industry, item.website].filter(Boolean).join(" · ") || "Company",
      status: item.archived_at ? "Archived" : "Active",
      owner: "Unassigned",
      updated: relativeTime(item.updated_at),
      archived: Boolean(item.archived_at),
    })),
    Contacts: contacts.map((item) => ({
      id: item.id,
      name: item.full_name,
      detail: [item.title, item.email].filter(Boolean).join(" · ") || "Contact",
      status: item.title || "Contact",
      owner: "Unassigned",
      updated: relativeTime(item.updated_at),
      company: item.company_id ? companyName.get(item.company_id) : undefined,
      archived: Boolean(item.archived_at),
    })),
    Leads: leads.map((item) => ({
      id: item.id,
      name: item.title,
      detail: item.source || "Lead",
      status: label(item.status),
      ownerId: item.owner_user_id,
      owner: ownerName.get(item.owner_user_id) || "Unassigned",
      updated: relativeTime(item.updated_at),
      company: item.company_id ? companyName.get(item.company_id) : undefined,
      contact: item.contact_id ? contactName.get(item.contact_id) : undefined,
      archived: Boolean(item.archived_at),
    })),
    "Customer inquiries": inquiries.map((item) => ({
      id: item.id,
      name: item.subject,
      detail: item.body,
      status: item.archived_at ? "Archived" : "Open",
      owner: "Unassigned",
      updated: relativeTime(item.created_at),
      company: item.company_id ? companyName.get(item.company_id) : undefined,
      archived: Boolean(item.archived_at),
    })),
    Opportunities: opportunities.map((item) => ({
      id: item.id,
      name: item.title,
      detail: item.company_id ? companyName.get(item.company_id) || "Opportunity" : "Opportunity",
      status: label(item.stage),
      stage: label(item.stage),
      stageKey: item.stage,
      ownerId: item.owner_user_id,
      owner: ownerName.get(item.owner_user_id) || "Unassigned",
      updated: "",
      company: item.company_id ? companyName.get(item.company_id) : undefined,
      value: item.value,
      currency: item.currency,
      expectedCloseDate: item.expected_close_date,
      lossReason: item.loss_reason,
      archived: Boolean(item.archived_at),
    })),
    Tasks: tasks.map((item) => ({
      id: item.id,
      name: item.title,
      detail: item.description || "Task",
      status: label(item.status),
      owner: item.assignee_user_id ? ownerName.get(item.assignee_user_id) || "Unassigned" : "Unassigned",
      updated: relativeTime(item.updated_at),
      company: item.lead_id ? leads.find((lead) => lead.id === item.lead_id)?.title : undefined,
      leadId: item.lead_id || undefined,
    })),
    "Customer interactions": interactions.map((item) => ({
      id: item.id,
      name: label(item.kind),
      detail: item.body,
      status: label(item.kind),
      owner: "Recorded",
      updated: relativeTime(item.created_at),
      company: leads.find((lead) => lead.id === item.lead_id)?.title,
      leadId: item.lead_id,
    })),
  };
}

export async function listPipelineStages(): Promise<PipelineStage[]> {
  return apiFetch<PipelineStage[]>(orgPath("/pipeline/stages"));
}

export type StudioGraphNode = {
  id: string;
  type: string;
  label?: string | null;
  config: Record<string, unknown>;
  ui: Record<string, unknown>;
};
export type StudioGraphEdge = {
  id: string;
  source: string;
  target: string;
  source_handle?: string | null;
  target_handle?: string | null;
  label?: string | null;
};
export type StudioGraph = { schema_version: 1; nodes: StudioGraphNode[]; edges: StudioGraphEdge[] };
export type StudioIssue = { severity: "error" | "warning"; code: string; message: string; node_id?: string | null; edge_id?: string | null };
export type StudioRegistryNode = { type: string; label: string; category: string; description: string; execution_support: "supported" | "draft_only" | "unavailable"; consequential: boolean; approval_required: boolean; source_handles: string[]; target_handles: string[]; config_fields: string[] };
export type StudioTemplate = {
  id: string;
  name: string;
  description: string;
  business_category: string;
  intended_outcome: string;
  required_node_types: string[];
  required_business_data: string[];
  required_user_configuration: string[];
  required_permissions: string[];
  approval_requirements: string[];
  supported_trigger: string;
  runtime_compatibility: "supported" | "draft_only" | "unavailable";
  limitations: string[];
  graph: StudioGraph;
};
export type StudioRegistry = { schema_version: 1; node_types: StudioRegistryNode[]; templates: StudioTemplate[] };
export type StudioVersion = { id: string; workflow_id: string; version: number; state: string; graph_schema_version: number; graph: StudioGraph; validation: { errors: number; warnings: number; issues: StudioIssue[] }; created_at: string; published_at: string | null; activation_issues?: StudioIssue[] };
export type StudioWorkflow = { id: string; name: string; slug: string; description: string | null; status: string; draft_version: number; published_version: number | null; optimistic_version: number; draft: StudioVersion; issues?: StudioIssue[]; updated_at?: string; last_run?: { id: string; state: string; created_at: string } | null };
export type StudioStep = { id: string; run_id: string; node_id: string; node_type: string; ordinal: number; state: string; attempts: number; input: Record<string, unknown>; output: Record<string, unknown>; error_code: string | null; error_message: string | null; approval_id: string | null; started_at: string | null; finished_at: string | null };
export type StudioRun = { id: string; workflow_id: string; version_id: string; version: number | null; graph?: StudioGraph | null; trigger_type: string; state: string; current_node_id: string | null; authorization_principal: string; idempotency_key: string; causal_chain_id: string; causal_depth: number; attempt_count: number; error_code: string | null; error_message: string | null; approval_id: string | null; cancellation_requested_at: string | null; created_at: string; started_at: string | null; finished_at: string | null; steps: StudioStep[] };

export function getAutomationStudioRegistry(): Promise<StudioRegistry> {
  return apiFetch<StudioRegistry>(orgPath("/automation-studio/registry"));
}
export function listAutomationStudioWorkflows(): Promise<StudioWorkflow[]> {
  return apiFetch<StudioWorkflow[]>(orgPath("/automation-studio/workflows"));
}
export function createAutomationStudioWorkflow(body: { name: string; slug: string; description?: string; graph: StudioGraph }): Promise<StudioWorkflow> {
  return apiFetch<StudioWorkflow>(orgPath("/automation-studio/workflows"), { method: "POST", body: JSON.stringify(body) });
}
export function instantiateAutomationStudioTemplate(templateId: string, body: { name: string; slug: string; description?: string; configuration?: Record<string, unknown> }): Promise<StudioWorkflow> {
  return apiFetch<StudioWorkflow>(orgPath(`/automation-studio/templates/${templateId}/instantiate`), { method: "POST", body: JSON.stringify(body) });
}
export function saveAutomationStudioDraft(workflowId: string, body: { graph: StudioGraph; expected_version: number }): Promise<StudioWorkflow> {
  return apiFetch<StudioWorkflow>(orgPath(`/automation-studio/workflows/${workflowId}/draft`), { method: "PATCH", body: JSON.stringify(body) });
}
export function publishAutomationStudioWorkflow(workflowId: string): Promise<StudioWorkflow> {
  return apiFetch<StudioWorkflow>(orgPath(`/automation-studio/workflows/${workflowId}/publish`), { method: "POST", body: "{}" });
}
export function activateAutomationStudioWorkflow(workflowId: string): Promise<StudioWorkflow> {
  return apiFetch<StudioWorkflow>(orgPath(`/automation-studio/workflows/${workflowId}/activate`), { method: "POST", body: "{}" });
}
export function deactivateAutomationStudioWorkflow(workflowId: string): Promise<StudioWorkflow> {
  return apiFetch<StudioWorkflow>(orgPath(`/automation-studio/workflows/${workflowId}/deactivate`), { method: "POST", body: "{}" });
}
export function runAutomationStudioWorkflow(workflowId: string, input: Record<string, unknown>, idempotencyKey?: string): Promise<StudioRun> {
  return apiFetch<StudioRun>(orgPath(`/automation-studio/workflows/${workflowId}/runs`), { method: "POST", body: JSON.stringify({ input, idempotency_key: idempotencyKey }) });
}
export function listAutomationStudioRuns(workflowId: string, filters: { state?: string; trigger_type?: string } = {}): Promise<{ items: StudioRun[]; total: number }> {
  const params = new URLSearchParams({ page: "1", page_size: "50" });
  if (filters.state) params.set("state", filters.state);
  if (filters.trigger_type) params.set("trigger_type", filters.trigger_type);
  return apiFetch<{ items: StudioRun[]; total: number }>(orgPath(`/automation-studio/workflows/${workflowId}/runs?${params.toString()}`));
}
export function getAutomationStudioRun(workflowId: string, runId: string): Promise<StudioRun> {
  return apiFetch<StudioRun>(orgPath(`/automation-studio/workflows/${workflowId}/runs/${runId}`));
}
export function cancelAutomationStudioRun(workflowId: string, runId: string): Promise<StudioRun> {
  return apiFetch<StudioRun>(orgPath(`/automation-studio/workflows/${workflowId}/runs/${runId}/cancel`), { method: "POST", body: "{}" });
}
export function retryAutomationStudioRun(workflowId: string, runId: string): Promise<StudioRun> {
  return apiFetch<StudioRun>(orgPath(`/automation-studio/workflows/${workflowId}/runs/${runId}/retry`), { method: "POST", body: "{}" });
}

export async function saveCrm(section: CrmSection, record: { id?: string; name: string; company?: string; status: string; stageKey?: string; ownerId?: string; value?: number | null; currency?: string; expectedCloseDate?: string | null; lossReason?: string | null }, companies: CrmRecord[], leads: CrmRecord[]): Promise<void> {
  const companyId = companies.find((item) => item.name === record.company)?.id ?? null;
  const status = record.status === "Complete" ? "completed" : record.status.toLowerCase().replaceAll(" ", "_");
  if (section === "Companies") {
    const body = { name: record.name };
    await apiFetch(orgPath(record.id ? `/companies/${record.id}` : "/companies"), { method: record.id ? "PATCH" : "POST", body: JSON.stringify(body) });
    return;
  }
  if (section === "Contacts") {
    const body = { full_name: record.name, company_id: companyId, title: record.status || null };
    await apiFetch(orgPath(record.id ? `/contacts/${record.id}` : "/contacts"), { method: record.id ? "PATCH" : "POST", body: JSON.stringify(body) });
    return;
  }
  if (section === "Leads") {
    const body: Record<string, unknown> = { title: record.name, status, company_id: companyId };
    if (record.ownerId) body.owner_user_id = record.ownerId;
    await apiFetch(orgPath(record.id ? `/leads/${record.id}` : "/leads"), { method: record.id ? "PATCH" : "POST", body: JSON.stringify(body) });
    return;
  }
  if (section === "Customer inquiries") {
    const body = { subject: record.name, body: record.company || "Recorded from the workspace.", company_id: companyId };
    await apiFetch(orgPath(record.id ? `/inquiries/${record.id}` : "/inquiries"), { method: record.id ? "PATCH" : "POST", body: JSON.stringify(body) });
    return;
  }
  if (section === "Opportunities") {
    const body: Record<string, unknown> = { title: record.name, stage: record.stageKey || status.toLowerCase().replaceAll(" ", "-"), company_id: companyId, value: record.value ?? null, currency: record.currency || "USD", expected_close_date: record.expectedCloseDate || null, loss_reason: record.lossReason || null };
    if (record.ownerId) body.owner_user_id = record.ownerId;
    await apiFetch(orgPath(record.id ? `/opportunities/${record.id}` : "/opportunities"), { method: record.id ? "PATCH" : "POST", body: JSON.stringify(body) });
    return;
  }
  if (section === "Tasks") {
    if (record.id) {
      await apiFetch(orgPath(`/workflow-tasks/${record.id}`), { method: "PATCH", body: JSON.stringify({ status }) });
      return;
    }
    const lead = leads.find((item) => item.name === record.company);
    await apiFetch(orgPath("/workflow-tasks"), { method: "POST", body: JSON.stringify({ title: record.name, lead_id: lead?.id }) });
    return;
  }
  const lead = leads.find((item) => item.name === record.company) || leads[0];
  if (!lead) throw new ApiError(400, "lead_required", "Add a lead before recording an interaction.");
  await apiFetch(orgPath(`/leads/${lead.id}/interactions`), { method: "POST", body: JSON.stringify({ kind: status === "call" || status === "email" ? status : "note", body: record.name }) });
}

export async function archiveCrm(section: CrmSection, id: string): Promise<void> {
  const path = section === "Companies" ? `/companies/${id}` : section === "Contacts" ? `/contacts/${id}` : section === "Leads" ? `/leads/${id}` : section === "Customer inquiries" ? `/inquiries/${id}` : section === "Opportunities" ? `/opportunities/${id}` : "";
  if (!path) throw new ApiError(400, "not_archivable", "This record type cannot be archived.");
  await apiFetch(orgPath(path), { method: "DELETE" });
}

export async function restoreCrm(section: CrmSection, id: string): Promise<void> {
  const path = section === "Companies" ? `/companies/${id}/restore` : section === "Contacts" ? `/contacts/${id}/restore` : section === "Leads" ? `/leads/${id}/restore` : section === "Customer inquiries" ? `/inquiries/${id}/restore` : section === "Opportunities" ? `/opportunities/${id}/restore` : "";
  if (!path) throw new ApiError(400, "not_restorable", "This record type cannot be restored.");
  await apiFetch(orgPath(path), { method: "POST" });
}

export type ConvertLeadResult = {
  id: string;
  title: string;
  stage: string;
  created: boolean;
};

export function convertLead(id: string) {
  return apiFetch<ConvertLeadResult>(orgPath(`/leads/${id}/convert`), { method: "POST" });
}

export type InboxItem = {
  id: string;
  customer: string;
  initials: string;
  company: string;
  subject: string;
  preview: string;
  time: string;
  channel: "Website chat" | "Email" | "WhatsApp";
  status: "Open" | "Pending" | "Resolved";
  assignee: string;
  unread: boolean;
  email?: string | null;
  replyRecipient?: string | null;
  leadId?: string | null;
  inquiryId?: string | null;
  messages: { id: string; author: string; body: string; time: string; direction: "in" | "out"; state?: "sent" | "delivered" | "failed" | "pending" }[];
};

function channelLabel(value: string): InboxItem["channel"] {
  if (value === "email") return "Email";
  if (value === "whatsapp") return "WhatsApp";
  return "Website chat";
}

function statusLabel(value: string): InboxItem["status"] {
  if (value === "resolved" || value === "closed") return "Resolved";
  if (value === "pending" || value === "waiting") return "Pending";
  return "Open";
}

export async function loadInbox(): Promise<InboxItem[]> {
  const rows = await apiFetch<{ id: string; subject: string; channel: string; status: string; unread_count: number; assignee_name?: string | null; updated_at: string; customer_name?: string | null; company_name?: string | null; preview?: string | null }[]>(orgPath("/inbox"));
  return rows.map((row) => ({
    id: row.id,
    customer: row.customer_name || "Unknown customer",
    initials: (row.customer_name || "?").split(" ").map((part) => part[0]).join("").slice(0, 2).toUpperCase(),
    company: row.company_name || "No company",
    subject: row.subject,
    preview: row.preview || row.subject,
    time: relativeTime(row.updated_at),
    channel: channelLabel(row.channel),
    status: statusLabel(row.status),
    assignee: row.assignee_name || "Unassigned",
    unread: row.unread_count > 0,
    messages: [],
  }));
}

export async function loadInboxThread(id: string): Promise<Pick<InboxItem, "messages" | "email" | "replyRecipient" | "leadId" | "inquiryId" | "customer" | "company">> {
  const detail = await apiFetch<{ customer_name?: string | null; company_name?: string | null; lead_id?: string | null; reply_recipient?: string | null; customer?: { email?: string | null; name?: string | null; company_name?: string | null; inquiry_id?: string | null } | null; messages: { id: string; sender: string; body: string; direction: string; delivery_status: string; created_at: string }[] }>(orgPath(`/inbox/${id}`));
  return {
    customer: detail.customer?.name || detail.customer_name || "Unknown customer",
    company: detail.customer?.company_name || detail.company_name || "No company",
    email: detail.customer?.email ?? null,
    replyRecipient: detail.reply_recipient ?? null,
    leadId: detail.lead_id ?? null,
    inquiryId: detail.customer?.inquiry_id ?? null,
    messages: detail.messages.map((message) => ({
      id: message.id,
      author: message.sender,
      body: message.body,
      time: relativeTime(message.created_at),
      direction: message.direction === "outbound" || message.direction === "out" ? "out" : "in",
      state: message.delivery_status === "failed" ? "failed" : message.delivery_status === "delivered" ? "delivered" : "sent",
    })),
  };
}

export function recordInboxInquiry(id: string, title: string) {
  return apiFetch<{ lead_id: string; inquiry_id: string }>(orgPath(`/inbox/${id}/crm-intake`), { method: "POST", body: JSON.stringify({ title }) });
}

export function submitInboxReply(id: string, recipient: string, subject: string, body: string) {
  return apiFetch<{ approval_id: string; status: string }>(orgPath(`/inbox/${id}/submit-for-approval`), { method: "POST", body: JSON.stringify({ recipient, subject, body }) });
}

export function draftInbox(id: string) {
  return apiFetch<{ subject: string; body: string }>(orgPath(`/inbox/${id}/draft-with-ai`), { method: "POST", body: JSON.stringify({}) });
}

export function inboxAssignees() {
  return apiFetch<{ user_id: string; full_name: string }[]>(orgPath("/inbox/assignees"));
}

export function assignInbox(id: string, userId: string | null) {
  return apiFetch(orgPath(`/inbox/${id}/assignment`), { method: "PATCH", body: JSON.stringify({ user_id: userId }) });
}

export function updateInboxStatus(id: string, status: string) {
  return apiFetch(orgPath(`/inbox/${id}/status?status=${encodeURIComponent(status)}`), { method: "PATCH" });
}

export function archiveInbox(id: string) {
  return apiFetch(orgPath(`/inbox/${id}/archive`), { method: "POST" });
}

export function restoreInbox(id: string) {
  return apiFetch(orgPath(`/inbox/${id}/restore`), { method: "POST" });
}

export function takeOverInbox(id: string) {
  return apiFetch(orgPath(`/inbox/${id}/takeover`), { method: "POST" });
}

export function getWidget() {
  return apiFetch<{ welcome_message: string; operating_mode: string; allowed_domains: string[]; enabled: boolean } | null>(orgPath("/inbox/widget"));
}

export function saveWidget(body: { welcome_message: string; operating_mode: string; allowed_domains: string[] }) {
  return apiFetch(orgPath("/inbox/widget"), { method: "PUT", body: JSON.stringify(body) });
}

export type AssistantSource = {
  kind: "document" | "crm";
  title: string;
  excerpt: string;
  document_id?: string | null;
  chunk_id?: string | null;
  page_number?: number | null;
  record_type?: string | null;
  record_id?: string | null;
};

export type AssistantProposal = {
  id: string;
  kind: "follow_up" | "appointment" | "task";
  status: "proposed" | "submitted" | "dismissed";
  title: string;
  summary: string;
  result_label: string;
  lead_id?: string | null;
  contact_id?: string | null;
  inquiry_id?: string | null;
  approval_id?: string | null;
  approval_status?: string | null;
  task_id?: string | null;
  run_id?: string | null;
};

export type AssistantStep = {
  tool_name: string;
  status: "succeeded" | "failed" | "recovered";
  duration_ms: number;
  detail: string;
};

export type AssistantMessage = {
  id: string;
  role: "user" | "assistant";
  body: string;
  sources: AssistantSource[];
  proposals: AssistantProposal[];
  steps: AssistantStep[];
};

export type AssistantThread = {
  id: string;
  title: string;
  updatedAt: string;
  messages: AssistantMessage[];
};

export type AssistantReply = {
  conversation_id: string;
  message: AssistantMessage;
  document_search: "ready" | "empty" | "unconfigured" | "unavailable" | "skipped";
};

type MessageRow = {
  id: string;
  role: "user" | "assistant";
  content: string;
  sources?: AssistantSource[];
  proposals?: AssistantProposal[];
  steps?: AssistantStep[];
};

function mapMessage(row: MessageRow): AssistantMessage {
  return {
    id: row.id,
    role: row.role,
    body: row.content,
    sources: row.sources ?? [],
    proposals: row.proposals ?? [],
    steps: row.steps ?? [],
  };
}

export type AssistantConversationRow = {
  id: string;
  title: string;
  updated_at: string;
  archived_at?: string | null;
};

export function listAssistantConversations(query = "", retention: "active" | "archived" = "active") {
  const params = new URLSearchParams({ retention });
  const trimmed = query.trim();
  if (trimmed) params.set("q", trimmed);
  return apiFetch<AssistantConversationRow[]>(orgPath(`/conversations?${params.toString()}`));
}

export function createAssistantConversation() {
  return apiFetch<AssistantConversationRow>(orgPath("/conversations"), { method: "POST", body: JSON.stringify({}) });
}

export function renameAssistantConversation(id: string, title: string) {
  return apiFetch<AssistantConversationRow>(orgPath(`/conversations/${id}`), {
    method: "PATCH",
    body: JSON.stringify({ title }),
  });
}

export function archiveAssistantConversation(id: string) {
  return apiFetch<AssistantConversationRow>(orgPath(`/conversations/${id}/archive`), { method: "POST" });
}

export function restoreAssistantConversation(id: string) {
  return apiFetch<AssistantConversationRow>(orgPath(`/conversations/${id}/restore`), { method: "POST" });
}

export function getAssistantConversation(id: string) {
  return apiFetch<{ id: string; title: string; updated_at: string; messages: MessageRow[] }>(orgPath(`/conversations/${id}`)).then((detail) => ({
    id: detail.id,
    title: detail.title,
    updatedAt: detail.updated_at,
    messages: detail.messages.map(mapMessage),
  }));
}

type ReplyRow = {
  conversation_id: string;
  document_search: AssistantReply["document_search"];
  message: MessageRow;
};

export function streamAssistantMessage(
  id: string,
  content: string,
  onToken: (text: string) => void,
  onPhase: (phase: string) => void,
  signal?: AbortSignal,
  context: { type: string; id: string }[] = [],
) {
  const body = context.length ? { content, context } : { content };
  return apiStream<ReplyRow>(orgPath(`/conversations/${id}/messages/stream`), body, onToken, onPhase, signal).then((reply) => ({
    conversation_id: reply.conversation_id,
    document_search: reply.document_search,
    message: mapMessage(reply.message),
  }));
}

export function submitProposal(conversationId: string, proposalId: string, times?: { starts_at: string; ends_at: string }) {
  return apiFetch<AssistantProposal>(orgPath(`/conversations/${conversationId}/proposals/${proposalId}/submit`), {
    method: "POST",
    body: JSON.stringify(times ?? {}),
  });
}

export function dismissProposal(conversationId: string, proposalId: string) {
  return apiFetch<AssistantProposal>(orgPath(`/conversations/${conversationId}/proposals/${proposalId}/dismiss`), { method: "POST" });
}

export type KnowledgeDoc = {
  id: string;
  title: string;
  filename: string;
  status: string;
  byte_size: number;
  error_message: string | null;
  created_at?: string;
  updated_at: string;
  media_type: string;
  archived_at?: string | null;
  document_type?: string;
  version_number?: number;
  version_label?: string | null;
  source_metadata?: Record<string, unknown>;
};

export type KnowledgeJob = { status: string; attempts?: number; max_attempts?: number; error_message?: string | null; updated_at?: string };

export function jobKnowledge(id: string) {
  return apiFetch<KnowledgeJob>(orgPath(`/documents/${id}/job`));
}

export function uploadLimits() {
  return apiFetch<{ max_bytes: number; extensions: string[] }>(orgPath("/documents/limits"));
}

export function getKnowledge(id: string) {
  return apiFetch<KnowledgeDoc>(orgPath(`/documents/${id}`));
}

export function listKnowledge(includeArchived = false) {
  return page<KnowledgeDoc>(`/documents?page=1&page_size=100&include_archived=${includeArchived ? "true" : "false"}`);
}

export function replaceKnowledge(id: string, file: File) {
  const body = new FormData();
  body.append("file", file);
  return apiFetch<KnowledgeDoc>(orgPath(`/documents/${id}/content`), { method: "POST", body });
}

export function reindexKnowledge(id: string) {
  return apiFetch<KnowledgeDoc>(orgPath(`/documents/${id}/reindex`), { method: "POST" });
}

export function uploadKnowledge(file: File) {
  const body = new FormData();
  body.append("file", file);
  body.append("origin", "operational");
  return apiFetch<KnowledgeDoc>(orgPath("/documents"), { method: "POST", body });
}

export function retryKnowledge(id: string) {
  return apiFetch(orgPath(`/documents/${id}/job/retry`), { method: "POST" });
}

export function archiveKnowledge(id: string) {
  return apiFetch(orgPath(`/documents/${id}/archive`), { method: "POST" });
}

export function restoreKnowledge(id: string) {
  return apiFetch(orgPath(`/documents/${id}/restore`), { method: "POST" });
}

export function previewKnowledge(id: string) {
  return apiFetch<{ excerpt: string; filename: string }>(orgPath(`/documents/${id}/preview`));
}

export type KnowledgePassage = { id: string; content: string; page_number: number | null; chunk_index: number; section_path?: string | null; source_locator?: string | null; embedding_model?: string | null };

export function chunksKnowledge(id: string) {
  return apiFetch<{ items: KnowledgePassage[] }>(orgPath(`/documents/${id}/chunks`));
}

export function searchKnowledge(q: string) {
  return apiFetch<{ items: { document_id: string; document_title: string; page_number: number | null; content: string; score: number }[] }>(orgPath(`/documents/search?q=${encodeURIComponent(q)}`));
}

export type ApprovalRecordState = "available" | "archived" | "unavailable";
export type ApprovalRecord = { role: string; type: string; id: string; label: string; detail: string | null; state: ApprovalRecordState; status: string | null };
export type ApprovalField = { key: string; label: string; value: string; kind: "text" | "longtext" | "datetime" | "status" };
export type ApprovalChange = { field: string; label: string; proposed: string; current: string | null; changed: boolean | null };
export type ApprovalContext = {
  operation: string;
  operation_key: string;
  effective_status: string;
  state_label: string;
  expired: boolean;
  consequence: { kind: "internal_write" | "external_message" | "external_booking"; irreversible: boolean; summary: string };
  origin: { kind: "studio" | "assistant" | "inbox" | "calendar" | "agent"; label: string; detail: string | null };
  requested_by_name: string | null;
  decided_by_name: string | null;
  records: ApprovalRecord[];
  fields: ApprovalField[];
  changes: ApprovalChange[];
  drift: { field: string; label: string; at_proposal: string; current: string | null; changed: boolean }[];
  blockers: { code: string; message: string }[];
  execution: {
    kind: "internal" | "external";
    attempts: number | null;
    intent_status: string | null;
    error_code: string | null;
    error_reason: string | null;
    executed_at: string | null;
    result_records: ApprovalRecord[];
    recovery_available: boolean;
    guidance: string | null;
  };
  can_decide: boolean;
  can_execute: boolean;
  justification: string | null;
  snapshot_note: string;
};
export type ApprovalRow = {
  id: string;
  status: string;
  action_type: string;
  payload: Record<string, unknown>;
  payload_hash?: string;
  created_at: string;
  expires_at?: string;
  decided_at?: string | null;
  executed_at?: string | null;
  decision_note: string | null;
  execution_error: string | null;
  execution_result?: Record<string, unknown> | null;
  requested_by: string;
  /** Absent in the static demonstration, whose recordings predate server-side context. */
  context?: ApprovalContext;
};
export type ApprovalFacets = { status: Record<string, number>; origin: Record<string, number>; operation: Record<string, number> };
export type ApprovalPage = { page: number; page_size: number; total: number; items: ApprovalRow[]; facets?: ApprovalFacets };
export type ApprovalQuery = { statuses: string[]; origins: string[]; operations: string[]; q: string; sort: "newest" | "oldest" | "expiring"; page: number; pageSize: number };

export function approvalSearchParams(query: ApprovalQuery): URLSearchParams {
  const params = new URLSearchParams({ page: String(query.page), page_size: String(query.pageSize), sort: query.sort });
  for (const value of query.statuses) params.append("status", value);
  for (const value of query.origins) params.append("origin", value);
  for (const value of query.operations) params.append("operation", value);
  if (query.q.trim()) params.set("q", query.q.trim());
  return params;
}

export function loadApprovals(query: ApprovalQuery, signal?: AbortSignal) {
  return apiFetch<ApprovalPage>(orgPath(`/approvals?${approvalSearchParams(query).toString()}`), { signal });
}

export function loadApproval(id: string, signal?: AbortSignal) {
  return apiFetch<ApprovalRow>(orgPath(`/approvals/${id}`), { signal });
}

export async function getLeadRecord(id: string) {
  const lead = await apiFetch<{ id: string; title: string; company_id?: string | null; contact_id?: string | null; status: string; owner_user_id?: string | null; notes?: string | null }>(orgPath(`/leads/${id}`));
  let companyName: string | null = null;
  let contactName: string | null = null;
  if (lead.company_id) {
    try {
      companyName = (await apiFetch<{ name: string }>(orgPath(`/companies/${lead.company_id}`))).name;
    } catch {
      companyName = null;
    }
  }
  if (lead.contact_id) {
    try {
      contactName = (await apiFetch<{ full_name: string }>(orgPath(`/contacts/${lead.contact_id}`))).full_name;
    } catch {
      contactName = null;
    }
  }
  return {
    ...lead,
    company_name: companyName,
    contact_name: contactName,
  };
}

export function decideApprovalRow(id: string, decision: "approve" | "reject", note: string) {
  return apiFetch<ApprovalRow>(orgPath(`/approvals/${id}/${decision}`), { method: "POST", body: JSON.stringify({ note: note.trim() || null }) });
}

export function executeApprovalRow(id: string) {
  return apiFetch<ApprovalRow>(orgPath(`/approvals/${id}/execute`), { method: "POST" });
}

export type WorkflowAction = { type: string; title?: string; note?: string; status?: string; priority?: string };
export type WorkflowGraph = {
  trigger: string;
  actions: WorkflowAction[];
  conditions?: { field: string; operator: string; value: string }[];
  otherwise_actions?: WorkflowAction[];
  interval_seconds?: number;
};
export type WorkflowRow = {
  id: string;
  name: string;
  slug: string;
  description: string | null;
  active: boolean;
  version: number;
  definition: WorkflowGraph;
  updated_at: string;
  archived_at: string | null;
  last_run_at: string | null;
};

export function workflowDefinition(name: string, trigger: string, intervalSeconds = 86400, branch?: { condition?: string; otherwiseTitle?: string }): WorkflowGraph {
  const mapped = trigger === "Schedule" ? "schedule" : trigger === "Status changed" ? "lead_status_changed" : trigger === "Record created" ? "lead_created" : "manual";
  const definition: WorkflowGraph = {
    trigger: mapped,
    actions: [
      { type: "require_approval", note: name.slice(0, 500) },
      { type: "create_task", title: name.slice(0, 200), priority: "normal" },
    ],
  };
  if (mapped === "schedule") definition.interval_seconds = intervalSeconds;
  if (mapped === "lead_status_changed") {
    definition.conditions = [{ field: "lead_status", operator: "equals", value: branch?.condition || "qualified" }];
    const otherwiseTitle = branch?.otherwiseTitle?.trim();
    if (otherwiseTitle) {
      definition.otherwise_actions = [
        { type: "require_approval", note: `Otherwise: ${name}`.slice(0, 500) },
        { type: "create_task", title: otherwiseTitle.slice(0, 200), priority: "normal" },
      ];
    }
  }
  return definition;
}

function workflowSlug(name: string): string {
  const base = name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 60);
  return `${base.length >= 3 ? base : "workflow"}-${crypto.randomUUID().slice(0, 8)}`;
}

export function createWorkflowRow(name: string, trigger: string, intervalSeconds = 86400, branch?: { condition?: string; otherwiseTitle?: string }) {
  return apiFetch<WorkflowRow>(orgPath("/workflow-definitions"), {
    method: "POST",
    body: JSON.stringify({ name, slug: workflowSlug(name), description: name, definition: workflowDefinition(name, trigger, intervalSeconds, branch) }),
  });
}

export function updateWorkflowRow(row: Pick<WorkflowRow, "id" | "slug" | "version">, name: string, trigger: string, intervalSeconds = 86400, branch?: { condition?: string; otherwiseTitle?: string }) {
  return apiFetch<WorkflowRow>(orgPath(`/workflow-definitions/${row.id}`), {
    method: "PATCH",
    body: JSON.stringify({
      name,
      slug: row.slug,
      description: name,
      definition: workflowDefinition(name, trigger, intervalSeconds, branch),
      expected_version: row.version,
    }),
  });
}

export function listWorkflows() {
  return apiFetch<WorkflowRow[]>(orgPath("/workflow-definitions"));
}

export function workflowCommand(id: string, action: "activate" | "pause" | "duplicate") {
  return apiFetch(orgPath(`/workflow-definitions/${id}/${action}`), { method: "POST" });
}

export function startWorkflow(id: string, dryRun: boolean, context?: { leadId?: string; opportunityId?: string }) {
  return apiFetch<WorkflowRunDetail>(orgPath(`/workflow-definitions/${id}/runs`), {
    method: "POST",
    body: JSON.stringify({
      request_id: crypto.randomUUID(),
      dry_run: dryRun,
      lead_id: context?.leadId || null,
      opportunity_id: context?.opportunityId || null,
    }),
  });
}

export function reviewWorkflowRun(workflowId: string, runId: string, decision: "approve" | "reject") {
  return apiFetch(orgPath(`/workflow-definitions/${workflowId}/runs/${runId}/review`), {
    method: "POST",
    body: JSON.stringify({ decision }),
  });
}

export function listLeadChoices(status?: string) {
  const statusQuery = status ? `&status=${encodeURIComponent(status)}` : "";
  return apiFetch<Page<{ id: string; title: string; status: string }>>(orgPath(`/leads?page=1&page_size=100${statusQuery}`)).then((pageResult) => pageResult.items);
}

export type WorkflowRunDetail = {
  id: string;
  status: string;
  error: string | null;
  created_at: string;
  dry_run?: boolean;
  branch?: string | null;
  steps?: { type: string; status: string }[];
};

export function listWorkflowRunRows(id: string) {
  return apiFetch<WorkflowRunDetail[]>(orgPath(`/workflow-definitions/${id}/runs`));
}

export type RunRow = { id: string; inquiry_subject: string; status: string; started_at: string; finished_at: string | null; error_message: string | null };

export function listRuns() {
  return apiFetch<{ items: RunRow[] }>(orgPath("/agent-runs?page=1&scope=all")).then((pageResult) => pageResult.items);
}

export function resumeRun(id: string) {
  return apiFetch(orgPath(`/agent-runs/${id}/resume`), { method: "POST" });
}

export function getRun(id: string) {
  return apiFetch<{ run: RunRow; events: { step: string; status: string; error_message: string | null; created_at: string }[]; approvals: { id: string; status: string; action_type: string }[] }>(orgPath(`/agent-runs/${id}`));
}

export type LeadMetrics = {
  total: number;
  active: number;
  won: number;
  lost: number;
  unqualified: number;
  converted: number;
  unassigned_active?: number;
};

export type AnalyticsSnapshot = {
  companies_total: number;
  leads_total: number;
  lead_metrics: LeadMetrics;
  open_inquiries: number;
  inquiries_total: number;
  lead_status: { status: string; count: number }[];
  recent_interactions: { id: string; summary: string; created_at: string; kind: string }[];
  customer_activity?: { day: string; inquiries: number; interactions: number }[];
  lead_trend?: { day: string; count: number }[];
  conversion?: { won: number; denominator: number; rate: number | null };
  period?: { start: string; end: string };
  sales?: { opportunities_total: number; open_opportunities: number; tasks_completed?: number; tasks_overdue?: number; by_stage: { stage: string; count: number }[] };
  support?: { average_first_response_seconds: number | null; first_response_sample_size: number };
  approvals?: { pending: number };
  comparison?: Partial<Record<"leads_created" | "opportunities_created" | "conversations" | "opportunities_won", { current: number; previous: number; delta: number }>>;
  pipeline?: PipelineSnapshot;
  executions?: { period: ExecutionSummary; current_by_state: Record<string, number> };
};

export type PipelineSnapshot = {
  as_of: string;
  open: { currency: string; count: number; valued_count: number; value: number | null; weighted_count: number; weighted_value: number | null }[];
  by_stage: { stage: string; currency: string; count: number; value: number | null; terminal: boolean }[];
};

export type ExecutionSummary = {
  studio_included: boolean;
  total: number;
  by_state: Record<string, number>;
  by_source: { source: string; total: number; succeeded: number; failed: number; needs_attention: number; waiting: number }[];
  success_rate: number | null;
  completed_sample: number;
  durations: { sample: number; median_seconds: number | null; average_seconds: number | null };
  trend: { day: string; succeeded: number; failed: number; needs_attention: number; other: number }[];
};

export type AnalyticsRange = { start: string; end: string };

export function analyticsQuery(period: string, channel: string, ownerId = "", range?: AnalyticsRange): URLSearchParams {
  const query = new URLSearchParams({ scope: "all", period });
  if (period === "custom" && range) {
    query.set("start_date", range.start);
    query.set("end_date", range.end);
  }
  if (channel && channel !== "all") query.set("channel", channel);
  if (ownerId) query.set("owner_user_id", ownerId);
  return query;
}

export function loadAnalytics(period: string, channel: string, ownerId = "", range?: AnalyticsRange) {
  return apiFetch<AnalyticsSnapshot>(orgPath(`/analytics?${analyticsQuery(period, channel, ownerId, range).toString()}`));
}

export async function exportAnalytics(period: string, channel: string, report: string, ownerId = "", range?: AnalyticsRange): Promise<void> {
  const query = analyticsQuery(period, channel, ownerId, range);
  query.set("report", report);
  const response = await fetch(orgPath(`/analytics/export?${query.toString()}`), { credentials: "include", cache: "no-store" });
  if (!response.ok) {
    const payload = (await response.json().catch(() => null)) as { error?: { message?: string } } | null;
    throw new ApiError(response.status, "export_failed", payload?.error?.message ?? "The report was not exported.");
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${report}.csv`;
  link.click();
  URL.revokeObjectURL(url);
}

export type CampaignRow = { id: string; name: string; status: string; subject: string | null; body: string | null; updated_at: string; delivery_mode: string; segment_id: string | null; scheduled_at?: string | null };

export function listCampaignRows() {
  return apiFetch<CampaignRow[]>(orgPath("/campaigns"));
}

export function createCampaignRow(body: { name: string; subject: string; body: string; segment_id: string | null }) {
  return apiFetch<CampaignRow>(orgPath("/campaigns"), { method: "POST", body: JSON.stringify({ ...body, channel: "email" }) });
}

export function updateCampaignRow(id: string, body: { name: string; subject: string | null; body: string | null; segment_id: string | null }) {
  return apiFetch<CampaignRow>(orgPath(`/campaigns/${id}`), { method: "PATCH", body: JSON.stringify(body) });
}

export function previewCampaignRow(id: string) {
  return apiFetch<{ eligible: number; suppressed: number; missing_consent: number; matching_contacts: number }>(orgPath(`/campaigns/${id}/recipients/preview`), { method: "POST" });
}

export function campaignTransport() {
  return apiFetch<{ mode: string; ready: boolean; detail: string | null }>(orgPath("/campaign-transport"));
}

export function scheduleCampaignSandbox(id: string) {
  return apiFetch(orgPath(`/campaigns/${id}/schedule`), { method: "POST", body: JSON.stringify({ scheduled_at: null, delivery_mode: "sandbox" }) });
}

export function cancelCampaignRow(id: string) {
  return apiFetch<CampaignRow>(orgPath(`/campaigns/${id}/cancel`), { method: "POST" });
}

export type SegmentRow = { id: string; name: string; preview?: { contacts: number; leads: number } };

export function listSegments() {
  return apiFetch<SegmentRow[]>(orgPath("/segments"));
}

export function listCampaignDeliveries(id: string) {
  return apiFetch<{ id: string; email: string; status: string }[]>(orgPath(`/campaigns/${id}/deliveries?offset=0`));
}

export type IntegrationRow = {
  integration_type: string;
  provider: string;
  status: string;
  verified_at: string | null;
  verification_detail: string | null;
  has_credentials: boolean;
  credential_version: number;
  last_inbound_at?: string | null;
  config?: Record<string, unknown>;
};

export type ProviderStatusSnapshot = {
  llm_provider: string;
  llm_model: string;
  llm_ready: boolean;
  llm_detail: string;
  embedding_provider: string;
  embedding_model: string;
  embedding_dimensions: number;
  embedding_ready: boolean;
  embedding_detail: string;
  incompatible_documents: number;
};

export type CalendarConnection = {
  available: boolean;
  connected: boolean;
  calendar_name: string | null;
  connection_error: string | null;
};

export function listIntegrationRows() {
  return apiFetch<IntegrationRow[]>(orgPath("/integration-configs"));
}

export function verifyIntegrationRow(type: string) {
  return apiFetch<{ verified: boolean; detail: string; integration?: IntegrationRow | null }>(
    orgPath(`/integration-configs/${type}/verify`),
    { method: "POST" },
  );
}

export function saveIntegrationRow(
  type: string,
  body: {
    provider: string;
    config: Record<string, unknown>;
    credentials?: string;
    expected_version?: number;
    merge_email_credentials?: boolean;
  },
) {
  const payload: Record<string, unknown> = { provider: body.provider, config: body.config };
  if (body.credentials) payload.credentials = body.credentials;
  if (body.expected_version) payload.expected_version = body.expected_version;
  if (body.merge_email_credentials) payload.merge_email_credentials = true;
  return apiFetch<IntegrationRow>(orgPath(`/integration-configs/${type}`), { method: "PUT", body: JSON.stringify(payload) });
}

export function setIntegrationEnabled(type: string, enabled: boolean, version: number) {
  return apiFetch<IntegrationRow>(orgPath(`/integration-configs/${type}/${enabled ? "enable" : "disable"}`), {
    method: "POST",
    body: JSON.stringify({ expected_version: version }),
  });
}

export function revokeIntegrationCredentials(type: string, version: number) {
  return apiFetch<IntegrationRow>(orgPath(`/integration-configs/${type}/revoke`), {
    method: "POST",
    body: JSON.stringify({ expected_version: version }),
  });
}

export function loadCalendarConnection() {
  return apiFetch<CalendarConnection>(orgPath("/calendar/google"));
}

export function connectGoogleCalendar() {
  return apiFetch<{ url: string }>(orgPath("/calendar/google/connect"), { method: "POST" });
}

export function disconnectGoogleCalendar() {
  return apiFetch<{ grant_revoked: boolean }>(orgPath("/calendar/google/disconnect"), { method: "POST" });
}

export type WebhookKeyStatus = {
  id: string;
  created_at: string;
  rotated_at: string | null;
  revoked_at: string | null;
  last_accepted_at: string | null;
  n8n_configured?: boolean;
  n8n_reachable?: boolean | null;
  n8n_runtime_detail?: string | null;
} | null;

export function webhookKeyStatus() {
  return apiFetch<WebhookKeyStatus>(orgPath("/integrations/webhook-keys"));
}

export function issueWebhookKey(rotate: boolean) {
  return apiFetch<{ id: string; secret: string }>(orgPath(`/integrations/webhook-keys${rotate ? "/rotate" : ""}`), { method: "POST" });
}

export function revokeWebhookKey() {
  return apiFetch<void>(orgPath("/integrations/webhook-keys/revoke"), { method: "POST" });
}

export type BillingUsage = { consumed: number; reserved: number; limit: number; remaining: number };
export type BillingPlan = { code: string; name: string; entitlements: Record<string, number | string> };
export type BillingSnapshot = {
  mode: "sandbox" | "stripe";
  pending_checkout: boolean;
  checkout_available: boolean;
  portal_available: boolean;
  attention: string | null;
  subscription: {
    plan_code: string;
    entitled_plan_code: string;
    status: string;
    provider: string;
    billing_interval: string;
    cancels_at_period_end: boolean;
    scheduled_plan_code: string | null;
    scheduled_billing_interval: string | null;
    scheduled_change_at: string | null;
    current_period_start: string | null;
    current_period_end: string | null;
    usage_period_start: string | null;
    usage_period_end: string | null;
  };
  usage: Record<string, number>;
  usage_breakdown: Record<string, BillingUsage>;
  plan: Record<string, number | string>;
  features: Record<string, boolean>;
  metering: { period_policy: string; resources: Record<string, string> };
};

export function loadBilling() {
  return apiFetch<BillingSnapshot>(orgPath("/billing"));
}

export function loadBillingPlans() {
  return apiFetch<BillingPlan[]>(orgPath("/billing/plans"));
}

export function checkoutBilling(planCode: string, billingInterval: "monthly" | "yearly" = "monthly") {
  return apiFetch<{ mode: string; checkout_url?: string; status: string }>(orgPath("/billing/checkout"), {
    method: "POST",
    body: JSON.stringify({ plan_code: planCode, billing_interval: billingInterval }),
  });
}

export function openBillingPortal() {
  return apiFetch<{ portal_url: string }>(orgPath("/billing/portal"), { method: "POST" });
}

export function cancelBilling() {
  return apiFetch<{ mode: string; status: string; cancels_at_period_end: boolean; scheduled_change_at: string | null }>(orgPath("/billing/cancel"), { method: "POST" });
}

export function resumeBilling() {
  return apiFetch<{ mode: string; status: string; cancels_at_period_end: boolean; scheduled_change_at: string | null }>(orgPath("/billing/resume"), { method: "POST" });
}

export type Diagnostics = {
  platform_visible?: boolean;
  workers: { id: string; kind: string; status: string; generation?: string; heartbeat_at?: string; last_success_at?: string | null; last_error_code: string | null; processed_count: number }[];
  executions?: {
    studio_included: boolean;
    by_state: Record<string, number>;
    problems_total: number;
    recent_problems: { id: string; source: string; title: string; state: string; started_at: string; failure_code: string | null; failure_message: string | null }[];
  };
  activity?: {
    knowledge: { ready: number; indexing: number; failed: number };
    approvals?: { pending: number; delayed: number; oldest_pending_hours: number | null };
    delivery?: { sent: number; failed: number; needs_attention: number };
    assistant: { status: string; recent_replies?: number; recent_errors: number; last_error_code: string | null };
    integrations: { type: string; provider: string; status: string; health?: string; verified_at?: string | null }[];
    connection_incidents?: { provider: string; operation: string; error_code: string | null; at: string }[];
  };
};

export function loadDiagnostics() {
  return apiFetch<Diagnostics>(orgPath("/diagnostics?scope=all"));
}

export function loadTeam() {
  return apiFetch<Member[]>(orgPath("/members"));
}

export function loadInvitations() {
  return apiFetch<{ id: string; email: string; role: string; accepted_at: string | null; revoked_at: string | null }[]>(orgPath("/invitations"));
}

export function inviteMember(email: string) {
  return apiFetch<{ id: string; email: string; token: string }>(orgPath("/invitations"), { method: "POST", body: JSON.stringify({ email }) });
}

export function revokeInvitation(id: string) {
  return apiFetch(orgPath(`/invitations/${id}/revoke`), { method: "POST" });
}

export function loadWorkspaceAdministration() {
  return apiFetch<{
    lifecycle_status: string;
    suspension_reason: string | null;
    subscription: { plan_code: string; entitled_plan_code: string; scheduled_plan_code: string | null; cancels_at_period_end: boolean };
    usage: Record<string, number>;
    restrictions: string[];
    integrations: { type: string; provider: string; status: string }[];
    audit: { id: string; action: string; created_at: string }[];
    permanent_deletion_supported: boolean;
  }>(orgPath("/administration"));
}

export type PlatformOverview = {
  registered_accounts: number;
  verified_accounts: number;
  organization_count: number;
  active_organizations: number;
  suspended_organizations: number;
  membership_count: number;
  subscription_distribution: Record<string, number>;
  entitled_plan_distribution: Record<string, number>;
  active_workflow_definitions: number;
  recent_workflow_runs: number;
  failed_workflow_runs: number;
  pending_approvals: number;
  metered_ai_requests: number;
  sandbox_recurring_value_note: string;
};

export type PlatformOrganization = {
  id: string;
  name: string;
  slug: string;
  created_at: string;
  lifecycle_status: string;
  plan_code: string;
  entitled_plan_code: string;
  seats: number;
  usage: Record<string, number>;
  last_admin_activity_at: string | null;
  suspension_reason?: string | null;
  restrictions?: string[];
  diagnostics?: string[];
};

export function loadPlatformOverview() {
  return apiFetch<PlatformOverview>("/api/v1/platform/overview");
}

export function loadPlatformOrganizations(query = "") {
  return apiFetch<{ items: PlatformOrganization[]; total: number }>(`/api/v1/platform/organizations?q=${encodeURIComponent(query)}&limit=20&offset=0`);
}

export function loadPlatformOrganization(id: string) {
  return apiFetch<PlatformOrganization>(`/api/v1/platform/organizations/${id}`);
}

export function loadPlatformHealth() {
  return apiFetch<{ components: { name: string; state: string; detail: string }[] }>("/api/v1/platform/health");
}

export function loadPlatformEvents() {
  return apiFetch<{ id: string; action: string; reason: string; organization_id: string | null; created_at: string; outcome: string }[]>("/api/v1/platform/events");
}

export function suspendPlatformOrganization(id: string, reason: string) {
  return apiFetch<PlatformOrganization>(`/api/v1/platform/organizations/${id}/suspend`, { method: "POST", body: JSON.stringify({ reason }) });
}

export function restorePlatformOrganization(id: string, reason: string) {
  return apiFetch<PlatformOrganization>(`/api/v1/platform/organizations/${id}/restore`, { method: "POST", body: JSON.stringify({ reason }) });
}

export function createFollowUp(title: string, description: string) {
  return apiFetch<{ id: string; title: string; status: string }>(orgPath("/workflow-tasks"), {
    method: "POST",
    body: JSON.stringify({ title, description }),
  });
}

export type SearchHit = { id: string; label: string; kind: "Companies" | "Contacts" | "Leads" };

export async function searchRecords(query: string): Promise<SearchHit[]> {
  const q = encodeURIComponent(query);
  const [companies, contacts, leads] = await Promise.all([
    apiFetch<Page<{ id: string; name: string }>>(orgPath(`/companies?q=${q}&page=1&page_size=5`)),
    apiFetch<Page<{ id: string; full_name: string }>>(orgPath(`/contacts?q=${q}&page=1&page_size=5`)),
    apiFetch<Page<{ id: string; title: string }>>(orgPath(`/leads?q=${q}&page=1&page_size=5`)),
  ]);
  return [
    ...companies.items.map((item) => ({ id: item.id, label: item.name, kind: "Companies" as const })),
    ...contacts.items.map((item) => ({ id: item.id, label: item.full_name, kind: "Contacts" as const })),
    ...leads.items.map((item) => ({ id: item.id, label: item.title, kind: "Leads" as const })),
  ];
}

export type LeadPredictionResult = {
  id: string;
  label: string;
  probability: number;
  confidence: number | null;
  synthetic: boolean;
  model_version: string;
  notice: string;
  explanation: string;
};

export function getLeadPrediction(id: string) {
  return apiFetch<LeadPredictionResult>(orgPath(`/leads/${id}/predictions`));
}

export function createLeadPrediction(id: string) {
  return apiFetch<LeadPredictionResult>(orgPath(`/leads/${id}/predictions`), { method: "POST" });
}

export function changeMemberRole(membershipId: string, role: "admin" | "staff") {
  return apiFetch(orgPath(`/members/${membershipId}`), { method: "PATCH", body: JSON.stringify({ role }) });
}

export function removeTeamMember(membershipId: string) {
  return apiFetch(orgPath(`/members/${membershipId}`), { method: "DELETE" });
}

export function renameOrganization(name: string) {
  return apiFetch(orgPath(""), { method: "PATCH", body: JSON.stringify({ name }) });
}

export function loadOnboardingProgress() {
  return apiFetch<Record<string, boolean>>(orgPath("/onboarding/progress"));
}

export function loadProviderStatus() {
  return apiFetch<ProviderStatusSnapshot>(orgPath("/provider-status"));
}

export function changePassword(currentPassword: string, newPassword: string) {
  return apiFetch("/api/v1/auth/password", { method: "POST", body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }) });
}

export function resendInvitation(id: string) {
  return apiFetch<{ token: string }>(orgPath(`/invitations/${id}/resend`), { method: "POST" });
}

export function leaveOrganization() {
  return apiFetch(orgPath("/leave"), { method: "POST" });
}

export function loadOnboarding() {
  return apiFetch<{
    setup: {
      business_description: string | null;
      industry: string | null;
      timezone: string;
      language: string;
      team_size_range: string | null;
      locale: string;
      default_currency: string;
      goals: string[];
      completed: boolean;
    };
    organization: { name: string };
  }>(orgPath("/onboarding"));
}

export function saveOnboarding(body: {
  name?: string;
  business_description?: string;
  industry?: string;
  timezone?: string;
  team_size_range?: string;
  locale?: string;
  default_currency?: string;
  goals?: string[];
  completed?: boolean;
}) {
  return apiFetch(orgPath("/onboarding"), { method: "PATCH", body: JSON.stringify(body) });
}

export type NewOrganizationRequest = {
  name: string;
  industry: string;
  team_size_range: "1-5" | "6-20" | "21-50" | "51-200" | "201+";
  timezone: string;
  locale: string;
  default_currency: string;
  business_description?: string;
  goals: string[];
  industry_pack_id?: "general-business" | "professional-services" | "real-estate" | "digital-agency";
};

export type IndustryPack = {
  id: string;
  version: string;
  name: string;
  description: string;
  supported_industry: string;
  pipeline: { key: string; label: string; position: number }[];
  fields: { key: string; entity_type: string; label: string; field_type: string; native?: boolean; options?: string[] }[];
  automation_templates: string[];
  dashboard_metrics: { key: string; label: string; calculation: string; window: string; missing_data: string }[];
  knowledge_guidance: string[];
  onboarding_checklist: string[];
  terminology: Record<string, string>;
  limitations: string[];
};

export type CrmFieldDefinition = {
  id: string;
  entity_type: string;
  key: string;
  label: string;
  field_type: string;
  required: boolean;
  options: string[];
  display_order: number;
  pack_id: string | null;
};

export type WorkspaceIndustry = {
  pack: IndustryPack;
  state: { pack_id: string; pack_version: string; applied_at: string } | null;
  fields: CrmFieldDefinition[];
  metrics: { pack_id: string; definitions: IndustryPack["dashboard_metrics"]; values: Record<string, unknown>; note: string };
  history: { id: string; action: string; pack_id: string; outcome: string; created_at: string }[];
};

export function listIndustryCatalog() {
  return apiFetch<{ items: IndustryPack[] }>("/api/v1/industry/catalog");
}

export function loadWorkspaceIndustry() {
  return apiFetch<WorkspaceIndustry>(orgPath("/industry"));
}

export function previewIndustryPack(packId: string, version?: string) {
  return apiFetch<{ pack: IndustryPack; conflicts: { code: string; message: string }[]; idempotent: boolean }>(
    orgPath("/industry/preview"),
    { method: "POST", body: JSON.stringify({ pack_id: packId, version }) },
  );
}

export function applyIndustryPack(packId: string, version?: string) {
  return apiFetch<WorkspaceIndustry>(orgPath("/industry/apply"), {
    method: "POST",
    body: JSON.stringify({ pack_id: packId, version }),
  });
}

export function listCrmFieldDefinitions(entityType?: "lead" | "opportunity" | "company") {
  const query = entityType ? `?entity_type=${entityType}` : "";
  return apiFetch<{ items: CrmFieldDefinition[] }>(orgPath(`/crm-fields${query}`));
}

export function loadCrmFieldValues(entityType: "lead" | "opportunity" | "company", entityId: string) {
  return apiFetch<{ values: Record<string, unknown> }>(orgPath(`/${entityType}/${entityId}/fields`));
}

export function saveCrmFieldValues(entityType: "lead" | "opportunity" | "company", entityId: string, values: Record<string, unknown>) {
  return apiFetch<{ values: Record<string, unknown> }>(orgPath(`/${entityType}/${entityId}/fields`), {
    method: "PUT",
    body: JSON.stringify({ values }),
  });
}

export function createOrganization(body: NewOrganizationRequest, idempotencyKey: string) {
  return apiFetch<{
    organization: { id: string; name: string; slug: string; role: "admin" | "staff" };
    onboarding: Record<string, unknown>;
  }>("/api/v1/organizations", {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(body),
  });
}

export type InsightSeverity = "low" | "medium" | "high" | "critical";
export type InsightState = "active" | "acknowledged" | "dismissed" | "resolved";
export type InsightCategory = "sales" | "customer" | "operations";

export type IntelligenceInsight = {
  id: string;
  organization_id: string;
  detector_id: string;
  category: InsightCategory;
  severity: InsightSeverity;
  title: string;
  description: string;
  evidence: { record_type: string; record_id: string; fields: Record<string, unknown> }[];
  affected_entities: { type: string; id: string | null; label: string }[];
  affected_record_count: number;
  metrics: Record<string, unknown>;
  currency: string | null;
  detector_version: string;
  first_detected_at: string;
  last_observed_at: string;
  lifecycle_state: InsightState;
  deduplication_key: string;
  suggested_investigation: string;
  proposal_type: string | null;
  acknowledged_by: string | null;
  acknowledged_at: string | null;
  dismissed_by: string | null;
  dismissed_at: string | null;
  resolution_reason: string | null;
  resolved_at: string | null;
  created_at: string;
  updated_at: string;
};

export type InsightEntity = {
  type: string;
  id: string | null;
  label: string;
  /** Checked by the server inside the workspace. False when deleted, archived or unknown. */
  available: boolean;
  current_status: string | null;
};

export type SeverityBasis = {
  rule: string;
  severity: InsightSeverity;
  base_severity: InsightSeverity;
  inputs: Record<string, unknown>;
  adjustments: string[];
  summary: string;
  escalates_when: string;
  deescalates_when: string;
};

export type InsightRule = {
  label: string;
  condition: string;
  why_it_matters: string;
  eligible: string;
  excluded: string;
  time_semantics: string;
  evidence: string;
  resolution: string;
  identity: string;
  limitation: string;
  record_limit: number;
  thresholds: { key: string; label: string; unit: string; value: number | string; default: number | string }[];
};

export type IntelligenceDetail = IntelligenceInsight & {
  lifecycle_events: { id: string; event_type: string; actor_user_id: string | null; detail: Record<string, unknown>; created_at: string }[];
  rule: InsightRule | null;
  severity_basis: SeverityBasis | null;
  entities: InsightEntity[];
  recurrence_count: number;
};

export type InsightFacets = Record<"state" | "severity" | "category" | "detector", Record<string, number>>;
export type IntelligencePage = {
  page: number;
  page_size: number;
  total: number;
  items: IntelligenceInsight[];
  facets: InsightFacets;
  last_run?: { status: string; trigger: string; started_at: string; finished_at: string | null } | null;
};
export type Investigation = { insight_id: string; question: string; current_state: Record<string, unknown>; evidence: IntelligenceInsight["evidence"] };
export type InsightProposal = { insight_id: string; supported: boolean; kind?: string; title?: string; summary: string; payload: Record<string, unknown> };

export type InsightQuery = {
  states?: InsightState[];
  categories?: InsightCategory[];
  severities?: InsightSeverity[];
  detectors?: string[];
  q?: string;
  sort?: "priority" | "recent" | "oldest";
  page?: number;
  pageSize?: number;
};

export function insightSearchParams(query: InsightQuery): URLSearchParams {
  const params = new URLSearchParams({ page: String(query.page ?? 1), page_size: String(query.pageSize ?? 20), sort: query.sort ?? "priority" });
  for (const value of query.states ?? ["active"]) params.append("state", value);
  for (const value of query.categories ?? []) params.append("category", value);
  for (const value of query.severities ?? []) params.append("severity", value);
  for (const value of query.detectors ?? []) params.append("detector_id", value);
  if (query.q?.trim()) params.set("q", query.q.trim());
  return params;
}

export function loadInsights(query: InsightQuery = {}, signal?: AbortSignal) {
  return apiFetch<IntelligencePage>(orgPath(`/insights?${insightSearchParams(query).toString()}`), { signal });
}

export function loadInsight(id: string, signal?: AbortSignal) {
  return apiFetch<IntelligenceDetail>(orgPath(`/insights/${id}`), { signal });
}

export type DetectionRunResult = {
  id: string;
  status: string;
  created_insights: number;
  updated_insights: number;
  resolved_insights: number;
  evaluated_records: number;
  coverage: { detector_id: string; qualifying: number; evaluated: number; truncated: boolean; enabled: boolean }[];
};

export function refreshInsights() {
  return apiFetch<DetectionRunResult>(orgPath("/insights/refresh"), { method: "POST" });
}

export type DetectorCoverage = {
  record_limit: number;
  partial: boolean;
  last_run_at: string | null;
  last_run_trigger: string | null;
  detectors: { detector_id: string; label: string; category: InsightCategory; enabled: boolean; qualifying: number; limit: number; truncated: boolean; recorded: number; limitation: string | null }[];
};

export function loadInsightCoverage(signal?: AbortSignal) {
  return apiFetch<DetectorCoverage>(orgPath("/insights/coverage"), { signal });
}

export type InsightConfigField = {
  key: string;
  label: string;
  description: string;
  unit: string;
  default: number | string;
  value: number | string;
  minimum: number | null;
  maximum: number | null;
  choices: string[];
  detectors: string[];
};

export type InsightConfig = {
  settings: Record<string, number | string>;
  fields: InsightConfigField[];
  detectors: { id: string; label: string; category: InsightCategory; enabled: boolean }[];
  editable: boolean;
  required_role: string;
  effect: string;
};

export function loadInsightConfig(signal?: AbortSignal) {
  return apiFetch<InsightConfig>(orgPath("/insight-config"), { signal });
}

export function saveInsightConfig(values: Record<string, number | string>) {
  return apiFetch<InsightConfig>(orgPath("/insight-config"), { method: "PATCH", body: JSON.stringify(values) });
}

export function transitionInsight(id: string, action: "acknowledge" | "dismiss") {
  return apiFetch<IntelligenceInsight>(orgPath(`/insights/${id}/${action}`), { method: "POST" });
}

export function investigateInsight(id: string) {
  return apiFetch<Investigation>(orgPath(`/insights/${id}/investigate`), { method: "POST" });
}

export function prepareInsightProposal(id: string) {
  return apiFetch<InsightProposal>(orgPath(`/insights/${id}/proposal`), { method: "POST" });
}

export type InsightDetectorInfo = {
  id: string;
  purpose: string;
  category: InsightCategory;
  label: string;
  version: string;
  required_permission: string;
  rule: InsightRule;
};

export function loadInsightDetectors(signal?: AbortSignal) {
  return apiFetch<InsightDetectorInfo[]>(orgPath("/insight-detectors"), { signal });
}
