// Typed record references the Assistant accepts. The server validates every reference under the
// caller's organization; this module only describes what to send and how to label it. It never
// resolves names or ids on the client.

export type ContextKind = "company" | "contact" | "lead" | "opportunity" | "inquiry" | "inbox_conversation";

export type ContextAttachment = { type: ContextKind; id: string; label: string };

export type LaunchOrigin = { workspace: "CRM" | "Inbox" | "Intelligence"; description: string; section?: string; recordId?: string };

export type AssistantLaunch = {
  nonce: number;
  refs: ContextAttachment[];
  prompt: string;
  origin: LaunchOrigin | null;
};

export const CONTEXT_KIND_LABEL: Record<ContextKind, string> = {
  company: "Company",
  contact: "Contact",
  lead: "Lead",
  opportunity: "Opportunity",
  inquiry: "Inquiry",
  inbox_conversation: "Inbox conversation",
};

const CRM_KIND: Record<string, ContextKind | undefined> = {
  Companies: "company",
  Contacts: "contact",
  Leads: "lead",
  Opportunities: "opportunity",
  "Customer inquiries": "inquiry",
};

export const CONTEXT_ACTION: Record<ContextKind, { label: string; prompt: string }> = {
  company: {
    label: "Investigate this company",
    prompt: "Summarize this company: the relationship, status and open work.",
  },
  contact: {
    label: "Summarize this customer relationship",
    prompt: "Summarize this customer relationship and status.",
  },
  lead: {
    label: "Identify relevant knowledge and next steps",
    prompt: "Summarize this lead and identify the relevant requirements.",
  },
  opportunity: {
    label: "Analyze this opportunity",
    prompt: "Summarize this opportunity: status and what is missing.",
  },
  inquiry: {
    label: "Investigate this inquiry",
    prompt: "Summarize this inquiry and identify the relevant requirements.",
  },
  inbox_conversation: {
    label: "Investigate this conversation",
    prompt: "Summarize this conversation: status and what the customer needs.",
  },
};

/** The context kind a CRM section maps to, or null for sections the Assistant cannot reference. */
export function contextKindForSection(section: string): ContextKind | null {
  return CRM_KIND[section] ?? null;
}

export function buildLaunch(
  nonce: number,
  ref: ContextAttachment,
  origin: LaunchOrigin,
): AssistantLaunch {
  return { nonce, refs: [ref], prompt: CONTEXT_ACTION[ref.type].prompt, origin };
}

/** Wire format: only the type and id leave the browser. */
export function contextPayload(refs: ContextAttachment[]): { type: ContextKind; id: string }[] {
  return refs.map(({ type, id }) => ({ type, id }));
}

export function addAttachment(current: ContextAttachment[], next: ContextAttachment, limit = 5): ContextAttachment[] {
  if (current.some((item) => item.type === next.type && item.id === next.id)) return current;
  return [...current, next].slice(0, limit);
}
