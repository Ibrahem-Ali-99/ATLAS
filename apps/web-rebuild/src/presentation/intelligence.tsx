"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  ChevronLeft,
  ChevronRight,
  LineChart,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Target,
  X,
} from "lucide-react";
import type { ContextAttachment, LaunchOrigin } from "@/data/assistantContext";
import type { CrmTarget } from "@/data/crmQuery";
import {
  CATEGORIES,
  CATEGORY_LABEL,
  DETECTOR_LABEL,
  SEVERITIES,
  SEVERITY_LABEL,
  STATES,
  STATE_LABEL,
  coverageNotice,
  detectorLabel,
  findingDistinctionLine,
  relativeAge,
  severityTone,
  type EntityAction,
} from "@/data/intelligenceModel";
import { ApiError } from "@/data/client";
import {
  failureMessage,
  investigateInsight,
  loadInsight,
  loadInsightCoverage,
  loadInsights,
  prepareInsightProposal,
  refreshInsights,
  transitionInsight,
  type DetectorCoverage,
  type InsightCategory,
  type InsightProposal,
  type InsightQuery,
  type InsightSeverity,
  type InsightState,
  type IntelligenceDetail,
  type IntelligenceInsight,
  type IntelligencePage,
} from "@/data/resources";
import { Badge, Button } from "@/presentation/components";
import { InsightInspector } from "@/presentation/intelligenceDetail";
import { DetectionRules } from "@/presentation/intelligenceRules";
import { showcaseEnabled } from "@/showcase/config.ts";

export type IntelligenceEntry = { nonce: number; insightId: string | null; detector: string | null };

const PAGE_SIZE = 12;
const DEFAULT_QUERY: Required<Pick<InsightQuery, "states" | "categories" | "severities" | "detectors" | "q" | "sort" | "page">> = {
  states: ["active"],
  categories: [],
  severities: [],
  detectors: [],
  q: "",
  sort: "priority",
  page: 1,
};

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

export function IntelligenceWorkspace({
  isAdmin,
  entry,
  onToast,
  onAskAssistant,
  onOpenCrm,
  onOpenInbox,
  onNavigate,
  onOpenExecution,
  onEntryConsumed,
}: {
  onOpenExecution: (runId: string) => void;
  isAdmin: boolean;
  entry: IntelligenceEntry;
  onEntryConsumed: () => void;
  onToast: (message: string) => void;
  onAskAssistant: (ref: ContextAttachment, origin: LaunchOrigin) => void;
  onOpenCrm: (target: CrmTarget) => void;
  onOpenInbox: (query: string) => void;
  onNavigate: (label: string) => void;
}) {
  const wide = useWide();
  const [tab, setTab] = useState<"findings" | "rules">("findings");
  const [query, setQuery] = useState({ ...DEFAULT_QUERY });
  const [search, setSearch] = useState("");
  const [page, setPage] = useState<IntelligencePage | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [coverage, setCoverage] = useState<DetectorCoverage | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<IntelligenceDetail | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailError, setDetailError] = useState("");
  const [proposal, setProposal] = useState<InsightProposal | null>(null);
  const [working, setWorking] = useState("");
  const [refreshing, setRefreshing] = useState(false);
  const listSeq = useRef(0);
  const detailSeq = useRef(0);
  const mounted = useRef(true);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      listSeq.current += 1;
      detailSeq.current += 1;
    };
  }, []);

  // Debounce the search box into the query. The query is the single source of truth, and
  // every change reloads from the server, so counts and pages always describe the full dataset.
  useEffect(() => {
    const handle = window.setTimeout(() => setQuery((current) => (current.q === search ? current : { ...current, q: search, page: 1 })), 250);
    return () => window.clearTimeout(handle);
  }, [search]);

  const loadList = useCallback(async () => {
    const sequence = ++listSeq.current;
    setLoading(true);
    try {
      const result = await loadInsights({ ...query, pageSize: PAGE_SIZE });
      if (sequence !== listSeq.current || !mounted.current) return;
      setPage(result);
      setError("");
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

  const loadCoverage = useCallback(async () => {
    try {
      const result = await loadInsightCoverage();
      if (mounted.current) setCoverage(result);
    } catch {
      if (mounted.current) setCoverage(null);
    }
  }, []);

  useEffect(() => {
    void loadCoverage();
  }, [loadCoverage]);

  const openDetail = useCallback(async (id: string) => {
    const sequence = ++detailSeq.current;
    setSelectedId(id);
    setDetailLoading(true);
    setDetailError("");
    try {
      const result = await loadInsight(id);
      if (sequence !== detailSeq.current || !mounted.current) return;
      setDetail(result);
    } catch (caught) {
      if (sequence !== detailSeq.current || !mounted.current) return;
      const listed = page?.items.find((item) => item.id === id);
      if (listed && caught instanceof ApiError && caught.code === "showcase_miss") {
        // The static demonstration has no per-finding endpoint: show what the list recorded.
        setDetail({ ...listed, lifecycle_events: [], rule: null, severity_basis: (listed.metrics.severity_basis as IntelligenceDetail["severity_basis"]) ?? null, entities: [], recurrence_count: 0 });
      } else {
        setDetail(null);
        setDetailError(failureMessage(caught));
      }
    } finally {
      if (sequence === detailSeq.current && mounted.current) setDetailLoading(false);
    }
  }, [page]);

  // A link from the Overview names a finding or a detector. Apply it once per navigation.
  const appliedEntry = useRef(0);
  const linkedInsight = useRef<string | null>(null);
  useEffect(() => {
    if (entry.nonce === appliedEntry.current) return;
    appliedEntry.current = entry.nonce;
    if (!entry.insightId && !entry.detector) return;
    setTab("findings");
    linkedInsight.current = entry.insightId;
    onEntryConsumed();
    if (entry.insightId) {
      void openDetail(entry.insightId);
    } else if (entry.detector) {
      setSearch("");
      setSelectedId(null);
      setDetail(null);
      setQuery({ ...DEFAULT_QUERY, detectors: [entry.detector] });
    }
  }, [entry, openDetail, onEntryConsumed]);

  // A finding opened from a link may not be active: show the state it is actually in.
  useEffect(() => {
    if (!detail || linkedInsight.current !== detail.id) return;
    linkedInsight.current = null;
    setQuery((current) => (current.states.includes(detail.lifecycle_state) ? current : { ...current, states: [detail.lifecycle_state], page: 1 }));
  }, [detail]);

  const facets = page?.facets;
  const total = page?.total ?? 0;
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const filtered = query.severities.length > 0 || query.categories.length > 0 || query.detectors.length > 0 || query.q.trim() !== "";
  const notice = useMemo(() => coverageNotice(coverage?.detectors ?? []), [coverage]);
  // Null means detection never ran; an absent value means a showcase recording that does not say.
  const neverDetected = page?.last_run === null;

  async function refresh() {
    setRefreshing(true);
    try {
      const result = await refreshInsights();
      const partial = result.coverage.filter((item) => item.truncated).length;
      onToast(
        `Detection finished: ${result.created_insights} new, ${result.resolved_insights} resolved${partial ? `, partial coverage on ${partial} rule${partial === 1 ? "" : "s"}` : ""}`,
      );
      await Promise.all([loadList(), loadCoverage(), selectedId ? openDetail(selectedId) : Promise.resolve()]);
    } catch (caught) {
      setError(failureMessage(caught));
    } finally {
      setRefreshing(false);
    }
  }

  async function transition(item: IntelligenceInsight, action: "acknowledge" | "dismiss") {
    setWorking(action);
    try {
      await transitionInsight(item.id, action);
      onToast(action === "acknowledge" ? "Acknowledged. The condition is not marked as fixed." : "Dismissed. The condition is not marked as fixed.");
      await Promise.all([loadList(), openDetail(item.id), loadCoverage()]);
    } catch (caught) {
      setDetailError(failureMessage(caught));
      await openDetail(item.id);
    } finally {
      setWorking("");
    }
  }

  async function prepare(item: IntelligenceInsight) {
    setWorking("proposal");
    try {
      setProposal(await prepareInsightProposal(item.id));
    } catch (caught) {
      setDetailError(failureMessage(caught));
    } finally {
      setWorking("");
    }
  }

  async function act(item: IntelligenceDetail, label: string, action: EntityAction) {
    if (action.kind === "crm") {
      onOpenCrm({ section: action.section, recordId: action.id });
    } else if (action.kind === "inbox") {
      onOpenInbox(label);
    } else if (action.kind === "execution") {
      onOpenExecution(action.runId);
    } else if (action.kind === "navigate") {
      onNavigate(action.destination);
    } else {
      setWorking(`assistant:${action.id}`);
      try {
        // Investigating reads current state and records the investigation. It sends nothing.
        await investigateInsight(item.id);
        onAskAssistant(
          { type: action.contextType, id: action.id, label },
          { workspace: "Intelligence", description: item.title, recordId: item.id },
        );
      } catch (caught) {
        setDetailError(failureMessage(caught));
      } finally {
        setWorking("");
      }
    }
  }

  function openDraftInAssistant(draft: InsightProposal) {
    const leadId = draft.payload.lead_id;
    if (typeof leadId !== "string") {
      onNavigate("Assistant");
      return;
    }
    const lead = detail?.affected_entities.find((item) => item.id === leadId);
    onAskAssistant(
      { type: "lead", id: leadId, label: String(lead?.label ?? draft.title ?? "Lead") },
      { workspace: "Intelligence", description: detail?.title ?? "Follow-up draft", recordId: draft.insight_id },
    );
  }

  function clearFilters() {
    setSearch("");
    setQuery((current) => ({ ...DEFAULT_QUERY, states: current.states }));
  }

  function closeDetail() {
    detailSeq.current += 1;
    setSelectedId(null);
    setDetail(null);
    setDetailError("");
  }

  const inspector = (
    <InsightInspector
      detail={detail}
      loading={detailLoading}
      error={detailError}
      working={working}
      onRetry={selectedId ? () => void openDetail(selectedId) : undefined}
      onTransition={(action) => detail && void transition(detail, action)}
      onPrepare={() => detail && void prepare(detail)}
      onAct={(label, action) => detail && void act(detail, label, action)}
      onClose={closeDetail}
      showClose={!wide}
    />
  );

  return (
    <main className="intelligence-main ic">
      <div className="module-heading">
        <div>
          <div className="eyebrow">
            <span className="live-dot" /> Rule-based findings
          </div>
          <h1>Intelligence Center</h1>
          <p>Business conditions detected by explicit rules over your stored records. Every finding shows the rule, the threshold and the records behind it. No model is called and nothing is sent or executed from this screen.</p>
        </div>
        <div className="page-actions">
          {showcaseEnabled() ? (
            <Badge>Read-only demonstration · detection does not run</Badge>
          ) : (
            <Button variant="secondary" disabled={refreshing} onClick={() => void refresh()}>
              <RefreshCw size={15} className={refreshing ? "ic-spin" : undefined} /> {refreshing ? "Detecting…" : "Run detection"}
            </Button>
          )}
        </div>
      </div>

      <div className="ic-tabs">
        <div className="ic-tablist" role="tablist" aria-label="Intelligence sections">
        <button role="tab" aria-selected={tab === "findings"} className={tab === "findings" ? "active" : ""} onClick={() => setTab("findings")}>
          Findings
        </button>
        <button role="tab" aria-selected={tab === "rules"} className={tab === "rules" ? "active" : ""} onClick={() => setTab("rules")}>
          <SlidersHorizontal size={14} /> Detection rules
        </button>
        </div>
        <span className="ic-lastrun" aria-live="polite">
          {page?.last_run ? `Last detection ${relativeAge(page.last_run.finished_at ?? page.last_run.started_at)} (${page.last_run.trigger})` : neverDetected ? "Detection has not run yet" : ""}
        </span>
      </div>

      {tab === "rules" ? (
        <DetectionRules isAdmin={isAdmin} coverage={coverage} onToast={onToast} onSaved={() => void loadCoverage()} />
      ) : (
        <>
          {notice.partial.length ? (
            <div className="state-banner warning ic-notice" role="status">
              <AlertTriangle size={16} />
              <div>
                <strong>Detection coverage is partial.</strong> Totals below count recorded findings, not every qualifying record.
                <ul>
                  {notice.partial.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </div>
            </div>
          ) : null}

          <section className="ic-summary" aria-label="Active finding summary">
            <article className="ic-summary-card">
              <span className="ic-summary-icon" aria-hidden="true">
                <Target size={18} />
              </span>
              <span className="ic-summary-label">Active findings</span>
              <strong>{facets?.state?.active ?? (loading ? "…" : 0)}</strong>
              <small>Rule-detected conditions on stored records</small>
            </article>
            <article className="ic-summary-card">
              <span className="ic-summary-icon" aria-hidden="true">
                <LineChart size={18} />
              </span>
              <span className="ic-summary-label">Critical & high</span>
              <strong>
                {((facets?.severity?.critical ?? 0) + (facets?.severity?.high ?? 0)).toLocaleString("en-US")}
              </strong>
              <small>
                {SEVERITY_LABEL.critical} {facets?.severity?.critical ?? 0} · {SEVERITY_LABEL.high}{" "}
                {facets?.severity?.high ?? 0}
              </small>
            </article>
            <div className="ic-severity-chart" role="img" aria-label="Severity distribution">
              {SEVERITIES.map((severity) => {
                const count = facets?.severity?.[severity] ?? 0;
                const totalSev = SEVERITIES.reduce((sum, key) => sum + (facets?.severity?.[key] ?? 0), 0) || 1;
                return (
                  <div key={severity} className={`ic-severity-bar sev-${severity}`} style={{ flexGrow: Math.max(count, 0.15) }}>
                    <span>{SEVERITY_LABEL[severity]}</span>
                    <strong>{count}</strong>
                    <small>{Math.round((count / totalSev) * 100)}%</small>
                  </div>
                );
              })}
            </div>
          </section>

          <section className="ic-states" aria-label="Finding lifecycle">
            {STATES.map((state) => {
              const count = facets?.state?.[state];
              const active = query.states.length === 1 && query.states[0] === state;
              return (
                <button
                  key={state}
                  className={active ? "active" : ""}
                  aria-pressed={active}
                  onClick={() => setQuery((current) => ({ ...current, states: [state], page: 1 }))}
                >
                  <span>{STATE_LABEL[state]}</span>
                  <strong>{count ?? (loading ? "…" : 0)}</strong>
                </button>
              );
            })}
          </section>

          <section className="ic-toolbar" aria-label="Filter findings">
            <label className="ic-search">
              <Search size={14} aria-hidden="true" />
              <input
                type="search"
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                placeholder="Search findings or records"
                aria-label="Search findings"
              />
            </label>
            <div className="ic-chipset" role="group" aria-label="Severity">
              {SEVERITIES.map((severity) => (
                <button
                  key={severity}
                  className={`ic-chip sev-${severity} ${query.severities.includes(severity) ? "active" : ""}`}
                  aria-pressed={query.severities.includes(severity)}
                  onClick={() => setQuery((current) => ({ ...current, severities: toggle<InsightSeverity>(current.severities, severity), page: 1 }))}
                >
                  {SEVERITY_LABEL[severity]} <small>{facets?.severity?.[severity] ?? 0}</small>
                </button>
              ))}
            </div>
            <div className="ic-chipset" role="group" aria-label="Category">
              {CATEGORIES.map((category) => (
                <button
                  key={category}
                  className={`ic-chip ${query.categories.includes(category) ? "active" : ""}`}
                  aria-pressed={query.categories.includes(category)}
                  onClick={() => setQuery((current) => ({ ...current, categories: toggle<InsightCategory>(current.categories, category), page: 1 }))}
                >
                  {CATEGORY_LABEL[category]} <small>{facets?.category?.[category] ?? 0}</small>
                </button>
              ))}
            </div>
            <label className="ic-select">
              <span>Rule</span>
              <select
                value={query.detectors[0] ?? ""}
                onChange={(event) => setQuery((current) => ({ ...current, detectors: event.target.value ? [event.target.value] : [], page: 1 }))}
              >
                <option value="">All rules</option>
                {Object.keys(DETECTOR_LABEL).map((id) => (
                  <option key={id} value={id}>
                    {DETECTOR_LABEL[id]} ({facets?.detector?.[id] ?? 0})
                  </option>
                ))}
              </select>
            </label>
            <label className="ic-select">
              <span>Sort</span>
              <select value={query.sort} onChange={(event) => setQuery((current) => ({ ...current, sort: event.target.value as "priority" | "recent" | "oldest", page: 1 }))}>
                <option value="priority">Severity, longest-standing first</option>
                <option value="recent">Newest detected</option>
                <option value="oldest">Oldest detected</option>
              </select>
            </label>
            {filtered ? (
              <button type="button" className="text-button" onClick={clearFilters}>
                <X size={13} /> Clear filters
              </button>
            ) : null}
          </section>

          <div className={`ic-layout ${wide ? "with-detail" : ""}`}>
            <section className="panel ic-directory" aria-labelledby="ic-directory-title">
              <div className="panel-header">
                <div>
                  <h2 id="ic-directory-title">Findings</h2>
                  <p>
                    {loading && !page
                      ? "Loading…"
                      : `${total.toLocaleString("en-US")} ${filtered ? "matching" : STATE_LABEL[query.states[0] ?? "active"].toLowerCase()} finding${total === 1 ? "" : "s"}${total > PAGE_SIZE ? ` · showing ${(query.page - 1) * PAGE_SIZE + 1}–${Math.min(total, query.page * PAGE_SIZE)}` : ""}`}
                  </p>
                </div>
              </div>
              {error ? (
                <div className="state-banner error" role="alert">
                  <AlertTriangle size={16} /> {error}
                  <Button size="sm" variant="secondary" onClick={() => void loadList()}>
                    Retry
                  </Button>
                </div>
              ) : null}
              {loading && !page ? (
                <div className="ic-skeleton" role="status" aria-label="Loading findings">
                  {Array.from({ length: 5 }).map((_, index) => (
                    <span key={index} />
                  ))}
                </div>
              ) : null}
              {!loading && !error && page && page.items.length === 0 ? (
                <div className="module-empty">
                  <Check size={26} />
                  {filtered ? (
                    <>
                      <strong>No findings match these filters</strong>
                      <p>Counts beside each filter show how many findings it would return.</p>
                      <Button size="sm" variant="secondary" onClick={clearFilters}>
                        Clear filters
                      </Button>
                    </>
                  ) : neverDetected ? (
                    <>
                      <strong>Detection has not run yet</strong>
                      <p>Run detection to evaluate this workspace&apos;s records against the rules.</p>
                      <Button size="sm" variant="primary" onClick={() => void refresh()}>
                        Run detection
                      </Button>
                    </>
                  ) : (
                    <>
                      <strong>No {STATE_LABEL[query.states[0] ?? "active"].toLowerCase()} findings</strong>
                      <p>The rules found nothing in this state. Detection runs automatically every few minutes.</p>
                    </>
                  )}
                </div>
              ) : null}
              {page && page.items.length ? (
                <ul className="ic-list" aria-label="Findings">
                  {page.items.map((item) => (
                    <li key={item.id}>
                      <FindingRow item={item} selected={item.id === selectedId} onSelect={() => void openDetail(item.id)} />
                    </li>
                  ))}
                </ul>
              ) : null}
              {pageCount > 1 ? (
                <div className="pager" role="navigation" aria-label="Finding pages">
                  <Button size="sm" variant="secondary" disabled={query.page <= 1 || loading} onClick={() => setQuery((current) => ({ ...current, page: current.page - 1 }))}>
                    <ChevronLeft size={14} /> Previous
                  </Button>
                  <span>
                    Page {query.page} of {pageCount}
                  </span>
                  <Button size="sm" variant="secondary" disabled={query.page >= pageCount || loading} onClick={() => setQuery((current) => ({ ...current, page: current.page + 1 }))}>
                    Next <ChevronRight size={14} />
                  </Button>
                </div>
              ) : null}
            </section>

            {wide ? (
              <aside className="ic-inspector" aria-label="Finding details">
                {selectedId || detail ? (
                  inspector
                ) : (
                  <div className="ic-placeholder">
                    <strong>Select a finding</strong>
                    <p>See the rule that fired, why it has this severity, the records involved and the supported next steps.</p>
                  </div>
                )}
              </aside>
            ) : selectedId ? (
              <>
                <button className="drawer-backdrop" aria-label="Close finding details" onClick={closeDetail} />
                <aside className="drawer ic-drawer" aria-label="Finding details">
                  {inspector}
                </aside>
              </>
            ) : null}
          </div>
        </>
      )}

      {proposal ? (
        <>
          <button className="drawer-backdrop" aria-label="Close proposal" onClick={() => setProposal(null)} />
          <aside className="drawer" aria-label="Proposed action">
            <div className="drawer-header">
              <div>
                <h2>Review action draft</h2>
                <p>Proposing only. Nothing has been created, sent or executed.</p>
              </div>
              <Button variant="ghost" size="icon" aria-label="Close proposal" onClick={() => setProposal(null)}>
                <X size={17} />
              </Button>
            </div>
            <div className="drawer-content">
              <h3>{proposal.title || "No supported action"}</h3>
              <p className="detail-copy">{proposal.summary}</p>
              {proposal.supported ? <pre className="correlation-card">{JSON.stringify(proposal.payload, null, 2)}</pre> : null}
              <p className="detail-copy">This draft has not been submitted anywhere. To act on it, ask the Assistant to prepare the follow-up: nothing is created until you confirm it there.</p>
            </div>
            <div className="drawer-footer">
              <Button variant="secondary" onClick={() => setProposal(null)}>
                Close
              </Button>
              {proposal.supported ? (
                <Button variant="primary" onClick={() => { setProposal(null); openDraftInAssistant(proposal); }}>
                  Continue in Assistant
                </Button>
              ) : null}
            </div>
          </aside>
        </>
      ) : null}
    </main>
  );
}

function recordCount(item: IntelligenceInsight): number {
  return item.affected_record_count ?? item.affected_entities.filter((entity) => entity.id && entity.type !== "owner").length;
}

function FindingRow({ item, selected, onSelect }: { item: IntelligenceInsight; selected: boolean; onSelect: () => void }) {
  const recorded = relativeAge(item.first_detected_at);
  const distinction = findingDistinctionLine(item);
  return (
    <button type="button" className={`ic-row sev-${item.severity} ${selected ? "selected" : ""}`} aria-current={selected ? "true" : undefined} onClick={onSelect}>
      <span className="ic-row-main">
        <span className="ic-row-top">
          <Badge tone={severityTone(item.severity)}>{SEVERITY_LABEL[item.severity]}</Badge>
          <span className="ic-row-kind">{detectorLabel(item.detector_id)}</span>
          {item.lifecycle_state !== "active" ? <Badge tone={item.lifecycle_state === "resolved" ? "green" : "neutral"}>{STATE_LABEL[item.lifecycle_state as InsightState]}</Badge> : null}
        </span>
        <strong>{item.title}</strong>
        {distinction ? <span className="ic-row-records">{distinction}</span> : null}
        <p className="ic-row-summary">{item.description}</p>
        <small className="ic-row-next">{item.suggested_investigation}</small>
      </span>
      <span className="ic-row-meta">
        <span>
          {recordCount(item)} record{recordCount(item) === 1 ? "" : "s"}
        </span>
        <span>{CATEGORY_LABEL[item.category]}</span>
        <span title={new Date(item.first_detected_at).toLocaleString()}>Detected {recorded}</span>
      </span>
    </button>
  );
}
