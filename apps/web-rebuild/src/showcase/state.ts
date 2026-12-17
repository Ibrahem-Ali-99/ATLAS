import { clearShowcaseDiagnostics } from "./diagnostics.ts";
import type { ShowcaseResponse, ShowcaseSnapshot } from "./types.ts";

export type SimulatedAction = {
  at: string;
  summary: string;
};

type StoredMessage = { id: string; role: string; content: string } & Record<string, unknown>;
type StoredConversation = { id: string; title: string; updated_at: string; messages: StoredMessage[] };

export const READ_ONLY_CODE = "showcase_read_only";
export const READ_ONLY_MESSAGE = "This recorded demonstration cannot make that change. Nothing was saved.";

// Writes the app makes without the visitor asking for a change.
const QUIET_WRITES = [/\/inbox\/[^/]+\/read$/, /^\/api\/v1\/auth\/logout$/];

function cloneBody<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

export class ShowcaseState {
  private responses: Record<string, ShowcaseResponse>;
  readonly snapshot: ShowcaseSnapshot;
  readonly simulated: SimulatedAction[] = [];

  constructor(snapshot: ShowcaseSnapshot) {
    this.snapshot = snapshot;
    this.responses = cloneBody(snapshot.responses);
  }

  reset(): void {
    this.responses = cloneBody(this.snapshot.responses);
    this.simulated.length = 0;
  }

  note(summary: string): void {
    this.simulated.push({ at: new Date().toISOString(), summary });
  }

  get(method: string, path: string): ShowcaseResponse | undefined {
    const key = requestKey(method, path);
    return this.responses[key];
  }

  allResponses(): Record<string, ShowcaseResponse> {
    return this.responses;
  }

  private set(key: string, body: unknown, status = 200): void {
    this.responses[key] = { status, body };
  }

  applyMutation(method: string, path: string, bodyText?: string): ShowcaseResponse {
    const org = this.snapshot.organization_id;
    const approvalMatch = path.match(
      new RegExp(`/api/v1/organizations/${org}/approvals/([^/]+)/(approve|reject)$`),
    );
    if (approvalMatch && method === "POST") {
      const [, approvalId, decision] = approvalMatch;
      return this.simulateApprovalDecision(approvalId, decision === "approve", bodyText);
    }
    const base = path.split("?")[0] ?? path;
    if (method === "POST" && base === `/api/v1/organizations/${org}/conversations`) {
      return this.createConversation();
    }
    if (method !== "GET" && method !== "HEAD") {
      if (QUIET_WRITES.some((pattern) => pattern.test(base))) {
        return { status: 200, body: { marked: false } };
      }
      return { status: 409, body: { error: { code: READ_ONLY_CODE, message: READ_ONLY_MESSAGE } } };
    }
    const existing = this.get(method, path);
    if (existing) return existing;
    return { status: 404, body: { error: { code: "showcase_miss", message: "No recorded response." } } };
  }

  /** Keep a question and its reply, so reloading the thread shows them. Returns the stored reply. */
  appendTurn(conversationId: string, question: string, reply: StoredMessage): StoredMessage {
    const key = this.conversationKey(conversationId);
    const detail = this.responses[key]?.body as StoredConversation | undefined;
    if (!detail) return reply;
    const used = new Set(detail.messages.map((message) => message.id));
    // "#n" keeps a repeated reply unique while still naming the reply it repeats.
    let stored = reply;
    for (let n = 2; used.has(stored.id); n += 1) stored = { ...reply, id: `${reply.id}#${n}` };
    const asked = {
      id: `demo-question-${detail.messages.length + 1}`,
      role: "user",
      content: question,
      sources: [],
      proposals: [],
      steps: [],
    };
    const title = detail.title === "New conversation" ? question.slice(0, 60) : detail.title;
    this.set(key, { ...detail, title, messages: [...detail.messages, asked, stored] });
    return stored;
  }

  private conversationKey(id: string): string {
    return requestKey("GET", `/api/v1/organizations/${this.snapshot.organization_id}/conversations/${id}`);
  }

  private createConversation(): ShowcaseResponse {
    let n = 1;
    while (this.responses[this.conversationKey(`demo-conversation-${n}`)]) n += 1;
    const created = {
      id: `demo-conversation-${n}`,
      title: "New conversation",
      updated_at: new Date().toISOString(),
      archived_at: null,
    };
    this.set(this.conversationKey(created.id), { ...created, messages: [] });
    return { status: 201, body: created };
  }

  private simulateApprovalDecision(
    approvalId: string,
    approved: boolean,
    bodyText?: string,
  ): ShowcaseResponse {
    const pendingKey = requestKey(
      "GET",
      `/api/v1/organizations/${this.snapshot.organization_id}/approvals?page=1&status=pending&page_size=100`,
    );
    const pending = this.responses[pendingKey];
    let record: Record<string, unknown> | undefined;
    if (pending?.body && typeof pending.body === "object" && pending.body !== null) {
      const page = pending.body as { items?: Record<string, unknown>[] };
      const items = page.items ?? [];
      const index = items.findIndex((item) => item.id === approvalId);
      if (index >= 0) {
        record = { ...items[index] };
        const nextItems = [...items];
        nextItems.splice(index, 1);
        this.set(pendingKey, { ...page, items: nextItems, total: nextItems.length });
      }
    }
    const status = approved ? "approved" : "rejected";
    if (record) {
      record.status = status;
      if (bodyText) {
        try {
          const parsed = JSON.parse(bodyText) as { note?: string | null };
          if (parsed.note) record.decision_note = parsed.note;
        } catch {
          // ignore
        }
      }
      const recentKey = requestKey(
        "GET",
        `/api/v1/organizations/${this.snapshot.organization_id}/approvals?page=1&page_size=20`,
      );
      const recent = this.responses[recentKey];
      const recentBody =
        recent?.body && typeof recent.body === "object" && recent.body !== null
          ? (recent.body as { items?: Record<string, unknown>[] })
          : { items: [] };
      recentBody.items = [record, ...(recentBody.items ?? [])].slice(0, 20);
      this.set(recentKey, recentBody);
    }
    this.note(
      approved
        ? `Approved in this demo session. CRM updates stay in the browser until you reset the demonstration.`
        : `Rejected in this demo session. No outbound action was sent.`,
    );
    return { status: 200, body: { id: approvalId, status, simulated: true } };
  }
}

let globalState: ShowcaseState | null = null;

export function requestKey(method: string, path: string): string {
  const normalized = path.startsWith("http")
    ? new URL(path).pathname + (new URL(path).search || "")
    : path;
  const [base, query] = normalized.split("?");
  return `${method.toUpperCase()} ${query ? `${base}?${query}` : base}`;
}

export function getShowcaseState(snapshot: ShowcaseSnapshot): ShowcaseState {
  if (!globalState) globalState = new ShowcaseState(snapshot);
  return globalState;
}

export function resetShowcaseState(snapshot: ShowcaseSnapshot): ShowcaseState {
  clearShowcaseDiagnostics();
  globalState = new ShowcaseState(snapshot);
  if (typeof globalThis.window !== "undefined") {
    globalThis.localStorage.setItem("atlas.rebuild.organization", snapshot.organization_id);
    globalThis.localStorage.setItem("atlas.rebuild.preferFlagship", "1");
  }
  return globalState;
}