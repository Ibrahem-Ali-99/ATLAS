import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { AlertCircle, X } from "lucide-react";
import { ApiError } from "@/data/client";
import { saveRecord, searchEntities, type CompanyRow, type ContactRow, type CrmRow, type EntityKind, type EntityOption, type InquiryRow, type InteractionRow, type LeadRow, type OpportunityRow, type TaskRow } from "@/data/crmData";
import { humanize, INTERACTION_KINDS, LEAD_STATUSES, TASK_PRIORITIES, TASK_STATUSES, type CrmSection, type EntityRef } from "@/data/crmQuery";
import type { PipelineStage } from "@/data/resources";
import { Button, Modal } from "./components";

export type MemberOption = { user_id: string; full_name: string; email?: string };

// --- Searchable relationship picker ---------------------------------------------------------

export function EntityPicker({
  kind,
  value,
  onChange,
  scopeCompanyId,
  placeholder,
  invalid,
  describedBy,
  inputId,
}: {
  kind: EntityKind;
  value: EntityRef | null;
  onChange: (next: EntityRef | null) => void;
  scopeCompanyId?: string | null;
  placeholder?: string;
  invalid?: boolean;
  describedBy?: string;
  inputId?: string;
}) {
  const listId = useId();
  const [term, setTerm] = useState("");
  const [options, setOptions] = useState<EntityOption[]>([]);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [active, setActive] = useState(0);
  const ticket = useRef(0);
  useEffect(() => {
    if (!open) return;
    const mine = ++ticket.current;
    setBusy(true);
    setFailed(false);
    const timer = window.setTimeout(() => {
      searchEntities(kind, term, { companyId: scopeCompanyId })
        .then((rows) => { if (mine === ticket.current) { setOptions(rows); setActive(0); } })
        .catch(() => { if (mine === ticket.current) { setOptions([]); setFailed(true); } })
        .finally(() => { if (mine === ticket.current) setBusy(false); });
    }, term ? 200 : 0);
    return () => window.clearTimeout(timer);
  }, [open, term, kind, scopeCompanyId]);
  const pick = (option: EntityOption) => {
    onChange({ id: option.id, label: option.label });
    setTerm("");
    setOpen(false);
  };
  if (value && !open) {
    return (
      <span className="picker-chip">
        <span>{value.label || "Selected record"}</span>
        <button type="button" aria-label={`Clear ${kind}`} onClick={() => onChange(null)}><X size={13} /></button>
      </span>
    );
  }
  return (
    <div className="picker">
      <input
        id={inputId}
        role="combobox"
        aria-expanded={open}
        aria-controls={listId}
        aria-autocomplete="list"
        aria-invalid={invalid || undefined}
        aria-describedby={describedBy}
        aria-activedescendant={open && options[active] ? `${listId}-${active}` : undefined}
        autoComplete="off"
        value={term}
        placeholder={placeholder ?? `Search ${kind}s`}
        onFocus={() => setOpen(true)}
        onBlur={() => window.setTimeout(() => setOpen(false), 120)}
        onChange={(event) => { setTerm(event.target.value); setOpen(true); }}
        onKeyDown={(event) => {
          if (event.key === "ArrowDown") { event.preventDefault(); setOpen(true); setActive((index) => Math.min(options.length - 1, index + 1)); }
          else if (event.key === "ArrowUp") { event.preventDefault(); setActive((index) => Math.max(0, index - 1)); }
          else if (event.key === "Enter" && open && options[active]) { event.preventDefault(); pick(options[active]); }
          else if (event.key === "Escape" && open) { event.stopPropagation(); setOpen(false); }
        }}
      />
      {open ? (
        <ul className="picker-list" role="listbox" id={listId}>
          {busy && options.length === 0 ? <li className="picker-note" role="status">Searching…</li> : null}
          {failed ? <li className="picker-note" role="alert">The search failed. Try again.</li> : null}
          {!busy && !failed && options.length === 0 ? <li className="picker-note">{term ? "No matching records" : `No ${kind}s yet`}</li> : null}
          {options.map((option, index) => (
            <li key={option.id} id={`${listId}-${index}`} role="option" aria-selected={index === active} className={index === active ? "active" : undefined} onMouseDown={(event) => { event.preventDefault(); pick(option); }}>
              <strong>{option.label}</strong>{option.hint ? <small>{option.hint}</small> : null}
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

// --- Form plumbing ---------------------------------------------------------------------------

type Values = Record<string, unknown>;

function toLocalInput(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

const ref = (id: string | null | undefined, label: string | null | undefined): EntityRef | null => (id ? { id, label: label ?? "" } : null);

function initialValues(section: CrmSection, record: CrmRow | null, defaults: Values, currentUserId: string | null, firstStage: string): Values {
  if (section === "Companies") {
    const c = record as CompanyRow | null;
    return { name: c?.name ?? "", website: c?.website ?? "", industry: c?.industry ?? "", notes: c?.notes ?? "" };
  }
  if (section === "Contacts") {
    const c = record as ContactRow | null;
    return { full_name: c?.full_name ?? "", title: c?.title ?? "", email: c?.email ?? "", phone: c?.phone ?? "", company: ref(c?.company_id, c?.company_name) ?? (defaults.company as EntityRef | null) ?? null };
  }
  if (section === "Leads") {
    const l = record as LeadRow | null;
    return { title: l?.title ?? "", status: l?.status ?? "new", company: ref(l?.company_id, l?.company_name) ?? (defaults.company as EntityRef | null) ?? null, contact: ref(l?.contact_id, l?.contact_name) ?? (defaults.contact as EntityRef | null) ?? null, owner: l ? (l.owner_user_id ?? "") : (currentUserId ?? ""), source: l?.source ?? "", notes: l?.notes ?? "" };
  }
  if (section === "Opportunities") {
    const o = record as OpportunityRow | null;
    return { title: o?.title ?? "", stage: o?.stage ?? firstStage, value: o?.value == null ? "" : String(o.value), currency: o?.currency ?? "USD", close: o?.expected_close_date ? o.expected_close_date.slice(0, 10) : "", owner: o?.owner_user_id ?? currentUserId ?? "", company: ref(o?.company_id, o?.company_name) ?? (defaults.company as EntityRef | null) ?? null, contact: ref(o?.contact_id, o?.contact_name) ?? (defaults.contact as EntityRef | null) ?? null, lead: ref(o?.lead_id, o?.lead_title) ?? (defaults.lead as EntityRef | null) ?? null, loss_reason: o?.loss_reason ?? "" };
  }
  if (section === "Tasks") {
    const t = record as TaskRow | null;
    return { title: t?.title ?? "", description: t?.description ?? "", status: t?.status ?? "open", priority: t?.priority ?? "normal", due: toLocalInput(t?.due_at), assignee: t ? (t.assignee_user_id ?? "") : (currentUserId ?? ""), lead: ref(t?.lead_id, t?.lead_title) ?? (defaults.lead as EntityRef | null) ?? null };
  }
  if (section === "Customer inquiries") {
    const i = record as InquiryRow | null;
    return { subject: i?.subject ?? "", body: i?.body ?? "", company: ref(i?.company_id, i?.company_name) ?? (defaults.company as EntityRef | null) ?? null, lead: ref(i?.lead_id, i?.lead_title) ?? (defaults.lead as EntityRef | null) ?? null };
  }
  const i = record as InteractionRow | null;
  return { lead: ref(i?.lead_id, i?.lead_title) ?? (defaults.lead as EntityRef | null) ?? null, kind: i?.kind ?? "note", body: i?.body ?? "" };
}

const text = (v: unknown) => String(v ?? "").trim();
const orNull = (v: unknown) => text(v) || null;
const idOf = (v: unknown) => (v as EntityRef | null)?.id ?? null;

function buildBody(section: CrmSection, v: Values, editing: boolean): Values {
  if (section === "Companies") return { name: text(v.name), website: orNull(v.website), industry: orNull(v.industry), notes: orNull(v.notes) };
  if (section === "Contacts") return { full_name: text(v.full_name), title: orNull(v.title), email: orNull(v.email), phone: orNull(v.phone), company_id: idOf(v.company) };
  if (section === "Leads") {
    const body: Values = { title: text(v.title), status: v.status, company_id: idOf(v.company), contact_id: idOf(v.contact), source: orNull(v.source), notes: orNull(v.notes) };
    if (editing || text(v.owner)) body.owner_user_id = orNull(v.owner);
    return body;
  }
  if (section === "Opportunities") {
    const body: Values = { title: text(v.title), stage: v.stage, value: text(v.value) ? Number(v.value) : null, currency: text(v.currency).toUpperCase() || "USD", expected_close_date: text(v.close) ? `${text(v.close)}T00:00:00Z` : null, company_id: idOf(v.company), contact_id: idOf(v.contact), lead_id: idOf(v.lead), loss_reason: orNull(v.loss_reason) };
    if (text(v.owner)) body.owner_user_id = text(v.owner);
    return body;
  }
  if (section === "Tasks") {
    const due = text(v.due) ? new Date(text(v.due)).toISOString() : null;
    if (editing) return { status: v.status, priority: v.priority, assignee_user_id: orNull(v.assignee), due_at: due };
    const body: Values = { title: text(v.title), description: orNull(v.description), priority: v.priority, lead_id: idOf(v.lead) };
    if (due) body.due_at = due;
    if (text(v.assignee)) body.assignee_user_id = text(v.assignee);
    return body;
  }
  if (section === "Customer inquiries") return { subject: text(v.subject), body: text(v.body), company_id: idOf(v.company), lead_id: idOf(v.lead) };
  return { lead_id: idOf(v.lead), kind: v.kind, body: text(v.body) };
}

/** Client-side checks only catch obvious omissions; the server remains the authority. */
function localErrors(section: CrmSection, v: Values, editing: boolean): Record<string, string> {
  const errors: Record<string, string> = {};
  const need = (key: string, field: string, message: string) => { if (!text(v[key])) errors[field] = message; };
  if (section === "Companies") need("name", "name", "Enter the company name.");
  if (section === "Contacts") need("full_name", "full_name", "Enter the contact's name.");
  if (section === "Leads") need("title", "title", "Enter a lead title.");
  if (section === "Opportunities") {
    need("title", "title", "Enter a deal name.");
    if (text(v.value) && (!Number.isFinite(Number(v.value)) || Number(v.value) < 0)) errors.value = "Enter a value of zero or more.";
    if (text(v.currency).length !== 3) errors.currency = "Use a three-letter currency code.";
  }
  if (section === "Tasks" && !editing) need("title", "title", "Enter a task title.");
  if (section === "Customer inquiries") { need("subject", "subject", "Enter a subject."); need("body", "body", "Enter the inquiry message."); }
  if (section === "Customer interactions") { if (!idOf(v.lead)) errors.lead_id = "Choose the lead this was recorded on."; need("body", "body", "Describe the interaction."); }
  if (section === "Contacts" && text(v.email) && !/^\S+@\S+\.\S+$/.test(text(v.email))) errors.email = "Enter a valid email address.";
  return errors;
}

const SERVER_FIELD: Record<string, string> = { stage: "stage", expected_close_date: "close", owner_user_id: "owner", assignee_user_id: "assignee", company_id: "company", contact_id: "contact", lead_id: "lead", due_at: "due", probability: "stage" };

function Field({ label, required, error, hint, children, id, wide }: { label: string; required?: boolean; error?: string; hint?: string; children: ReactNode; id: string; wide?: boolean }) {
  return (
    <div className={`field${wide ? " field-wide" : ""}`}>
      <label htmlFor={id}><span>{label}{required ? <i className="req" aria-hidden="true"> *</i> : <em className="opt"> Optional</em>}</span></label>
      {children}
      {error ? <small className="field-error" id={`${id}-error`} role="alert">{error}</small> : hint ? <small className="field-help">{hint}</small> : null}
    </div>
  );
}

export function RecordForm({
  section,
  record,
  defaults,
  members,
  stages,
  currentUserId,
  singular,
  onClose,
  onSaved,
}: {
  section: CrmSection;
  record: CrmRow | null;
  defaults: Values;
  members: MemberOption[];
  stages: PipelineStage[];
  currentUserId: string | null;
  singular: string;
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  const editing = record !== null;
  const activeStages = stages.filter((stage) => stage.active !== false);
  const firstStage = activeStages[0]?.key ?? "new";
  const [values, setValues] = useState<Values>(() => initialValues(section, record, defaults, currentUserId, firstStage));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const inFlight = useRef(false);
  const uid = useId();
  const set = (key: string, value: unknown) => setValues((current) => ({ ...current, [key]: value }));
  const fid = (key: string) => `${uid}-${key}`;
  const err = (key: string) => errors[key];
  const company = values.company as EntityRef | null | undefined;
  const stageOptions = useMemo(() => {
    const current = String(values.stage ?? "");
    const known = activeStages.some((stage) => stage.key === current);
    return { known, current };
  }, [activeStages, values.stage]);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (inFlight.current) return;
    const local = localErrors(section, values, editing);
    setFormError("");
    if (Object.keys(local).length) { setErrors(local); return; }
    inFlight.current = true;
    setSubmitting(true);
    setErrors({});
    try {
      await saveRecord(section, record?.id ?? null, buildBody(section, values, editing));
      onSaved(editing ? `${singular[0].toUpperCase()}${singular.slice(1)} updated` : `${singular[0].toUpperCase()}${singular.slice(1)} created`);
    } catch (caught) {
      if (caught instanceof ApiError) {
        const mapped: Record<string, string> = {};
        for (const [field, message] of Object.entries(caught.fieldErrors)) mapped[SERVER_FIELD[field] ?? field] = message;
        if (Object.keys(mapped).length) setErrors(mapped);
        setFormError(Object.keys(mapped).length ? "The server rejected some values. Fix the marked fields and save again." : caught.message);
      } else setFormError("The request failed. Nothing was saved.");
    } finally {
      inFlight.current = false;
      setSubmitting(false);
    }
  }

  const memberSelect = (key: string, label: string, optionalText: string) => (
    <Field label={label} id={fid(key)} error={err(key)} hint={optionalText}>
      <select id={fid(key)} value={String(values[key] ?? "")} onChange={(event) => set(key, event.target.value)} aria-invalid={err(key) ? true : undefined}>
        <option value="">Unassigned</option>
        {members.map((member) => <option key={member.user_id} value={member.user_id}>{member.full_name}</option>)}
      </select>
    </Field>
  );
  const picker = (key: string, apiKey: string, label: string, kind: EntityKind, scope?: string | null, hint?: string, required?: boolean) => (
    <Field label={label} id={fid(key)} error={err(key) ?? err(apiKey)} hint={hint} required={required}>
      <EntityPicker kind={kind} inputId={fid(key)} value={(values[key] as EntityRef | null) ?? null} scopeCompanyId={scope} invalid={Boolean(err(key) ?? err(apiKey))} describedBy={err(key) ?? err(apiKey) ? `${fid(key)}-error` : undefined} onChange={(next) => {
        set(key, next);
        if (key === "company") { set("contact", null); if (section === "Opportunities") set("lead", null); }
      }} />
    </Field>
  );
  const input = (key: string, label: string, opts: { required?: boolean; type?: string; hint?: string; placeholder?: string; max?: number } = {}) => (
    <Field label={label} id={fid(key)} required={opts.required} error={err(key)} hint={opts.hint}>
      <input id={fid(key)} type={opts.type ?? "text"} value={String(values[key] ?? "")} maxLength={opts.max} placeholder={opts.placeholder} onChange={(event) => set(key, event.target.value)} aria-invalid={err(key) ? true : undefined} aria-describedby={err(key) ? `${fid(key)}-error` : undefined} autoFocus={opts.required && !editing && key === "title"} />
    </Field>
  );
  const area = (key: string, label: string, required = false, max = 4000) => (
    <Field label={label} id={fid(key)} required={required} error={err(key)} wide>
      <textarea id={fid(key)} value={String(values[key] ?? "")} maxLength={max} onChange={(event) => set(key, event.target.value)} aria-invalid={err(key) ? true : undefined} />
    </Field>
  );

  const heading = editing ? `Edit ${singular}` : `New ${singular}`;
  return (
    <Modal open title={heading} description={editing ? "Changes are validated by the server before they are saved." : `Fields marked * are required.`} onClose={() => { if (!submitting) onClose(); }}>
      <form onSubmit={(event) => void submit(event)} noValidate>
        <div className="dialog-body form-grid">
          {section === "Companies" && (<>
            {input("name", "Company name", { required: true, max: 200 })}
            <div className="field-row">{input("website", "Website", { max: 300, placeholder: "example.com" })}{input("industry", "Industry", { max: 120 })}</div>
            {area("notes", "Notes")}
          </>)}
          {section === "Contacts" && (<>
            {input("full_name", "Full name", { required: true, max: 200 })}
            <div className="field-row">{input("title", "Role", { max: 120 })}{picker("company", "company_id", "Company", "company")}</div>
            <div className="field-row">{input("email", "Email", { type: "email", max: 320 })}{input("phone", "Phone", { max: 40 })}</div>
          </>)}
          {section === "Leads" && (<>
            {input("title", "Lead title", { required: true, max: 200 })}
            <div className="field-row">
              <Field label="Status" id={fid("status")} error={err("status")}>
                <select id={fid("status")} value={String(values.status)} onChange={(event) => set("status", event.target.value)}>{LEAD_STATUSES.map((status) => <option key={status} value={status}>{humanize(status)}</option>)}</select>
              </Field>
              {memberSelect("owner", "Owner", "Leave unassigned to route later.")}
            </div>
            <div className="field-row">{picker("company", "company_id", "Company", "company")}{picker("contact", "contact_id", "Contact", "contact", company?.id, company ? "Limited to this company's contacts." : "Choose a company to narrow the list.")}</div>
            <div className="field-row">{input("source", "Source", { max: 120, placeholder: "Referral, website…" })}</div>
            {area("notes", "Notes")}
          </>)}
          {section === "Opportunities" && (<>
            {input("title", "Deal name", { required: true, max: 200 })}
            <div className="field-row">
              <Field label="Stage" id={fid("stage")} error={err("stage")} required>
                <select id={fid("stage")} value={stageOptions.current} onChange={(event) => set("stage", event.target.value)} aria-invalid={err("stage") ? true : undefined}>
                  {!stageOptions.known && stageOptions.current ? <option value={stageOptions.current} disabled>{humanize(stageOptions.current)} (not configured)</option> : null}
                  {activeStages.map((stage) => <option key={stage.key} value={stage.key}>{stage.label}</option>)}
                </select>
              </Field>
              {memberSelect("owner", "Owner", "Required by the pipeline.")}
            </div>
            <div className="field-row">{picker("company", "company_id", "Company", "company")}{picker("contact", "contact_id", "Contact", "contact", company?.id)}</div>
            <div className="field-row">{picker("lead", "lead_id", "Source lead", "lead", company?.id, "A lead must belong to the same company.")}</div>
            <div className="field-row">{input("value", "Value", { type: "number", hint: "Amounts are never converted between currencies." })}{input("currency", "Currency", { max: 3, required: true })}{input("close", "Expected close", { type: "date" })}</div>
            {input("loss_reason", "Loss reason", { max: 240, hint: "Only meaningful when the deal is lost." })}
          </>)}
          {section === "Tasks" && (<>
            {editing ? (
              <div className="field"><span className="field-static">{(record as TaskRow).title}</span><small className="field-help">The title is fixed. Create a new task to change it.</small></div>
            ) : (<>{input("title", "Task title", { required: true, max: 200 })}{area("description", "Description", false, 2000)}</>)}
            <div className="field-row">
              {editing ? (
                <Field label="Status" id={fid("status")} error={err("status")}><select id={fid("status")} value={String(values.status)} onChange={(event) => set("status", event.target.value)}>{TASK_STATUSES.map((status) => <option key={status} value={status}>{humanize(status)}</option>)}</select></Field>
              ) : null}
              <Field label="Priority" id={fid("priority")} error={err("priority")}><select id={fid("priority")} value={String(values.priority)} onChange={(event) => set("priority", event.target.value)}>{TASK_PRIORITIES.map((priority) => <option key={priority} value={priority}>{humanize(priority)}</option>)}</select></Field>
            </div>
            <div className="field-row">{input("due", "Due", { type: "datetime-local" })}{memberSelect("assignee", "Assignee", "")}</div>
            {!editing ? <div className="field-row">{picker("lead", "lead_id", "Related lead", "lead")}</div> : null}
          </>)}
          {section === "Customer inquiries" && (<>
            {input("subject", "Subject", { required: true, max: 200 })}
            {area("body", "Message", true, 8000)}
            <div className="field-row">{picker("company", "company_id", "Company", "company")}{picker("lead", "lead_id", "Related lead", "lead", company?.id)}</div>
          </>)}
          {section === "Customer interactions" && (<>
            {picker("lead", "lead_id", "Lead", "lead", undefined, undefined, true)}
            <Field label="Type" id={fid("kind")}><select id={fid("kind")} value={String(values.kind)} onChange={(event) => set("kind", event.target.value)}>{INTERACTION_KINDS.map((kind) => <option key={kind} value={kind}>{humanize(kind)}</option>)}</select></Field>
            {area("body", "What happened", true)}
          </>)}
        </div>
        {formError ? <div className="auth-error form-error" role="alert"><AlertCircle size={15} />{formError}</div> : null}
        <div className="dialog-footer">
          <Button type="button" onClick={onClose} disabled={submitting}>Cancel</Button>
          <Button type="submit" variant="primary" disabled={submitting} aria-busy={submitting}>{submitting ? "Saving…" : editing ? "Save changes" : `Create ${singular}`}</Button>
        </div>
      </form>
    </Modal>
  );
}
