"use client";

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Activity, ChevronRight, CircleAlert, LoaderCircle, PlugZap, RefreshCw, ShieldAlert } from "lucide-react";
import { failureMessage, loadDiagnostics, type Diagnostics } from "@/data/resources";
import { connectionLabel, workerSignal, type Signal } from "@/data/monitoringModel";
import { SOURCE_LABELS, STATE_LABELS, stateTone, type ExecutionEntry, type ExecutionSource, type ExecutionState } from "@/data/executions";
import { showcaseEnabled } from "@/showcase/config.ts";
import { Badge, Button, ModuleHeading, ModuleMetric, ModuleMetrics } from "./components";
import { humanize } from "./studioGraph";

type Props = {
  onToast: (message: string) => void;
  onOpenExecutions: (entry: ExecutionEntry) => void;
  onOpenExecution: (runId: string) => void;
  onNavigate: (label: string) => void;
};

const BACKLOG: ExecutionState[] = ["queued", "running", "retry_scheduled", "awaiting_approval", "awaiting_execution", "failed", "needs_attention"];

export function MonitoringWorkspace({ onOpenExecutions, onOpenExecution, onNavigate }: Props) {
  const [data, setData] = useState<Diagnostics | null>(null);
  const [checkedAt, setCheckedAt] = useState<Date | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const request = useRef(0);

  const load = useCallback(async () => {
    const current = ++request.current;
    setLoading(true);
    try {
      const next = await loadDiagnostics();
      if (current !== request.current) return;
      setData(next);
      setCheckedAt(new Date());
      setError("");
    } catch (failure) {
      if (current === request.current) setError(failureMessage(failure));
    } finally {
      if (current === request.current) setLoading(false);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  const recorded = showcaseEnabled();
  const runs = data?.executions;
  const activity = data?.activity;
  const worker = workerSignal(data?.workers ?? [], Boolean(data?.platform_visible), recorded);

  const failedRuns = runs ? (runs.by_state.failed ?? 0) + (runs.by_state.needs_attention ?? 0) : null;
  const pendingApprovals = activity?.approvals?.pending;
  const integrationCount = activity?.integrations?.length ?? 0;

  return (
    <main className="module-main mo module-recovery">
      <ModuleHeading
        kicker="Operations"
        title="Monitoring"
        description="What ATLAS has actually observed. Uptime, latency history and server resources are not collected."
      >
        <Button size="sm" disabled={loading} onClick={() => void load()}><RefreshCw size={13} /> Refresh</Button>
      </ModuleHeading>
      {data ? (
        <ModuleMetrics>
          <ModuleMetric label="Runs needing attention" value={failedRuns ?? "Unavailable"} detail={runs ? "Failed or uncertain outcomes" : "Diagnostics unavailable"} icon={ShieldAlert} />
          <ModuleMetric label="Pending approvals" value={pendingApprovals ?? "Unavailable"} detail={activity?.approvals ? `${activity.approvals.delayed} older than a day` : "Not reported"} icon={Activity} />
          <ModuleMetric label="Provider records" value={integrationCount} detail="Configured integrations" icon={PlugZap} />
          <ModuleMetric label="Problem runs listed" value={runs?.recent_problems.length ?? "Unavailable"} detail={runs ? `${runs.problems_total} total recorded` : "Not reported"} />
        </ModuleMetrics>
      ) : null}
      <p className="mo-checked" role="status">{loading ? "Checking…" : checkedAt ? `${recorded ? "Recorded snapshot, opened" : "Checked"} ${checkedAt.toLocaleTimeString()}` : ""}</p>

      {error ? (
        <div className="panel an-message" role="alert"><CircleAlert size={18} /> {error} <Button size="sm" onClick={() => void load()}>Try again</Button></div>
      ) : !data ? (
        <div className="panel an-message"><LoaderCircle size={18} className="spinning" /> Loading diagnostics…</div>
      ) : (
        <div className="an-report">
          <Panel title="Signals">
            <ul className="mo-rows">
              <Row name="Application and database" signal={{ label: recorded ? "Recorded" : "Responding", tone: recorded ? "neutral" : "green", detail: recorded ? "Static demonstration; no server is contacted." : "This page was answered. That says nothing about background workers." }} />
              <Row name="Background worker" signal={worker} />
              <Row name="Assistant replies" signal={activity?.assistant.status === "errors"
                ? { label: "Last reply failed", tone: "red", detail: activity.assistant.last_error_code ?? "No error code stored." }
                : activity?.assistant.status === "available"
                  ? { label: "Last reply succeeded", tone: "green", detail: `${activity.assistant.recent_errors} failed in the last 24 hours.` }
                  : { label: "No recent replies", tone: "neutral", detail: "Nothing to judge from in the last 24 hours." }} />
              <Row name="Knowledge indexing" signal={activity
                ? { label: activity.knowledge.failed ? `${activity.knowledge.failed} failed` : "No failures", tone: activity.knowledge.failed ? "red" : "neutral", detail: `${activity.knowledge.ready} ready, ${activity.knowledge.indexing} indexing.` }
                : { label: "Unavailable", tone: "neutral", detail: "Not reported." }}
                action={<Button size="sm" onClick={() => onNavigate("Knowledge")}>Open Knowledge</Button>} />
            </ul>
          </Panel>

          <Panel title="Work waiting and unresolved" note={`All runs as they stand now.${runs && !runs.studio_included ? " Studio workflow runs are visible to administrators only and are not included." : ""}`}>
            {runs ? (
              <dl className="an-figures">
                {BACKLOG.map((state) => (
                  <div className="an-figure" key={state}>
                    <dt>{STATE_LABELS[state]}</dt>
                    <dd><button type="button" aria-label={`${STATE_LABELS[state]}: ${runs.by_state[state] ?? 0}. Open`} onClick={() => onOpenExecutions({ state })}>{runs.by_state[state] ?? 0}<ChevronRight size={14} aria-hidden="true" /></button></dd>
                  </div>
                ))}
              </dl>
            ) : <p className="an-empty">Run states are unavailable.</p>}
            <ul className="mo-rows">
              <Row name="Approvals" signal={activity?.approvals
                ? { label: `${activity.approvals.pending} pending`, tone: activity.approvals.delayed ? "amber" : "neutral", detail: activity.approvals.pending ? `${activity.approvals.delayed} older than a day; oldest ${activity.approvals.oldest_pending_hours} hours.` : "Nothing is waiting." }
                : { label: "Unavailable", tone: "neutral", detail: "Not reported." }}
                action={<Button size="sm" onClick={() => onNavigate("Approvals")}>Open Approvals</Button>} />
              <Row name="Email delivery records" signal={activity?.delivery
                ? { label: `${activity.delivery.needs_attention} uncertain`, tone: activity.delivery.needs_attention || activity.delivery.failed ? "amber" : "neutral", detail: `${activity.delivery.sent} sent, ${activity.delivery.failed} failed. Live customer delivery is disabled.` }
                : { label: "Unavailable", tone: "neutral", detail: "Not reported." }} />
            </ul>
          </Panel>

          <Panel title="Recent failures and unknown outcomes" note={runs ? `${runs.problems_total} in total; the newest ${runs.recent_problems.length} are listed.` : undefined}>
            {runs?.recent_problems.length ? (
              <>
                <ul className="mo-problems">
                  {runs.recent_problems.map((item) => (
                    <li key={item.id}>
                      <button type="button" onClick={() => onOpenExecution(item.id)}>
                        <Badge tone={stateTone(item.state)}>{STATE_LABELS[item.state as ExecutionState] ?? humanize(item.state)}</Badge>
                        <span><strong>{item.title}</strong><small>{SOURCE_LABELS[item.source as ExecutionSource] ?? humanize(item.source)} · {new Date(item.started_at).toLocaleString()} · {item.failure_message ?? (item.failure_code ? humanize(item.failure_code) : "No cause stored")}</small></span>
                        <ChevronRight size={14} aria-hidden="true" />
                      </button>
                    </li>
                  ))}
                </ul>
                <div><Button size="sm" onClick={() => onOpenExecutions({ needsAction: true })}>All runs that need a person</Button></div>
              </>
            ) : <p className="an-empty">No failed or uncertain runs are recorded.</p>}
          </Panel>

          <Panel title="Providers" note="A stored configuration is not a working connection. Verified means a check succeeded at that time.">
            {activity?.integrations.length ? (
              <ul className="mo-rows">
                {activity.integrations.map((item) => (
                  <Row key={`${item.type}-${item.provider}`} name={`${humanize(item.type)} · ${item.provider}`} signal={connectionLabel(item.health ?? item.status, item.verified_at)} />
                ))}
              </ul>
            ) : <p className="an-empty">No provider is configured for this workspace.</p>}
            {activity?.connection_incidents?.length ? (
              <details className="mo-incidents">
                <summary>Earlier provider errors ({activity.connection_incidents.length})</summary>
                <ul>{activity.connection_incidents.map((item, index) => <li key={index}>{item.provider} · {humanize(item.operation)} · {item.error_code ?? "no code"} · {new Date(item.at).toLocaleString()}</li>)}</ul>
              </details>
            ) : null}
            <div><Button size="sm" onClick={() => onNavigate("Integrations")}>Open Integrations</Button></div>
          </Panel>
        </div>
      )}
    </main>
  );
}

function Panel({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="panel an-section" aria-label={title}>
      <header><h2>{title}</h2>{note ? <p>{note}</p> : null}</header>
      {children}
    </section>
  );
}

function Row({ name, signal, action }: { name: string; signal: Signal; action?: ReactNode }) {
  return (
    <li>
      <span><strong>{name}</strong><small>{signal.detail}</small></span>
      <Badge tone={signal.tone}>{signal.label}</Badge>
      {action}
    </li>
  );
}
