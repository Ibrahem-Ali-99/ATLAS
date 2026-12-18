"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { Building2, ChevronRight, CircleAlert, Download, LineChart, LoaderCircle, MessageSquareText, RotateCcw, Users } from "lucide-react";
import {
  exportAnalytics,
  failureMessage,
  loadAnalytics,
  loadTeam,
  type AnalyticsRange,
  type AnalyticsSnapshot,
  type ExecutionSummary,
} from "@/data/resources";
import { daysBetween, money, percent, rangeError, rangeInstants, stageRows } from "@/data/analyticsModel";
import { formatDuration, SOURCE_LABELS, STATE_LABELS, type ExecutionEntry, type ExecutionSource, type ExecutionState } from "@/data/executions";
import { crmTargets, type CrmTarget } from "@/data/crmQuery";
import { showcaseEnabled } from "@/showcase/config.ts";
import { Button, ModuleHeading, ModuleMetric, ModuleMetrics } from "./components";
import { humanize } from "./studioGraph";

type Props = {
  onToast: (message: string) => void;
  onOpenCrm: (target: CrmTarget) => void;
  onOpenExecutions: (entry: ExecutionEntry) => void;
  onOpenApprovals: () => void;
};

const PERIODS = [
  { key: "7d", label: "Last 7 days" },
  { key: "30d", label: "Last 30 days" },
  { key: "90d", label: "Last 90 days" },
  { key: "custom", label: "Custom range" },
];
const REPORTS = ["opportunities", "leads", "conversations", "tasks", "executions"];
const WAITING: ExecutionState[] = ["awaiting_approval", "awaiting_execution", "queued", "running", "retry_scheduled"];
const OTHER_STATES: ExecutionState[] = ["rejected", "expired", "cancelled", "delegated", "not_configured"];

export function AnalyticsWorkspace({ onToast, onOpenCrm, onOpenExecutions, onOpenApprovals }: Props) {
  const [period, setPeriod] = useState("30d");
  const [start, setStart] = useState("");
  const [end, setEnd] = useState("");
  const [channel, setChannel] = useState("all");
  const [ownerId, setOwnerId] = useState("");
  const [owners, setOwners] = useState<{ user_id: string; full_name: string }[]>([]);
  const [report, setReport] = useState("opportunities");
  const [exporting, setExporting] = useState(false);
  const [data, setData] = useState<AnalyticsSnapshot | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  const request = useRef(0);

  const custom = period === "custom";
  const invalid = custom ? rangeError(start, end) : "";
  const range: AnalyticsRange | undefined = custom ? { start, end } : undefined;

  useEffect(() => {
    let live = true;
    loadTeam()
      .then((team) => { if (live) setOwners(team.map((member) => ({ user_id: member.user_id, full_name: member.full_name }))); })
      .catch(() => { if (live) setOwners([]); });
    return () => { live = false; };
  }, []);

  useEffect(() => {
    if (invalid) return;
    const current = ++request.current;
    setLoading(true);
    loadAnalytics(period, channel, ownerId, custom ? { start, end } : undefined)
      .then((next) => {
        if (current !== request.current) return;
        setData(next);
        setError("");
      })
      .catch((failure: unknown) => { if (current === request.current) setError(failureMessage(failure)); })
      .finally(() => { if (current === request.current) setLoading(false); });
  }, [period, channel, ownerId, start, end, custom, invalid, attempt]);

  const exportReport = () => {
    setExporting(true);
    void exportAnalytics(period, channel, report, ownerId, range)
      .then(() => onToast(`${humanize(report)} report downloaded`))
      .catch((failure: unknown) => onToast(failureMessage(failure)))
      .finally(() => setExporting(false));
  };
  const reset = () => { setPeriod("30d"); setStart(""); setEnd(""); setChannel("all"); setOwnerId(""); };

  return (
    <main className="module-main an module-recovery">
      <ModuleHeading
        kicker="Business performance"
        title="Analytics"
        description="What the business has now, what happened in the selected period, and what needs a person."
      >
        {showcaseEnabled() ? null : (
          <div className="an-export">
            <label className="field"><span className="sr-only">Report to export</span>
              <select aria-label="Report to export" value={report} onChange={(event) => setReport(event.target.value)}>
                {REPORTS.map((item) => <option key={item} value={item}>{humanize(item)}</option>)}
              </select>
            </label>
            <Button size="sm" disabled={exporting || Boolean(invalid)} onClick={exportReport}><Download size={13} /> {exporting ? "Exporting…" : `Export ${report}`}</Button>
          </div>
        )}
      </ModuleHeading>

      <section className="panel an-filters" aria-label="Analytics filters">
        {showcaseEnabled() ? (
          <p>Recorded demonstration figures. Date, channel and owner filtering are available in the live application.</p>
        ) : (
          <>
            <label className="field"><span>Period</span>
              <select value={period} onChange={(event) => setPeriod(event.target.value)}>
                {PERIODS.map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
              </select>
            </label>
            {custom ? (
              <>
                <label className="field"><span>Start date</span><input type="date" value={start} onChange={(event) => setStart(event.target.value)} /></label>
                <label className="field"><span>End date</span><input type="date" value={end} onChange={(event) => setEnd(event.target.value)} /></label>
              </>
            ) : null}
            <label className="field"><span>Conversation channel</span>
              <select value={channel} onChange={(event) => setChannel(event.target.value)}>
                <option value="all">All channels</option>
                <option value="webchat">Website chat</option>
                <option value="email">Email</option>
                <option value="whatsapp">WhatsApp</option>
              </select>
            </label>
            <label className="field"><span>Opportunity owner</span>
              <select value={ownerId} onChange={(event) => setOwnerId(event.target.value)}>
                <option value="">All owners</option>
                {owners.map((person) => <option key={person.user_id} value={person.user_id}>{person.full_name}</option>)}
              </select>
            </label>
            <Button size="sm" onClick={reset}><RotateCcw size={13} /> Reset</Button>
          </>
        )}
      </section>

      {invalid ? <p className="an-invalid" role="alert">{invalid}</p> : null}
      <p className="sr-only" role="status">{loading ? "Updating analytics" : data ? "Analytics updated" : ""}</p>

      {error ? (
        <div className="panel an-message" role="alert"><CircleAlert size={18} /> {error} <Button size="sm" onClick={() => setAttempt(attempt + 1)}>Try again</Button></div>
      ) : !data ? (
        <div className="panel an-message"><LoaderCircle size={18} className="spinning" /> Loading analytics…</div>
      ) : (
        <Report data={data} busy={loading} onOpenCrm={onOpenCrm} onOpenExecutions={onOpenExecutions} onOpenApprovals={onOpenApprovals} />
      )}
    </main>
  );
}

function Report({ data, busy, onOpenCrm, onOpenExecutions, onOpenApprovals }: Omit<Props, "onToast"> & { data: AnalyticsSnapshot; busy: boolean }) {
  const first = data.period?.start ?? data.customer_activity?.[0]?.day ?? "";
  const last = data.period?.end ?? data.customer_activity?.at(-1)?.day ?? "";
  const periodLabel = first === last ? first : `${first} to ${last} (UTC)`;
  const stages = stageRows(data.pipeline?.by_stage ?? []);
  const largest = Math.max(1, ...stages.map((row) => row.count));
  const inquiries = (data.customer_activity ?? []).reduce((sum, row) => sum + row.inquiries, 0);
  const activity = data.customer_activity ?? [];
  const leadsByDay = new Map((data.lead_trend ?? []).map((row) => [row.day, row.count]));
  const response = data.support;
  const openOpps = data.pipeline?.open.reduce((sum, row) => sum + row.count, 0) ?? 0;
  const currencies = data.pipeline?.open.length ?? 0;
  const pendingApprovals = data.approvals?.pending ?? "—";
  const leadsPeriod = data.comparison?.leads_created?.current ?? [...leadsByDay.values()].reduce((a, b) => a + b, 0);

  return (
    <div className="an-report" aria-busy={busy}>
      <ModuleMetrics>
        <ModuleMetric label="Open opportunities" value={openOpps} detail={currencies ? `${currencies} ${currencies === 1 ? "currency" : "currencies"}` : "Current pipeline"} icon={LineChart} onClick={() => onOpenCrm(crmTargets.openOpportunities())} />
        <ModuleMetric label="Leads in period" value={leadsPeriod} detail={periodLabel} icon={Users} />
        <ModuleMetric label="Inquiries in period" value={inquiries} detail="Recorded customer inquiries" icon={MessageSquareText} />
        <ModuleMetric label="Pending approvals" value={pendingApprovals} detail="Waiting on a person now" icon={Building2} onClick={onOpenApprovals} />
      </ModuleMetrics>
      <Section title="Pipeline now" note="Current opportunities. The date period does not apply; the owner filter does. Amounts are recorded values, not revenue, and are never converted between currencies.">
        {data.pipeline?.open.length ? (
          <div className="an-table-wrap">
            <table className="an-table">
              <caption className="sr-only">Open pipeline by currency</caption>
              <thead><tr><th scope="col">Currency</th><th scope="col">Open opportunities</th><th scope="col">Recorded value</th><th scope="col">Probability-weighted</th></tr></thead>
              <tbody>
                {data.pipeline.open.map((row) => (
                  <tr key={row.currency}>
                    <th scope="row">{row.currency}</th>
                    <td>{row.count}</td>
                    <td>{money(row.value, row.currency)}{row.valued_count < row.count ? <small>{row.count - row.valued_count} without an amount</small> : null}</td>
                    <td>{row.weighted_value === null ? "Unavailable" : money(row.weighted_value, row.currency)}<small>covers {row.weighted_count} of {row.count}</small></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : <p className="an-empty">No open opportunities.</p>}
        {stages.length ? (
          <ul className="an-stages" aria-label="Opportunities by current stage">
            {stages.map((row) => (
              <li key={row.stage}>
                <button type="button" onClick={() => onOpenCrm(crmTargets.opportunitiesInStage(row.stage))}>
                  <span className="an-stage-name">{humanize(row.stage)}{row.terminal ? <small>closed</small> : null}</span>
                  <span className="an-bar" aria-hidden="true"><i style={{ width: `${(row.count / largest) * 100}%` }} className={row.terminal ? "an-muted" : ""} /></span>
                  <strong>{row.count}</strong>
                  <span className="an-amounts">{row.amounts.map((amount) => money(amount.value, amount.currency)).join(" · ")}</span>
                  <ChevronRight size={14} aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        ) : null}
        <p className="an-footnote">This is where opportunities are today. Stage history is not recorded, so it is not a conversion funnel.</p>
      </Section>

      <Section title="Lead outcomes" note="All leads as they stand now. No date period, channel or owner filter applies.">
        <dl className="an-figures">
          <Figure
            label="Win rate"
            value={data.conversion ? percent(data.conversion.rate) : "Unavailable"}
            hint={data.conversion ? `${data.conversion.won} won of ${data.conversion.denominator} won or lost` : undefined}
          />
        </dl>
      </Section>

      <Section title="Activity in the period" note={periodLabel}>
        <dl className="an-figures">
          <Figure label="Leads created" value={data.comparison?.leads_created?.current ?? [...leadsByDay.values()].reduce((a, b) => a + b, 0)} compare={data.comparison?.leads_created?.previous} />
          <Figure label="Inquiries received" value={inquiries} />
          <Figure label="Opportunities created" value={data.comparison?.opportunities_created?.current ?? "Unavailable"} compare={data.comparison?.opportunities_created?.previous} />
          <Figure label="Conversations started" value={data.comparison?.conversations?.current ?? "Unavailable"} compare={data.comparison?.conversations?.previous} />
          <Figure label="Tasks completed" value={data.sales?.tasks_completed ?? "Unavailable"} hint="by last update" />
          <Figure
            label="Average first response"
            value={response && response.average_first_response_seconds !== null ? formatDuration(response.average_first_response_seconds) : "Unavailable"}
            hint={response ? `${response.first_response_sample_size} answered ${response.first_response_sample_size === 1 ? "conversation" : "conversations"}` : undefined}
          />
        </dl>
        <Columns
          title="Leads and inquiries per day"
          series={[{ key: "leads", label: "Leads created", tone: "primary" }, { key: "inquiries", label: "Inquiries received", tone: "amber" }]}
          rows={activity.map((row) => ({ day: row.day, values: { leads: leadsByDay.get(row.day) ?? 0, inquiries: row.inquiries } }))}
        />
      </Section>

      <Section title="Waiting on the team now" note="Current records. No date period applies.">
        <dl className="an-figures">
          <Figure label="Active leads" value={data.lead_metrics?.active ?? "Unavailable"} hint={data.lead_metrics ? `of ${data.lead_metrics.total} leads` : undefined} onOpen={() => onOpenCrm(crmTargets.activeLeads())} />
          <Figure label="Active leads without an owner" value={data.lead_metrics?.unassigned_active ?? "Unavailable"} onOpen={() => onOpenCrm(crmTargets.unassignedActiveLeads())} />
          <Figure label="Overdue tasks" value={data.sales?.tasks_overdue ?? "Unavailable"} onOpen={() => onOpenCrm(crmTargets.overdueTasks())} />
          <Figure label="Pending approvals" value={data.approvals?.pending ?? "Unavailable"} onOpen={onOpenApprovals} />
        </dl>
      </Section>

      {data.executions ? (
        <Executions summary={data.executions.period} first={first} last={last} periodLabel={periodLabel} onOpen={onOpenExecutions} />
      ) : null}
    </div>
  );
}

function Executions({ summary, first, last, periodLabel, onOpen }: { summary: ExecutionSummary; first: string; last: string; periodLabel: string; onOpen: (entry: ExecutionEntry) => void }) {
  const bounds = showcaseEnabled() ? {} : { ...rangeInstants(first, last), rangeLabel: periodLabel };
  const count = (state: string) => summary.by_state[state] ?? 0;
  const byDay = new Map(summary.trend.map((row) => [row.day, row]));
  const days = showcaseEnabled() ? summary.trend.map((row) => row.day) : daysBetween(first, last);
  return (
    <Section title="Runs started in the period" note={`${periodLabel}. Agent runs, requested actions, Studio and legacy workflows; one run counts once.${summary.studio_included ? "" : " Studio workflow runs are visible to administrators only and are not included."}`}>
      {summary.total === 0 ? <p className="an-empty">Nothing ran in this period.</p> : (
        <>
          <dl className="an-figures">
            <Figure label="Runs" value={summary.total} onOpen={() => onOpen(bounds)} />
            <Figure label="Success rate" value={percent(summary.success_rate)} hint={`${count("succeeded")} of ${summary.completed_sample} succeeded or failed`} />
            <Figure label="Failed" value={count("failed")} onOpen={() => onOpen({ ...bounds, state: "failed" })} />
            <Figure label="Outcome uncertain" value={count("needs_attention")} onOpen={() => onOpen({ ...bounds, state: "needs_attention" })} />
            <Figure label="Median elapsed time" value={formatDuration(summary.durations.median_seconds)} hint={`${summary.durations.sample} finished runs, approval waits included`} />
          </dl>
          <Columns
            title="Run outcomes per day"
            stacked
            series={[{ key: "succeeded", label: "Succeeded", tone: "green" }, { key: "failed", label: "Failed", tone: "red" }, { key: "needs_attention", label: "Uncertain", tone: "amber" }, { key: "other", label: "Not finished or closed otherwise", tone: "neutral" }]}
            rows={days.map((day) => ({ day, values: { succeeded: byDay.get(day)?.succeeded ?? 0, failed: byDay.get(day)?.failed ?? 0, needs_attention: byDay.get(day)?.needs_attention ?? 0, other: byDay.get(day)?.other ?? 0 } }))}
          />
          <div className="an-split">
            <div className="an-table-wrap">
              <table className="an-table">
                <caption>By source</caption>
                <thead><tr><th scope="col">Source</th><th scope="col">Runs</th><th scope="col">Succeeded</th><th scope="col">Failed</th><th scope="col">Waiting</th></tr></thead>
                <tbody>
                  {summary.by_source.map((row) => (
                    <tr key={row.source}>
                      <th scope="row"><button type="button" className="text-button" onClick={() => onOpen({ ...bounds, source: row.source as ExecutionSource })}>{SOURCE_LABELS[row.source as ExecutionSource] ?? humanize(row.source)}</button></th>
                      <td>{row.total}</td><td>{row.succeeded}</td><td>{row.failed}</td><td>{row.waiting}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <ul className="an-states" aria-label="Runs that are waiting or closed otherwise">
              {[...WAITING, ...OTHER_STATES].filter((state) => count(state) > 0).map((state) => (
                <li key={state}><button type="button" onClick={() => onOpen({ ...bounds, state })}><span>{STATE_LABELS[state]}</span><strong>{count(state)}</strong></button></li>
              ))}
            </ul>
          </div>
        </>
      )}
    </Section>
  );
}

function Section({ title, note, children }: { title: string; note: string; children: ReactNode }) {
  return (
    <section className="panel an-section" aria-label={title}>
      <header><h2>{title}</h2><p>{note}</p></header>
      {children}
    </section>
  );
}

function Figure({ label, value, hint, compare, onOpen }: { label: string; value: number | string; hint?: string; compare?: number; onOpen?: () => void }) {
  return (
    <div className="an-figure">
      <dt>{label}</dt>
      <dd>
        {onOpen ? <button type="button" onClick={onOpen} aria-label={`${label}: ${value}. Open`}>{value}<ChevronRight size={14} aria-hidden="true" /></button> : <strong>{value}</strong>}
        {hint ? <small>{hint}</small> : null}
        {compare !== undefined ? <small>{compare} in the period before</small> : null}
      </dd>
    </div>
  );
}

type Series = { key: string; label: string; tone: "primary" | "green" | "red" | "amber" | "neutral" };

/** Daily counts as columns from zero, with the same numbers available as a table. */
function Columns({ title, series, rows, stacked }: { title: string; series: Series[]; rows: { day: string; values: Record<string, number> }[]; stacked?: boolean }) {
  const total = (row: { values: Record<string, number> }) => series.reduce((sum, item) => sum + (row.values[item.key] ?? 0), 0);
  const max = Math.max(0, ...rows.map((row) => (stacked ? total(row) : Math.max(...series.map((item) => row.values[item.key] ?? 0)))));
  if (max === 0) return <p className="an-empty">{title}: nothing recorded in this period.</p>;
  const busy = rows.filter((row) => total(row) > 0);
  return (
    <figure className="an-chart">
      <figcaption>
        <strong>{title}</strong>
        <span className="an-legend">{series.map((item) => <span key={item.key}><i className={`an-${item.tone}`} />{item.label}</span>)}</span>
      </figcaption>
      <div className="an-plot" role="img" aria-label={`${title}. Highest day ${max}. Days with records: ${busy.length} of ${rows.length}. Figures follow in the table.`}>
        <span className="an-axis"><span>{max}</span><span>0</span></span>
        <div className={`an-columns${stacked ? " an-stacked" : ""}`}>
          {rows.map((row) => (
            <span key={row.day} title={`${row.day}: ${series.map((item) => `${item.label} ${row.values[item.key] ?? 0}`).join(", ")}`}>
              {series.map((item) => <i key={item.key} className={`an-${item.tone}`} style={{ height: `${((row.values[item.key] ?? 0) / max) * 100}%` }} />)}
            </span>
          ))}
        </div>
      </div>
      <div className="an-days"><span>{rows[0]?.day}</span><span>{rows.at(-1)?.day}</span></div>
      <details>
        <summary>Show figures</summary>
        <div className="an-table-wrap">
          <table className="an-table">
            <caption className="sr-only">{title}</caption>
            <thead><tr><th scope="col">Day</th>{series.map((item) => <th scope="col" key={item.key}>{item.label}</th>)}</tr></thead>
            <tbody>{busy.map((row) => <tr key={row.day}><th scope="row">{row.day}</th>{series.map((item) => <td key={item.key}>{row.values[item.key] ?? 0}</td>)}</tr>)}</tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
