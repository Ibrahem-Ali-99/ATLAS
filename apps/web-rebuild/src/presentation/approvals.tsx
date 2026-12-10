import { useEffect, useMemo, useState } from "react";
import {
  ArrowRight,
  BadgeCheck,
  Ban,
  Building2,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  CircleAlert,
  Code2,
  FileCheck2,
  Filter,
  LoaderCircle,
  LockKeyhole,
  Search,
  ShieldCheck,
  Target,
  X,
  XCircle,
} from "lucide-react";
import { decideApprovalRow, executeApprovalRow, failureMessage, listApprovalRows, loadTeam } from "@/data/resources";
import { Badge, Button, Modal, type Tone } from "./components";
import { formatActionType as actionLabel } from "./actionLabels";

type ApprovalStatus = "Pending" | "Approved" | "Rejected" | "Executed" | "Failed" | "Executing";
type SummaryRow = { label: string; value: string };
type Approval = {
  id: string;
  title: string;
  action: string;
  requester: string;
  company: string;
  status: ApprovalStatus;
  created: string;
  destination: string;
  actionType: string;
  rationale: string;
  restricted?: boolean;
  payload: Record<string, unknown>;
  summary: SummaryRow[];
  outcome: string;
};

function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

function nested(payload: Record<string, unknown>, key: string): Record<string, unknown> | null {
  const value = payload[key];
  return value && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : null;
}

function firstText(...values: unknown[]): string {
  for (const value of values) {
    const next = text(value);
    if (next) return next;
  }
  return "";
}

function humanizeWhen(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  try {
    return date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short", timeZoneName: "short" });
  } catch {
    return date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  }
}

const APPROVAL_STATUS_MAP: Record<string, ApprovalStatus> = {
  pending: "Pending",
  approved: "Approved",
  rejected: "Rejected",
  executed: "Executed",
  failed: "Failed",
  executing: "Executing",
  needs_attention: "Failed",
  expired: "Rejected",
};

function approvalStatusFor(rowStatus: string): ApprovalStatus {
  return APPROVAL_STATUS_MAP[rowStatus] ?? (rowStatus ? (rowStatus.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase()) as ApprovalStatus) : "Failed");
}

function leadIdFrom(payload: Record<string, unknown>): string | null {
  const argumentsPayload = nested(payload, "arguments");
  const value = firstText(payload.lead_id, argumentsPayload?.lead_id, nested(payload, "lead")?.id);
  return value || null;
}

function buildSummary(
  actionType: string,
  payload: Record<string, unknown>,
  resolved: { title?: string; company?: string; contact?: string; status?: string } | null,
  requester: string,
): { title: string; company: string; action: string; summary: SummaryRow[]; outcome: string; destination: string } {
  const argumentsPayload = nested(payload, "arguments");
  const company = firstText(resolved?.company, payload.company_name, payload.company, nested(payload, "lead")?.company_name) || "Workspace record";
  const contact = firstText(resolved?.contact, payload.contact_name, payload.contact, nested(payload, "lead")?.contact_name);
  const title = firstText(resolved?.title, payload.title, payload.subject, payload.lead_title, nested(payload, "lead")?.title) || actionLabel(actionType);
  const reason = firstText(payload.body, payload.notes, payload.message, payload.reason, payload.summary, argumentsPayload?.note);
  const rows: SummaryRow[] = [{ label: "Requested action", value: actionLabel(actionType) }];
  if (company && company !== "Workspace record") rows.push({ label: "Customer or company", value: company });
  if (contact) rows.push({ label: "Contact", value: contact });
  rows.push({ label: "Requesting agent or workflow", value: requester });
  if (reason) rows.push({ label: "Reason for the proposal", value: reason.slice(0, 280) });

  const missing = (label: string) => rows.push({ label, value: "Not provided in this proposal" });

  if (actionType === "update_lead") {
    rows.push({ label: "Lead identity", value: title });
    rows.push({ label: "Associated company", value: company !== "Workspace record" ? company : "Not provided in this proposal" });
    const existingStatus = firstText(resolved?.status);
    const proposedStatus = firstText(payload.status, argumentsPayload?.status, nested(payload, "proposal")?.status);
    if (existingStatus) rows.push({ label: "Existing field values", value: `Status: ${existingStatus.replaceAll("_", " ")}` });
    else missing("Existing field values");
    if (proposedStatus) rows.push({ label: "Proposed field values", value: `Status: ${proposedStatus.replaceAll("_", " ")}` });
    else missing("Proposed field values");
    const proposedNotes = firstText(payload.notes, argumentsPayload?.notes, reason);
    if (proposedNotes) rows.push({ label: "Reason for the change", value: proposedNotes.slice(0, 240) });
    else missing("Reason for the change");
    rows.push({ label: "Expected outcome", value: "Lead record is updated after approval and execution." });
  } else if (actionType === "request_appointment") {
    rows.push({ label: "Customer or contact", value: contact || title || "Not provided in this proposal" });
    rows.push({ label: "Associated company", value: company !== "Workspace record" ? company : "Not provided in this proposal" });
    const purpose = firstText(payload.purpose, payload.subject, payload.title, argumentsPayload?.purpose, reason);
    if (purpose) rows.push({ label: "Purpose", value: purpose.slice(0, 240) });
    else missing("Purpose");
    const starts = firstText(payload.starts_at, payload.start_at, argumentsPayload?.starts_at);
    const ends = firstText(payload.ends_at, payload.end_at, argumentsPayload?.ends_at);
    const timezone = firstText(payload.timezone, payload.time_zone, argumentsPayload?.timezone);
    if (starts) rows.push({ label: "Proposed date and time", value: ends ? `${humanizeWhen(starts)} – ${humanizeWhen(ends)}` : humanizeWhen(starts) });
    else missing("Proposed date and time");
    if (timezone) rows.push({ label: "Time zone", value: timezone });
    else if (starts) rows.push({ label: "Time zone", value: "Shown in your local time zone" });
    else missing("Time zone");
    const destination = firstText(payload.provider_calendar_id)
      ? "Connected external calendar (authorization-gated)"
      : "Internal ATLAS calendar reservation";
    rows.push({ label: "Booking destination", value: destination });
    rows.push({ label: "Expected result", value: "Appointment is recorded for the linked customer after controlled execution." });
  } else if (actionType === "prepare_customer_response") {
    const recipient = firstText(payload.to, payload.recipient, payload.email, contact);
    const channel = firstText(payload.channel, payload.delivery_mode) || "email";
    const subject = firstText(payload.subject, payload.title);
    const message = firstText(payload.body, payload.message);
    const conversation = firstText(payload.conversation_id, payload.inbox_conversation_id, payload.thread_id);
    if (recipient) rows.push({ label: "Recipient", value: recipient });
    else missing("Recipient");
    rows.push({ label: "Channel", value: channel });
    if (message) rows.push({ label: "Proposed message", value: message.slice(0, 320) });
    else if (subject) rows.push({ label: "Proposed message", value: subject });
    else missing("Proposed message");
    if (conversation) rows.push({ label: "Associated conversation", value: conversation });
    else missing("Associated conversation");
    rows.push({
      label: "Delivery restrictions",
      value: channel === "whatsapp"
        ? "WhatsApp delivery stays authorization-gated and uses only the approved recipient."
        : "Live customer messaging stays disabled unless a connected provider is authorized; sandbox delivery does not reach customers.",
    });
    rows.push({ label: "Expected outcome", value: "Response draft is approved for sandbox or authorized delivery handling." });
  } else if (actionType === "create_task" || actionType.includes("task")) {
    const taskTitle = firstText(payload.title, payload.task_title, argumentsPayload?.title) || title;
    const description = firstText(payload.description, payload.body, payload.notes, argumentsPayload?.description, reason);
    const assignee = firstText(payload.assignee_name, payload.assignee, argumentsPayload?.assignee_id);
    const priority = firstText(payload.priority, argumentsPayload?.priority);
    const deadline = firstText(payload.due_at, payload.deadline, argumentsPayload?.due_at);
    rows.push({ label: "Task title", value: taskTitle });
    if (description) rows.push({ label: "Description", value: description.slice(0, 280) });
    else missing("Description");
    if (assignee) rows.push({ label: "Assignee", value: assignee });
    else missing("Assignee");
    if (priority) rows.push({ label: "Priority", value: priority });
    else missing("Priority");
    if (deadline) rows.push({ label: "Deadline", value: humanizeWhen(deadline) });
    else missing("Deadline");
    rows.push({ label: "Related customer or business record", value: company !== "Workspace record" ? company : contact || title || "Not provided in this proposal" });
    rows.push({ label: "Expected outcome", value: "Internal task is created after approval." });
  } else if (actionType === "assign_owner") {
    const owner = firstText(payload.owner_name, payload.owner_id, argumentsPayload?.owner_id);
    if (owner) rows.push({ label: "Proposed owner", value: owner });
    else missing("Proposed owner");
    rows.push({ label: "Expected outcome", value: "Lead ownership is assigned after approval." });
  } else {
    rows.push({ label: "Expected outcome", value: "Stored proposal is applied only after review and controlled execution." });
  }

  if (leadIdFrom(payload)) rows.push({ label: "Affected business records", value: `Lead · ${title}` });

  return {
    title,
    company,
    action: reason || actionLabel(actionType),
    summary: rows,
    outcome: rows.find((row) => row.label === "Expected outcome")?.value || "Controlled execution after review.",
    destination: actionLabel(actionType),
  };
}

function mapApproval(
  row: { id: string; status: string; action_type: string; payload: Record<string, unknown> | null; created_at: string; decision_note: string | null; execution_error: string | null; requested_by: string },
  names: Map<string, string>,
  leads: Map<string, { title?: string; company?: string; contact?: string; status?: string }>,
): Approval {
  const requester = names.get(row.requested_by) || "Workspace member";
  const payload = row.payload && typeof row.payload === "object" ? row.payload : {};
  const lead = leadIdFrom(payload);
  const resolved = lead ? leads.get(lead) || null : null;
  const built = buildSummary(row.action_type, payload, resolved, requester);
  return {
    id: row.id,
    title: built.title,
    action: built.action,
    requester,
    company: built.company,
    status: approvalStatusFor(row.status),
    created: String(row.created_at || "").slice(0, 10),
    destination: built.destination,
    actionType: row.action_type,
    rationale: row.decision_note || row.execution_error || built.outcome,
    payload,
    summary: built.summary,
    outcome: built.outcome,
  };
}

const toneFor = (status: ApprovalStatus): Tone =>
  status === "Pending" ? "amber" : status === "Executing" ? "blue" : status === "Executed" || status === "Approved" ? "green" : "red";

export function ApprovalsWorkspace({
  onToast,
  onOpenCrm,
  onCountsChange,
}: {
  onToast: (message: string) => void;
  onOpenCrm?: (query: string) => void;
  onCountsChange?: () => void;
}) {
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [pendingTotal, setPendingTotal] = useState(0);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("All statuses");
  const [selected, setSelected] = useState<Approval | null>(null);
  const [reviewed, setReviewed] = useState<string[]>([]);
  const [confirm, setConfirm] = useState<"approve" | "reject" | null>(null);
  const [reason, setReason] = useState("");
  const [loading, setLoading] = useState(false);
  const [techOpen, setTechOpen] = useState(false);
  const filtered = useMemo(() => approvals.filter((approval) =>
    `${approval.title} ${approval.company} ${approval.requester}`.toLowerCase().includes(search.toLowerCase()) &&
    (status === "All statuses" || approval.status === status),
  ), [approvals, search, status]);
  const reload = async () => {
    const snapshot = await listApprovalRows();
    let names = new Map<string, string>();
    try {
      const team = await loadTeam();
      names = new Map((Array.isArray(team) ? team : []).map((member) => [member.user_id, member.full_name]));
    } catch {
      names = new Map();
    }
    const mapped = (snapshot.items || []).map((row) => {
      try {
        return mapApproval(row, names, new Map());
      } catch (error) {
        return {
          id: row.id,
          title: row.action_type || "Approval request",
          action: row.action_type || "Approval request",
          requester: names.get(row.requested_by) || "Workspace member",
          company: "Workspace record",
          status: approvalStatusFor(row.status),
          created: String(row.created_at || "").slice(0, 10),
          destination: row.action_type || "approval",
          actionType: row.action_type,
          rationale: error instanceof Error ? error.message : "Could not summarize this request.",
          payload: row.payload || {},
          summary: [{ label: "Requested action", value: row.action_type || "approval" }],
          outcome: "Review the technical details before deciding.",
        };
      }
    });
    setPendingTotal(snapshot.pendingTotal);
    setApprovals(mapped);
    setSelected((current) => (current ? mapped.find((item) => item.id === current.id) || null : null));
    onCountsChange?.();
  };
  useEffect(() => {
    reload().catch((error: unknown) => onToast(failureMessage(error)));
  }, [onToast]);
  const decide = () => {
    if (!selected || !confirm) return;
    setLoading(true);
    void decideApprovalRow(selected.id, confirm, reason).then(() => { onToast(confirm === "approve" ? "Approval confirmed" : "Request rejected"); setConfirm(null); setReason(""); return reload(); }).catch((error: unknown) => onToast(failureMessage(error))).finally(() => setLoading(false));
  };
  const external = selected?.actionType === "prepare_customer_response" || selected?.actionType === "request_appointment";
  const retry = () => {
    if (!selected) return;
    setLoading(true);
    void executeApprovalRow(selected.id).then(() => { onToast("Execution recorded"); return reload(); }).catch((error: unknown) => onToast(failureMessage(error))).finally(() => setLoading(false));
  };
  return (
    <main className="module-main operations-main">
      <div className="module-heading"><div><div className="eyebrow"><span className="live-dot" /> Governed actions</div><h1>Approvals</h1><p>Review proposed workspace changes before they are executed.</p></div><Badge tone="amber">{pendingTotal} pending</Badge></div>
      <section className="panel operations-panel">
        <div className="operations-toolbar"><label className="module-search"><Search size={15} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search approval requests" aria-label="Search approval requests" />{search && <button onClick={() => setSearch("")} aria-label="Clear search"><X size={14} /></button>}</label><label className="toolbar-select"><Filter size={14} /><select value={status} onChange={(event) => setStatus(event.target.value)} aria-label="Filter by approval status"><option>All statuses</option><option>Pending</option><option>Approved</option><option>Rejected</option><option>Executed</option><option>Failed</option><option>Executing</option></select></label></div>
        <div className="operations-table approvals-table" aria-label="Approval review queue">
          <div className="operations-row head"><span>Request</span><span>Requester</span><span>Affected account</span><span>Status</span><span>Created</span><span /></div>
          {filtered.length ? filtered.map((approval) => <button className="operations-row" type="button" key={approval.id} data-approval-status={approval.status} onClick={() => { setSelected(approval); setReason(""); setTechOpen(false); }}>
            <span className="operation-primary"><span className="operation-icon"><FileCheck2 size={15} /></span><span><strong>{approval.title}</strong><small>{approval.summary.find((row) => row.label === "Purpose" || row.label === "Proposed message" || row.label === "Task title" || row.label === "Reason for the change")?.value || approval.summary.find((row) => row.label === "Customer or contact" || row.label === "Associated company")?.value || approval.summary.find((row) => row.label === "Requested action")?.value || approval.destination}</small></span></span>
            <span>{approval.requester}</span><span>{approval.company}</span><span><Badge tone={toneFor(approval.status)}>{approval.status}</Badge></span><span>{approval.created}</span><ChevronRight size={15} />
          </button>) : <div className="module-empty"><BadgeCheck size={25} /><strong>No approval requests found</strong><p>Change the search or status filter to see other requests.</p><Button size="sm" onClick={() => { setSearch(""); setStatus("All statuses"); }}>Clear filters</Button></div>}
        </div>
      </section>

      {selected && <><button className="drawer-backdrop" aria-label="Close approval details" onClick={() => setSelected(null)} /><aside className="drawer operations-drawer" aria-label={`${selected.title} approval details`}>
        <div className="drawer-header"><div><h2>{selected.title}</h2><p>{actionLabel(selected.actionType)} · Created {selected.created}</p></div><Button size="icon" variant="ghost" aria-label="Close approval details" onClick={() => setSelected(null)}><X size={17} /></Button></div>
        <div className="drawer-content">
          <div className="detail-status"><Badge tone={toneFor(selected.status)}>{selected.status}</Badge><span>{selected.requester}</span></div>
          {selected.restricted && <div className="permission-state"><LockKeyhole size={18} /><span><strong>Administrator review required</strong><small>You can inspect this request, but only an administrator can approve or reject it.</small></span></div>}
          <section className="approval-detail-section"><h3>Business summary</h3><div className="approval-summary-grid">{selected.summary.map((row) => <div key={row.label}><span>{row.label}</span><strong>{row.value}</strong></div>)}</div></section>
          <section className="approval-detail-section"><h3>Proposed action</h3><div className="proposed-change"><Target size={17} /><div><strong>{selected.summary.find((row) => row.label === "Requested action")?.value || selected.destination}</strong><p>{selected.outcome}</p></div></div></section>
          <section className="approval-detail-section"><h3>Affected records</h3><button className="affected-record" onClick={() => onOpenCrm ? onOpenCrm(selected.company) : onToast(selected.company)}><Building2 size={15} /><span><strong>{selected.company}</strong><small>{selected.title}</small></span><ChevronRight size={14} /></button></section>
          <section className="approval-detail-section"><button className="tech-details-toggle" onClick={() => setTechOpen((open) => !open)} aria-expanded={techOpen}><span><Code2 size={14} /> Technical details</span>{techOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}</button>{techOpen && <pre><code>{JSON.stringify(selected.payload, null, 2)}</code></pre>}</section>
          {selected.status === "Failed" && !external && <div className="state-banner error"><CircleAlert size={16} /><span><strong>Execution failed</strong><small>{selected.rationale}</small></span><Button size="sm" disabled={loading} onClick={retry}>{loading ? <LoaderCircle size={13} /> : <ArrowRight size={13} />} Retry</Button></div>}
          {external && <div className="permission-state"><LockKeyhole size={18} /><span><strong>Customer delivery stays stopped</strong><small>Approving this request does not send a message or book an external calendar event without authorized connections.</small></span></div>}
          {selected.status === "Executed" && <div className="execution-result"><CheckCircle2 size={17} /><span><strong>Execution completed</strong><small>The reviewed action was applied to the linked business records.</small></span></div>}
          {selected.status === "Rejected" && <div className="execution-result rejected"><XCircle size={17} /><span><strong>Request rejected</strong><small>No workspace changes were applied.</small></span></div>}
          {selected.status === "Pending" && !reviewed.includes(selected.id) && <div className="review-gate"><ShieldCheck size={18} /><div><strong>Review required</strong><p>Inspect the business summary, expected outcome, and affected records before continuing.</p></div><Button size="sm" onClick={() => setReviewed([...reviewed, selected.id])}><Check size={13} /> Mark review complete</Button></div>}
        </div>
        <div className="drawer-footer">{selected.status === "Approved" && !external ? <Button variant="primary" disabled={loading} onClick={retry}>{loading ? <LoaderCircle size={14} /> : <Check size={14} />} Execute stored action</Button> : <><Button disabled={selected.status !== "Pending" || selected.restricted || !reviewed.includes(selected.id)} onClick={() => setConfirm("reject")}><Ban size={14} /> Reject</Button><Button variant="primary" disabled={selected.status !== "Pending" || selected.restricted || !reviewed.includes(selected.id)} onClick={() => setConfirm("approve")}><Check size={14} /> Approve</Button></>}</div>
      </aside></>}

      <Modal open={confirm !== null} title={confirm === "approve" ? "Approve request?" : "Reject request?"} description={confirm === "approve" ? "The request will be approved for controlled execution." : "Explain why this request should not proceed."} onClose={() => setConfirm(null)}>
        <div className="dialog-body">{confirm === "approve" ? <div className="review-callout"><ShieldCheck size={17} /><span><strong>Review complete</strong><p>You reviewed the business summary, expected outcome, and affected records.</p></span></div> : <label className="field"><span>Rejection reason</span><textarea autoFocus value={reason} onChange={(event) => setReason(event.target.value)} placeholder="Provide a reason for the requester" /></label>}</div>
        <div className="dialog-footer"><Button onClick={() => setConfirm(null)}>Cancel</Button><Button variant={confirm === "approve" ? "primary" : "danger"} disabled={confirm === "reject" && reason.trim().length < 8} onClick={decide}>{confirm === "approve" ? "Confirm approval" : "Reject request"}</Button></div>
      </Modal>
    </main>
  );
}
