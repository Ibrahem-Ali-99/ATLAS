import assert from "node:assert/strict";
import { test } from "node:test";
import { bindWorkspace } from "../presentation/appConfig.ts";
import { fetchDirectory, fetchThread, requestReplyApproval } from "./inboxData.ts";
import {
  clearChip,
  composerPlan,
  createDraftStore,
  dayLabel,
  defaultInboxQuery,
  deliveryView,
  groupByDay,
  initialsOf,
  inboxChips,
  toDirectoryParams,
  validateReply,
  type ThreadFacts,
  type ThreadMessage,
} from "./inboxModel.ts";

const message = (id: string, createdAt: string, direction: "inbound" | "outbound" = "inbound", deliveryStatus = "received"): ThreadMessage => ({ id, sender: "s", recipient: "r", body: id, direction, deliveryStatus, channel: "email", createdAt });

test("the directory query sends only the filters in use and always a page", () => {
  const base = defaultInboxQuery();
  assert.equal(toDirectoryParams(base).toString(), "page=1&page_size=30");
  const params = toDirectoryParams({ ...base, search: " pallet ", page: 3, filters: { ...base.filters, assigned: "mine", channel: "email", unread: true, company: { id: "c1", label: "Quay" } } });
  assert.equal(params.get("q"), "pallet");
  assert.equal(params.get("assigned"), "mine");
  assert.equal(params.get("channel"), "email");
  assert.equal(params.get("unread"), "true");
  assert.equal(params.get("company_id"), "c1");
  assert.equal(params.get("page"), "3");
  assert.equal(params.get("retention"), null);
});

test("each chip removes exactly one filter and returns to page 1", () => {
  const base = defaultInboxQuery();
  const query = { ...base, search: "x", page: 4, filters: { ...base.filters, assigned: "unassigned" as const, archived: true } };
  assert.deepEqual(inboxChips(query).map((chip) => chip.key), ["search", "assigned", "archived"]);
  const next = clearChip(query, "assigned");
  assert.equal(next.filters.assigned, "all");
  assert.equal(next.filters.archived, true);
  assert.equal(next.page, 1);
  assert.equal(clearChip(query, "search").search, "");
});

test("threads are ordered chronologically and split by calendar day", () => {
  const now = new Date(2026, 10, 10, 12, 0, 0);
  const groups = groupByDay(
    [message("late", new Date(2026, 10, 10, 9).toISOString()), message("old", new Date(2026, 10, 8, 9).toISOString()), message("mid", new Date(2026, 10, 9, 23).toISOString()), message("same", new Date(2026, 10, 10, 8).toISOString())],
    now,
  );
  assert.deepEqual(groups.map((group) => group.label), [dayLabel(new Date(2026, 10, 8, 9).toISOString(), now), "Yesterday", "Today"]);
  assert.deepEqual(groups[2]?.messages.map((item) => item.id), ["same", "late"]);
  assert.equal(groupByDay([], now).length, 0);
});

test("delivery states never imply more than the backend stored", () => {
  assert.equal(deliveryView({ direction: "inbound", deliveryStatus: "received" }, "sandbox"), null);
  assert.equal(deliveryView({ direction: "outbound", deliveryStatus: "draft" }, "sandbox")?.label, "Draft");
  const sandbox = deliveryView({ direction: "outbound", deliveryStatus: "sent" }, "sandbox");
  assert.equal(sandbox?.label, "Sent in sandbox");
  assert.match(sandbox?.detail ?? "", /no external message/);
  assert.equal(deliveryView({ direction: "outbound", deliveryStatus: "sent" }, "live")?.label, "Sent");
  assert.equal(deliveryView({ direction: "outbound", deliveryStatus: "failed" }, "live")?.tone, "danger");
  // No read receipts exist: nothing maps to "read" or "seen".
  for (const status of ["sent", "delivered", "accepted", "draft", "failed", "queued"]) {
    assert.doesNotMatch(deliveryView({ direction: "outbound", deliveryStatus: status }, "sandbox")?.label ?? "", /read|seen/i);
  }
});

const ready: ThreadFacts = { channel: "email", archived: false, contactId: "c", leadId: "l", inquiryId: "i", replyRecipient: "a@example.com", replyUnavailable: null, deliveryMode: "sandbox" };

test("the composer says what sending really does and lists every blocker", () => {
  const plan = composerPlan(ready);
  assert.equal(plan.kind, "approval");
  assert.equal(plan.action, "Request approval to send");
  assert.match(plan.explain, /administrator/);
  assert.match(plan.explain, /sandbox-only/);
  assert.doesNotMatch(composerPlan({ ...ready, deliveryMode: "live" }).explain, /sandbox/);
  const blocked = composerPlan({ ...ready, contactId: null, replyRecipient: null, leadId: null, inquiryId: null });
  assert.equal(blocked.kind, "blocked");
  assert.deepEqual(blocked.blockers.map((item) => item.code), ["contact", "lead"]);
  assert.deepEqual(composerPlan({ ...ready, inquiryId: null }).blockers.map((item) => item.code), ["inquiry"]);
  assert.deepEqual(composerPlan({ ...ready, replyRecipient: null }).blockers.map((item) => item.code), ["address"]);
  assert.deepEqual(composerPlan({ ...ready, archived: true }).blockers.map((item) => item.code), ["archived"]);
  const chat = composerPlan({ ...ready, channel: "webchat", contactId: null, leadId: null });
  assert.equal(chat.kind, "direct");
  assert.match(chat.explain, /No approval/);
});

test("reply validation and initials", () => {
  assert.ok(validateReply("   "));
  assert.equal(validateReply("Hello"), null);
  assert.ok(validateReply("x".repeat(10_001)));
  assert.equal(initialsOf("Jonah Rossi"), "JR");
  assert.equal(initialsOf("mara@example.com"), "MA");
  assert.equal(initialsOf(""), "?");
});

test("drafts are keyed by workspace and conversation so they cannot cross", () => {
  const store = createDraftStore();
  store.set("org-a", "thread-1", "for Mara");
  assert.equal(store.get("org-a", "thread-1"), "for Mara");
  assert.equal(store.get("org-a", "thread-2"), "");
  assert.equal(store.get("org-b", "thread-1"), "");
  store.set("org-a", "thread-1", "");
  assert.equal(store.size(), 0);
});

test("Inbox requests are bound to the workspace and carry the exact reply", async () => {
  const originalFetch = globalThis.fetch;
  const calls: string[] = [];
  const bodies: string[] = [];
  globalThis.fetch = async (input, init) => {
    const request = new Request(new URL(String(input), "http://localhost").toString(), init);
    calls.push(`${request.method} ${new URL(request.url).pathname}${new URL(request.url).search}`);
    if (request.method !== "GET") bodies.push(await request.text());
    if (request.url.includes("/inbox/directory")) return Response.json({ items: [], total: 0, page: 1, page_size: 30, summary: { active: 0, unread: 0, mine: 0, unassigned: 0, archived: 0 } });
    if (request.url.endsWith("/submit-for-approval")) return Response.json({ approval_id: "a1", status: "pending", duplicate: true });
    return Response.json({ id: "t1", messages: [{ id: "m", sender: "s", recipient: "r", body: "hi", direction: "out", delivery_status: "sent", channel: "email", created_at: "2026-01-01T00:00:00Z" }], customer: {}, pending_replies: undefined });
  };
  try {
    bindWorkspace({ organizationId: "org-a", organizationName: "A", userName: "P", email: "p@example.com" });
    await fetchDirectory({ ...defaultInboxQuery(), search: "q" });
    bindWorkspace({ organizationId: "org-b", organizationName: "B", userName: "P", email: "p@example.com" });
    const thread = await fetchThread("t1");
    const result = await requestReplyApproval("t1", { recipient: "a@example.com", subject: "S", body: "Body" });
    assert.equal(calls[0], "GET /api/v1/organizations/org-a/inbox/directory?q=q&page=1&page_size=30");
    assert.equal(calls[1], "GET /api/v1/organizations/org-b/inbox/t1");
    assert.equal(calls[2], "POST /api/v1/organizations/org-b/inbox/t1/submit-for-approval");
    assert.deepEqual(JSON.parse(bodies[0] ?? "{}"), { recipient: "a@example.com", subject: "S", body: "Body" });
    assert.equal(result.duplicate, true);
    assert.equal(thread.messages[0]?.direction, "outbound");
    assert.deepEqual(thread.pending_replies, []);
    assert.equal(thread.delivery_mode, "sandbox");
  } finally {
    globalThis.fetch = originalFetch;
  }
});
