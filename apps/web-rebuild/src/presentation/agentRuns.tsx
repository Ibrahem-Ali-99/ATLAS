import { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  Bot,
  Building2,
  Check,
  CheckCircle2,
  ChevronRight,
  CircleAlert,
  Clock3,
  Filter,
  History,
  LoaderCircle,
  Pause,
  Play,
  RefreshCw,
  Search,
  ShieldCheck,
  Terminal,
  X,
  XCircle,
} from "lucide-react";
import { failureMessage, getRun, listRuns, relativeTime, resumeRun } from "@/data/resources";
import { showcaseEnabled } from "@/showcase/config.ts";
import { formatActionType } from "./actionLabels";
import { Badge, Button, ModuleHeading, ModuleMetric, ModuleMetrics, type Tone } from "./components";

type RunStatus = "Running" | "Completed" | "Waiting approval" | "Failed" | "Cancelled";
type AgentRun = {
  id: string;
  name: string;
  agent: string;
  status: RunStatus;
  started: string;
  duration: string;
  linked: string;
  retryable?: boolean;
};

const statusLabel = (value: string): RunStatus => value === "awaiting_approval" ? "Waiting approval" : value === "completed" ? "Completed" : value === "failed" ? "Failed" : value === "running" ? "Running" : "Cancelled";

const toneFor = (status: RunStatus): Tone =>
  status === "Completed" ? "green" : status === "Running" ? "blue" : status === "Waiting approval" ? "amber" : "red";

function readableStep(step: string): string {
  return step.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

type TimelineStep = { title: string; detail: string; state: "complete" | "failed" | "waiting" };

function eventTimelineState(status: string): TimelineStep["state"] {
  const normalized = status.toLowerCase();
  if (normalized === "failed") return "failed";
  if (normalized === "paused" || normalized === "awaiting_approval" || normalized === "running" || normalized === "pending" || normalized === "retry_scheduled") {
    return "waiting";
  }
  return "complete";
}

function synthesizeTimeline(detail: Awaited<ReturnType<typeof getRun>> | null, selected: AgentRun): TimelineStep[] {
  if (detail?.events.length) {
    return detail.events.map((event) => ({
      title: readableStep(event.step),
      detail: event.error_message || readableStep(event.status),
      state: eventTimelineState(event.status),
    }));
  }
  const steps: TimelineStep[] = [
    { title: "Run initiated", detail: `Inquiry agent started for “${selected.linked}”.`, state: "complete" },
    { title: "Business context retrieved", detail: "Linked inquiry and customer context were loaded for the run.", state: "complete" },
  ];
  if (detail?.approvals.length) {
    for (const approval of detail.approvals) {
      steps.push({
        title: `Proposed ${formatActionType(approval.action_type)}`,
        detail: `Approval status: ${approval.status.replaceAll("_", " ")}.`,
        state: approval.status === "rejected" || approval.status === "failed" ? "failed" : approval.status === "pending" || approval.status === "awaiting_approval" || approval.status === "executing" ? "waiting" : "complete",
      });
    }
  } else {
    steps.push({ title: "No consequential action proposed", detail: "This run did not create a pending approval.", state: "complete" });
  }
  if (selected.status === "Completed") steps.push({ title: "Run finished", detail: "The stored run completed.", state: "complete" });
  if (selected.status === "Waiting approval") steps.push({ title: "Waiting for human approval", detail: "Execution pauses until a reviewer decides.", state: "waiting" });
  if (selected.status === "Failed") steps.push({ title: "Run failed", detail: detail?.run.error_message || "The stored run did not finish.", state: "failed" });
  if (selected.status === "Cancelled") steps.push({ title: "Run cancelled", detail: "No further action was taken.", state: "failed" });
  return steps;
}

export function AgentRunsWorkspace({ onToast, onOpenApprovals, onOpenInbox, onOpenExecutions }: { onToast: (message: string) => void; onOpenApprovals?: () => void; onOpenInbox?: (query: string) => void; onOpenExecutions?: () => void }) {
  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("All statuses");
  const [selected, setSelected] = useState<AgentRun | null>(null);
  const [detail, setDetail] = useState<Awaited<ReturnType<typeof getRun>> | null>(null);
  const [retrying, setRetrying] = useState(false);
  const filtered = useMemo(() => runs.filter((run) =>
    `${run.name} ${run.agent} ${run.linked}`.toLowerCase().includes(search.toLowerCase()) &&
    (status === "All statuses" || run.status === status),
  ), [runs, search, status]);
  useEffect(() => {
    listRuns().then((rows) => {
      const mapped = rows.map((row) => ({
        id: row.id,
        name: row.inquiry_subject || "Customer inquiry follow-up",
        agent: "Inquiry agent",
        status: statusLabel(row.status),
        started: relativeTime(row.started_at),
        duration: row.finished_at ? "Finished" : "In progress",
        linked: row.inquiry_subject || "Inquiry",
        retryable: row.status === "failed",
      }));
      setRuns(mapped);
      if (showcaseEnabled() && mapped.length) {
        setSelected((current) => current ?? mapped[0]);
      }
    }).catch((error: unknown) => onToast(failureMessage(error)));
  }, [onToast]);
  useEffect(() => {
    if (!selected) { setDetail(null); return; }
    getRun(selected.id).then(setDetail).catch(() => setDetail(null));
  }, [selected]);
  const retry = () => {
    if (!selected?.retryable) return;
    setRetrying(true);
    void resumeRun(selected.id).then(() => getRun(selected.id)).then((next) => {
      const updated = { ...selected, status: statusLabel(next.run.status), started: "Just now" };
      setRuns((current) => current.map((run) => run.id === selected.id ? updated : run));
      setSelected(updated);
      onToast("Agent run resume was recorded");
    }).catch((error: unknown) => onToast(failureMessage(error))).finally(() => setRetrying(false));
  };
  const timeline = selected ? synthesizeTimeline(detail, selected) : [];
  const proposed = detail?.approvals || [];
  return (
    <main className="module-main operations-main module-recovery">
      <ModuleHeading
        kicker={<><span className="live-dot" /> Agent execution history</>}
        title="Agent Runs"
        description={<>Agent reasoning detail: evidence, approvals and tool calls. {onOpenExecutions ? <button type="button" className="text-button" onClick={onOpenExecutions}>Workflow and action runs are in Executions</button> : null}</>}
      >
        <Badge tone="blue">{runs.filter((run) => run.status === "Running").length} running</Badge>
      </ModuleHeading>
      {runs.length ? (
        <ModuleMetrics>
          <ModuleMetric label="Completed" value={runs.filter((run) => run.status === "Completed").length} detail="Stored finishes" icon={CheckCircle2} />
          <ModuleMetric label="Waiting approval" value={runs.filter((run) => run.status === "Waiting approval").length} detail="Paused for review" icon={ShieldCheck} />
          <ModuleMetric label="Failed" value={runs.filter((run) => run.status === "Failed").length} detail="Did not finish" icon={AlertTriangle} />
          <ModuleMetric label="In progress" value={runs.filter((run) => run.status === "Running").length} detail="Currently running" icon={LoaderCircle} />
        </ModuleMetrics>
      ) : null}
      <section className="panel operations-panel">
        <div className="operations-toolbar"><label className="module-search"><Search size={15} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search agent runs" aria-label="Search agent runs" />{search && <button onClick={() => setSearch("")} aria-label="Clear search"><X size={14} /></button>}</label><label className="toolbar-select"><Filter size={14} /><select value={status} onChange={(event) => setStatus(event.target.value)} aria-label="Filter run status"><option>All statuses</option><option>Running</option><option>Completed</option><option>Waiting approval</option><option>Failed</option><option>Cancelled</option></select></label></div>
        <div className="operations-table runs-table" aria-label="Agent run history">
          <div className="operations-row head"><span>Run</span><span>Agent</span><span>Status</span><span>Started</span><span>Duration</span><span>Linked records</span><span /></div>
          {filtered.length ? filtered.map((run) => <button className="operations-row" type="button" key={run.id} onClick={() => setSelected(run)}>
            <span className="operation-primary"><span className="operation-icon"><Bot size={15} /></span><span><strong>{run.name}</strong><small>{run.agent}</small></span></span><span>{run.agent}</span><span><Badge tone={toneFor(run.status)}>{run.status}</Badge></span><span>{run.started}</span><span>{run.duration}</span><span>{run.linked}</span><ChevronRight size={15} />
          </button>) : <div className="module-empty"><History size={25} /><strong>No agent runs found</strong><p>Change the search or status filter to view other runs.</p><Button size="sm" onClick={() => { setSearch(""); setStatus("All statuses"); }}>Clear filters</Button></div>}
        </div>
      </section>

      {selected && <><button className="drawer-backdrop" aria-label="Close run details" onClick={() => setSelected(null)} /><aside className="drawer operations-drawer run-drawer" aria-label={`${selected.name} run details`}>
        <div className="drawer-header"><div><h2>{selected.name}</h2><p>{selected.agent} · {selected.started}</p></div><Button size="icon" variant="ghost" aria-label="Close run details" onClick={() => setSelected(null)}><X size={17} /></Button></div>
        <div className="drawer-content">
          <div className="detail-status"><Badge tone={toneFor(selected.status)}>{selected.status}</Badge><span>{selected.duration}</span></div>
          <div className="sandbox-callout"><Terminal size={16} /><span><strong>What happened</strong><small>This view explains initiation, retrieved context, proposed actions, approvals, and the business outcome.</small></span></div>
          <section className="run-section"><h3>Execution summary</h3><p className="detail-copy">{detail?.run.error_message ? detail.run.error_message : selected.status === "Completed" ? "The inquiry agent finished after proposing governed actions. External delivery and CRM writes stay behind approvals." : selected.status === "Waiting approval" ? "The run paused while a reviewer inspects the proposed action." : "Steps below show how context was loaded and which actions were proposed."}</p></section>
          <section className="run-section"><h3>Execution timeline</h3><div className="run-timeline" aria-label="Run step timeline">{timeline.map((event, index) => <RunStep key={`${event.title}-${index}`} icon={event.state === "failed" ? AlertTriangle : event.state === "waiting" ? (event.title.toLowerCase().includes("approval") ? ShieldCheck : Pause) : Play} title={event.title} detail={event.detail} state={event.state} />)}</div></section>
          <section className="run-section"><h3>Approvals required</h3>{proposed.length ? <div className="evidence-list">{proposed.map((approval) => <div key={approval.id}><ShieldCheck size={14} /><span><strong>{formatActionType(approval.action_type)}</strong><small>{approval.status.replaceAll("_", " ")}</small></span></div>)}</div> : <p className="detail-copy">No approval is linked to this run.</p>}</section>
          <section className="run-section"><h3>Linked business record</h3><div className="evidence-list"><div><Building2 size={14} /><span><strong>{selected.linked}</strong><small>{detail?.run.error_message || selected.status}</small></span>{onOpenInbox && selected.linked !== "Inquiry" ? <Button size="sm" onClick={() => onOpenInbox(selected.linked)}>Open conversation</Button> : null}</div></div></section>
          {selected.status === "Failed" && <div className="state-banner error"><CircleAlert size={16} /><span><strong>Run failed</strong><small>{detail?.run.error_message || "The stored run did not finish."}</small></span></div>}
          {selected.status === "Completed" && <div className="execution-result"><CheckCircle2 size={17} /><span><strong>Run completed</strong><small>The stored run finished. External delivery stays behind an approval.</small></span></div>}
          {selected.status === "Waiting approval" ? (
            <div className="state-banner warning">
              <ShieldCheck size={16} />
              <span>
                <strong>Approval required</strong>
                <small>The proposed action will not continue until a reviewer decides.</small>
              </span>
              {onOpenApprovals ? (
                <Button size="sm" onClick={onOpenApprovals}>
                  Open approval
                  <ArrowRight size={13} />
                </Button>
              ) : null}
            </div>
          ) : null}
          {selected.status === "Cancelled" ? (
            <div className="execution-result rejected">
              <XCircle size={17} />
              <span>
                <strong>Run cancelled</strong>
                <small>No action was executed.</small>
              </span>
            </div>
          ) : null}
        </div>
        <div className="drawer-footer">
          <Button disabled={!selected.retryable || retrying} onClick={retry}>
            {retrying ? <LoaderCircle size={14} /> : <RefreshCw size={14} />} Retry run
          </Button>
          <Button
            variant="primary"
            onClick={() => {
              const text = timeline.map((event) => `${event.title}: ${event.detail}`).join("\n") || selected.name;
              void navigator.clipboard.writeText(text).then(() => onToast("Run summary copied")).catch(() => onToast("The run summary could not be copied"));
            }}
          >
            Copy run summary
          </Button>
        </div>
      </aside></>}
    </main>
  );
}

function RunStep({ icon: Icon, title, detail, state }: { icon: typeof Play; title: string; detail: string; state: TimelineStep["state"] }) {
  const trailing = state === "failed" ? <AlertTriangle size={14} /> : state === "waiting" ? <Clock3 size={14} /> : <Check size={14} />;
  const leading = state === "failed" ? <XCircle size={14} /> : <Icon size={14} />;
  return <div className={`run-step ${state}`}><span>{leading}</span><div><strong>{title}</strong><small>{detail}</small></div>{trailing}</div>;
}
