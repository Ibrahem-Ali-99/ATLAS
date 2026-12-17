import { useEffect, useRef, useState, type ReactNode } from "react";
import { AlertCircle, Archive, Building2, CalendarPlus, ChevronRight, CircleUserRound, ExternalLink, Link2, MailOpen, RotateCcw, Sparkles, Target, UserRoundCheck, X } from "lucide-react";
import { CONTEXT_ACTION } from "@/data/assistantContext";
import { fetchRecord, loadRelated, type RelatedGroup } from "@/data/crmData";
import { createRequestGate, humanize, type CrmSection, type CrmTarget, type EntityRef } from "@/data/crmQuery";
import type { ThreadDetail } from "@/data/inboxData";
import { initialsOf, STATUS_LABEL, type InboxStatus } from "@/data/inboxModel";
import { failureMessage, relativeTime } from "@/data/resources";
import { Avatar, Button } from "./components";
import { describe } from "./crmDetail";

export type Assignee = { user_id: string; full_name: string };

type Props = {
  organizationId: string;
  version: number;
  thread: ThreadDetail;
  assignees: Assignee[];
  currentUserId: string | null;
  mobileOpen: boolean;
  busy: boolean;
  onClose: () => void;
  onAssign: (userId: string | null) => void;
  onStatus: (status: InboxStatus) => void;
  onTakeOver: () => void;
  onArchiveToggle: () => void;
  onMarkUnread: () => void;
  onOpenRecord: (section: CrmSection, id: string) => void;
  onOpenCrm: (target: CrmTarget) => void;
  onLinkContact: () => void;
  onLinkLead: () => void;
  onRecordIntake: () => void;
  onFollowUp: () => void;
  onFilterCompany: (company: EntityRef) => void;
  onAskAssistant?: () => void;
};

function Section({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="ctx-section">
      <div className="ctx-title"><h3>{title}</h3>{action}</div>
      {children}
    </section>
  );
}

function LinkRow({ icon, title, sub, onClick }: { icon: ReactNode; title: string; sub: string; onClick: () => void }) {
  return (
    <button type="button" className="ctx-link" onClick={onClick}>
      <span className="ctx-link-icon" aria-hidden="true">{icon}</span>
      <span><strong>{title}</strong><small>{sub}</small></span>
      <ChevronRight size={14} aria-hidden="true" />
    </button>
  );
}

export function CustomerContext(props: Props) {
  const { thread, assignees, organizationId, version } = props;
  const [groups, setGroups] = useState<RelatedGroup[] | null>(null);
  const [error, setError] = useState("");
  const [leadStatus, setLeadStatus] = useState<{ title: string; status: string } | null>(null);
  const gate = useRef(createRequestGate());

  // Related records follow the linked lead (richest) or contact. Late answers for another thread are dropped.
  useEffect(() => {
    const g = gate.current;
    const scope = `${organizationId}|${thread.id}|${thread.lead_id ?? ""}|${thread.contact_id ?? ""}|${version}`;
    const ticket = g.begin(scope);
    setGroups(null);
    setError("");
    setLeadStatus(null);
    const target: { section: CrmSection; id: string } | null = thread.lead_id ? { section: "Leads", id: thread.lead_id } : thread.contact_id ? { section: "Contacts", id: thread.contact_id } : null;
    if (!target) { setGroups([]); return; }
    fetchRecord(target.section, target.id)
      .then(async (row) => {
        if (!row) return [];
        if (g.accepts(ticket, scope) && target.section === "Leads") setLeadStatus({ title: describe("Leads", row).title, status: describe("Leads", row).sub });
        return loadRelated(target.section, row);
      })
      .then((next) => { if (g.accepts(ticket, scope)) setGroups(next); })
      .catch((caught: unknown) => { if (g.accepts(ticket, scope)) { setError(failureMessage(caught)); setGroups([]); } });
    return () => g.invalidate();
  }, [organizationId, version, thread.id, thread.lead_id, thread.contact_id]);

  const { customer } = thread;
  const name = customer.name ?? "Unlinked sender";
  const archived = Boolean(thread.archived_at);
  const nonEmpty = (groups ?? []).filter((group) => group.total > 0 && group.section !== "Customer inquiries");

  return (
    <aside className={`inbox-context${props.mobileOpen ? " is-open" : ""}`} aria-label="Customer context">
      <header className="ctx-header">
        <div><h2>Customer</h2></div>
        <Button className="context-close" size="icon" variant="ghost" aria-label="Close customer context" onClick={props.onClose}><X size={16} /></Button>
      </header>
      <div className="ctx-scroll">
        <div className="ctx-identity">
          <Avatar initials={initialsOf(name)} tone={customer.name ? "blue" : "neutral"} />
          <div>
            <strong>{name}</strong>
            <span>{customer.company_name ?? "No company linked"}</span>
          </div>
        </div>
        <dl className="ctx-details">
          <div><dt>Email</dt><dd>{customer.email ? <a href={`mailto:${customer.email}`}>{customer.email}</a> : <span className="crm-muted">Not recorded</span>}</dd></div>
          <div><dt>Phone</dt><dd>{customer.phone ?? <span className="crm-muted">Not recorded</span>}</dd></div>
          <div><dt>Channel</dt><dd>{thread.channel === "webchat" ? "Website chat" : humanize(thread.channel)}</dd></div>
        </dl>

        <Section title="Conversation">
          <label className="field"><span>Assignee</span>
            <select value={thread.assigned_to ?? ""} disabled={props.busy || archived} onChange={(event) => props.onAssign(event.target.value || null)}>
              <option value="">Unassigned</option>
              {assignees.map((person) => <option key={person.user_id} value={person.user_id}>{person.full_name}{person.user_id === props.currentUserId ? " (you)" : ""}</option>)}
            </select>
          </label>
          <label className="field"><span>Status</span>
            <select value={thread.status} disabled={props.busy || archived} onChange={(event) => props.onStatus(event.target.value as InboxStatus)}>
              {(Object.keys(STATUS_LABEL) as InboxStatus[]).map((status) => <option key={status} value={status}>{STATUS_LABEL[status]}</option>)}
            </select>
          </label>
          {thread.handoff_requested ? <p className="ctx-note"><AlertCircle size={13} aria-hidden="true" /> {thread.handoff_reason ?? "A handoff to staff was requested."}</p> : null}
          <div className="ctx-actions">
            {thread.assigned_to !== props.currentUserId && !archived ? <Button size="sm" variant="secondary" disabled={props.busy} onClick={props.onTakeOver}><UserRoundCheck size={14} /> Take over</Button> : null}
            {thread.unread_count === 0 && !archived ? <Button size="sm" variant="ghost" disabled={props.busy} onClick={props.onMarkUnread}><MailOpen size={14} /> Mark unread</Button> : null}
            <Button size="sm" variant="ghost" disabled={props.busy} onClick={props.onArchiveToggle}>{archived ? <><RotateCcw size={14} /> Restore</> : <><Archive size={14} /> Archive</>}</Button>
          </div>
        </Section>

        <Section title="Linked records">
          <div className="ctx-links">
            {thread.contact_id ? <LinkRow icon={<CircleUserRound size={15} />} title={customer.name ?? "Contact"} sub="Contact" onClick={() => props.onOpenRecord("Contacts", thread.contact_id as string)} /> : <p className="ctx-missing">No contact is linked. <button type="button" className="crm-inline-link" onClick={props.onLinkContact}>Link a contact</button></p>}
            {customer.company_id ? <LinkRow icon={<Building2 size={15} />} title={customer.company_name ?? "Company"} sub="Company" onClick={() => props.onOpenRecord("Companies", customer.company_id as string)} /> : thread.contact_id ? <p className="ctx-missing">The contact has no company.</p> : null}
            {thread.lead_id ? <LinkRow icon={<Target size={15} />} title={leadStatus?.title ?? "Lead"} sub={`Lead${leadStatus ? ` · ${leadStatus.status}` : ""}`} onClick={() => props.onOpenRecord("Leads", thread.lead_id as string)} /> : (
              <p className="ctx-missing">No lead is linked.{" "}
                <button type="button" className="crm-inline-link" onClick={props.onLinkLead}>Link a lead</button>
                {thread.contact_id ? <> or <button type="button" className="crm-inline-link" onClick={props.onRecordIntake}>record this request as a lead</button></> : null}
              </p>
            )}
            {thread.lead_id && !customer.inquiry_id ? <p className="ctx-missing">No inquiry is recorded for this lead. <button type="button" className="crm-inline-link" onClick={props.onRecordIntake}>Record inquiry</button></p> : null}
            {customer.inquiry_id ? <LinkRow icon={<Link2 size={15} />} title={customer.inquiry_subject ?? "Inquiry"} sub="Inquiry" onClick={() => props.onOpenRecord("Customer inquiries", customer.inquiry_id as string)} /> : null}
          </div>
          <div className="ctx-actions">
            {customer.company_id ? <Button size="sm" variant="ghost" onClick={() => props.onFilterCompany({ id: customer.company_id as string, label: customer.company_name ?? "Company" })}>More from this company</Button> : null}
            {thread.contact_id || thread.lead_id ? <Button size="sm" variant="ghost" onClick={() => props.onOpenCrm({ section: thread.lead_id ? "Leads" : "Contacts", recordId: (thread.lead_id ?? thread.contact_id) as string })}><ExternalLink size={13} /> Open in CRM</Button> : null}
          </div>
        </Section>

        {error ? <div className="auth-error" role="alert"><AlertCircle size={15} />Related records could not be loaded: {error}</div> : null}
        {groups === null ? <p className="ctx-missing" role="status">Loading related records…</p> : null}
        {nonEmpty.map((group) => (
          <Section key={group.label} title={`${group.label} (${group.total})`}>
            <div className="ctx-links">
              {group.items.slice(0, 4).map((item) => {
                const text = describe(group.section, item);
                return <LinkRow key={item.id} icon={null} title={text.title} sub={text.sub} onClick={() => props.onOpenRecord(group.section, item.id)} />;
              })}
            </div>
          </Section>
        ))}
        {groups !== null && !error && nonEmpty.length === 0 && (thread.lead_id || thread.contact_id) ? <p className="ctx-missing">No opportunities, tasks or interactions are connected yet.</p> : null}

        {props.onAskAssistant && !archived ? (
          <Section title="Assistant">
            <Button size="sm" variant="secondary" onClick={props.onAskAssistant}><Sparkles size={14} /> {CONTEXT_ACTION.inbox_conversation.label}</Button>
            <small className="ctx-hint">{thread.lead_id || thread.contact_id ? "Opens the Assistant with this conversation attached. Nothing is sent until you ask." : "Link a contact or lead first; the Assistant needs a customer to look up."}</small>
          </Section>
        ) : null}

        <Section title="Follow-up">
          <Button size="sm" variant="secondary" disabled={!thread.lead_id && !thread.contact_id} onClick={props.onFollowUp}><CalendarPlus size={14} /> Create follow-up task</Button>
          {!thread.lead_id && !thread.contact_id ? <p className="ctx-missing">Link a contact or lead so the task is attached to a customer.</p> : <small className="ctx-hint">Last activity {relativeTime(thread.updated_at)}</small>}
        </Section>
      </div>
    </aside>
  );
}

