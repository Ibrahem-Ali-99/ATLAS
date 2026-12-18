"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Check, ChevronDown, ChevronLeft, ChevronRight, CircleAlert, Clock3, Code2, Info, LoaderCircle, LockKeyhole, Search, ShieldCheck, X } from "lucide-react";
import type { CrmTarget } from "@/data/crmQuery";
import { crmTargets } from "@/data/crmQuery";
import { ApiError } from "@/data/client";
import {
  ORIGIN_LABEL,
  OPERATION_LABEL,
  ROLE_LABEL,
  STATUSES,
  STATUS_LABEL,
  STATUS_MEANING,
  STATUS_SHORT,
  contextFor,
  deadlineText,
  decisionCopy,
  emptyMessage,
  executeCopy,
  formatWhen,
  nextAction,
  recordAction,
  recordStateNote,
  relativeAge,
  rowSummary,
  statusTone,
  type RecordAction,
} from "@/data/approvalsModel";
import {
  decideApprovalRow,
  executeApprovalRow,
  failureMessage,
  loadApproval,
  loadApprovals,
  type ApprovalPage,
  type ApprovalQuery,
  type ApprovalRecord,
  type ApprovalRow,
} from "@/data/resources";
import { Badge, Button, Modal, ModuleHeading, ModuleMetric, ModuleMetrics } from "./components";

const PAGE_SIZE = 12;
const ORIGINS = ["agent", "assistant", "inbox", "calendar", "studio"] as const;
const DEFAULT_QUERY: ApprovalQuery = { statuses: ["pending"], origins: [], operations: [], q: "", sort: "newest", page: 1, pageSize: PAGE_SIZE };

function useWide(): boolean {
  const [wide, setWide] = useState(true);
  useEffect(() => {
    const media = window.matchMedia("(min-width: 1100px)");
    const update = () => setWide(media.matches);
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, []);
  return wide;
}

function toggle<T>(list: T[], value: T): T[] {
  return list.includes(value) ? list.filter((item) => item !== value) : [...list, value];
}

export type ApprovalsNavigation = {
  onOpenCrm: (target: CrmTarget) => void;
  onOpenConversation: (id: string) => void;
  onOpenAssistantConversation: (id: string) => void;
  onNavigate: (label: string) => void;
};

export function ApprovalsWorkspace({
  onToast,
  onCountsChange,
  onOpenCrm,
  onOpenConversation,
  onOpenAssistantConversation,
  onNavigate,
}: { onToast: (message: string) => void; onCountsChange?: () => void } & ApprovalsNavigation) {
  const wide = useWide();
  const [query, setQuery] = useState<ApprovalQuery>({ ...DEFAULT_QUERY });
  const [search, setSearch] = useState("");
  const [page, setPage] = useState<ApprovalPage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ApprovalRow | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [decision, setDecision] = useState<"approve" | "reject" | null>(null);
  const [reason, setReason] = useState("");
  const [decisionError, setDecisionError] = useState("");
  const [working, setWorking] = useState<"" | "approve" | "reject" | "execute">("");
  const [everAny, setEverAny] = useState(false);
  const listSeq = useRef(0);
  const detailSeq = useRef(0);
  const mounted = useRef(true);
  const busy = useRef(false);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      listSeq.current += 1;
      detailSeq.current += 1;
    };
  }, []);

  useEffect(() => {
    const handle = window.setTimeout(() => setQuery((current) => (current.q === search ? current : { ...current, q: search, page: 1 })), 250);
    return () => window.clearTimeout(handle);
  }, [search]);

  const loadList = useCallback(async () => {
    const sequence = ++listSeq.current;
    setLoading(true);
    try {
      const result = await loadApprovals(query);
      if (sequence !== listSeq.current || !mounted.current) return;
      setPage(result);
      setError("");
      if (result.total > 0) setEverAny(true);
    } catch (caught) {
      if (sequence !== listSeq.current || !mounted.current) return;
      setError(failureMessage(caught));
    } finally {
      if (sequence === listSeq.current && mounted.current) setLoading(false);
    }
  }, [query]);

  useEffect(() => {
    void loadList();
  }, [loadList]);

  const openDetail = useCallback(
    async (id: string) => {
      const sequence = ++detailSeq.current;
      setSelectedId(id);
      setDetailLoading(true);
      setDetailError("");
      try {
        const result = await loadApproval(id);
        if (sequence !== detailSeq.current || !mounted.current) return;
        setDetail(result);
      } catch (caught) {
        if (sequence !== detailSeq.current || !mounted.current) return;
        const listed = page?.items.find((item) => item.id === id);
        if (listed && caught instanceof ApiError && caught.code === "showcase_miss") setDetail(listed);
        else {
          setDetail(null);
          setDetailError(failureMessage(caught));
        }
      } finally {
        if (sequence === detailSeq.current && mounted.current) setDetailLoading(false);
      }
    },
    [page],
  );

  // External delivery is completed by a worker. Re-read while it is in flight, for a bounded time.
  const inFlight = detail?.status === "executing" ? detail.id : "";
  const loadListRef = useRef(loadList);
  const countsRef = useRef(onCountsChange);
  useEffect(() => {
    loadListRef.current = loadList;
    countsRef.current = onCountsChange;
  }, [loadList, onCountsChange]);
  useEffect(() => {
    if (!inFlight) return;
    const sequence = detailSeq.current;
    let remaining = 30;
    const timer = window.setInterval(() => {
      if (--remaining <= 0) window.clearInterval(timer);
      void loadApproval(inFlight)
        .then((result) => {
          if (sequence !== detailSeq.current || result.status === "executing") return;
          setDetail(result);
          void loadListRef.current();
          countsRef.current?.();
        })
        .catch(() => undefined);
    }, 1500);
    return () => window.clearInterval(timer);
  }, [inFlight]);

  const closeDetail = () => {
    detailSeq.current += 1;
    setSelectedId(null);
    setDetail(null);
    setDetailError("");
  };

  const facets = page?.facets;
  const total = page?.total ?? 0;
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const filtered = query.origins.length > 0 || query.operations.length > 0 || query.q.trim() !== "" || query.statuses.length !== 1 || query.statuses[0] !== "pending";
  const context = detail ? contextFor(detail) : null;

  async function refreshAll(id: string) {
    await Promise.all([loadList(), openDetail(id)]);
    onCountsChange?.();
  }

  async function submitDecision() {
    if (!detail || !decision || busy.current) return;
    busy.current = true;
    setWorking(decision);
    setDecisionError("");
    try {
      await decideApprovalRow(detail.id, decision, reason);
      onToast(decision === "approve" ? "Approved. Nothing has run yet." : "Rejected. Nothing was changed.");
      setDecision(null);
      setReason("");
      await refreshAll(detail.id);
    } catch (caught) {
      const code = caught instanceof ApiError ? caught.code : "";
      setDecisionError(
        code === "already_decided"
          ? "Someone else already decided this request. The latest state is shown."
          : code === "approval_expired"
            ? "This request expired while you were reviewing it. Nothing was changed."
            : failureMessage(caught),
      );
      if (code === "already_decided" || code === "approval_expired" || code === "approval_invalid") await refreshAll(detail.id);
    } finally {
      busy.current = false;
      if (mounted.current) setWorking("");
    }
  }

  async function execute() {
    if (!detail || busy.current) return;
    busy.current = true;
    setWorking("execute");
    try {
      const result = await executeApprovalRow(detail.id);
      onToast(result.status === "executed" ? "Executed. The recorded result is shown below." : "Execution started. The outcome appears here when it is recorded.");
    } catch (caught) {
      onToast(failureMessage(caught));
    } finally {
      busy.current = false;
      if (mounted.current) setWorking("");
      if (mounted.current) await refreshAll(detail.id);
    }
  }

  const act = (action: RecordAction) => {
    if (action.kind === "crm") onOpenCrm(crmTargets.record(action.section, action.id));
    else if (action.kind === "inbox") onOpenConversation(action.id);
    else if (action.kind === "assistant") onOpenAssistantConversation(action.id);
    else onNavigate(action.destination);
  };

  const inspector = (
    <ApprovalInspector
      row={detail}
      loading={detailLoading}
      error={detailError}
      showClose={!wide}
      working={working}
      onClose={closeDetail}
      onApprove={() => { setDecisionError(""); setDecision("approve"); }}
      onReject={() => { setDecisionError(""); setReason(""); setDecision("reject"); }}
      onExecute={() => void execute()}
      onRecordAction={act}
      onRetry={() => selectedId && void openDetail(selectedId)}
    />
  );

  const pendingCount = facets?.status?.pending ?? 0;
  const executingCount = facets?.status?.executing ?? 0;
  const expiredCount = facets?.status?.expired ?? 0;
  const decidedCount = (facets?.status?.approved ?? 0) + (facets?.status?.rejected ?? 0) + (facets?.status?.executed ?? 0);

  return (
    <main className="module-main operations-main ic ap module-recovery">
      <ModuleHeading
        kicker={<><span className="live-dot" /> Governed actions</>}
        title="Approvals"
        description="Review the exact action an agent, workflow, the Assistant or the Inbox proposed. Approving authorises it. Execution is a separate, recorded step."
      />
      {facets ? (
        <ModuleMetrics>
          <ModuleMetric label="Pending review" value={pendingCount} detail="Needs a decision" icon={ShieldCheck} />
          <ModuleMetric label="Executing" value={executingCount} detail="Approved, delivery in flight" icon={LoaderCircle} />
          <ModuleMetric label="Expired" value={expiredCount} detail="Past deadline, unchanged" icon={Clock3} />
          <ModuleMetric label="Decided" value={decidedCount} detail="Approved, rejected or executed" icon={Check} />
        </ModuleMetrics>
      ) : null}

      <section className="ic-toolbar ap-statuses" aria-label="Filter by status">
        <div className="ic-chipset" role="group" aria-label="Status">
          {STATUSES.map((status) => {
            const count = facets?.status[status];
            return (
              <button key={status} type="button" className={`ic-chip ap-chip ${query.statuses.includes(status) ? "active" : ""}`} aria-pressed={query.statuses.includes(status)} onClick={() => setQuery((current) => ({ ...current, statuses: toggle(current.statuses, status), page: 1 }))}>
                {STATUS_SHORT[status]}
                {count !== undefined ? <small>{count}</small> : null}
              </button>
            );
          })}
          {query.statuses.length > 0 ? (
            <button type="button" className="ic-chip" onClick={() => setQuery((current) => ({ ...current, statuses: [], page: 1 }))}>
              All states
            </button>
          ) : null}
        </div>
      </section>

      <section className="ic-toolbar" aria-label="Filter approvals">
        <label className="ic-search">
          <Search size={14} aria-hidden="true" />
          <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search recipient, lead, contact, requester" aria-label="Search approval requests" />
        </label>
        {facets ? (
        <div className="ic-chipset" role="group" aria-label="Origin">
          {ORIGINS.map((origin) => (
            <button key={origin} type="button" className={`ic-chip ${query.origins.includes(origin) ? "active" : ""}`} aria-pressed={query.origins.includes(origin)} onClick={() => setQuery((current) => ({ ...current, origins: toggle(current.origins, origin), page: 1 }))}>
              {ORIGIN_LABEL[origin]}
              <small>{facets.origin[origin] ?? 0}</small>
            </button>
          ))}
        </div>
        ) : null}
        <label className="ic-select">
          Operation
          <select value={query.operations[0] ?? ""} onChange={(event) => setQuery((current) => ({ ...current, operations: event.target.value ? [event.target.value] : [], page: 1 }))} aria-label="Filter by operation">
            <option value="">All operations</option>
            {Object.keys(OPERATION_LABEL).map((key) => (
              <option key={key} value={key}>
                {OPERATION_LABEL[key]}
                {facets ? ` (${facets.operation[key] ?? 0})` : ""}
              </option>
            ))}
          </select>
        </label>
        <label className="ic-select">
          Sort
          <select value={query.sort} onChange={(event) => setQuery((current) => ({ ...current, sort: event.target.value as ApprovalQuery["sort"], page: 1 }))} aria-label="Sort approvals">
            <option value="newest">Newest first</option>
            <option value="oldest">Oldest first</option>
            <option value="expiring">Deadline soonest</option>
          </select>
        </label>
      </section>

      <div className={`ic-layout ${wide ? "with-detail" : ""}`}>
        <section className="panel ic-directory" aria-labelledby="ap-directory-title">
          <div className="panel-header">
            <div>
              <h2 id="ap-directory-title">Requests</h2>
              <p>{loading && !page ? "Loading…" : `${total.toLocaleString("en-US")} ${filtered ? "matching" : "pending"} request${total === 1 ? "" : "s"}${total > PAGE_SIZE ? ` · showing ${(query.page - 1) * PAGE_SIZE + 1}–${Math.min(total, query.page * PAGE_SIZE)}` : ""}`}</p>
            </div>
          </div>
          {error ? (
            <div className="state-banner error" role="alert">
              <CircleAlert size={16} />
              <span>
                <strong>Could not load approvals</strong>
                <small>{error}</small>
              </span>
              <Button size="sm" onClick={() => void loadList()}>
                Retry
              </Button>
            </div>
          ) : null}
          {loading && !page ? (
            <div className="ic-skeleton" role="status" aria-label="Loading approvals">
              {[0, 1, 2, 3].map((item) => (
                <span key={item} />
              ))}
            </div>
          ) : page && page.items.length === 0 && !error ? (
            <div className="module-empty">
              <Check size={24} />
              <strong>{emptyMessage(filtered, everAny).title}</strong>
              <p>{emptyMessage(filtered, everAny).body}</p>
              {filtered ? (
                <Button size="sm" onClick={() => { setSearch(""); setQuery({ ...DEFAULT_QUERY }); }}>
                  Reset filters
                </Button>
              ) : null}
            </div>
          ) : (
            <ul className="ic-list" aria-label="Approval requests">
              {(page?.items ?? []).map((item) => (
                <li key={item.id}>
                  <ApprovalRowButton row={item} selected={item.id === selectedId} onSelect={() => void openDetail(item.id)} />
                </li>
              ))}
            </ul>
          )}
          {total > PAGE_SIZE ? (
            <div className="pager" role="navigation" aria-label="Approval pages">
              <Button size="sm" variant="ghost" disabled={query.page <= 1 || loading} onClick={() => setQuery((current) => ({ ...current, page: current.page - 1 }))}>
                <ChevronLeft size={14} /> Previous
              </Button>
              <span>
                Page {query.page} of {pageCount}
              </span>
              <Button size="sm" variant="ghost" disabled={query.page >= pageCount || loading} onClick={() => setQuery((current) => ({ ...current, page: current.page + 1 }))}>
                Next <ChevronRight size={14} />
              </Button>
            </div>
          ) : null}
        </section>

        {wide ? (
          <aside className="ic-inspector" aria-label="Approval details">
            {selectedId || detail ? (
              inspector
            ) : (
              <div className="ic-placeholder">
                <strong>Select a request</strong>
                <p>See what would change, why it was proposed, the records it affects and what happened after the decision.</p>
              </div>
            )}
          </aside>
        ) : selectedId ? (
          <>
            <button className="drawer-backdrop" aria-label="Close approval details" onClick={closeDetail} />
            <aside className="drawer ic-drawer" aria-label="Approval details">
              {inspector}
            </aside>
          </>
        ) : null}
      </div>

      {context && decision ? (
        <Modal open title={decisionCopy(decision, context).title} description={decisionCopy(decision, context).description} onClose={() => (working ? undefined : setDecision(null))}>
          <div className="dialog-body">
            {decision === "reject" ? (
              <label className="field">
                <span>Reason for the requester</span>
                <textarea autoFocus value={reason} onChange={(event) => setReason(event.target.value)} placeholder="Say why this should not proceed (at least 8 characters)" />
              </label>
            ) : (
              <ConfirmSummary context={context} />
            )}
            {decisionError ? (
              <p className="ic-error" role="alert">
                {decisionError}
              </p>
            ) : null}
          </div>
          <div className="dialog-footer">
            <Button disabled={working !== ""} onClick={() => setDecision(null)}>
              Cancel
            </Button>
            <Button variant={decisionCopy(decision, context).tone} disabled={working !== "" || (decision === "reject" && reason.trim().length < 8)} onClick={() => void submitDecision()}>
              {working === decision ? <LoaderCircle size={14} className="ic-spin" /> : null} {working === decision ? "Submitting…" : decisionCopy(decision, context).confirm}
            </Button>
          </div>
        </Modal>
      ) : null}
    </main>
  );
}

function ApprovalRowButton({ row, selected, onSelect }: { row: ApprovalRow; selected: boolean; onSelect: () => void }) {
  const context = contextFor(row);
  const summary = rowSummary(context);
  const status = context.effective_status;
  const deadline = deadlineText(status, row.expires_at);
  const next = nextAction(context);
  return (
    <button type="button" className={`ic-row ap-row st-${status} ${selected ? "selected" : ""}`} aria-current={selected ? "true" : undefined} onClick={onSelect}>
      <span className="ic-row-main">
        <span className="ic-row-top">
          <Badge tone={statusTone(status)}>{STATUS_SHORT[status] ?? status}</Badge>
          <span className="ic-row-kind">{context.origin.label}</span>
          {context.consequence.irreversible ? <span className="ap-flag">Irreversible</span> : null}
        </span>
        <strong>{summary.title}</strong>
        <small className="ic-row-next">{summary.detail}</small>
      </span>
      <span className="ic-row-meta">
        <span>{context.requested_by_name ?? "Workspace member"}</span>
        <span>{relativeAge(row.created_at)}</span>
        {deadline ? <span>{deadline}</span> : null}
        {next ? <span className="ap-next">{next}</span> : null}
      </span>
    </button>
  );
}

function ConfirmSummary({ context }: { context: ReturnType<typeof contextFor> }) {
  const lines = context.fields.filter((field) => ["recipient", "subject", "body", "starts_at", "ends_at", "title"].includes(field.key));
  return (
    <div className="ap-confirm">
      {lines.map((field) => (
        <div key={field.key}>
          <span>{field.label}</span>
          <strong>{field.kind === "datetime" ? formatWhen(field.value) : field.value}</strong>
        </div>
      ))}
      {context.changes.map((change) => (
        <div key={change.field}>
          <span>{change.label}</span>
          <strong>
            {change.current ?? "unknown"} → {change.proposed}
          </strong>
        </div>
      ))}
      <p className="ic-fineprint">{context.consequence.summary}</p>
    </div>
  );
}

function RecordList({ records, onAction }: { records: ApprovalRecord[]; onAction: (action: RecordAction) => void }) {
  return (
    <ul className="ic-records">
      {records.map((record) => {
        const action = recordAction(record);
        const note = recordStateNote(record);
        return (
          <li key={`${record.role}-${record.id}`}>
            <span>
              <strong>{record.label}</strong>
              <small>
                {ROLE_LABEL[record.role] ?? record.role}
                {record.status ? ` · ${record.status}` : ""}
                {record.detail ? ` · ${record.detail}` : ""}
                {note ? ` · ${note}` : ""}
              </small>
            </span>
            {action ? (
              <Button size="sm" variant="ghost" aria-label={`${action.label}: ${record.label}`} onClick={() => onAction(action)}>
                {action.label}
              </Button>
            ) : null}
          </li>
        );
      })}
    </ul>
  );
}

function ApprovalInspector({
  row,
  loading,
  error,
  showClose,
  working,
  onClose,
  onApprove,
  onReject,
  onExecute,
  onRecordAction,
  onRetry,
}: {
  row: ApprovalRow | null;
  loading: boolean;
  error: string;
  showClose: boolean;
  working: "" | "approve" | "reject" | "execute";
  onClose: () => void;
  onApprove: () => void;
  onReject: () => void;
  onExecute: () => void;
  onRecordAction: (action: RecordAction) => void;
  onRetry: () => void;
}) {
  const [techOpen, setTechOpen] = useState(false);
  const context = useMemo(() => (row ? contextFor(row) : null), [row]);
  if (error && !row) {
    return (
      <div className="ic-detail">
        <div className="state-banner error" role="alert">
          <CircleAlert size={16} />
          <span>
            <strong>Could not load this request</strong>
            <small>{error}</small>
          </span>
          <Button size="sm" onClick={onRetry}>
            Retry
          </Button>
        </div>
      </div>
    );
  }
  if (!row || !context) {
    return (
      <div className="ic-detail" role="status">
        <div className="ic-skeleton">
          <span />
          <span />
        </div>
      </div>
    );
  }
  const status = context.effective_status;
  const summary = rowSummary(context);
  const deadline = deadlineText(status, row.expires_at);
  const entityRecords = context.records.filter((record) => ["company", "contact", "lead", "opportunity"].includes(record.role));
  const originRecords = context.records.filter((record) => !["company", "contact", "lead", "opportunity"].includes(record.role));
  const message = context.operation_key === "prepare_customer_response";
  const body = context.fields.find((field) => field.key === "body");
  const plainFields = context.fields.filter((field) => !(message && field.key === "body"));
  // A justification that only repeats a listed detail, or the message itself, adds nothing.
  const showWhy = Boolean(context.justification) && !context.fields.some((field) => field.value === context.justification);
  const exec = executeCopy(context);
  const studio = context.origin.kind === "studio";
  return (
    <div className="ic-detail" aria-busy={loading}>
      <header className="ic-detail-head">
        <div className="ic-row-top">
          <Badge tone={statusTone(status)}>{STATUS_SHORT[status] ?? status}</Badge>
          <span className="ic-row-kind">{context.operation}</span>
          {context.consequence.irreversible ? <span className="ap-flag">Irreversible</span> : null}
          {showClose ? (
            <Button className="ic-detail-close" variant="ghost" size="icon" aria-label="Close approval details" onClick={onClose}>
              <X size={17} />
            </Button>
          ) : null}
        </div>
        <h2>{summary.title}</h2>
        <span className="ic-detail-sub">
          Requested by {context.requested_by_name ?? "a workspace member"} · {context.origin.label}
          {context.origin.detail ? ` (${context.origin.detail})` : ""} · {formatWhen(row.created_at)}
        </span>
      </header>

      <section className="ic-block ap-decision" aria-label="Decision">
        <h3>Decision and outcome</h3>
        <p className="ic-state-line">
          <strong>{STATUS_LABEL[status] ?? status}.</strong> {STATUS_MEANING[status] ?? ""}
        </p>
        {row.decided_at ? (
          <p className="ic-fineprint">
            {status === "rejected" ? "Rejected" : "Approved"} by {context.decided_by_name ?? "an administrator"} · {formatWhen(row.decided_at)}
            {row.decision_note ? ` · “${row.decision_note}”` : ""}
          </p>
        ) : null}
        {deadline ? <p className="ic-fineprint">{deadline}{status === "approved" ? ". Execute before then or the approval lapses." : ""}</p> : null}
        {context.blockers.length > 0 ? (
          <div className="ic-note warn" role="alert">
            <AlertTriangle size={13} />
            <span>
              <strong>Cannot run as proposed.</strong> {context.blockers.map((blocker) => blocker.message).join(" ")} Reject it, or request a new one.
            </span>
          </div>
        ) : null}
        <div className="ic-actions">
          {context.can_decide ? (
            <>
              <Button size="sm" variant="primary" disabled={working !== "" || context.blockers.length > 0} onClick={onApprove}>
                <Check size={13} /> Approve…
              </Button>
              <Button size="sm" variant="secondary" disabled={working !== ""} onClick={onReject}>
                Reject…
              </Button>
            </>
          ) : null}
          {context.can_execute ? (
            <Button size="sm" variant="primary" disabled={working !== ""} onClick={onExecute}>
              {working === "execute" ? <LoaderCircle size={13} className="ic-spin" /> : null} {working === "execute" ? "Executing…" : exec.label}
            </Button>
          ) : null}
        </div>
        {context.can_execute ? <p className="ic-fineprint">{exec.description}</p> : null}
        {status === "pending" && !context.can_decide ? (
          <p className="ic-fineprint">
            <LockKeyhole size={11} /> Only an administrator can approve or reject. You can review everything here.
          </p>
        ) : null}
        {status === "approved" && studio ? <p className="ic-fineprint">This workflow resumes when approved, so it should already be running or finished.</p> : null}
      </section>

      <section className="ic-block" aria-label="Requested operation">
        <h3>What is being requested</h3>
        <p>{context.consequence.summary}</p>
        {showWhy ? (
          <>
            <h3>Why</h3>
            <p>{context.justification}</p>
          </>
        ) : null}
        {plainFields.length > 0 ? (
          <dl className="ic-facts">
            {plainFields.map((field) => (
              <div key={field.key}>
                <dt>{field.label}</dt>
                <dd>{field.kind === "datetime" ? formatWhen(field.value) : field.value}</dd>
              </div>
            ))}
          </dl>
        ) : null}
        {message && body ? (
          <figure className="ap-message" aria-label="Proposed message">
            <figcaption>Message as it will be sent</figcaption>
            <pre>{body.value}</pre>
          </figure>
        ) : null}
      </section>

      {context.changes.length > 0 ? (
        <section className="ic-block" aria-label="Proposed changes">
          <h3>Proposed change</h3>
          <table className="ap-changes">
            <thead>
              <tr>
                <th scope="col">Field</th>
                <th scope="col">Current value</th>
                <th scope="col">Proposed</th>
              </tr>
            </thead>
            <tbody>
              {context.changes.map((change) => (
                <tr key={change.field} className={change.changed === false ? "same" : ""}>
                  <th scope="row">{change.label}</th>
                  <td>{change.current ?? <em>Not available</em>}</td>
                  <td>
                    {change.proposed}
                    {change.changed === false ? <small> (already this value)</small> : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="ic-fineprint">{context.snapshot_note}</p>
        </section>
      ) : null}

      {context.drift.some((item) => item.changed) ? (
        <section className="ic-block" aria-label="Changes since proposal">
          <h3>Changed since proposed</h3>
          <dl className="ic-facts">
            {context.drift
              .filter((item) => item.changed)
              .map((item) => (
                <div key={item.field}>
                  <dt>{item.label}</dt>
                  <dd>
                    {item.at_proposal} → {item.current ?? "no longer set"}
                  </dd>
                </div>
              ))}
          </dl>
        </section>
      ) : null}

      <section className="ic-block" aria-label="Affected records">
        <h3>
          Affected records <small>{entityRecords.length}</small>
        </h3>
        {entityRecords.length > 0 ? <RecordList records={entityRecords} onAction={onRecordAction} /> : <p>This request is not linked to a CRM record.</p>}
      </section>

      {originRecords.length > 0 ? (
        <section className="ic-block" aria-label="Origin">
          <h3>Where it came from</h3>
          <RecordList records={originRecords} onAction={onRecordAction} />
        </section>
      ) : null}

      {["executed", "failed", "needs_attention", "executing", "approved"].includes(status) ? (
        <section className="ic-block" aria-label="Execution">
          <h3>Execution</h3>
          <dl className="ic-facts">
            <div>
              <dt>Kind</dt>
              <dd>{context.execution.kind === "external" ? "External delivery" : "Workspace change"}</dd>
            </div>
            <div>
              <dt>Attempts</dt>
              <dd>{context.execution.attempts ?? (status === "approved" ? "Not run yet" : "Not recorded")}</dd>
            </div>
            {context.execution.intent_status ? (
              <div>
                <dt>Delivery record</dt>
                <dd>{context.execution.intent_status.replaceAll("_", " ")}</dd>
              </div>
            ) : null}
            {context.execution.executed_at ? (
              <div>
                <dt>Executed</dt>
                <dd>{formatWhen(context.execution.executed_at)}</dd>
              </div>
            ) : null}
          </dl>
          {context.execution.error_reason ? (
            <div className="ic-note warn" role="status">
              <Info size={13} />
              <span>
                <strong>{status === "needs_attention" ? "Outcome unknown." : "Reason."}</strong> {context.execution.error_reason}
              </span>
            </div>
          ) : null}
          {context.execution.guidance ? <p className="ic-fineprint">{context.execution.guidance}</p> : null}
          {context.execution.result_records.length > 0 ? (
            <>
              <h3>Result</h3>
              <RecordList records={context.execution.result_records} onAction={onRecordAction} />
            </>
          ) : null}
        </section>
      ) : null}

      <section className="ic-block" aria-label="Technical details">
        <button type="button" className="tech-details-toggle" aria-expanded={techOpen} onClick={() => setTechOpen((open) => !open)}>
          <span>
            <Code2 size={14} /> Exact stored payload
          </span>
          {techOpen ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
        </button>
        {techOpen ? (
          <>
            <pre>
              <code>{JSON.stringify(row.payload, null, 2)}</code>
            </pre>
            {row.payload_hash ? <p className="mono">sha256 {row.payload_hash}</p> : null}
            <p className="ic-fineprint">Approval is bound to this payload’s hash. If it changes, the approval is voided and nothing runs.</p>
          </>
        ) : null}
      </section>
    </div>
  );
}

