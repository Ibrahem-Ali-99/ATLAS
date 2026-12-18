import { useEffect, useRef, useState, type ReactNode } from "react";
import { AlertCircle, Archive, ArrowLeft, ChevronRight, Edit3, LockKeyhole, RotateCcw, Sparkles, X } from "lucide-react";
import { CONTEXT_ACTION, contextKindForSection, type ContextKind } from "@/data/assistantContext";
import { ApiError } from "@/data/client";
import { loadRelated, saveRecord, type CompanyRow, type ContactRow, type CrmRow, type InquiryRow, type InteractionRow, type LeadRow, type OpportunityRow, type RelatedGroup, type TaskRow } from "@/data/crmData";
import { humanize, INTERACTION_KINDS, type CrmSection, type CrmTarget } from "@/data/crmQuery";
import { createFollowUp, failureMessage, relativeTime, type PipelineStage } from "@/data/resources";
import { Avatar, Badge, Button } from "./components";
import { IndustryFields, LeadPrediction } from "./crmExtras";
import { formatDate, formatMoney, initialsOf, LEAD_TONE, PRIORITY_TONE, stageTone } from "./crmTable";
import type { StageMover } from "./crmPipeline";

type Prop = { label: string; value: ReactNode };

export function recordName(section: CrmSection, row: CrmRow): string {
  switch (section) {
    case "Companies": return (row as CompanyRow).name;
    case "Contacts": return (row as ContactRow).full_name;
    case "Leads": return (row as LeadRow).title;
    case "Opportunities": return (row as OpportunityRow).title;
    case "Tasks": return (row as TaskRow).title;
    case "Customer inquiries": return (row as InquiryRow).subject;
    default: return humanize((row as InteractionRow).kind);
  }
}

export function recordSubtitle(section: CrmSection, row: CrmRow): string {
  switch (section) {
    case "Companies": return (row as CompanyRow).industry ?? "Company";
    case "Contacts": return [(row as ContactRow).title, (row as ContactRow).company_name].filter(Boolean).join(" at ") || "Contact";
    case "Leads": return (row as LeadRow).company_name ?? "Lead";
    case "Opportunities": return (row as OpportunityRow).company_name ?? "Opportunity";
    case "Tasks": return "Task";
    case "Customer inquiries": return "Customer inquiry";
    default: return (row as InteractionRow).lead_title ?? "Interaction";
  }
}

const SECTION_NOUN: Record<CrmSection, string> = {
  Companies: "Company", Contacts: "Contact", Leads: "Lead", Opportunities: "Opportunity", Tasks: "Task", "Customer inquiries": "Inquiry", "Customer interactions": "Interaction",
};

export function describe(section: CrmSection, row: CrmRow): { title: string; sub: string } {
  switch (section) {
    case "Contacts": { const c = row as ContactRow; return { title: c.full_name, sub: c.title ?? c.email ?? "" }; }
    case "Leads": { const l = row as LeadRow; return { title: l.title, sub: humanize(l.status) }; }
    case "Opportunities": { const o = row as OpportunityRow; return { title: o.title, sub: `${humanize(o.stage)} · ${formatMoney(o.value, o.currency)}` }; }
    case "Tasks": { const t = row as TaskRow; return { title: t.title, sub: `${humanize(t.status)}${t.due_at ? ` · due ${formatDate(t.due_at)}` : ""}${t.overdue ? " · overdue" : ""}` }; }
    case "Customer inquiries": { const i = row as InquiryRow; return { title: i.subject, sub: relativeTime(i.created_at) }; }
    case "Customer interactions": { const i = row as InteractionRow; return { title: i.body.length > 80 ? `${i.body.slice(0, 80)}…` : i.body, sub: `${humanize(i.kind)} · ${relativeTime(i.created_at)}` }; }
    default: return { title: (row as CompanyRow).name, sub: "" };
  }
}

const OPENABLE: CrmSection[] = ["Companies", "Contacts", "Leads", "Opportunities", "Tasks", "Customer inquiries"];

export function RecordDrawer({
  section,
  row,
  canGoBack,
  stages,
  mover,
  onBack,
  onClose,
  onOpenRelated,
  onViewAll,
  onEdit,
  onArchive,
  onRestore,
  onConvert,
  onChanged,
  onToast,
  onAskAssistant,
}: {
  onAskAssistant?: (kind: ContextKind, id: string, label: string) => void;
  section: CrmSection;
  row: CrmRow;
  canGoBack: boolean;
  stages: PipelineStage[];
  mover?: StageMover;
  onBack: () => void;
  onClose: () => void;
  onOpenRelated: (section: CrmSection, id: string) => void;
  onViewAll: (target: CrmTarget) => void;
  onEdit?: () => void;
  onArchive?: () => void;
  onRestore?: () => void;
  onConvert?: () => void;
  onChanged: () => void;
  onToast: (message: string) => void;
}) {
  const name = recordName(section, row);
  const askKind = contextKindForSection(section);
  const archivedAt = (row as { archived_at?: string | null }).archived_at ?? null;
  const [groups, setGroups] = useState<RelatedGroup[] | null>(null);
  const [groupsError, setGroupsError] = useState("");
  const panelRef = useRef<HTMLElement>(null);
  useEffect(() => {
    let cancelled = false;
    setGroups(null);
    setGroupsError("");
    loadRelated(section, row)
      .then((next) => { if (!cancelled) setGroups(next); })
      .catch((caught: unknown) => { if (!cancelled) setGroupsError(failureMessage(caught)); });
    return () => { cancelled = true; };
  }, [section, row]);
  // Closing returns focus to whatever opened the panel.
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    return () => opener?.focus();
  }, []);
  useEffect(() => {
    panelRef.current?.focus();
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose, row.id]);

  const open = (target: CrmSection, id: string | null | undefined, label: ReactNode) =>
    id ? <button type="button" className="crm-inline-link" onClick={() => onOpenRelated(target, id)}>{label}</button> : <span className="crm-muted">Not set</span>;
  const person = (value: string | null | undefined) => (value ? <span className="crm-owner"><Avatar initials={initialsOf(value)} size="sm" />{value}</span> : <span className="crm-muted">Unassigned</span>);

  let status: ReactNode = null;
  let props: Prop[] = [];
  const updatedAt = (row as { updated_at?: string }).updated_at ?? (row as { created_at?: string }).created_at;
  if (section === "Companies") {
    const c = row as CompanyRow;
    status = <Badge tone={archivedAt ? "red" : "green"}>{archivedAt ? "Archived" : "Active"}</Badge>;
    props = [
      { label: "Industry", value: c.industry ?? <span className="crm-muted">Not set</span> },
      { label: "Website", value: c.website ? <a className="crm-link" href={/^https?:/.test(c.website) ? c.website : `https://${c.website}`} target="_blank" rel="noreferrer">{c.website}</a> : <span className="crm-muted">Not set</span> },
      { label: "Contacts", value: <span className="crm-num">{c.contact_count}</span> },
      { label: "Active leads", value: <span className="crm-num">{c.active_lead_count}</span> },
      { label: "Open deals", value: <span className="crm-num">{c.open_opportunity_count}</span> },
    ];
  } else if (section === "Contacts") {
    const c = row as ContactRow;
    status = <Badge tone={archivedAt ? "red" : "green"}>{archivedAt ? "Archived" : "Active"}</Badge>;
    props = [
      { label: "Company", value: open("Companies", c.company_id, c.company_name) },
      { label: "Role", value: c.title ?? <span className="crm-muted">Not set</span> },
      { label: "Email", value: c.email ? <a className="crm-link" href={`mailto:${c.email}`}>{c.email}</a> : <span className="crm-muted">Not recorded</span> },
      { label: "Phone", value: c.phone ?? <span className="crm-muted">Not recorded</span> },
    ];
  } else if (section === "Leads") {
    const l = row as LeadRow;
    status = <Badge tone={LEAD_TONE[l.status] ?? "neutral"}>{humanize(l.status)}</Badge>;
    props = [
      { label: "Owner", value: person(l.owner_name) },
      { label: "Company", value: open("Companies", l.company_id, l.company_name) },
      { label: "Contact", value: open("Contacts", l.contact_id, l.contact_name) },
      { label: "Source", value: l.source ?? <span className="crm-muted">Not recorded</span> },
      { label: "Last activity", value: l.last_activity_at ? relativeTime(l.last_activity_at) : <span className="crm-muted">None recorded</span> },
      { label: "Created", value: formatDate(l.created_at) },
    ];
  } else if (section === "Opportunities") {
    const o = row as OpportunityRow;
    status = <Badge tone={stageTone(o.stage)}>{humanize(o.stage)}</Badge>;
    props = [
      { label: "Value", value: <span className="crm-num">{formatMoney(o.value, o.currency)}</span> },
      { label: "Expected close", value: o.expected_close_date ? formatDate(o.expected_close_date) : <span className="crm-muted">Not set</span> },
      { label: "Owner", value: person(o.owner_name) },
      { label: "Company", value: open("Companies", o.company_id, o.company_name) },
      { label: "Contact", value: open("Contacts", o.contact_id, o.contact_name) },
      { label: "Source lead", value: open("Leads", o.lead_id, o.lead_title) },
      ...(o.loss_reason ? [{ label: "Loss reason", value: o.loss_reason }] : []),
    ];
  } else if (section === "Tasks") {
    const t = row as TaskRow;
    status = <span className="crm-status-line"><Badge tone={PRIORITY_TONE[t.priority] ?? "neutral"}>{humanize(t.priority)}</Badge><span>{humanize(t.status)}</span></span>;
    props = [
      { label: "Due", value: t.due_at ? <span className={t.overdue ? "crm-late" : undefined}>{formatDate(t.due_at)}{t.overdue ? " · overdue" : ""}</span> : <span className="crm-muted">No deadline</span> },
      { label: "Assignee", value: person(t.assignee_name) },
      { label: "Lead", value: open("Leads", t.lead_id, t.lead_title) },
      { label: "Contact", value: open("Contacts", t.contact_id, t.contact_name) },
      { label: "Opportunity", value: open("Opportunities", t.opportunity_id, t.opportunity_title) },
    ];
  } else if (section === "Customer inquiries") {
    const i = row as InquiryRow;
    status = <Badge tone={archivedAt ? "red" : "blue"}>{archivedAt ? "Archived" : "Received"}</Badge>;
    props = [
      { label: "Company", value: open("Companies", i.company_id, i.company_name) },
      { label: "Lead", value: open("Leads", i.lead_id, i.lead_title) },
      { label: "Received", value: formatDate(i.created_at) },
    ];
  } else {
    const i = row as InteractionRow;
    status = <Badge tone={i.kind === "call" ? "purple" : i.kind === "email" ? "blue" : "neutral"}>{humanize(i.kind)}</Badge>;
    props = [
      { label: "Lead", value: open("Leads", i.lead_id, i.lead_title) },
      { label: "Company", value: open("Companies", i.company_id, i.company_name) },
      { label: "Recorded by", value: person(i.author_name) },
      { label: "Recorded", value: formatDate(i.created_at) },
    ];
  }

  const leadRow = section === "Leads" ? (row as LeadRow) : null;
  const convertBlocked = leadRow
    ? archivedAt ? "Restore this lead before converting it"
      : ["lost", "unqualified"].includes(leadRow.status) ? "Qualify this lead before converting it"
      : !leadRow.owner_user_id ? "Assign the lead before converting it" : null
    : null;
  const notes = section === "Companies" ? (row as CompanyRow).notes : section === "Leads" ? (row as LeadRow).notes : null;
  const body = section === "Customer inquiries" ? (row as InquiryRow).body : section === "Customer interactions" ? (row as InteractionRow).body : section === "Tasks" ? (row as TaskRow).description : null;
  const archivable = ["Companies", "Contacts", "Leads", "Opportunities", "Customer inquiries"].includes(section);
  const editable = section !== "Customer interactions" && !archivedAt;
  const activityGroups = (groups ?? []).filter((group) => group.section === "Customer interactions");
  const connected = (groups ?? []).filter((group) => group.section !== "Customer interactions");

  const stageRow = section === "Opportunities" ? (row as OpportunityRow) : null;
  const movable = stages.filter((stage) => stage.active !== false);

  return (
    <>
      <button type="button" className="drawer-backdrop" aria-label="Close record details" onClick={onClose} tabIndex={-1} />
      <aside className="drawer crm-detail-drawer" aria-label={`${name} details`} ref={panelRef} tabIndex={-1}>
        <div className="drawer-header">
          <div className="drawer-title-with-avatar">
            {canGoBack ? <Button size="icon" variant="ghost" aria-label="Back to previous record" onClick={onBack}><ArrowLeft size={16} /></Button> : null}
            <Avatar initials={initialsOf(name)} tone={section === "Leads" ? LEAD_TONE[(row as LeadRow).status] : "neutral"} />
            <div><p className="drawer-kicker">{SECTION_NOUN[section]}</p><h2>{name}</h2><p>{recordSubtitle(section, row)}</p></div>
          </div>
          <Button size="icon" variant="ghost" aria-label="Close record details" onClick={onClose}><X size={17} /></Button>
        </div>
        <div className="drawer-content">
          <div className="detail-status">{status}{updatedAt ? <span>Updated {relativeTime(updatedAt)}</span> : null}</div>
          {askKind && onAskAssistant && !archivedAt ? (
            <div className="assistant-entry">
              <Button size="sm" variant="secondary" onClick={() => onAskAssistant(askKind, row.id, name)}><Sparkles size={14} /> {CONTEXT_ACTION[askKind].label}</Button>
              <small>Opens the Assistant with this record attached. Nothing is sent until you ask.</small>
            </div>
          ) : null}
          <dl className="record-properties">
            {props.map((prop) => <div key={prop.label}><dt>{prop.label}</dt><dd>{prop.value}</dd></div>)}
          </dl>

          {stageRow && mover ? (
            <section className="drawer-section" aria-label="Stage">
              <div className="drawer-section-title"><h3>Stage</h3>{mover.busyId === stageRow.id ? <span role="status">Saving…</span> : null}</div>
              <label className="field">
                <span className="sr-only">Move opportunity to stage</span>
                <select value={stageRow.stage.toLowerCase()} disabled={mover.busyId !== null || Boolean(archivedAt)} onChange={(event) => mover.request(stageRow, event.target.value)}>
                  {!movable.some((stage) => stage.key === stageRow.stage.toLowerCase()) ? <option value={stageRow.stage.toLowerCase()} disabled>{humanize(stageRow.stage)} (not configured)</option> : null}
                  {movable.map((stage) => <option key={stage.key} value={stage.key}>{stage.label}</option>)}
                </select>
              </label>
              {mover.problem ? <div className="auth-error" role="alert"><AlertCircle size={15} />{mover.problem}</div> : null}
            </section>
          ) : null}

          {notes || body ? (
            <section className="drawer-section" aria-label="Notes">
              <div className="drawer-section-title"><h3>{section === "Customer inquiries" || section === "Customer interactions" ? "Message" : section === "Tasks" ? "Description" : "Notes"}</h3></div>
              <p className="detail-copy prewrap">{notes ?? body}</p>
              {section === "Customer inquiries" ? (
                <div className="inquiry-actions">
                  <Button size="sm" onClick={() => { void createFollowUp(`Follow up: ${(row as InquiryRow).subject}`, (row as InquiryRow).body).then(() => { onChanged(); onToast("Follow-up task created"); }).catch((error: unknown) => onToast(failureMessage(error))); }}>Create follow-up task</Button>
                </div>
              ) : null}
            </section>
          ) : null}

          {section === "Leads" ? <LeadPrediction leadId={row.id} /> : null}

          {groupsError ? <div className="auth-error" role="alert"><AlertCircle size={15} />Connected records could not be loaded: {groupsError}</div> : null}
          {connected.some((group) => group.total > 0) || groups === null ? (
            <section className="drawer-section" aria-label="Connected records">
              <div className="drawer-section-title"><h3>Connected records</h3></div>
              {groups === null && !groupsError ? <p className="detail-copy" role="status">Loading connected records…</p> : null}
              {connected.filter((group) => group.total > 0).map((group) => (
                <div className="related-group" key={group.label}>
                  <div className="related-head"><span>{group.label}</span><b>{group.total}</b></div>
                  <div className="related-list">
                    {group.items.map((item) => {
                      const text = describe(group.section, item);
                      return (
                        <button type="button" key={item.id} onClick={() => OPENABLE.includes(group.section) && onOpenRelated(group.section, item.id)}>
                          <span><strong>{text.title}</strong><small>{text.sub}</small></span><ChevronRight size={14} aria-hidden="true" />
                        </button>
                      );
                    })}
                  </div>
                  {group.total > group.items.length && group.filterKey !== "opportunity" ? (
                    <button type="button" className="text-button" onClick={() => onViewAll({ section: group.section, filters: { [group.filterKey]: { id: row.id, label: name } } })}>View all {group.total.toLocaleString("en-US")} {group.label.toLowerCase()}</button>
                  ) : null}
                </div>
              ))}
            </section>
          ) : null}

          {section === "Leads" || activityGroups.some((group) => group.total > 0) ? (
            <section className="drawer-section" aria-label="Activity">
              <div className="drawer-section-title"><h3>Activity</h3></div>
              {section === "Leads" && !archivedAt ? <InteractionComposer leadId={row.id} onLogged={() => { onChanged(); void loadRelated(section, row).then(setGroups).catch(() => undefined); onToast("Interaction recorded"); }} /> : null}
              {activityGroups.map((group) => (
                <ul className="mini-timeline" key={group.label} aria-label={group.label}>
                  {group.items.length === 0 ? <li className="crm-muted">No interactions recorded yet.</li> : null}
                  {group.items.map((item) => { const i = item as InteractionRow; return (
                    <li key={i.id}><span /><p><strong>{humanize(i.kind)}{i.lead_title && section === "Companies" ? ` · ${i.lead_title}` : ""}</strong><em>{i.body}</em><small>{i.author_name ? `${i.author_name} · ` : ""}{relativeTime(i.created_at)}</small></p></li>
                  ); })}
                </ul>
              ))}
              {activityGroups.map((group) => group.total > group.items.length ? <button type="button" key={`all-${group.label}`} className="text-button" onClick={() => onViewAll({ section: "Customer interactions", filters: section === "Leads" ? { lead: { id: row.id, label: name } } : { company: { id: row.id, label: name } } })}>View all {group.total} interactions</button> : null)}
            </section>
          ) : null}

          {section === "Leads" || section === "Opportunities" || section === "Companies" ? <IndustryFields section={section} recordId={row.id} onToast={onToast} /> : null}
          {section === "Customer interactions" ? <div className="permission-state"><LockKeyhole size={18} /><span><strong>Recorded history</strong><small>Interactions are an audit trail and cannot be edited here.</small></span></div> : null}
        </div>
        {(archivable && onArchive && onRestore) || (section === "Leads" && onConvert) || (editable && onEdit) ? <div className="drawer-footer">
          {archivable && onArchive && onRestore ? (archivedAt ? <Button variant="secondary" onClick={onRestore}><RotateCcw size={14} /> Restore</Button> : <Button variant="ghost" onClick={onArchive}><Archive size={14} /> Archive</Button>) : null}
          {section === "Leads" && onConvert ? <Button variant="secondary" disabled={Boolean(convertBlocked)} title={convertBlocked ?? undefined} onClick={onConvert}>Convert to opportunity</Button> : null}
          {editable && onEdit ? <Button variant="primary" onClick={onEdit}><Edit3 size={14} /> Edit</Button> : null}
        </div> : null}
      </aside>
    </>
  );
}

function InteractionComposer({ leadId, onLogged }: { leadId: string; onLogged: () => void }) {
  const [kind, setKind] = useState<string>("note");
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const inFlight = useRef(false);
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (inFlight.current) return;
    if (!text.trim()) { setError("Describe what happened."); return; }
    inFlight.current = true;
    setBusy(true);
    setError("");
    try {
      await saveRecord("Customer interactions", null, { lead_id: leadId, kind, body: text.trim() });
      setText("");
      onLogged();
    } catch (caught) {
      setError(caught instanceof ApiError ? caught.message : "The interaction was not saved.");
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }
  return (
    <form className="interaction-composer" onSubmit={(event) => void submit(event)}>
      <div className="field-row">
        <label className="field narrow"><span className="sr-only">Interaction type</span><select value={kind} onChange={(event) => setKind(event.target.value)}>{INTERACTION_KINDS.map((item) => <option key={item} value={item}>{humanize(item)}</option>)}</select></label>
        <label className="field"><span className="sr-only">What happened</span><input value={text} maxLength={4000} placeholder="Log a call, email or note" onChange={(event) => setText(event.target.value)} aria-invalid={error ? true : undefined} /></label>
        <Button type="submit" size="sm" variant="secondary" disabled={busy}>{busy ? "Saving…" : "Log"}</Button>
      </div>
      {error ? <small className="field-error" role="alert">{error}</small> : null}
    </form>
  );
}
