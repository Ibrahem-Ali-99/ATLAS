// Pure Inbox model: query contract, labels, thread grouping, composer rules and draft storage.
// Relative imports only so it can run under `node --test`.
import type { EntityRef } from "./crmQuery.ts";

export type InboxChannel = "email" | "whatsapp" | "webchat";
export type InboxStatus = "open" | "pending" | "resolved";
export type AssignedFilter = "all" | "mine" | "unassigned" | "assigned";

export type InboxFilters = {
  assigned: AssignedFilter;
  channel: "all" | InboxChannel;
  status: "all" | InboxStatus;
  unread: boolean;
  archived: boolean;
  company: EntityRef | null;
};

export type InboxQuery = { search: string; filters: InboxFilters; sort: "recent" | "oldest"; page: number; pageSize: number };

export const DEFAULT_INBOX_PAGE_SIZE = 30;

export const defaultInboxFilters = (): InboxFilters => ({ assigned: "all", channel: "all", status: "all", unread: false, archived: false, company: null });
export const defaultInboxQuery = (): InboxQuery => ({ search: "", filters: defaultInboxFilters(), sort: "recent", page: 1, pageSize: DEFAULT_INBOX_PAGE_SIZE });

export const CHANNEL_LABEL: Record<InboxChannel, string> = { email: "Email", whatsapp: "WhatsApp", webchat: "Website chat" };
export const STATUS_LABEL: Record<InboxStatus, string> = { open: "Open", pending: "Pending", resolved: "Resolved" };

export function toDirectoryParams(query: InboxQuery): URLSearchParams {
  const params = new URLSearchParams();
  const { filters } = query;
  if (query.search.trim()) params.set("q", query.search.trim());
  if (filters.assigned !== "all") params.set("assigned", filters.assigned);
  if (filters.channel !== "all") params.set("channel", filters.channel);
  if (filters.status !== "all") params.set("status", filters.status);
  if (filters.unread) params.set("unread", "true");
  if (filters.archived) params.set("retention", "archived");
  if (filters.company) params.set("company_id", filters.company.id);
  if (query.sort !== "recent") params.set("sort", query.sort);
  params.set("page", String(query.page));
  params.set("page_size", String(query.pageSize));
  return params;
}

export type InboxChip = { key: keyof InboxFilters | "search"; label: string };

export function inboxChips(query: InboxQuery): InboxChip[] {
  const { filters } = query;
  const chips: InboxChip[] = [];
  if (query.search.trim()) chips.push({ key: "search", label: `“${query.search.trim()}”` });
  if (filters.assigned === "mine") chips.push({ key: "assigned", label: "Assigned to me" });
  else if (filters.assigned === "unassigned") chips.push({ key: "assigned", label: "Unassigned" });
  else if (filters.assigned === "assigned") chips.push({ key: "assigned", label: "Assigned" });
  if (filters.channel !== "all") chips.push({ key: "channel", label: CHANNEL_LABEL[filters.channel] });
  if (filters.status !== "all") chips.push({ key: "status", label: STATUS_LABEL[filters.status] });
  if (filters.unread) chips.push({ key: "unread", label: "Unread" });
  if (filters.archived) chips.push({ key: "archived", label: "Archived" });
  if (filters.company) chips.push({ key: "company", label: filters.company.label });
  return chips;
}

export function clearChip(query: InboxQuery, key: InboxChip["key"]): InboxQuery {
  if (key === "search") return { ...query, search: "", page: 1 };
  const base = defaultInboxFilters();
  return { ...query, filters: { ...query.filters, [key]: base[key] }, page: 1 };
}

// --- Thread presentation -------------------------------------------------------------

export type ThreadMessage = {
  id: string;
  sender: string;
  recipient: string;
  body: string;
  direction: "inbound" | "outbound";
  deliveryStatus: string;
  channel: string;
  createdAt: string;
};

const startOfDay = (date: Date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();

export function dayLabel(value: string, now: Date = new Date()): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  const diff = Math.round((startOfDay(now) - startOfDay(date)) / 86_400_000);
  if (diff === 0) return "Today";
  if (diff === 1) return "Yesterday";
  return date.toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", year: date.getFullYear() === now.getFullYear() ? undefined : "numeric" });
}

export type ThreadGroup = { key: string; label: string; messages: ThreadMessage[] };

/** Chronological order is enforced here (server order is only a tiebreak); separators follow calendar days. */
export function groupByDay(messages: ThreadMessage[], now: Date = new Date()): ThreadGroup[] {
  const ordered = messages
    .map((message, index) => ({ message, index }))
    .sort((a, b) => new Date(a.message.createdAt).getTime() - new Date(b.message.createdAt).getTime() || a.index - b.index)
    .map((item) => item.message);
  const groups: ThreadGroup[] = [];
  for (const message of ordered) {
    const date = new Date(message.createdAt);
    const key = Number.isNaN(date.getTime()) ? "unknown" : `${date.getFullYear()}-${date.getMonth()}-${date.getDate()}`;
    const last = groups[groups.length - 1];
    if (last && last.key === key) last.messages.push(message);
    else groups.push({ key, label: dayLabel(message.createdAt, now), messages: [message] });
  }
  return groups;
}

export type DeliveryView = { tone: "neutral" | "warning" | "danger" | "success"; label: string; detail?: string } | null;

/** Only states the backend actually stores are shown; no read receipts exist, so none are implied. */
export function deliveryView(message: Pick<ThreadMessage, "direction" | "deliveryStatus">, deliveryMode: string): DeliveryView {
  if (message.direction === "inbound") return null;
  switch (message.deliveryStatus) {
    case "draft": return { tone: "warning", label: "Draft", detail: "Saved, not sent" };
    case "failed": return { tone: "danger", label: "Delivery failed" };
    case "delivered": return { tone: "success", label: "Delivered" };
    case "accepted": return { tone: "neutral", label: "Accepted by provider" };
    case "sent": return deliveryMode === "live" ? { tone: "neutral", label: "Sent" } : { tone: "neutral", label: "Sent in sandbox", detail: "Recorded locally; no external message left ATLAS" };
    default: return { tone: "neutral", label: message.deliveryStatus.replaceAll("_", " ") };
  }
}

// --- Composer ------------------------------------------------------------------------

export type ThreadFacts = {
  channel: InboxChannel;
  archived: boolean;
  contactId: string | null;
  leadId: string | null;
  inquiryId: string | null;
  replyRecipient: string | null;
  replyUnavailable: string | null;
  deliveryMode: string;
};

export type ComposerPlan = {
  kind: "approval" | "direct" | "blocked";
  action: string;
  explain: string;
  blockers: { code: "archived" | "contact" | "address" | "lead" | "inquiry" | "channel"; text: string }[];
};

/** What pressing the send button truly does, decided from stored state only. */
export function composerPlan(facts: ThreadFacts): ComposerPlan {
  if (facts.channel === "webchat") {
    return {
      kind: facts.archived ? "blocked" : "direct",
      action: "Send in website chat",
      explain: "Delivered to the visitor in the website chat immediately. No approval is involved.",
      blockers: facts.archived ? [{ code: "archived", text: "Restore this conversation before replying." }] : [],
    };
  }
  const blockers: ComposerPlan["blockers"] = [];
  if (facts.archived) blockers.push({ code: "archived", text: "Restore this conversation before replying." });
  if (facts.replyUnavailable) blockers.push({ code: "channel", text: facts.replyUnavailable });
  if (!facts.contactId) blockers.push({ code: "contact", text: "Link a contact so the reply has a verified recipient." });
  else if (!facts.replyRecipient) blockers.push({ code: "address", text: facts.channel === "whatsapp" ? "The linked contact has no phone number." : "The linked contact has no email address." });
  if (!facts.leadId) blockers.push({ code: "lead", text: "Record the request as a CRM lead first." });
  else if (!facts.inquiryId) blockers.push({ code: "inquiry", text: "Record the customer inquiry before requesting approval." });
  const sandbox = facts.deliveryMode !== "live";
  return {
    kind: blockers.length ? "blocked" : "approval",
    action: "Request approval to send",
    explain: sandbox
      ? "This creates a pending approval for an administrator. Nothing is sent until it is approved, and delivery is sandbox-only: no real message leaves ATLAS."
      : "This creates a pending approval for an administrator. Nothing is sent until it is approved.",
    blockers,
  };
}

export const REPLY_LIMIT = 10_000;

export function validateReply(body: string): string | null {
  const trimmed = body.trim();
  if (!trimmed) return "Write a message first.";
  if (trimmed.length > REPLY_LIMIT) return `Messages are limited to ${REPLY_LIMIT.toLocaleString("en-US")} characters.`;
  return null;
}

// --- Drafts --------------------------------------------------------------------------

/** In-memory drafts keyed by workspace and conversation, so a draft can only reach its own thread. */
export function createDraftStore() {
  const drafts = new Map<string, string>();
  const key = (organizationId: string, conversationId: string) => `${organizationId}:${conversationId}`;
  return {
    get: (organizationId: string, conversationId: string) => drafts.get(key(organizationId, conversationId)) ?? "",
    set(organizationId: string, conversationId: string, value: string) {
      if (value) drafts.set(key(organizationId, conversationId), value);
      else drafts.delete(key(organizationId, conversationId));
    },
    clear: (organizationId: string, conversationId: string) => void drafts.delete(key(organizationId, conversationId)),
    size: () => drafts.size,
  };
}

export function initialsOf(name: string): string {
  const parts = name.replace(/@.*$/, "").split(/[\s._-]+/).filter(Boolean);
  if (!parts.length) return "?";
  return (parts.length === 1 ? parts[0].slice(0, 2) : `${parts[0][0]}${parts[parts.length - 1][0]}`).toUpperCase();
}
