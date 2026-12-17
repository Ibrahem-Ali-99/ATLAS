import { apiFetch } from "./client.ts";
import { toDirectoryParams, type InboxChannel, type InboxQuery, type InboxStatus, type ThreadMessage } from "./inboxModel.ts";
import { orgPath } from "./resources.ts";

export type DirectoryItem = {
  id: string;
  subject: string;
  channel: InboxChannel;
  status: InboxStatus;
  unread_count: number;
  contact_id: string | null;
  lead_id: string | null;
  assigned_to: string | null;
  assignee_name: string | null;
  archived_at: string | null;
  handoff_requested: boolean;
  updated_at: string;
  customer_name: string | null;
  company_id: string | null;
  company_name: string | null;
  preview: string | null;
  last_direction: string | null;
  last_message_at: string | null;
};

export type DirectorySummary = { active: number; unread: number; mine: number; unassigned: number; archived: number };
export type DirectoryPage = { items: DirectoryItem[]; total: number; page: number; page_size: number; summary: DirectorySummary };

export type PendingReply = { approval_id: string; body: string; recipient: string; subject: string; requested_by: string | null; requested_at: string };

export type ThreadDetail = {
  id: string;
  subject: string;
  channel: InboxChannel;
  status: InboxStatus;
  unread_count: number;
  updated_at: string;
  contact_id: string | null;
  lead_id: string | null;
  assigned_to: string | null;
  assignee_name: string | null;
  archived_at: string | null;
  handoff_requested: boolean;
  handoff_reason: string | null;
  customer: { name: string | null; email: string | null; phone: string | null; company_id: string | null; company_name: string | null; inquiry_id: string | null; inquiry_subject: string | null };
  reply_recipient: string | null;
  reply_unavailable: string | null;
  delivery_mode: string;
  whatsapp_service_window: { open: boolean; closes_at: string | null; provider: string } | null;
  pending_replies: PendingReply[];
  messages: ThreadMessage[];
};

type WireMessage = { id: string; sender: string; recipient: string; body: string; direction: string; delivery_status: string; channel: string; created_at: string };
type WireThread = Omit<ThreadDetail, "messages"> & { messages: WireMessage[] };

const showcase = () => process.env.NEXT_PUBLIC_SHOWCASE_MODE === "1";

export async function fetchDirectory(query: InboxQuery): Promise<DirectoryPage> {
  if (showcase()) return showcaseDirectory(query);
  return apiFetch<DirectoryPage>(orgPath(`/inbox/directory?${toDirectoryParams(query).toString()}`));
}

// The static demo only has the legacy list recording, so it is filtered locally with the same rules.
async function showcaseDirectory(query: InboxQuery): Promise<DirectoryPage> {
  const rows = await apiFetch<DirectoryItem[]>(orgPath("/inbox"));
  const { filters } = query;
  const term = query.search.trim().toLowerCase();
  const matches = rows.filter((row) =>
    (filters.archived ? row.archived_at : !row.archived_at) !== null &&
    (filters.assigned === "all" || (filters.assigned === "unassigned" ? !row.assigned_to : filters.assigned === "assigned" ? Boolean(row.assigned_to) : true)) &&
    (filters.channel === "all" || row.channel === filters.channel) &&
    (filters.status === "all" || row.status === filters.status) &&
    (!filters.unread || row.unread_count > 0) &&
    (!term || `${row.subject} ${row.customer_name ?? ""} ${row.company_name ?? ""} ${row.preview ?? ""}`.toLowerCase().includes(term)),
  );
  const start = (query.page - 1) * query.pageSize;
  const live = rows.filter((row) => !row.archived_at);
  return {
    items: matches.slice(start, start + query.pageSize),
    total: matches.length,
    page: query.page,
    page_size: query.pageSize,
    summary: { active: live.length, unread: live.filter((row) => row.unread_count > 0).length, mine: 0, unassigned: live.filter((row) => !row.assigned_to).length, archived: rows.length - live.length },
  };
}

export async function fetchThread(id: string): Promise<ThreadDetail> {
  const wire = await apiFetch<WireThread>(orgPath(`/inbox/${id}`));
  return {
    ...wire,
    pending_replies: wire.pending_replies ?? [],
    delivery_mode: wire.delivery_mode ?? "sandbox",
    messages: wire.messages.map((message) => ({
      id: message.id,
      sender: message.sender,
      recipient: message.recipient,
      body: message.body,
      direction: message.direction === "outbound" || message.direction === "out" ? "outbound" : "inbound",
      deliveryStatus: message.delivery_status,
      channel: message.channel,
      createdAt: message.created_at,
    })),
  };
}

const post = (path: string, body?: unknown) => apiFetch<Record<string, unknown>>(orgPath(path), { method: "POST", ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
const patch = (path: string, body?: unknown) => apiFetch<Record<string, unknown>>(orgPath(path), { method: "PATCH", ...(body === undefined ? {} : { body: JSON.stringify(body) }) });

/** Mark read only if nothing changed since the thread was loaded (server compares updated_at). */
export const markRead = (id: string, updatedAt: string) => patch(`/inbox/${id}/read`, { updated_at: updatedAt });
export const markUnread = (id: string) => patch(`/inbox/${id}/unread`);
export const archiveConversation = (id: string) => post(`/inbox/${id}/archive`);
export const restoreConversation = (id: string) => post(`/inbox/${id}/restore`);
export const assignConversation = (id: string, userId: string | null) => patch(`/inbox/${id}/assignment`, { user_id: userId });
export const setConversationStatus = (id: string, status: InboxStatus) => patch(`/inbox/${id}/status?status=${status}`);
export const takeOverConversation = (id: string) => post(`/inbox/${id}/takeover`);
export const linkContact = (id: string, contactId: string) => patch(`/inbox/${id}/contact`, { contact_id: contactId });
export const linkLead = (id: string, leadId: string) => patch(`/inbox/${id}/lead`, { lead_id: leadId });
export const createContactFor = (id: string, body: { full_name: string; email?: string; phone?: string }) => post(`/inbox/${id}/contact`, body);
export const recordIntake = (id: string, title: string) => post(`/inbox/${id}/crm-intake`, { title });

export async function requestReplyApproval(id: string, body: { recipient: string; subject: string; body: string }) {
  return (await post(`/inbox/${id}/submit-for-approval`, body)) as { approval_id: string; status: string; duplicate?: boolean };
}

export const sendWebchatMessage = (id: string, body: string, clientMessageId: string) => post(`/inbox/${id}/staff-message`, { body, client_message_id: clientMessageId });

export async function draftWithAssistant(id: string, instruction?: string) {
  return apiFetch<{ subject: string; body: string }>(orgPath(`/inbox/${id}/draft-with-ai`), { method: "POST", body: JSON.stringify(instruction ? { instruction } : {}) });
}

export async function createFollowUpTask(body: { title: string; description?: string; lead_id?: string | null; contact_id?: string | null; due_at?: string | null; priority?: string }) {
  const payload: Record<string, unknown> = { title: body.title, priority: body.priority ?? "normal" };
  if (body.description) payload.description = body.description;
  if (body.lead_id) payload.lead_id = body.lead_id;
  if (body.contact_id) payload.contact_id = body.contact_id;
  if (body.due_at) payload.due_at = body.due_at;
  return apiFetch<{ id: string }>(orgPath("/workflow-tasks"), { method: "POST", body: JSON.stringify(payload) });
}

export type TeamMember = { user_id: string; full_name: string; email: string };
export const fetchAssignees = () => apiFetch<TeamMember[]>(orgPath("/inbox/assignees"));
