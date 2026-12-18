"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Background, Controls, ReactFlow } from "@xyflow/react";
import { AlertTriangle, ChevronLeft, ChevronRight, CircleAlert, LoaderCircle, RefreshCw, RotateCcw, ShieldCheck, Square, X } from "lucide-react";
import {
  cancelAutomationStudioRun,
  failureMessage,
  getAutomationStudioRegistry,
  getAutomationStudioRun,
  getRun,
  retryAutomationStudioRun,
  type StudioRegistry,
  type StudioRun,
} from "@/data/resources";
import {
  EXECUTION_PAGE_SIZE,
  SOURCE_LABELS,
  STATE_LABELS,
  formatDuration,
  listExecutions,
  stateLabel,
  stateTone,
  type Execution,
  type ExecutionEntry,
  type ExecutionPage,
  type ExecutionSource,
  type ExecutionState,
} from "@/data/executions";
import type { CrmTarget } from "@/data/crmQuery";
import { Badge, Button, ModuleHeading, ModuleMetric, ModuleMetrics } from "./components";
import { humanize, studioNodeTypes, toFlowEdges, toFlowNodes } from "./studioGraph";

export type ExecutionLinks = {
  onToast: (message: string) => void;
  onOpenApprovals: () => void;
  onOpenCrm: (target: CrmTarget) => void;
};

const LIVE_STATES = ["queued", "running", "retry_scheduled"];
const RECORD_SECTIONS: Record<string, CrmTarget["section"]> = { lead: "Leads" };

function when(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}

export function ExecutionsWorkspace({ focusRunId, workflowId, embedded, entry, ...links }: ExecutionLinks & { focusRunId?: string; workflowId?: string; embedded?: boolean; entry?: ExecutionEntry }) {
  const { onToast } = links;
  const [data, setData] = useState<ExecutionPage | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [source, setSource] = useState<ExecutionSource | "">(entry?.source ?? "");
  const [state, setState] = useState<ExecutionState | "">(entry?.state ?? "");
  const [needsAction, setNeedsAction] = useState(entry?.needsAction ?? false);
  const [period, setPeriod] = useState("");
  // A date range handed over by another screen, until the reader clears or replaces it.
  const [handed, setHanded] = useState(entry?.startedAfter ? entry : null);
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Execution | null>(null);
  const request = useRef(0);
  const focused = useRef("");

  const load = useCallback(async () => {
    const current = ++request.current;
    setLoading(true);
    try {
      const startedAfter = handed?.startedAfter ?? (period ? new Date(Date.now() - Number(period) * 86_400_000).toISOString() : undefined);
      const next = await listExecutions({ source, state, needsAction, workflowId, startedAfter, startedBefore: handed?.startedBefore, page });
      if (current !== request.current) return;
      setData(next);
      setError("");
      setSelected((open) => (open ? next.items.find((item) => item.id === open.id) ?? open : open));
    } catch (failure) {
      if (current === request.current) setError(failureMessage(failure));
    } finally {
      if (current === request.current) setLoading(false);
    }
  }, [handed, needsAction, page, period, source, state, workflowId]);

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    if (!focusRunId || focused.current === focusRunId) return;
    focused.current = focusRunId;
    void listExecutions({ runId: focusRunId })
      .then((result) => {
        if (result.items[0]) setSelected(result.items[0]);
        else onToast("That execution is no longer available.");
      })
      .catch((failure) => onToast(failureMessage(failure)));
  }, [focusRunId, onToast]);

  const filter = <T,>(apply: (value: T) => void) => (value: T) => {
    apply(value);
    setPage(1);
  };
  const pages = data ? Math.max(1, Math.ceil(data.total / EXECUTION_PAGE_SIZE)) : 1;
  const counts = data?.state_counts ?? {};
  const Container = embedded ? "div" : "main";

  return (
    <Container className={embedded ? "ex ex-embedded" : "module-main ex module-recovery"}>
      {embedded ? null : (
        <ModuleHeading
          kicker="Automation"
          title="Executions"
          description="Every agent run, requested action and workflow run, with what each one actually did."
        />
      )}
      {!embedded && data ? (
        <ModuleMetrics secondary className="ex-summary">
          <ModuleMetric label="Succeeded" value={counts.succeeded ?? 0} detail="Recorded completions" />
          <ModuleMetric label="Failed" value={counts.failed ?? 0} detail="Needs inspection" icon={AlertTriangle} />
          <ModuleMetric label="Awaiting approval" value={counts.awaiting_approval ?? 0} detail="Paused for review" icon={ShieldCheck} />
          <ModuleMetric label="Running or queued" value={(counts.running ?? 0) + (counts.queued ?? 0)} detail="In progress now" icon={LoaderCircle} />
        </ModuleMetrics>
      ) : null}
      <div className="ex-filters" role="group" aria-label="Execution filters">
        {workflowId ? null : (
          <label className="field">
            <span>Source</span>
            <select value={source} onChange={(event) => filter(setSource)(event.target.value as ExecutionSource | "")}>
              <option value="">All sources</option>
              {Object.entries(SOURCE_LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
        )}
        <label className="field">
          <span>State</span>
          <select value={state} onChange={(event) => filter(setState)(event.target.value as ExecutionState | "")}>
            <option value="">All states</option>
            {Object.entries(STATE_LABELS).map(([value, label]) => (
              <option key={value} value={value}>{label} ({counts[value as ExecutionState] ?? 0})</option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Started</span>
          <select value={period} onChange={(event) => { setHanded(null); filter(setPeriod)(event.target.value); }}>
            <option value="">Any time</option>
            <option value="1">Last 24 hours</option>
            <option value="7">Last 7 days</option>
            <option value="30">Last 30 days</option>
          </select>
        </label>
        <label className="ex-check">
          <input type="checkbox" checked={needsAction} onChange={(event) => filter(setNeedsAction)(event.target.checked)} />
          Needs a person
        </label>
        <Button onClick={() => void load()} disabled={loading}><RefreshCw size={13} /> Refresh</Button>
      </div>

      {handed ? (
        <p className="ex-range">Started {handed.rangeLabel ?? "in the selected range"} <Button size="sm" onClick={() => { setHanded(null); setPage(1); }}>Show any time</Button></p>
      ) : null}
      <p className="ex-status" role="status">
        {loading ? "Loading executions…" : data ? `${data.total} ${data.total === 1 ? "execution" : "executions"}` : ""}
      </p>

      <div className={`ex-body${selected ? " ex-body-open" : ""}`}>
        <section className="panel ex-list" aria-label="Execution history">
          {error ? (
            <div className="ex-empty" role="alert"><CircleAlert size={16} /> {error} <Button onClick={() => void load()}>Try again</Button></div>
          ) : data && data.items.length === 0 ? (
            <div className="ex-empty">
              {source || state || needsAction || period || handed ? "No executions match these filters." : "Nothing has run yet. Publish and run a workflow to see it here."}
            </div>
          ) : (
            <ul>
              {data?.items.map((item) => (
                <li key={`${item.source}-${item.id}`}>
                  <button type="button" className="ex-row" aria-pressed={selected?.id === item.id} onClick={() => setSelected(item)}>
                    <span className="ex-row-main">
                      <strong>{item.title}</strong>
                      <small>
                        {SOURCE_LABELS[item.source]}
                        {item.version ? ` · v${item.version}` : ""} · {when(item.started_at)}
                        {item.current_step ? ` · at ${item.current_step}` : ""}
                      </small>
                    </span>
                    <span className="ex-row-side">
                      <Badge tone={stateTone(item.state)}>{stateLabel(item.state)}</Badge>
                      <small>{formatDuration(item.duration_seconds)}</small>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {data && pages > 1 ? (
            <div className="ex-pager">
              <Button size="icon" aria-label="Previous page" disabled={page <= 1 || loading} onClick={() => setPage(page - 1)}><ChevronLeft size={14} /></Button>
              <span>Page {page} of {pages}</span>
              <Button size="icon" aria-label="Next page" disabled={page >= pages || loading} onClick={() => setPage(page + 1)}><ChevronRight size={14} /></Button>
            </div>
          ) : null}
        </section>
        {selected ? (
          <ExecutionInspector key={selected.id} execution={selected} {...links} onClose={() => setSelected(null)} onChanged={() => void load()} />
        ) : null}
      </div>
    </Container>
  );
}

type AgentDetail = Awaited<ReturnType<typeof getRun>>;

function ExecutionInspector({ execution, onClose, onChanged, onToast, onOpenApprovals, onOpenCrm }: ExecutionLinks & { execution: Execution; onClose: () => void; onChanged: () => void }) {
  const [run, setRun] = useState<StudioRun | null>(null);
  const [registry, setRegistry] = useState<StudioRegistry | null>(null);
  const [agent, setAgent] = useState<AgentDetail | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const panel = useRef<HTMLElement>(null);
  const studio = execution.source === "studio_run" && execution.workflow_id;

  const load = useCallback(async () => {
    try {
      if (execution.source === "studio_run" && execution.workflow_id) {
        const [nextRun, nextRegistry] = await Promise.all([
          getAutomationStudioRun(execution.workflow_id, execution.id),
          getAutomationStudioRegistry(),
        ]);
        setRun(nextRun);
        setRegistry(nextRegistry);
      } else if (execution.source !== "workflow_run") {
        setAgent(await getRun(execution.id));
      }
      setError("");
    } catch (failure) {
      setError(failureMessage(failure));
    }
  }, [execution.id, execution.source, execution.workflow_id]);

  useEffect(() => { void load(); }, [load, execution.state]);
  useEffect(() => { panel.current?.focus(); }, []);
  // Follow a run that is still moving, for a bounded time.
  useEffect(() => {
    if (!LIVE_STATES.includes(execution.state)) return;
    let polls = 0;
    const timer = window.setInterval(() => {
      polls += 1;
      if (polls > 40) window.clearInterval(timer);
      else onChanged();
    }, 1500);
    return () => window.clearInterval(timer);
  }, [execution.state, onChanged]);

  const act = async (action: "cancel" | "retry") => {
    if (!execution.workflow_id) return;
    setBusy(true);
    try {
      const call = action === "cancel" ? cancelAutomationStudioRun : retryAutomationStudioRun;
      setRun(await call(execution.workflow_id, execution.id));
      onToast(action === "cancel" ? "Cancellation recorded." : "Retry started.");
      onChanged();
    } catch (failure) {
      onToast(failureMessage(failure));
    } finally {
      setBusy(false);
    }
  };

  const stepStates = Object.fromEntries((run?.steps ?? []).map((step) => [step.node_id, step.state]));
  // The panel is narrow: open on the step that needs attention, or the last one that ran.
  const focusStep = run?.steps.find((step) => ["running", "awaiting_approval", "failed", "retry_scheduled"].includes(step.state))
    ?? [...(run?.steps ?? [])].reverse().find((step) => step.state === "succeeded");
  const stepName = (nodeId: string, type: string) => run?.graph?.nodes.find((node) => node.id === nodeId)?.label || humanize(type);

  return (
    <aside className="panel ex-inspector" aria-label="Execution details" tabIndex={-1} ref={panel} onKeyDown={(event) => { if (event.key === "Escape") onClose(); }}>
      <header>
        <div>
          <h2>{execution.title}</h2>
          <p>{SOURCE_LABELS[execution.source]}</p>
        </div>
        <Button size="icon" variant="ghost" aria-label="Close execution details" onClick={onClose}><X size={15} /></Button>
      </header>
      <div className="ex-inspector-body">
        <Badge tone={stateTone(execution.state)}>{stateLabel(execution.state)}</Badge>
        {execution.state === "awaiting_execution" ? <p className="ex-note">Approved, but nothing has been performed yet. Execute it from Approvals.</p> : null}
        {execution.state === "needs_attention" ? <p className="ex-note">The outcome is unknown. Check the destination before repeating anything.</p> : null}
        {execution.state === "delegated" ? <p className="ex-note">An external engine accepted this run. ATLAS has no confirmation that it completed.</p> : null}
        {execution.state === "awaiting_approval" && studio ? <p className="ex-note">Approving resumes this workflow automatically.</p> : null}

        <dl className="ex-facts">
          <div><dt>Trigger</dt><dd>{humanize(execution.trigger)}</dd></div>
          {execution.version ? <div><dt>Executed version</dt><dd>{execution.version}</dd></div> : null}
          <div><dt>Started</dt><dd>{when(execution.started_at)}</dd></div>
          <div><dt>Finished</dt><dd>{when(execution.finished_at)}</dd></div>
          <div><dt>Duration</dt><dd>{formatDuration(execution.duration_seconds)}</dd></div>
          {execution.steps_total !== null ? <div><dt>Steps succeeded</dt><dd>{execution.steps_done} of {execution.steps_total}</dd></div> : null}
          <div><dt>Attempts</dt><dd>{execution.attempts}</dd></div>
          <div><dt>Run reference</dt><dd><code>{execution.id.slice(0, 8)}</code></dd></div>
        </dl>

        {execution.failure_message || execution.failure_code ? (
          <div className="ex-failure">
            <CircleAlert size={15} aria-hidden="true" />
            <span><strong>{humanize(execution.failure_code ?? "failure")}</strong>{execution.failure_message}</span>
          </div>
        ) : null}

        <div className="ex-actions">
          {execution.recovery.includes("review_approval") ? <Button variant="primary" onClick={onOpenApprovals}><ShieldCheck size={13} /> Review in Approvals</Button> : null}
          {execution.recovery.includes("retry") ? <Button disabled={busy} onClick={() => void act("retry")}><RotateCcw size={13} /> Retry failed step</Button> : null}
          {execution.recovery.includes("cancel") ? <Button disabled={busy} onClick={() => void act("cancel")}><Square size={13} /> Cancel run</Button> : null}
        </div>

        {execution.records.length ? (
          <section>
            <h3>Records</h3>
            <ul className="ex-records">
              {execution.records.map((record) => (
                <li key={`${record.type}-${record.id}`}>
                  {RECORD_SECTIONS[record.type]
                    ? <button type="button" className="text-button" onClick={() => onOpenCrm({ section: RECORD_SECTIONS[record.type], recordId: record.id })}>Open {record.type} {record.id.slice(0, 8)}</button>
                    : <span>{humanize(record.type)} {record.id.slice(0, 8)}</span>}
                </li>
              ))}
            </ul>
          </section>
        ) : null}

        {error ? <div className="ex-failure" role="alert"><CircleAlert size={15} /> {error} <Button onClick={() => void load()}>Try again</Button></div> : null}

        {run?.graph && registry ? (
          <section>
            <h3>Executed graph</h3>
            <div className="ex-graph" aria-label="Executed workflow graph">
              <ReactFlow nodes={toFlowNodes(run.graph, registry.node_types, stepStates)} edges={toFlowEdges(run.graph)} nodeTypes={studioNodeTypes} fitView fitViewOptions={{ nodes: focusStep ? [{ id: focusStep.node_id }] : undefined, maxZoom: 0.8, padding: 0.12 }} minZoom={0.2} nodesDraggable={false} nodesConnectable={false} elementsSelectable={false}>
                <Background gap={20} size={1} />
                <Controls showInteractive={false} />
              </ReactFlow>
            </div>
          </section>
        ) : null}

        {run ? (
          <section>
            <h3>Step timeline</h3>
            <ol className="ex-timeline">
              {run.steps.map((step) => (
                <li key={step.id} className={`ex-step ex-step-${step.state}`}>
                  <div>
                    <strong>{stepName(step.node_id, step.node_type)}</strong>
                    <Badge tone={stateTone(step.state)}>{stateLabel(step.state)}</Badge>
                  </div>
                  <small>
                    {step.attempts === 0 ? "Not attempted" : `${step.attempts} ${step.attempts === 1 ? "attempt" : "attempts"}`}
                    {step.finished_at ? ` · ${when(step.finished_at)}` : ""}
                  </small>
                  {step.error_message ? <p className="ex-step-error">{humanize(step.error_code ?? "error")}: {step.error_message}</p> : null}
                  {step.attempts > 0 ? (
                    <details>
                      <summary>Input and output</summary>
                      <pre tabIndex={0}>{JSON.stringify({ input: step.input, output: step.output ?? {} }, null, 2)}</pre>
                    </details>
                  ) : null}
                </li>
              ))}
            </ol>
          </section>
        ) : null}

        {agent ? (
          <section>
            <h3>Recorded events</h3>
            {agent.events.length ? (
              <ol className="ex-timeline">
                {agent.events.map((event, index) => (
                  <li key={`${event.step}-${index}`} className={`ex-step ex-step-${event.status}`}>
                    <div><strong>{humanize(event.step)}</strong><small>{humanize(event.status)}</small></div>
                    <small>{when(event.created_at)}</small>
                    {event.error_message ? <p className="ex-step-error">{event.error_message}</p> : null}
                  </li>
                ))}
              </ol>
            ) : <p className="ex-note">No pipeline events. This run only carries the requested approval.</p>}
            {agent.approvals.length ? (
              <ul className="ex-records">
                {agent.approvals.map((approval) => <li key={approval.id}>{humanize(approval.action_type)}: {humanize(approval.status)}</li>)}
              </ul>
            ) : null}
          </section>
        ) : null}
      </div>
    </aside>
  );
}
