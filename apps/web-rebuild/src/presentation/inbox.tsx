import { useCallback, useEffect, useRef, useState } from "react";
import { AlertCircle, ChevronLeft, ChevronRight, Filter, Globe2, Inbox as InboxIcon, Mail, MessageCircle, RefreshCw, Search, Send, Settings2, ShieldCheck, X } from "lucide-react";
import { ApiError } from "@/data/client";
import { fetchRecord, type CrmRow } from "@/data/crmData";
import { createRequestGate, type CrmSection, type CrmTarget } from "@/data/crmQuery";
import {
  archiveConversation,
  assignConversation,
  createContactFor,
  createFollowUpTask,
  fetchAssignees,
  fetchDirectory,
  fetchThread,
  linkContact,
  linkLead,
  markRead,
  markUnread,
  recordIntake,
  restoreConversation,
  setConversationStatus,
  takeOverConversation,
  type DirectoryItem,
  type DirectoryPage,
  type TeamMember,
  type ThreadDetail,
} from "@/data/inboxData";
import { CHANNEL_LABEL, clearChip, createDraftStore, defaultInboxFilters, defaultInboxQuery, initialsOf, inboxChips, STATUS_LABEL, toDirectoryParams, type InboxChannel, type InboxQuery, type InboxStatus } from "@/data/inboxModel";
import { failureMessage, getWidget, relativeTime, saveWidget } from "@/data/resources";
import { appConfig } from "./appConfig";
import { Avatar, Badge, Button, Modal } from "./components";
import type { ContextKind } from "@/data/assistantContext";
import { RecordDrawer } from "./crmDetail";
import { EntityPicker } from "./crmForms";
import { CustomerContext } from "./inboxContext";
import { Composer, ThreadView } from "./inboxThread";

const CHANNEL_ICON = { email: Mail, whatsapp: MessageCircle, webchat: Globe2 } as const;
type Pane = "list" | "thread";
type Tab = "all" | "mine" | "unassigned" | "unread" | "archived";

function tabOf(query: InboxQuery): Tab | null {
  const { filters } = query;
  if (filters.archived) return filters.assigned === "all" && !filters.unread ? "archived" : null;
  if (filters.unread) return filters.assigned === "all" ? "unread" : null;
  if (filters.assigned === "mine") return "mine";
  if (filters.assigned === "unassigned") return "unassigned";
  if (filters.assigned === "all") return "all";
  return null;
}

const tabFilters = (tab: Tab, current: InboxQuery["filters"]): InboxQuery["filters"] => ({
  ...current,
  assigned: tab === "mine" ? "mine" : tab === "unassigned" ? "unassigned" : "all",
  unread: tab === "unread",
  archived: tab === "archived",
});

type ModalKind = null | "contact" | "lead" | "newContact" | "task" | "settings";

export function InboxWorkspace({
  organizationId,
  onToast,
  onOpenCrm,
  onCountsChange,
  focusQuery = "",
  focusConversation = null,
  onAskAssistant,
}: {
  onAskAssistant?: (ref: { type: "inbox_conversation" | ContextKind; id: string; label: string }) => void;
  organizationId: string;
  onToast: (message: string) => void;
  onOpenCrm: (target: CrmTarget) => void;
  onCountsChange?: () => void;
  focusQuery?: string;
  /** A typed request to open one conversation by id, from another module. */
  focusConversation?: { id: string; nonce: number } | null;
}) {
  const [query, setQuery] = useState<InboxQuery>(() => ({ ...defaultInboxQuery(), search: focusQuery }));
  const [directory, setDirectory] = useState<DirectoryPage | null>(null);
  const [dirLoading, setDirLoading] = useState(true);
  const [dirError, setDirError] = useState<string | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const [selectedId, setSelectedId] = useState("");
  const [thread, setThread] = useState<ThreadDetail | null>(null);
  const [threadError, setThreadError] = useState<string | null>(null);
  const [threadRefresh, setThreadRefresh] = useState(0);
  const [pane, setPane] = useState<Pane>("list");
  const [contextOpen, setContextOpen] = useState(false);
  const [members, setMembers] = useState<TeamMember[]>([]);
  const [busy, setBusy] = useState(false);
  const [modal, setModal] = useState<ModalKind>(null);
  const [stack, setStack] = useState<{ section: CrmSection; row: CrmRow }[]>([]);
  const [composerText, setComposerText] = useState<{ value: string; nonce: number } | null>(null);
  const drafts = useRef(createDraftStore());
  const dirGate = useRef(createRequestGate());
  const threadGate = useRef(createRequestGate());
  const autoSelected = useRef(false);
  const [search, setSearch] = useState(focusQuery);

  const currentUserId = members.find((member) => member.email?.toLowerCase() === appConfig.user.email.toLowerCase())?.user_id ?? null;

  // A cross-module search (for example from Agent Runs) seeds the search box once per request.
  useEffect(() => {
    if (!focusConversation?.id) return;
    setThread(null);
    setSelectedId(focusConversation.id);
    setPane("thread");
  }, [focusConversation]);
  useEffect(() => { if (focusQuery) { setSearch(focusQuery); setQuery((current) => ({ ...current, search: focusQuery, page: 1 })); } }, [focusQuery]);
  useEffect(() => {
    const timer = window.setTimeout(() => setQuery((current) => (current.search === search ? current : { ...current, search, page: 1 })), 280);
    return () => window.clearTimeout(timer);
  }, [search]);

  useEffect(() => {
    let cancelled = false;
    fetchAssignees().then((rows) => { if (!cancelled) setMembers(rows); }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [organizationId]);

  // Directory: the newest request for this workspace and query is the only one allowed to render.
  useEffect(() => {
    const scope = `${organizationId}|${toDirectoryParams(query).toString()}|${refresh}`;
    const ticket = dirGate.current.begin(scope);
    setDirLoading(true);
    setDirError(null);
    fetchDirectory(query)
      .then((page) => {
        if (!dirGate.current.accepts(ticket, scope)) return;
        setDirectory(page);
        const lastPage = Math.max(1, Math.ceil(page.total / query.pageSize));
        if (query.page > lastPage) setQuery((current) => ({ ...current, page: lastPage }));
        if (!autoSelected.current && page.items[0] && typeof window !== "undefined" && window.matchMedia("(min-width: 1100px)").matches) {
          autoSelected.current = true;
          setSelectedId(page.items[0].id);
          setPane("thread");
        }
      })
      .catch((caught: unknown) => { if (dirGate.current.accepts(ticket, scope)) setDirError(failureMessage(caught)); })
      .finally(() => { if (dirGate.current.accepts(ticket, scope)) setDirLoading(false); });
  }, [organizationId, query, refresh]);
  useEffect(() => () => { dirGate.current.invalidate(); threadGate.current.invalidate(); }, []);

  // Thread: switching conversations clears the previous thread immediately, and late replies are ignored.
  useEffect(() => {
    if (!selectedId) { setThread(null); return; }
    const scope = `${organizationId}|${selectedId}|${threadRefresh}`;
    const ticket = threadGate.current.begin(scope);
    setThreadError(null);
    fetchThread(selectedId)
      .then((detail) => {
        if (!threadGate.current.accepts(ticket, scope)) return;
        setThread(detail);
        if (detail.unread_count > 0 && !detail.archived_at) {
          markRead(detail.id, detail.updated_at)
            .then((result) => {
              if (!threadGate.current.accepts(ticket, scope)) return;
              setDirectory((current) => current && { ...current, items: current.items.map((item) => (item.id === detail.id ? { ...item, unread_count: 0 } : item)), summary: { ...current.summary, unread: Math.max(0, current.summary.unread - (result.marked ? 1 : 0)) } });
              if (result.marked) onCountsChange?.();
            })
            .catch(() => undefined);
        }
      })
      .catch((caught: unknown) => { if (threadGate.current.accepts(ticket, scope)) setThreadError(failureMessage(caught)); });
  }, [organizationId, selectedId, threadRefresh, onCountsChange]);

  const select = (item: DirectoryItem) => {
    if (item.id !== selectedId) { setThread(null); setSelectedId(item.id); }
    setPane("thread");
    setContextOpen(false);
  };

  const visibleThread = thread && thread.id === selectedId ? thread : null;
  const selectedItem = directory?.items.find((item) => item.id === selectedId) ?? null;
  const reloadAll = useCallback(() => { setRefresh((value) => value + 1); setThreadRefresh((value) => value + 1); onCountsChange?.(); }, [onCountsChange]);

  async function act(work: () => Promise<unknown>, success: string, after?: () => void) {
    if (busy) return;
    setBusy(true);
    try {
      await work();
      onToast(success);
      after?.();
      reloadAll();
    } catch (caught) {
      onToast(failureMessage(caught));
    } finally {
      setBusy(false);
    }
  }

  const onArchiveToggle = () => {
    if (!visibleThread) return;
    const archived = Boolean(visibleThread.archived_at);
    void act(() => (archived ? restoreConversation(visibleThread.id) : archiveConversation(visibleThread.id)), archived ? "Conversation restored" : "Conversation archived", () => { if (!archived) { setSelectedId(""); setPane("list"); } });
  };

  const openRecord = async (section: CrmSection, id: string) => {
    try {
      const row = await fetchRecord(section, id);
      if (!row) { onToast("That record no longer exists."); return; }
      setStack((current) => [...current, { section, row }]);
    } catch (caught) {
      onToast(failureMessage(caught));
    }
  };

  const chips = inboxChips(query);
  const tab = tabOf(query);
  const total = directory?.total ?? 0;
  const pageCount = Math.max(1, Math.ceil(total / query.pageSize));
  const from = total === 0 ? 0 : (query.page - 1) * query.pageSize + 1;
  const to = Math.min(query.page * query.pageSize, total);
  const summary = directory?.summary;
  const items = directory?.items ?? [];
  const resetAll = () => { setSearch(""); setQuery({ ...defaultInboxQuery(), pageSize: query.pageSize }); };
  const topRecord = stack[stack.length - 1] ?? null;

  const tabs: { id: Tab; label: string; count?: number }[] = [
    { id: "all", label: "All", count: summary?.active },
    { id: "mine", label: "Mine", count: summary?.mine },
    { id: "unassigned", label: "Unassigned", count: summary?.unassigned },
    { id: "unread", label: "Unread", count: summary?.unread },
    { id: "archived", label: "Archived", count: summary?.archived },
  ];

  return (
    <main className="module-main inbox-main">
      <div className="module-heading">
        <div><div className="eyebrow"><span className="live-dot" /> Customer communications</div><h1>Inbox</h1><p>Customer conversations, connected to the records behind them.</p></div>
        <Button onClick={() => setModal("settings")}><Settings2 size={15} /> Website chat</Button>
      </div>

      <div className={`inbox-shell pane-${pane}`}>
        <section className="inbox-dir" aria-label="Conversations">
          <div className="dir-head">
            <div className="dir-tabs" role="group" aria-label="Conversation views">
              {tabs.map((item) => (
                <button type="button" key={item.id} className={tab === item.id ? "active" : ""} aria-pressed={tab === item.id} onClick={() => setQuery((current) => ({ ...current, filters: tabFilters(item.id, current.filters), page: 1 }))}>
                  {item.label}{item.count !== undefined ? <b>{item.count.toLocaleString("en-US")}</b> : null}
                </button>
              ))}
            </div>
            <div className="dir-search">
              <label className="module-search"><Search size={15} aria-hidden="true" /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search subject, customer or message" aria-label="Search conversations" />{search ? <button type="button" aria-label="Clear search" onClick={() => setSearch("")}><X size={14} /></button> : null}</label>
              <Button size="sm" variant={filtersOpen || query.filters.channel !== "all" || query.filters.status !== "all" || query.filters.company ? "primary" : "secondary"} aria-expanded={filtersOpen} aria-controls="inbox-filter-region" onClick={() => setFiltersOpen((open) => !open)}><Filter size={14} /> Filters</Button>
            </div>
            {filtersOpen ? (
              <div className="dir-filters" id="inbox-filter-region">
                <label className="field"><span>Channel</span><select value={query.filters.channel} onChange={(event) => setQuery((current) => ({ ...current, filters: { ...current.filters, channel: event.target.value as InboxChannel | "all" }, page: 1 }))}><option value="all">All channels</option>{(Object.keys(CHANNEL_LABEL) as InboxChannel[]).map((key) => <option key={key} value={key}>{CHANNEL_LABEL[key]}</option>)}</select></label>
                <label className="field"><span>Status</span><select value={query.filters.status} onChange={(event) => setQuery((current) => ({ ...current, filters: { ...current.filters, status: event.target.value as InboxStatus | "all" }, page: 1 }))}><option value="all">Any status</option>{(Object.keys(STATUS_LABEL) as InboxStatus[]).map((key) => <option key={key} value={key}>{STATUS_LABEL[key]}</option>)}</select></label>
                <div className="field"><span>Company</span><EntityPicker kind="company" value={query.filters.company} placeholder="Any company" onChange={(company) => setQuery((current) => ({ ...current, filters: { ...current.filters, company }, page: 1 }))} /></div>
                <label className="field"><span>Order</span><select value={query.sort} onChange={(event) => setQuery((current) => ({ ...current, sort: event.target.value as InboxQuery["sort"], page: 1 }))}><option value="recent">Most recent activity</option><option value="oldest">Oldest activity</option></select></label>
              </div>
            ) : null}
            {chips.length ? (
              <div className="crm-chips" aria-label="Active filters">
                {chips.map((chip) => <span className="crm-chip" key={chip.key}>{chip.label}<button type="button" aria-label={`Remove filter ${chip.label}`} onClick={() => { if (chip.key === "search") setSearch(""); setQuery((current) => clearChip(current, chip.key)); }}><X size={11} /></button></span>)}
                <button type="button" className="crm-reset" onClick={resetAll}>Reset all</button>
              </div>
            ) : null}
          </div>

          <div className="dir-list" aria-busy={dirLoading}>
            {dirError ? (
              <div className="inbox-state" role="alert"><AlertCircle size={22} /><strong>Conversations could not be loaded</strong><p>{dirError}</p><Button size="sm" onClick={() => setRefresh((value) => value + 1)}><RefreshCw size={14} /> Try again</Button></div>
            ) : !directory ? (
              <div className="inbox-skeleton" role="status" aria-label="Loading conversations">{Array.from({ length: 6 }, (_, index) => <i key={index} />)}</div>
            ) : items.length === 0 ? (
              <div className="inbox-state"><InboxIcon size={24} /><strong>{chips.length ? "No conversations match" : query.filters.archived ? "No archived conversations" : "No conversations yet"}</strong><p>{chips.length ? "Change the search or remove a filter." : "Customer messages from email, website chat and WhatsApp appear here."}</p>{chips.length ? <Button size="sm" onClick={resetAll}>Reset filters</Button> : null}</div>
            ) : (
              <ul className="conv-list">
                {items.map((item) => {
                  const Icon = CHANNEL_ICON[item.channel] ?? Globe2;
                  const name = item.customer_name ?? "Unlinked sender";
                  const unread = item.unread_count > 0;
                  return (
                    <li key={item.id}>
                      <button type="button" className={`conv-row${selectedId === item.id ? " active" : ""}${unread ? " unread" : ""}`} aria-current={selectedId === item.id ? "true" : undefined} onClick={() => select(item)}>
                        <Avatar initials={initialsOf(name)} tone={unread ? "blue" : "neutral"} />
                        <span className="conv-body">
                          <span className="conv-top"><strong>{name}</strong><time dateTime={item.updated_at} title={new Date(item.updated_at).toLocaleString("en-US")}>{relativeTime(item.updated_at)}</time></span>
                          <span className="conv-subject">{item.subject}</span>
                          <span className="conv-preview">{item.last_direction === "outbound" ? <em>You: </em> : null}{item.preview ?? "No messages yet"}</span>
                          <span className="conv-meta">
                            <Icon size={12} aria-hidden="true" /><span>{CHANNEL_LABEL[item.channel] ?? item.channel}</span>
                            {item.company_name ? <span className="conv-company">· {item.company_name}</span> : null}
                            <span className="conv-spacer" />
                            {item.status !== "open" ? <Badge tone={item.status === "resolved" ? "green" : "amber"}>{STATUS_LABEL[item.status]}</Badge> : null}
                            <span className="conv-assignee" title={item.assignee_name ?? "Unassigned"}>{item.assignee_name ? initialsOf(item.assignee_name) : "—"}</span>
                          </span>
                        </span>
                        {unread ? <span className="conv-unread" aria-label={`${item.unread_count} unread`}>{item.unread_count > 9 ? "9+" : item.unread_count}</span> : null}
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>
          <footer className="dir-pager">
            <span aria-live="polite">{total ? `${from.toLocaleString("en-US")}–${to.toLocaleString("en-US")} of ${total.toLocaleString("en-US")}` : "0 conversations"}{dirLoading && directory ? " · updating" : ""}</span>
            <span>
              <Button size="icon" variant="ghost" disabled={query.page <= 1} aria-label="Previous page" onClick={() => setQuery((current) => ({ ...current, page: current.page - 1 }))}><ChevronLeft size={15} /></Button>
              <Button size="icon" variant="ghost" disabled={query.page >= pageCount} aria-label="Next page" onClick={() => setQuery((current) => ({ ...current, page: current.page + 1 }))}><ChevronRight size={15} /></Button>
            </span>
          </footer>
        </section>

        <section className="inbox-thread" aria-label="Conversation">
          {selectedId ? (
            <>
              <ThreadView
                thread={visibleThread}
                loading={!visibleThread}
                error={threadError}
                onRetry={() => setThreadRefresh((value) => value + 1)}
                customerName={selectedItem?.customer_name ?? ""}
                onBack={() => setPane("list")}
                onShowContext={() => setContextOpen(true)}
                onUseDraft={(body) => setComposerText((current) => ({ value: body, nonce: (current?.nonce ?? 0) + 1 }))}
              />
              {visibleThread ? (
                <Composer
                  key={`${organizationId}:${visibleThread.id}`}
                  thread={visibleThread}
                  initial={drafts.current.get(organizationId, visibleThread.id)}
                  externalText={composerText}
                  onTextChange={(value) => drafts.current.set(organizationId, visibleThread.id, value)}
                  onSent={(message) => { onToast(message); drafts.current.clear(organizationId, visibleThread.id); reloadAll(); }}
                  onLinkContact={() => setModal("contact")}
                  onRecordIntake={() => void act(() => recordIntake(visibleThread.id, visibleThread.subject || "Customer inquiry"), "Lead and inquiry recorded for this conversation")}
                  onToast={onToast}
                />
              ) : null}
            </>
          ) : (
            <div className="inbox-state fill"><InboxIcon size={28} /><strong>{total ? "Select a conversation" : "No conversation selected"}</strong><p>{total ? "Pick a thread to read the messages, see the customer's records and reply." : "Nothing to show yet."}</p></div>
          )}
        </section>

        {visibleThread ? (
          <CustomerContext
            organizationId={organizationId}
            version={threadRefresh}
            thread={visibleThread}
            assignees={members}
            currentUserId={currentUserId}
            mobileOpen={contextOpen}
            busy={busy}
            onClose={() => setContextOpen(false)}
            onAssign={(userId) => void act(() => assignConversation(visibleThread.id, userId), userId ? `Assigned to ${members.find((member) => member.user_id === userId)?.full_name ?? "teammate"}` : "Conversation unassigned")}
            onStatus={(status) => void act(() => setConversationStatus(visibleThread.id, status), `Marked ${STATUS_LABEL[status].toLowerCase()}`)}
            onTakeOver={() => void act(() => takeOverConversation(visibleThread.id), "You took over this conversation")}
            onArchiveToggle={onArchiveToggle}
            onMarkUnread={() => void act(() => markUnread(visibleThread.id), "Marked unread", () => { setSelectedId(""); setPane("list"); })}
            onOpenRecord={(section, id) => void openRecord(section, id)}
            onOpenCrm={onOpenCrm}
            onLinkContact={() => setModal("contact")}
            onLinkLead={() => setModal("lead")}
            onRecordIntake={() => void act(() => recordIntake(visibleThread.id, visibleThread.subject || "Customer inquiry"), "Lead and inquiry recorded for this conversation")}
            onFollowUp={() => setModal("task")}
            onFilterCompany={(company) => { setQuery((current) => ({ ...current, filters: { ...defaultInboxFilters(), company }, page: 1 })); setPane("list"); setContextOpen(false); }}
            onAskAssistant={onAskAssistant ? () => onAskAssistant({ type: "inbox_conversation", id: visibleThread.id, label: visibleThread.subject || visibleThread.customer.name || "Conversation" }) : undefined}
          />
        ) : null}
      </div>

      {topRecord ? (
        <RecordDrawer
          section={topRecord.section}
          row={topRecord.row}
          canGoBack={stack.length > 1}
          stages={[]}
          onBack={() => setStack((current) => current.slice(0, -1))}
          onClose={() => setStack([])}
          onOpenRelated={(section, id) => void openRecord(section, id)}
          onViewAll={onOpenCrm}
          onChanged={() => undefined}
          onToast={onToast}
          onAskAssistant={onAskAssistant ? (kind, id, label) => onAskAssistant({ type: kind, id, label }) : undefined}
        />
      ) : null}

      {visibleThread ? (
        <>
          <LinkContactModal open={modal === "contact"} onClose={() => setModal(null)} onCreate={() => setModal("newContact")} onLink={(id) => { setModal(null); void act(() => linkContact(visibleThread.id, id), "Contact linked"); }} />
          <LinkLeadModal open={modal === "lead"} onClose={() => setModal(null)} onLink={(id) => { setModal(null); void act(() => linkLead(visibleThread.id, id), "Lead linked"); }} />
          <NewContactModal open={modal === "newContact"} channel={visibleThread.channel} onClose={() => setModal(null)} onCreate={(body) => createContactFor(visibleThread.id, body).then(() => { setModal(null); onToast("Contact created and linked"); reloadAll(); })} />
          <FollowUpModal key={visibleThread.id} open={modal === "task"} defaultTitle={`Follow up: ${visibleThread.subject}`} onClose={() => setModal(null)} onCreate={(body) => createFollowUpTask({ ...body, lead_id: visibleThread.lead_id, contact_id: visibleThread.contact_id }).then(() => { setModal(null); onToast("Follow-up task created"); reloadAll(); })} />
        </>
      ) : null}
      <SettingsModal open={modal === "settings"} onClose={() => setModal(null)} onToast={onToast} />
    </main>
  );
}

// --- Modals ------------------------------------------------------------------------------

function LinkContactModal({ open, onClose, onLink, onCreate }: { open: boolean; onClose: () => void; onLink: (id: string) => void; onCreate: () => void }) {
  const [value, setValue] = useState<{ id: string; label: string } | null>(null);
  useEffect(() => { if (!open) setValue(null); }, [open]);
  return (
    <Modal open={open} title="Link a contact" description="The contact supplies the verified reply address. An existing lead for another contact is never unlinked." onClose={onClose}>
      <div className="dialog-body"><div className="field"><span>Contact</span><EntityPicker kind="contact" value={value} onChange={setValue} placeholder="Search contacts" /></div></div>
      <div className="dialog-footer"><Button variant="ghost" onClick={onCreate}>Create a new contact</Button><Button onClick={onClose}>Cancel</Button><Button variant="primary" disabled={!value} onClick={() => value && onLink(value.id)}>Link contact</Button></div>
    </Modal>
  );
}

function LinkLeadModal({ open, onClose, onLink }: { open: boolean; onClose: () => void; onLink: (id: string) => void }) {
  const [value, setValue] = useState<{ id: string; label: string } | null>(null);
  useEffect(() => { if (!open) setValue(null); }, [open]);
  return (
    <Modal open={open} title="Link a lead" description="Only active leads that have a contact can be linked. The lead must belong to the conversation's contact." onClose={onClose}>
      <div className="dialog-body"><div className="field"><span>Lead</span><EntityPicker kind="lead" value={value} onChange={setValue} placeholder="Search leads" /></div></div>
      <div className="dialog-footer"><Button onClick={onClose}>Cancel</Button><Button variant="primary" disabled={!value} onClick={() => value && onLink(value.id)}>Link lead</Button></div>
    </Modal>
  );
}

function useSubmit() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const flight = useRef(false);
  const run = async (work: () => Promise<unknown>) => {
    if (flight.current) return;
    flight.current = true;
    setBusy(true);
    setError("");
    try { await work(); } catch (caught) { setError(caught instanceof ApiError ? caught.message : failureMessage(caught)); } finally { flight.current = false; setBusy(false); }
  };
  return { busy, error, run, reset: () => setError("") };
}

function NewContactModal({ open, channel, onClose, onCreate }: { open: boolean; channel: InboxChannel; onClose: () => void; onCreate: (body: { full_name: string; email?: string; phone?: string }) => Promise<unknown> }) {
  const [name, setName] = useState("");
  const [address, setAddress] = useState("");
  const [local, setLocal] = useState("");
  const submit = useSubmit();
  const phone = channel === "whatsapp";
  useEffect(() => { if (!open) { setName(""); setAddress(""); setLocal(""); submit.reset(); } // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);
  return (
    <Modal open={open} title="Create a contact" description={`Created in the CRM and linked here. ${phone ? "WhatsApp needs a phone number." : "Email needs an address."}`} onClose={onClose}>
      <form onSubmit={(event) => { event.preventDefault(); if (!name.trim()) { setLocal("Enter a name."); return; } if (!address.trim() && channel !== "webchat") { setLocal(phone ? "Enter a phone number." : "Enter an email address."); return; } setLocal(""); void submit.run(() => onCreate({ full_name: name.trim(), ...(phone ? { phone: address.trim() } : { email: address.trim() }) })); }}>
        <div className="dialog-body">
          <label className="field"><span>Full name <em className="req">*</em></span><input value={name} maxLength={200} onChange={(event) => setName(event.target.value)} /></label>
          <label className="field"><span>{phone ? "Phone" : "Email"} <em className="req">*</em></span><input value={address} type={phone ? "tel" : "email"} maxLength={320} onChange={(event) => setAddress(event.target.value)} /></label>
          {local || submit.error ? <div className="auth-error" role="alert"><AlertCircle size={15} />{local || submit.error}</div> : null}
        </div>
        <div className="dialog-footer"><Button type="button" onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" disabled={submit.busy}>{submit.busy ? "Creating…" : "Create and link"}</Button></div>
      </form>
    </Modal>
  );
}

function FollowUpModal({ open, defaultTitle, onClose, onCreate }: { open: boolean; defaultTitle: string; onClose: () => void; onCreate: (body: { title: string; due_at?: string | null; priority: string }) => Promise<unknown> }) {
  const [title, setTitle] = useState(defaultTitle);
  const [due, setDue] = useState("");
  const [priority, setPriority] = useState("normal");
  const [local, setLocal] = useState("");
  const submit = useSubmit();
  useEffect(() => { if (open) { setTitle(defaultTitle); setDue(""); setPriority("normal"); setLocal(""); submit.reset(); } // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, defaultTitle]);
  return (
    <Modal open={open} title="Create follow-up task" description="The task is attached to this conversation's lead and contact." onClose={onClose}>
      <form onSubmit={(event) => { event.preventDefault(); if (!title.trim()) { setLocal("Enter a task title."); return; } setLocal(""); void submit.run(() => onCreate({ title: title.trim(), priority, due_at: due ? new Date(`${due}T17:00:00`).toISOString() : null })); }}>
        <div className="dialog-body">
          <label className="field"><span>Title <em className="req">*</em></span><input value={title} maxLength={200} onChange={(event) => setTitle(event.target.value)} /></label>
          <div className="field-row">
            <label className="field"><span>Due date <em className="opt">Optional</em></span><input type="date" value={due} onChange={(event) => setDue(event.target.value)} /></label>
            <label className="field"><span>Priority</span><select value={priority} onChange={(event) => setPriority(event.target.value)}><option value="low">Low</option><option value="normal">Normal</option><option value="high">High</option><option value="urgent">Urgent</option></select></label>
          </div>
          {local || submit.error ? <div className="auth-error" role="alert"><AlertCircle size={15} />{local || submit.error}</div> : null}
        </div>
        <div className="dialog-footer"><Button type="button" onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" disabled={submit.busy}>{submit.busy ? "Creating…" : "Create task"}</Button></div>
      </form>
    </Modal>
  );
}

function SettingsModal({ open, onClose, onToast }: { open: boolean; onClose: () => void; onToast: (message: string) => void }) {
  const [humanOnly, setHumanOnly] = useState(false);
  const [greeting, setGreeting] = useState("");
  const submit = useSubmit();
  useEffect(() => {
    if (!open) return;
    let cancelled = false;
    getWidget().then((widget) => { if (!cancelled && widget) { setGreeting(widget.welcome_message); setHumanOnly(widget.operating_mode === "human_review"); } }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [open]);
  return (
    <Modal open={open} title="Website chat" description="Configure how ATLAS handles new website conversations." onClose={onClose}>
      <div className="dialog-body">
        <label className="toggle-row"><span><strong>Human-only mode</strong><small>Route every new conversation directly to staff.</small></span><input type="checkbox" checked={humanOnly} onChange={(event) => setHumanOnly(event.target.checked)} /></label>
        <label className="field"><span>Greeting</span><input value={greeting} maxLength={500} onChange={(event) => setGreeting(event.target.value)} /></label>
        <div className="permission-state"><ShieldCheck size={17} /><span><strong>Domain settings are restricted</strong><small>An administrator must change the allowed website domains.</small></span></div>
        {submit.error ? <div className="auth-error" role="alert"><AlertCircle size={15} />{submit.error}</div> : null}
      </div>
      <div className="dialog-footer"><Button onClick={onClose}>Cancel</Button><Button variant="primary" disabled={submit.busy} onClick={() => void submit.run(() => saveWidget({ welcome_message: greeting, operating_mode: humanOnly ? "human_review" : "ai_assist", allowed_domains: [] }).then(() => { onClose(); onToast("Website chat settings saved"); }))}><Send size={14} /> Save settings</Button></div>
    </Modal>
  );
}

export type { DirectoryItem };
