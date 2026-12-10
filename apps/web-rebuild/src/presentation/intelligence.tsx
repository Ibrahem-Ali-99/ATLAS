"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertTriangle, Bot, Check, ClipboardCheck, FileSearch, Lightbulb, RefreshCw, X } from "lucide-react";
import {
  failureMessage,
  investigateInsight,
  loadInsights,
  prepareInsightProposal,
  refreshInsights,
  transitionInsight,
  type IntelligenceInsight,
  type InsightProposal,
} from "@/data/resources";
import { Badge, Button } from "@/presentation/components";

type Filter = "all" | "sales" | "customer" | "operations";

function tone(severity: IntelligenceInsight["severity"]): "neutral" | "blue" | "green" | "amber" | "red" {
  if (severity === "critical" || severity === "high") return "red";
  if (severity === "medium") return "amber";
  return "blue";
}

function readable(value: string): string {
  return value.replaceAll("_", " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

export function IntelligenceWorkspace({
  onToast,
  onOpenAssistant,
}: {
  onToast: (message: string) => void;
  onOpenAssistant: (prompt: string) => void;
}) {
  const [items, setItems] = useState<IntelligenceInsight[]>([]);
  const [filter, setFilter] = useState<Filter>("all");
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<IntelligenceInsight | null>(null);
  const [proposal, setProposal] = useState<InsightProposal | null>(null);
  const [working, setWorking] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const result = await loadInsights({ state: "active", category: filter });
      setItems(result.items);
      setError("");
    } catch (caught) {
      setError(failureMessage(caught));
    } finally {
      setLoading(false);
    }
  }, [filter]);

  useEffect(() => {
    void load();
  }, [load]);

  const [page, setPage] = useState(1);
  const pageSize = 8;
  const highPriority = useMemo(
    () => items.filter((item) => item.severity === "high" || item.severity === "critical").length,
    [items],
  );
  const grouped = useMemo(() => {
    const buckets = new Map<
      string,
      { sample: IntelligenceInsight; members: IntelligenceInsight[]; titles: Set<string> }
    >();
    for (const item of items) {
      const key = item.detector_id;
      const current = buckets.get(key);
      if (current) {
        current.members.push(item);
        current.titles.add(item.title);
        if (tone(item.severity) === "red" && tone(current.sample.severity) !== "red") {
          current.sample = item;
        }
      } else {
        buckets.set(key, { sample: item, members: [item], titles: new Set([item.title]) });
      }
    }
    return [...buckets.values()].sort((left, right) => {
      const rank = (severity: IntelligenceInsight["severity"]) =>
        severity === "critical" ? 0 : severity === "high" ? 1 : severity === "medium" ? 2 : 3;
      return rank(left.sample.severity) - rank(right.sample.severity) || right.members.length - left.members.length;
    });
  }, [items]);
  const pageCount = Math.max(1, Math.ceil(grouped.length / pageSize));
  const visible = grouped.slice((page - 1) * pageSize, page * pageSize);

  useEffect(() => {
    setPage(1);
  }, [filter, items.length]);

  async function refresh() {
    setRefreshing(true);
    try {
      const result = await refreshInsights();
      onToast(`Detection completed: ${result.created_insights} new, ${result.updated_insights} refreshed`);
      await load();
    } catch (caught) {
      setError(failureMessage(caught));
    } finally {
      setRefreshing(false);
    }
  }

  async function transition(id: string, action: "acknowledge" | "dismiss") {
    setWorking(id);
    try {
      await transitionInsight(id, action);
      onToast(action === "acknowledge" ? "Insight acknowledged" : "Insight dismissed");
      setSelected(null);
      await load();
    } catch (caught) {
      setError(failureMessage(caught));
    } finally {
      setWorking("");
    }
  }

  async function investigate(item: IntelligenceInsight) {
    setWorking(item.id);
    try {
      const result = await investigateInsight(item.id);
      onOpenAssistant(result.question);
      onToast("Investigation context opened in Assistant");
    } catch (caught) {
      setError(failureMessage(caught));
    } finally {
      setWorking("");
    }
  }

  async function prepare(item: IntelligenceInsight) {
    setWorking(item.id);
    try {
      setProposal(await prepareInsightProposal(item.id));
    } catch (caught) {
      setError(failureMessage(caught));
    } finally {
      setWorking("");
    }
  }

  return (
    <main className="intelligence-main">
      <div className="module-heading">
        <div>
          <div className="eyebrow"><span className="live-dot" /> Proactive business intelligence</div>
          <h1>Intelligence Center</h1>
          <p>Evidence-backed conditions from your stored records. Review and investigate—no external actions run from this screen.</p>
        </div>
        <div className="page-actions">
          <Button variant="secondary" disabled={refreshing} onClick={() => void refresh()}><RefreshCw size={15} /> {refreshing ? "Scanning…" : "Refresh detection"}</Button>
        </div>
      </div>
      <section className="metric-grid" aria-label="Intelligence summary">
        <div className="metric-card"><span className="metric-icon"><Lightbulb size={16} /></span><span className="metric-copy"><span className="metric-label">Active insights</span><strong>{items.length}</strong><span className="metric-meta">Current workspace conditions</span></span></div>
        <div className="metric-card"><span className="metric-icon"><AlertTriangle size={16} /></span><span className="metric-copy"><span className="metric-label">High priority</span><strong>{highPriority}</strong><span className="metric-meta">High or critical severity</span></span></div>
        <div className="metric-card"><span className="metric-icon"><ClipboardCheck size={16} /></span><span className="metric-copy"><span className="metric-label">Lifecycle</span><strong>Active</strong><span className="metric-meta">Acknowledged or dismissed conditions leave this list</span></span></div>
      </section>
      <section className="panel intelligence-panel" aria-labelledby="insight-list-heading">
        <div className="panel-header">
          <div><h2 id="insight-list-heading">What needs attention</h2><p>Each item links to the stored records and detector that produced it.</p></div>
          <div className="intelligence-filters" role="group" aria-label="Filter insights">
            {(["all", "sales", "customer", "operations"] as Filter[]).map((value) => <button key={value} className={filter === value ? "active" : ""} onClick={() => setFilter(value)}>{readable(value)}</button>)}
          </div>
        </div>
        {error ? <div className="state-banner error" role="alert"><AlertTriangle size={16} /> {error}</div> : null}
        {loading ? <div className="module-loading" role="status"><RefreshCw size={18} /> Loading insights…</div> : null}
        {!loading && !items.length ? <div className="module-empty"><Check size={26} /><strong>No active conditions</strong><p>Nothing in this category currently needs attention. Use Refresh detection after new inquiries, overdue tasks, or stalled opportunities are recorded.</p></div> : null}
        {!loading && items.length ? (
          <>
            <p className="detail-copy intelligence-list-meta">
              {items.length} active condition{items.length === 1 ? "" : "s"} grouped into {grouped.length} priorit{grouped.length === 1 ? "y" : "ies"}.
            </p>
            <div className="intelligence-list">
              {visible.map(({ sample, members, titles }) => {
                const distinct = [...titles];
                const title =
                  members.length > 1 && distinct.length > 1
                    ? `${readable(sample.detector_id)} across ${members.length} customer records`
                    : sample.title;
                const consequence =
                  members.length > 1
                    ? `${members.length} related conditions share this detector. Open any card to review the specific customer or workflow record.`
                    : sample.description;
                const entityLabel =
                  sample.affected_entities.map((entity) => entity.label).filter(Boolean).join(" · ") ||
                  `${sample.evidence.length} supporting record${sample.evidence.length === 1 ? "" : "s"}`;
                return (
                  <article className="intelligence-card" key={`${sample.detector_id}-${sample.id}`}>
                    <div className="intelligence-card-top">
                      <Badge tone={tone(sample.severity)}>{sample.severity}</Badge>
                      <Badge>{readable(sample.lifecycle_state)}</Badge>
                      <Badge>{readable(sample.category)}</Badge>
                      <span>{readable(sample.detector_id)}</span>
                      {members.length > 1 ? <Badge tone="blue">{members.length} related</Badge> : null}
                    </div>
                    <button className="intelligence-card-button" onClick={() => setSelected(sample)}>
                      <strong>{title}</strong>
                      <p>{consequence}</p>
                    </button>
                    <div className="intelligence-card-footer">
                      <span>
                        {entityLabel} · observed {new Date(sample.last_observed_at).toLocaleString()}
                      </span>
                      <div>
                        <Button size="sm" onClick={() => void investigate(sample)} disabled={working === sample.id}>
                          <Bot size={13} /> Investigate
                        </Button>
                        {sample.proposal_type ? (
                          <Button size="sm" variant="primary" onClick={() => void prepare(sample)} disabled={working === sample.id}>
                            Prepare draft
                          </Button>
                        ) : null}
                      </div>
                    </div>
                    {members.length > 1 ? (
                      <div className="intelligence-related">
                        {members.slice(0, 6).map((member) => (
                          <button key={member.id} type="button" onClick={() => setSelected(member)}>
                            {member.title}
                          </button>
                        ))}
                        {members.length > 6 ? <span>+{members.length - 6} more</span> : null}
                      </div>
                    ) : null}
                  </article>
                );
              })}
            </div>
            {pageCount > 1 ? (
              <div className="pager" role="navigation" aria-label="Insight pages">
                <Button size="sm" variant="secondary" disabled={page <= 1} onClick={() => setPage((value) => value - 1)}>
                  Previous
                </Button>
                <span>
                  Page {page} of {pageCount}
                </span>
                <Button size="sm" variant="secondary" disabled={page >= pageCount} onClick={() => setPage((value) => value + 1)}>
                  Next
                </Button>
              </div>
            ) : null}
          </>
        ) : null}
      </section>
      {selected ? <>
        <button className="drawer-backdrop" aria-label="Close insight details" onClick={() => setSelected(null)} />
        <aside className="drawer" aria-label="Insight details">
          <div className="drawer-header"><div><h2>{selected.title}</h2><p>{readable(selected.detector_id)} · version {selected.detector_version}</p></div><Button variant="ghost" size="icon" aria-label="Close insight details" onClick={() => setSelected(null)}><X size={17} /></Button></div>
          <div className="drawer-content"><div className="detail-status"><span><Badge tone={tone(selected.severity)}>{selected.severity}</Badge> <Badge>{readable(selected.lifecycle_state)}</Badge></span><span>{selected.currency ? `Related currency ${selected.currency}` : "No currency on this condition"}</span></div><p className="detail-copy">{selected.description}</p><section className="drawer-section"><h3>Why it matters</h3><p className="detail-copy">{selected.suggested_investigation}</p></section><section className="drawer-section"><h3>Supporting records</h3>{selected.affected_entities.length ? selected.affected_entities.map((entity) => <div className="detail-card" key={`${entity.type}-${entity.id}`}><FileSearch size={15} /><span><strong>{entity.label || readable(entity.type)}</strong><small>{readable(entity.type)}</small></span></div>) : selected.evidence.map((entry) => <div className="detail-card" key={`${entry.record_type}-${entry.record_id}`}><FileSearch size={15} /><span><strong>{readable(entry.record_type)}</strong><small>{entry.record_id}</small></span></div>)}</section><section className="drawer-section"><h3>Recorded metrics</h3><dl className="intelligence-metrics">{Object.entries(selected.metrics).map(([key, value]) => <div key={key}><dt>{readable(key)}</dt><dd>{String(value)}</dd></div>)}</dl></section></div>
          <div className="drawer-footer"><Button onClick={() => void transition(selected.id, "dismiss")} disabled={working === selected.id}>Dismiss</Button><Button onClick={() => void transition(selected.id, "acknowledge")} disabled={working === selected.id}>Acknowledge</Button>{selected.proposal_type ? <Button variant="primary" onClick={() => void prepare(selected)} disabled={working === selected.id}>Prepare draft</Button> : null}</div>
        </aside>
      </> : null}
      {proposal ? <>
        <button className="drawer-backdrop" aria-label="Close proposal" onClick={() => setProposal(null)} />
        <aside className="drawer" aria-label="Proposed action"><div className="drawer-header"><div><h2>Review action draft</h2><p>No workspace mutation has been performed.</p></div><Button variant="ghost" size="icon" aria-label="Close proposal" onClick={() => setProposal(null)}><X size={17} /></Button></div><div className="drawer-content"><div className="permission-state"><ClipboardCheck size={17} /><span><strong>Approval-controlled proposal</strong><small>Review the exact payload before any future execution.</small></span></div><h3>{proposal.title || "No supported action"}</h3><p className="detail-copy">{proposal.summary}</p><pre className="correlation-card">{JSON.stringify(proposal.payload, null, 2)}</pre></div><div className="drawer-footer"><Button variant="secondary" onClick={() => setProposal(null)}>Close</Button></div></aside>
      </> : null}
    </main>
  );
}

export function IntelligenceSummary({ onOpen }: { onOpen: () => void }) {
  const [items, setItems] = useState<IntelligenceInsight[]>([]);
  useEffect(() => {
    loadInsights({ state: "active" }).then((result) => setItems(result.items)).catch(() => setItems([]));
  }, []);
  const grouped = useMemo(() => {
    const buckets = new Map<string, { sample: IntelligenceInsight; count: number; entityCount: number; titles: Set<string> }>();
    for (const item of items) {
      const key = item.detector_id;
      const current = buckets.get(key);
      const entityCount = item.affected_entities?.length || item.evidence?.length || 1;
      if (current) {
        current.count += 1;
        current.entityCount += entityCount;
        current.titles.add(item.title);
        if (tone(item.severity) === "red" && tone(current.sample.severity) !== "red") current.sample = item;
      } else {
        buckets.set(key, { sample: item, count: 1, entityCount, titles: new Set([item.title]) });
      }
    }
    return [...buckets.values()]
      .sort((left, right) => {
        const rank = (severity: IntelligenceInsight["severity"]) =>
          severity === "critical" ? 0 : severity === "high" ? 1 : severity === "medium" ? 2 : 3;
        return rank(left.sample.severity) - rank(right.sample.severity) || right.count - left.count;
      })
      .slice(0, 4)
      .map((bucket) => {
        const distinctTitles = [...bucket.titles];
        const title =
          bucket.count > 1 && distinctTitles.length > 1
            ? `${readable(bucket.sample.detector_id)} across ${bucket.count} records`
            : bucket.sample.title;
        return { ...bucket, summaryTitle: title };
      });
  }, [items]);
  const totalConditions = items.length;
  return (
    <section className="panel intelligence-summary" aria-labelledby="intelligence-summary-heading">
      <div className="panel-header">
        <div>
          <h2 id="intelligence-summary-heading">Intelligence Center</h2>
          <p>
            {totalConditions
              ? `${totalConditions} active condition${totalConditions === 1 ? "" : "s"} · ${grouped.length} priorit${grouped.length === 1 ? "y" : "ies"} shown`
              : "No active conditions found"}
          </p>
        </div>
        <Button size="sm" onClick={onOpen}>Open center</Button>
      </div>
      {grouped.length ? (
        <div className="intelligence-summary-list">
          {grouped.map(({ sample, count, entityCount, summaryTitle }) => (
            <button key={`${sample.detector_id}-${sample.id}`} onClick={onOpen}>
              <Badge tone={tone(sample.severity)}>{sample.severity}</Badge>
              <span>
                <strong>{summaryTitle}</strong>
                <small>
                  {readable(sample.detector_id)}
                  {count > 1 ? ` · ${count} related records` : entityCount > 1 ? ` · ${entityCount} supporting records` : ""}
                </small>
              </span>
            </button>
          ))}
        </div>
      ) : (
        <div className="module-empty compact"><Check size={20} /><span>Detection is quiet for this workspace.</span></div>
      )}
    </section>
  );
}
