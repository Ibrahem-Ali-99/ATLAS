"use client";

import { useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Check,
  CheckCircle2,
  ChevronRight,
  LoaderCircle,
  Plus,
  RefreshCw,
  X,
} from "lucide-react";
import { ApiError } from "@/data/client";
import {
  companyIdByName,
  createOpportunity,
  decideApproval,
  loadOverview,
  type ApprovalItem,
  type OverviewSnapshot,
} from "@/data/overview";
import {
  detectorLabel,
  formatMoney,
  groupInsights,
  relativeTime,
  type ActivityEvent,
  type AttentionItem,
  type InsightGroup,
  type Severity,
} from "@/data/overviewModel";
import { failureMessage, loadInsights, loadOnboardingProgress, loadProviderStatus, loadWorkspaceIndustry, type IntelligenceInsight, type WorkspaceIndustry } from "@/data/resources";
import { Badge, Button, Modal, type Tone } from "@/presentation/components";
import { crmTargets, type CrmTarget } from "@/data/crmQuery";
import type { CRMSection } from "@/presentation/crm";
import { showcaseEnabled } from "@/showcase/config.ts";

const PERIODS = [
  { value: "7d", label: "Last 7 days" },
  { value: "30d", label: "Last 30 days" },
  { value: "90d", label: "Last 90 days" },
];

const SEVERITY_TONE: Record<Severity, Tone> = { critical: "red", high: "red", medium: "amber", info: "blue" };

function sectionLabel(section: string): string {
  return showcaseEnabled() && section === "Workflows" ? "Automation Studio" : section;
}

export function Overview({
  organizationId,
  organizationName,
  isAdmin,
  onApproved,
  onOpenSetup,
  onOpenCrm,
  onOpenRunProblems,
  onNavigate,
  onOpenIntelligence,
}: {
  organizationId: string;
  organizationName: string;
  isAdmin: boolean;
  onApproved: () => void;
  onOpenSetup: (section: string, crm?: CRMSection) => void;
  onOpenCrm: (target: CrmTarget) => void;
  onOpenRunProblems: () => void;
  onNavigate: (section: string) => void;
  onOpenIntelligence: (target?: { insightId?: string; detector?: string }) => void;
}) {
  const [period, setPeriod] = useState("30d");
  const [data, setData] = useState<OverviewSnapshot | null>(null);
  const [industry, setIndustry] = useState<WorkspaceIndustry | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [createOpen, setCreateOpen] = useState(false);
  const [opportunityName, setOpportunityName] = useState("");
  const [companyName, setCompanyName] = useState("");
  const [stage, setStage] = useState("new");
  const [formError, setFormError] = useState("");
  const [saving, setSaving] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [reviewing, setReviewing] = useState<ApprovalItem | null>(null);
  const [reviewError, setReviewError] = useState("");
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    loadWorkspaceIndustry().then((next) => { if (!cancelled) setIndustry(next); }).catch(() => { if (!cancelled) setIndustry(null); });
    loadOverview(organizationId, period)
      .then((next) => {
        if (cancelled) return;
        setData(next);
        setError(null);
      })
      .catch((caught: unknown) => {
        if (!cancelled) setError(caught instanceof ApiError ? caught.message : "The overview could not be loaded.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [organizationId, period, revision]);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), 3000);
    return () => window.clearTimeout(timer);
  }, [toast]);

  async function saveOpportunity() {
    setFormError("");
    setSaving(true);
    try {
      const companyId = await companyIdByName(organizationId, companyName);
      if (!companyId) {
        setFormError("Enter a company that already exists in this workspace.");
        return;
      }
      await createOpportunity(organizationId, opportunityName.trim(), companyId, stage);
      setCreateOpen(false);
      setOpportunityName("");
      setCompanyName("");
      setStage("new");
      setToast(`${opportunityName.trim()} was added`);
      setRevision((value) => value + 1);
    } catch (caught) {
      setFormError(caught instanceof ApiError ? caught.message : "The opportunity was not created.");
    } finally {
      setSaving(false);
    }
  }

  async function confirmApproval() {
    if (!reviewing) return;
    setReviewError("");
    setSaving(true);
    try {
      await decideApproval(organizationId, reviewing.id);
      setReviewing(null);
      setToast("Approval completed after review");
      setRevision((value) => value + 1);
      onApproved();
    } catch (caught) {
      setReviewError(caught instanceof ApiError ? caught.message : "The approval was not recorded.");
    } finally {
      setSaving(false);
    }
  }

  if (loading && !data) {
    return <main className="module-loading" role="status"><LoaderCircle size={20} /><span>Loading workspace…</span></main>;
  }
  if (error && !data) {
    return (
      <main>
        <div className="empty-state" role="alert">
          <AlertCircle size={22} />
          <strong>Overview unavailable</strong>
          <p>{error}</p>
          <Button size="sm" onClick={() => setRevision((value) => value + 1)}><RefreshCw size={14} /> Try again</Button>
        </div>
      </main>
    );
  }
  if (!data) return null;

  const periodLabel = PERIODS.find((item) => item.value === period)?.label.toLowerCase() ?? "";
  const hasWork = data.leadsTotal + data.pipeline.openCount + data.companies + data.inquiriesTotal > 0;
  const openValueLines = data.pipeline.openValues.map(formatMoney);
  const industryCards = showcaseEnabled()
    ? []
    : (industry?.metrics.definitions ?? [])
        .filter((item) => item.key !== "open_inquiries" && item.key !== "qualified_leads")
        .slice(0, 4)
        .map((definition) => {
          const raw = industry?.metrics.values[definition.key];
          const display =
            raw == null
              ? "—"
              : Array.isArray(raw)
                ? raw
                    .map((item) =>
                      typeof item === "object" && item && "currency" in item
                        ? `${(item as { currency: string }).currency} ${Number((item as { amount: number }).amount).toLocaleString()}`
                        : String(item),
                    )
                    .join(" · ") || "—"
                : typeof raw === "number"
                  ? raw.toLocaleString()
                  : String(raw);
          return { key: definition.key, label: definition.label, value: display, meta: industry?.metrics.note || definition.window };
        });

  function openAttention(item: AttentionItem) {
    const target = item.destination;
    if (target.kind === "approvals") onNavigate("Approvals");
    else if (target.kind === "crm") onOpenCrm(target.view === "overdueTasks" ? crmTargets.overdueTasks() : crmTargets.unassignedActiveLeads());
    else if (target.kind === "campaigns") onNavigate("Campaigns");
    else onOpenRunProblems();
  }

  function openEvent(event: ActivityEvent) {
    if (event.target === "lead" && event.leadId) onOpenCrm(crmTargets.record("Leads", event.leadId));
    else if (event.target === "lead") onOpenCrm(crmTargets.search("Leads", event.leadTitle ?? ""));
    else if (event.target === "approvals") onNavigate("Approvals");
    else onNavigate("Agent Runs");
  }

  return (
    <>
      <main className="ov">
        {showcaseEnabled() ? (
          <section className="showcase-command-rail" aria-label="Explore the showcase">
            {[
              ["Assistant", "Grounded answers with citations and tool traces"],
              ["Agent Runs", "Objective, stages, and approval checkpoints"],
              ["Workflows", "Automation Studio — successful run and rejection"],
              ["Approvals", "Human control over consequential actions"],
              ["Knowledge", "Document inspection and retrieval evidence"],
              ["CRM", "Summit Lane companies, leads, and opportunities"],
            ].map(([section, hint]) => (
              <button key={section} type="button" onClick={() => onNavigate(section)}>
                <strong>{sectionLabel(section)}</strong>
                <span>{hint}</span>
              </button>
            ))}
          </section>
        ) : null}

        <header className="ov-head">
          <div>
            <div className="eyebrow"><span className="live-dot" /> {industry?.pack.name ?? "Workspace"}</div>
            <h1>Overview</h1>
            <p>{organizationName}</p>
          </div>
          <div className="page-actions">
            <label className="ov-period">
              <span>Period</span>
              <select value={period} onChange={(event) => setPeriod(event.target.value)} aria-label="Period for new-record counts">
                {PERIODS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
              </select>
            </label>
            <Button variant="primary" onClick={() => { setFormError(""); setCreateOpen(true); }}><Plus size={16} /> New opportunity</Button>
          </div>
        </header>

        <section className="ov-metrics" aria-label="Workspace metrics">
          <MetricLink
            label="Active leads"
            value={data.activeLeads}
            lines={[`of ${data.leadsTotal.toLocaleString("en-US")} ${data.leadsTotal === 1 ? "lead" : "leads"}`, data.leadsCreatedInPeriod != null ? `${data.leadsCreatedInPeriod} created in ${periodLabel}` : ""]}
            onClick={() => onOpenCrm(crmTargets.activeLeads())}
          />
          <MetricLink
            label="Open opportunities"
            value={data.pipeline.openCount}
            lines={openValueLines.length ? [...openValueLines.map((line) => `${line} open`), "Pipeline value, not revenue"] : ["No open pipeline value recorded"]}
            onClick={() => onOpenCrm(crmTargets.openOpportunities())}
          />
          <MetricLink
            label="Pending approvals"
            value={data.pendingApprovals}
            lines={[data.pendingApprovals ? "Waiting for review" : "Nothing waiting"]}
            onClick={() => onNavigate("Approvals")}
          />
          <MetricLink label="Inquiries" value={data.inquiriesTotal} lines={["Recorded in this workspace"]} onClick={() => onOpenCrm(crmTargets.inquiries())} />
          <MetricLink label="Companies" value={data.companies} lines={["Total accounts"]} onClick={() => onOpenCrm(crmTargets.companies())} />
        </section>

        {industryCards.length >= 2 ? (
          <section className="ov-metrics ov-metrics-secondary" aria-label={`${industry?.pack.name ?? "Industry"} metrics`}>
            {industryCards.map((card) => <MetricStatic key={card.key} label={card.label} value={card.value} meta={card.meta} />)}
          </section>
        ) : null}

        {!hasWork ? (
          <section className="ov-panel ov-empty" aria-labelledby="ov-empty-title">
            <h2 id="ov-empty-title">This workspace has no business records yet</h2>
            <p>Start with an account, then add the leads and opportunities that belong to it. Everything on this page is derived from stored records.</p>
            <div className="ov-empty-actions">
              <Button variant="primary" onClick={() => onOpenSetup("CRM", "Companies")}><Plus size={15} /> Add a company</Button>
              <Button onClick={() => onOpenSetup("CRM", "Leads")}>Add a lead</Button>
              <Button variant="ghost" onClick={() => onOpenSetup("Settings")}>Review settings</Button>
            </div>
          </section>
        ) : null}

        <div className="ov-grid">
          <section className="ov-panel ov-attention" aria-labelledby="ov-attention-title">
            <div className="ov-panel-head">
              <h2 id="ov-attention-title">Needs attention</h2>
              <span>{data.attention.length ? `${data.attention.length} ${data.attention.length === 1 ? "condition" : "conditions"}` : ""}</span>
            </div>
            {data.attention.length ? (
              <ul className="ov-list">
                {data.attention.map((item) => (
                  <li key={item.key} className="ov-attention-row">
                    <span className={`ov-sev ov-sev-${item.severity}`} aria-hidden="true" />
                    <div className="ov-row-copy">
                      <strong><span className="sr-only">{item.severity} priority: </span>{item.title}</strong>
                      <small>{item.detail}</small>
                      {item.key === "pending-approvals" && data.approvals.length ? (
                        <ul className="ov-sublist" aria-label="Pending approvals">
                          {data.approvals.slice(0, 3).map((approval) => (
                            <li key={approval.id}>
                              <span><b>{approval.title}</b> {approval.detail}</span>
                              {isAdmin ? (
                                <Button size="sm" onClick={() => { setReviewError(""); setReviewing(approval); }}>Review</Button>
                              ) : null}
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </div>
                    <Button size="sm" variant="secondary" onClick={() => openAttention(item)}>{item.action} <ArrowRight size={13} /></Button>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="ov-calm" role="status"><CheckCircle2 size={18} /><div><strong>Nothing needs attention</strong><small>No pending approvals, overdue tasks, unowned active leads or failures were found in stored records.</small></div></div>
            )}
          </section>

          <IntelligencePanel
            organizationId={organizationId}
            coveredKeys={data.attention.map((item) => item.key)}
            onOpen={onOpenIntelligence}
          />

          <section className="ov-panel ov-pipeline" aria-labelledby="ov-pipeline-title">
            <div className="ov-panel-head">
              <h2 id="ov-pipeline-title">Opportunity pipeline</h2>
              <button className="text-button" onClick={() => onOpenCrm(crmTargets.openOpportunities())}>Open in CRM <ArrowRight size={13} /></button>
            </div>
            {data.pipeline.openCount === 0 && data.pipeline.won + data.pipeline.lost === 0 ? (
              <div className="ov-calm"><div><strong>No opportunities yet</strong><small>Convert a qualified lead or add an opportunity to see stage counts and open value here.</small></div><Button size="sm" onClick={() => { setFormError(""); setCreateOpen(true); }}><Plus size={14} /> New opportunity</Button></div>
            ) : (
              <>
                <p className="ov-note">Open value is the sum of stored opportunity values per currency. It is pipeline, not revenue, and currencies are never converted.</p>
                <ul className="ov-stages">
                  {data.pipeline.open.map((item) => {
                    const widest = Math.max(1, ...data.pipeline.open.map((stage) => stage.count));
                    return (
                      <li key={item.stage}>
                        <button type="button" onClick={() => onOpenCrm(crmTargets.opportunitiesInStage(item.stage))}>
                          <span className="ov-stage-name">{item.label}</span>
                          <span className="ov-stage-bar" aria-hidden="true"><i style={{ width: `${(item.count / widest) * 100}%` }} /></span>
                          <span className="ov-stage-count">{item.count}<span className="sr-only"> open {item.count === 1 ? "opportunity" : "opportunities"}</span></span>
                          <span className="ov-stage-value">{item.values.length ? item.values.map(formatMoney).join(" · ") : "No value"}{item.unvalued && item.values.length ? ` (+${item.unvalued} unvalued)` : ""}</span>
                        </button>
                      </li>
                    );
                  })}
                </ul>
                <p className="ov-closed">Closed: <button type="button" className="text-button" onClick={() => onOpenCrm({ section: "Opportunities", filters: { stage: ["won"] } })}><b>{data.pipeline.won}</b> won</button> · <button type="button" className="text-button" onClick={() => onOpenCrm({ section: "Opportunities", filters: { stage: ["lost"] } })}><b>{data.pipeline.lost}</b> lost</button> <small>(counted, not valued)</small></p>
              </>
            )}
          </section>

          <section className="ov-panel ov-activity" aria-labelledby="ov-activity-title">
            <div className="ov-panel-head">
              <h2 id="ov-activity-title">Recent activity</h2>
              <span>Latest stored records</span>
            </div>
            {data.events.length ? (
              <ul className="ov-list">
                {data.events.map((event) => (
                  <li key={event.id}>
                    <button type="button" className="ov-event" onClick={() => openEvent(event)}>
                      <Badge tone={event.kind === "approval" ? "amber" : event.kind === "agent_run" ? "purple" : "blue"}>{event.kind === "agent_run" ? "Agent" : event.kind === "approval" ? "Approval" : "CRM"}</Badge>
                      <span className="ov-row-copy"><strong>{event.title}</strong><small>{event.detail}</small></span>
                      <time dateTime={event.at}>{relativeTime(event.at)}</time>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="ov-calm"><div><strong>No recorded activity yet</strong><small>Interactions, agent runs and approvals appear here as they are stored.</small></div></div>
            )}
          </section>
        </div>

        <SetupStrip organizationId={organizationId} onOpen={onOpenSetup} />
      </main>

      <Modal open={createOpen} title="New opportunity" description="Add a qualified opportunity to your CRM." onClose={() => setCreateOpen(false)}>
        <div className="dialog-body">
          <label className="field"><span>Opportunity name</span><input autoFocus value={opportunityName} onChange={(event) => setOpportunityName(event.target.value)} placeholder="e.g. Enterprise expansion" /></label>
          <label className="field"><span>Company</span><input value={companyName} onChange={(event) => setCompanyName(event.target.value)} placeholder="Enter a company in this workspace" list="overview-companies" /></label>
          <datalist id="overview-companies">{data.companyNames.map((name, index) => <option key={`${name}-${index}`} value={name} />)}</datalist>
          <div className="field-row">
            <label className="field"><span>Stage</span><select value={stage} onChange={(event) => setStage(event.target.value)}><option value="new">New</option><option value="contacted">Contacted</option><option value="qualified">Qualified</option></select></label>
          </div>
          {formError ? <div className="auth-error" role="alert"><AlertCircle size={15} />{formError}</div> : null}
        </div>
        <div className="dialog-footer">
          <Button variant="secondary" onClick={() => setCreateOpen(false)}>Cancel</Button>
          <Button variant="primary" disabled={!opportunityName.trim() || !companyName.trim() || saving} onClick={() => void saveOpportunity()}>{saving ? "Creating…" : "Create opportunity"}</Button>
        </div>
      </Modal>
      <Modal open={reviewing !== null} title={reviewing?.title ?? ""} description="Review the request details before confirming approval." onClose={() => { if (!saving) setReviewing(null); }}>
        <div className="approval-review">
          <div className="review-callout"><AlertCircle size={17} /><span><strong>Review required</strong><p>Confirm the stored request before it can run.</p></span></div>
          <dl>
            <div><dt>Request</dt><dd>{reviewing?.request}</dd></div>
            <div><dt>Record</dt><dd>{reviewing?.detail}</dd></div>
          </dl>
          {reviewError ? <div className="auth-error" role="alert"><AlertCircle size={15} />{reviewError}</div> : null}
        </div>
        <div className="dialog-footer">
          <Button onClick={() => setReviewing(null)} disabled={saving}>Cancel</Button>
          <Button variant="secondary" disabled={saving} onClick={() => { setReviewing(null); onNavigate("Approvals"); }}>Open in Approvals</Button>
          <Button variant="primary" disabled={saving} onClick={() => void confirmApproval()}><Check size={14} /> {saving ? "Confirming…" : "Confirm approval"}</Button>
        </div>
      </Modal>
      {toast && <div className="toast" role="status"><CheckCircle2 size={16} />{toast}</div>}
    </>
  );
}

function MetricLink({ label, value, lines, onClick }: { label: string; value: number; lines: string[]; onClick: () => void }) {
  return (
    <button type="button" className="ov-metric" onClick={onClick}>
      <span className="ov-metric-label">{label}</span>
      <strong>{value.toLocaleString("en-US")}</strong>
      {lines.filter(Boolean).map((line) => <small key={line}>{line}</small>)}
    </button>
  );
}

function MetricStatic({ label, value, meta }: { label: string; value: string; meta: string }) {
  return (
    <div className="ov-metric ov-metric-static">
      <span className="ov-metric-label">{label}</span>
      <strong>{value}</strong>
      {meta ? <small>{meta}</small> : null}
    </div>
  );
}

type InsightsState =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; items: IntelligenceInsight[]; totals: { total: number; byDetector: Record<string, number> } };

/**
 * Compact view of active findings. Loading, failure and "nothing active" are different states
 * and are shown differently; a failed request is never rendered as an empty result.
 */
function IntelligencePanel({ organizationId, coveredKeys, onOpen }: { organizationId: string; coveredKeys: string[]; onOpen: (target?: { insightId?: string; detector?: string }) => void }) {
  const [state, setState] = useState<InsightsState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setState({ status: "loading" });
    loadInsights({ states: ["active"], pageSize: 50 })
      .then((result) => { if (!cancelled) setState({ status: "ready", items: result.items, totals: { total: result.total, byDetector: result.facets?.detector ?? {} } }); })
      .catch((caught: unknown) => { if (!cancelled) setState({ status: "error", message: failureMessage(caught) }); });
    return () => {
      cancelled = true;
    };
  }, [organizationId, attempt]);

  const grouped = state.status === "ready" ? groupInsights(state.items, coveredKeys, 3, state.totals.total > state.items.length || Object.keys(state.totals.byDetector).length ? state.totals : undefined) : null;
  return (
    <section className="ov-panel ov-intel" aria-labelledby="ov-intel-title">
      <div className="ov-panel-head">
        <h2 id="ov-intel-title">Business intelligence</h2>
        <button className="text-button" onClick={() => onOpen()}>Open center <ArrowRight size={13} /></button>
      </div>
      {state.status === "loading" ? (
        <div className="ov-calm" role="status"><LoaderCircle size={16} className="ov-spin" /><div><strong>Loading findings…</strong></div></div>
      ) : state.status === "error" ? (
        <div className="ov-calm" role="alert"><AlertCircle size={18} className="ov-warn" /><div><strong>Findings are unavailable</strong><small>{state.message}</small></div><Button size="sm" onClick={() => setAttempt((value) => value + 1)}><RefreshCw size={13} /> Retry</Button></div>
      ) : grouped && grouped.total === 0 ? (
        <div className="ov-calm" role="status"><CheckCircle2 size={18} /><div><strong>No active findings</strong><small>The Intelligence Center has no active conditions for this workspace.</small></div></div>
      ) : grouped ? (
        <>
          <p className="ov-note">{grouped.total} active {grouped.total === 1 ? "finding" : "findings"} across the Intelligence Center.</p>
          {grouped.groups.length ? (
            <ul className="ov-list">
              {grouped.groups.map((group: InsightGroup) => (
                <li key={group.detector}>
                  <button type="button" className="ov-finding" onClick={() => onOpen(group.count > 1 ? { detector: group.detector } : { insightId: group.insightId })}>
                    <Badge tone={SEVERITY_TONE[group.severity]}>{group.severity}</Badge>
                    <span className="ov-row-copy">
                      <strong>{group.label}</strong>
                      <small>{detectorLabel(group.detector)}{group.affected.length ? ` · ${group.affected.join(", ")}${group.count > group.affected.length ? " …" : ""}` : ""}</small>
                      <small className="ov-next">Next: {group.nextAction}</small>
                    </span>
                    <ChevronRight size={14} aria-hidden="true" />
                  </button>
                </li>
              ))}
            </ul>
          ) : null}
          {grouped.hiddenAsDuplicate ? (
            <p className="ov-note ov-note-foot">{grouped.hiddenAsDuplicate} further {grouped.hiddenAsDuplicate === 1 ? "finding concerns" : "findings concern"} conditions already listed under Needs attention.</p>
          ) : null}
        </>
      ) : null}
    </section>
  );
}

/** Compact, subordinate onboarding row. Completion rules and destinations are unchanged. */
function SetupStrip({ organizationId, onOpen }: { organizationId: string; onOpen: (section: string, crm?: CRMSection) => void }) {
  const storageKey = `atlas.setupChecklist.dismissed.${organizationId}`;
  const [progress, setProgress] = useState<Record<string, boolean> | null>(null);
  const [providersReady, setProvidersReady] = useState(false);
  const [dismissed, setDismissed] = useState(false);
  useEffect(() => {
    setDismissed(window.localStorage.getItem(storageKey) === "1");
    loadOnboardingProgress().then(setProgress).catch(() => setProgress(null));
    loadProviderStatus().then((status) => setProvidersReady(Boolean(status.llm_ready && status.embedding_ready))).catch(() => setProvidersReady(false));
  }, [storageKey]);
  if (!progress || dismissed) return null;
  const items: { key: string; title: string; section: string; crm?: CRMSection }[] = [
    { key: "profile", title: "Save the organization profile", section: "Settings" },
    { key: "company", title: "Add the first company", section: "CRM", crm: "Companies" },
    { key: "contact", title: "Add the first contact", section: "CRM", crm: "Contacts" },
    { key: "lead", title: "Create the first lead", section: "CRM", crm: "Leads" },
    { key: "inquiry", title: "Record the first customer inquiry", section: "CRM", crm: "Customer inquiries" },
    { key: "workflow", title: "Complete a workflow run", section: "Workflows" },
    { key: "knowledge", title: "Index the first document", section: "Knowledge" },
    { key: "assistant", title: providersReady ? "Verify an answer with citations" : "Configure chat and embeddings", section: providersReady ? "Assistant" : "Integrations" },
  ];
  const completed = items.filter((item) => progress[item.key]).length;
  if (completed === items.length) return null;
  const remaining = items.filter((item) => !progress[item.key]);
  return (
    <details className="ov-setup">
      <summary>
        <span className="ov-setup-title">Setup</span>
        <span className="ov-setup-bar" aria-hidden="true">{items.map((item) => <i key={item.key} className={progress[item.key] ? "done" : ""} />)}</span>
        <span role="status">{completed} of {items.length} steps complete</span>
        <span className="ov-setup-more">{remaining.length} remaining</span>
      </summary>
      <ul>
        {remaining.map((item) => (
          <li key={item.key}>
            <button type="button" onClick={() => onOpen(item.section, item.crm)}>
              <span>{item.title}</span><ChevronRight size={14} aria-hidden="true" />
            </button>
          </li>
        ))}
      </ul>
      <div className="ov-setup-foot">
        <Button size="sm" variant="ghost" aria-label="Dismiss getting started" onClick={() => { window.localStorage.setItem(storageKey, "1"); setDismissed(true); }}><X size={14} /> Dismiss</Button>
      </div>
    </details>
  );
}
