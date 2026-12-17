// Pure presentation rules for Approvals: the backend state vocabulary, how each state reads,
// which typed destinations exist for a referenced record, and the wording of a decision. No
// application imports, so it is unit tested directly. The server decides what a person may
// do (`can_decide`, `can_execute`) and whether a record exists (`state`). Nothing here infers
// either from a role or from the absence of a field.

import type { CrmSection } from "./crmQuery.ts";
import type { ApprovalContext, ApprovalRecord, ApprovalRow } from "./resources.ts";

export type BadgeTone = "neutral" | "blue" | "green" | "amber" | "red";

/** The backend vocabulary, in the order a reviewer works through it. `expired` is derived by
 * the server: a pending request past its deadline. */
export const STATUSES = ["pending", "approved", "executing", "executed", "rejected", "expired", "failed", "needs_attention"] as const;

export const STATUS_LABEL: Record<string, string> = {
  pending: "Pending review",
  approved: "Approved, not executed",
  rejected: "Rejected",
  expired: "Expired",
  executing: "Executing",
  executed: "Executed",
  failed: "Failed",
  needs_attention: "Needs attention",
};

export const STATUS_SHORT: Record<string, string> = {
  pending: "Pending",
  approved: "Approved",
  rejected: "Rejected",
  expired: "Expired",
  executing: "Executing",
  executed: "Executed",
  failed: "Failed",
  needs_attention: "Needs attention",
};

export const STATUS_MEANING: Record<string, string> = {
  pending: "Waiting for an administrator's decision. Nothing has changed.",
  approved: "Approved. The action has not run yet; execution is a separate step.",
  rejected: "Rejected. Nothing was changed.",
  expired: "The review window closed before a decision. Nothing was changed.",
  executing: "The action is queued or in progress. No outcome is recorded yet.",
  executed: "The action ran and its result is recorded.",
  failed: "The action did not complete and will not run again.",
  needs_attention: "ATLAS cannot tell whether the action took effect, so it was not repeated.",
};

export function statusTone(status: string): BadgeTone {
  switch (status) {
    case "pending":
      return "amber";
    case "approved":
    case "executing":
      return "blue";
    case "executed":
      return "green";
    case "failed":
      return "red";
    case "needs_attention":
      return "amber";
    default:
      return "neutral";
  }
}

export const ORIGIN_LABEL: Record<string, string> = {
  agent: "Agent run or workflow",
  assistant: "Assistant proposal",
  inbox: "Inbox reply",
  calendar: "Calendar request",
  studio: "Automation Studio",
};

export const OPERATION_LABEL: Record<string, string> = {
  create_lead: "Create lead",
  update_lead: "Update lead",
  create_task: "Create follow-up task",
  assign_owner: "Assign lead owner",
  prepare_customer_response: "Send customer response",
  request_appointment: "Book appointment",
};

export function operationLabel(key: string): string {
  return OPERATION_LABEL[key] ?? key.replaceAll("_", " ").replace(/^\w/, (letter) => letter.toUpperCase());
}

export function readable(value: string): string {
  return value.replaceAll("_", " ").replace(/^\w/, (letter) => letter.toUpperCase());
}

export function formatWhen(value: string | null | undefined, now: number = Date.now()): string {
  if (!value) return "";
  const time = new Date(value).getTime();
  if (Number.isNaN(time)) return value;
  const date = new Date(time);
  const sameYear = date.getFullYear() === new Date(now).getFullYear();
  return date.toLocaleString("en-US", { month: "short", day: "numeric", ...(sameYear ? {} : { year: "numeric" }), hour: "numeric", minute: "2-digit" });
}

export function relativeAge(value: string | null | undefined, now: number = Date.now()): string {
  if (!value) return "";
  const diff = now - new Date(value).getTime();
  if (Number.isNaN(diff)) return "";
  const minutes = Math.round(diff / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.round(hours / 24);
  return `${days} d ago`;
}

/** How long a pending or approved request has left, or null when no deadline applies. */
export function deadlineText(status: string, expiresAt: string | null | undefined, now: number = Date.now()): string | null {
  if (!expiresAt || (status !== "pending" && status !== "approved")) return null;
  const remaining = new Date(expiresAt).getTime() - now;
  if (Number.isNaN(remaining)) return null;
  if (remaining <= 0) return "Deadline passed";
  const hours = Math.floor(remaining / 3600000);
  if (hours < 1) return `Expires in ${Math.max(1, Math.round(remaining / 60000))} min`;
  if (hours < 48) return `Expires in ${hours} h`;
  return `Expires in ${Math.floor(hours / 24)} d`;
}

/** Builds a minimal context for rows that carry none (the static demonstration's recordings).
 * It claims only what the stored row says. */
export function contextFor(row: ApprovalRow): ApprovalContext {
  if (row.context) return row.context;
  const payload = row.payload ?? {};
  const operation = typeof (payload as { operation?: unknown }).operation === "string" ? String((payload as { operation: string }).operation) : row.action_type;
  const fields = ["title", "subject", "body", "to", "recipient", "notes", "starts_at", "ends_at", "status"]
    .filter((key) => typeof payload[key] === "string" && String(payload[key]).trim())
    .map((key) => ({ key, label: readable(key), value: String(payload[key]), kind: key === "body" || key === "notes" ? ("longtext" as const) : key.endsWith("_at") ? ("datetime" as const) : ("text" as const) }));
  return {
    operation: operationLabel(operation),
    operation_key: operation,
    effective_status: row.status,
    state_label: STATUS_LABEL[row.status] ?? readable(row.status),
    expired: row.status === "expired",
    consequence: { kind: "internal_write", irreversible: false, summary: "Recorded demonstration request." },
    origin: { kind: "agent", label: "Recorded request", detail: null },
    requested_by_name: null,
    decided_by_name: null,
    records: [],
    fields,
    changes: [],
    drift: [],
    blockers: [],
    execution: { kind: "internal", attempts: null, intent_status: null, error_code: row.execution_error, error_reason: row.execution_error, executed_at: row.executed_at ?? null, result_records: [], recovery_available: false, guidance: null },
    can_decide: row.status === "pending",
    can_execute: false,
    justification: null,
    snapshot_note: "This recording carries no live record context.",
  };
}

export type RecordAction =
  | { kind: "crm"; label: string; section: CrmSection; id: string }
  | { kind: "inbox"; label: string; id: string }
  | { kind: "assistant"; label: string; id: string }
  | { kind: "navigate"; label: string; destination: "Agent Runs" | "Workflows" };

const CRM_SECTION: Record<string, CrmSection> = {
  company: "Companies",
  contact: "Contacts",
  lead: "Leads",
  opportunity: "Opportunities",
  inquiry: "Customer inquiries",
  task: "Tasks",
};

const OPEN_LABEL: Record<string, string> = {
  company: "Open company",
  contact: "Open contact",
  lead: "Open lead",
  opportunity: "Open opportunity",
  inquiry: "Open inquiry",
  task: "Open task",
};

/** The destination for a referenced record, or none. Only an available record is linked. Where
 * the destination cannot open the exact record, the label says what it opens instead. */
export function recordAction(record: ApprovalRecord): RecordAction | null {
  if (record.state !== "available") return null;
  const section = CRM_SECTION[record.type];
  if (section) return { kind: "crm", label: OPEN_LABEL[record.type] ?? "Open record", section, id: record.id };
  if (record.type === "inbox_conversation") return { kind: "inbox", label: "Open conversation", id: record.id };
  if (record.type === "assistant_conversation") return { kind: "assistant", label: "Open Assistant conversation", id: record.id };
  if (record.type === "agent_run") return { kind: "navigate", label: "Open Agent Runs (run list)", destination: "Agent Runs" };
  if (record.type === "studio_run") return { kind: "navigate", label: "Open Workflows (run list)", destination: "Workflows" };
  return null;
}

export const ROLE_LABEL: Record<string, string> = {
  company: "Company",
  contact: "Contact",
  lead: "Lead",
  opportunity: "Opportunity",
  inquiry: "Inquiry",
  conversation: "Inbox conversation",
  assistant_proposal: "Assistant proposal",
  agent_run: "Agent run",
  studio_run: "Automation run",
  result: "Result",
};

export function recordStateNote(record: ApprovalRecord): string | null {
  if (record.state === "archived") return "Archived since this was proposed";
  if (record.state === "unavailable") return "No longer available";
  return null;
}

export type DecisionCopy = { title: string; description: string; confirm: string; tone: "primary" | "danger" };

/** Action-specific confirmation language. Approving is never described as executing. */
export function decisionCopy(decision: "approve" | "reject", context: ApprovalContext): DecisionCopy {
  if (decision === "reject") {
    return { title: "Reject this request?", description: "Nothing will be changed or sent. The requester can see your reason.", confirm: "Reject request", tone: "danger" };
  }
  const key = context.operation_key;
  const studio = context.origin.kind === "studio";
  const tail = studio ? " The workflow resumes and applies it immediately." : " It does not run until you execute it.";
  if (key === "prepare_customer_response") {
    return {
      title: "Approve this message?",
      description: `You are approving the exact message shown, to the recipient shown. ${context.consequence.irreversible ? "A delivered message cannot be recalled." : ""}${tail}`.trim(),
      confirm: "Approve message",
      tone: "primary",
    };
  }
  if (key === "request_appointment") {
    return { title: "Approve this appointment?", description: `The booking is made only when you execute it.${studio ? tail : ""}`, confirm: "Approve appointment", tone: "primary" };
  }
  return { title: `Approve: ${context.operation.toLowerCase()}?`, description: `You are approving the exact change shown.${tail}`, confirm: "Approve request", tone: "primary" };
}

export function executeCopy(context: ApprovalContext): { label: string; description: string } {
  if (context.operation_key === "prepare_customer_response") {
    return { label: "Execute and deliver", description: context.consequence.summary };
  }
  if (context.operation_key === "request_appointment") return { label: "Execute and book", description: context.consequence.summary };
  return { label: "Execute approved action", description: context.consequence.summary };
}

export function emptyMessage(filtered: boolean, everAny: boolean): { title: string; body: string } {
  if (filtered) return { title: "No requests match", body: "Change or clear the filters to see other requests." };
  if (!everAny) return { title: "Nothing to review", body: "When an agent, workflow, the Assistant or the Inbox proposes an action, it waits here for an administrator." };
  return { title: "No requests", body: "There are no requests in this view." };
}

const TITLE_ROLES = ["lead", "contact", "company", "conversation"] as const;

/** One line naming the operation and what it targets, and one line of the most useful detail. */
export function rowSummary(context: ApprovalContext): { title: string; detail: string } {
  const target = TITLE_ROLES.map((role) => context.records.find((record) => record.role === role && record.state !== "unavailable")).find(Boolean);
  const title = target ? `${context.operation} · ${target.label}` : context.operation;
  const field = (key: string) => context.fields.find((item) => item.key === key)?.value ?? "";
  let detail = "";
  if (context.operation_key === "prepare_customer_response") {
    const to = field("recipient");
    const subject = field("subject");
    detail = [to && `To ${to}`, subject].filter(Boolean).join(" · ");
  } else if (context.operation_key === "request_appointment") {
    const starts = field("starts_at");
    detail = starts ? `Starts ${formatWhen(starts)}` : "";
  } else if (context.changes.length) {
    detail = context.changes.map((change) => `${change.label}: ${change.current ?? "unknown"} → ${change.proposed}`).join(" · ");
  } else {
    detail = field("title") || field("notes");
  }
  return { title, detail: detail || context.consequence.summary };
}

/** The next thing a reviewer can do, as shown in the directory. */
export function nextAction(context: ApprovalContext): string {
  if (context.can_decide) return "Review";
  if (context.can_execute) return "Execute";
  if (context.effective_status === "pending") return "Awaiting an administrator";
  if (context.effective_status === "approved") return context.blockers.length ? "Blocked" : "Awaiting execution";
  return "";
}
