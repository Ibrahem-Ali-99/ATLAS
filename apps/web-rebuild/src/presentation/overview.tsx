"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  Building2,
  Check,
  CheckCircle2,
  ChevronRight,
  LineChart,
  LoaderCircle,
  MessageSquareText,
  Plus,
  RefreshCw,
  Users,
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
  ATTENTION_DETECTORS,
  chartAxis,
  detectorLabel,
  formatAxisTick,
  formatMoneyDisplay,
  relativeTime,
  stageValue,
  type ActivityEvent,
  type AttentionItem,
  type CurrencyPipeline,
  type MoneyTotal,
} from "@/data/overviewModel";
import { failureMessage, loadInsights, loadOnboardingProgress, loadProviderStatus, loadWorkspaceIndustry, type IntelligenceInsight, type InsightFacets, type WorkspaceIndustry } from "@/data/resources";
import { Button, Modal } from "@/presentation/components";
import { crmTargets, type CrmTarget } from "@/data/crmQuery";
import type { CRMSection } from "@/presentation/crm";
import { showcaseEnabled } from "@/showcase/config.ts";

const PERIODS = [
  { value: "7d", label: "Last 7 days" },
  { value: "30d", label: "Last 30 days" },
  { value: "90d", label: "Last 90 days" },
];

const SEVERITY_RANK: Record<string, number> = { critical: 0, high: 1, medium: 2, low: 3 };

function sectionLabel(section: string): string {
  return showcaseEnabled() && section === "Workflows" ? "Automation Studio" : section;
}

function moneyLine(values: MoneyTotal[]): string {
  return values.length ? values.map(formatMoneyDisplay).join(" · ") : "No recorded value";
}

function currencyTone(currency: string): "eur" | "usd" | "other" {
  if (currency === "EUR") return "eur";
  if (currency === "USD") return "usd";
  return "other";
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
  const [chartCurrency, setChartCurrency] = useState("USD");
  const insights = useActiveInsights(organizationId);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    loadWorkspaceIndustry().then((next) => { if (!cancelled) setIndustry(next); }).catch(() => { if (!cancelled) setIndustry(null); });
    loadOverview(organizationId, period)
      .then((next) => {
        if (cancelled) return;
        setData(next);
        setError(null);
        const currencies = next.pipeline.openByCurrency.map((item) => item.currency);
        setChartCurrency((current) => (currencies.includes(current) ? current : currencies.includes("USD") ? "USD" : currencies.includes("EUR") ? "EUR" : currencies[0] ?? "USD"));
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
  const currencies = [...data.pipeline.openByCurrency].sort((a, b) => {
    const rank = (currency: string) => (currency === "USD" ? 0 : currency === "EUR" ? 1 : 2);
    return rank(a.currency) - rank(b.currency) || a.currency.localeCompare(b.currency);
  });
  const selected = currencies.find((item) => item.currency === chartCurrency) ?? currencies[0] ?? null;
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
            <div className="kicker">{industry?.pack.name ?? organizationName}</div>
            <h1>Overview</h1>
            <p>Current pipeline, work that needs attention, and the latest stored activity.</p>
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
          <MetricLink icon={Users} label="Active leads" value={data.activeLeads} detail={`of ${data.leadsTotal.toLocaleString("en-US")} ${data.leadsTotal === 1 ? "lead" : "leads"}`} extra={data.leadsCreatedInPeriod != null ? `${data.leadsCreatedInPeriod} created in ${periodLabel}` : ""} onClick={() => onOpenCrm(crmTargets.activeLeads())} />
          <MetricLink icon={LineChart} label="Open opportunities" value={data.pipeline.openCount} detail="Current open pipeline" onClick={() => onOpenCrm(crmTargets.openOpportunities())} />
          <MetricLink icon={MessageSquareText} label="Inquiries" value={data.inquiriesTotal} detail="Recorded in this workspace" onClick={() => onOpenCrm(crmTargets.inquiries())} />
          <MetricLink icon={Building2} label="Companies" value={data.companies} detail="Total accounts" onClick={() => onOpenCrm(crmTargets.companies())} />
        </section>

        {industryCards.length >= 2 ? (
          <section className="ov-metrics ov-metrics-secondary" aria-label={`${industry?.pack.name ?? "Industry"} metrics`}>
            {industryCards.map((card) => (
              <div key={card.key} className="ov-metric ov-metric-static">
                <span className="ov-metric-label">{card.label}</span>
                <strong>{card.value}</strong>
                {card.meta ? <small>{card.meta}</small> : null}
              </div>
            ))}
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

        <section className="ov-finance ov-pipeline" aria-label="Opportunity pipeline">
          <div className="ov-money">
            {currencies.length ? currencies.map((item) => <CurrencySummary key={item.currency} item={item} />) : (
              <p className="ov-money-note">No open pipeline value is recorded.</p>
            )}
            <p className="ov-money-note">Pipeline value, not revenue. Currencies are never converted.</p>
          </div>
          <PipelineChart
            stages={data.pipeline.open}
            currency={selected?.currency ?? chartCurrency}
            currencies={currencies.map((item) => item.currency)}
            onCurrency={setChartCurrency}
            onOpenStage={(stageKey) => onOpenCrm(crmTargets.opportunitiesInStage(stageKey))}
            onOpenPipeline={() => onOpenCrm(crmTargets.openOpportunities())}
          />
        </section>

        <div className="ov-grid ov-mid">
          <section className="ov-panel ov-attention" aria-labelledby="ov-attention-title">
            <div className="ov-block-head">
              <h2 id="ov-attention-title">Needs attention</h2>
              <p>{data.attention.length ? `${data.attention.length} stored ${data.attention.length === 1 ? "condition" : "conditions"} in this workspace.` : "No stored conditions need a person right now."}</p>
            </div>
            {data.attention.length ? (
              <ul className="ov-priority-list">
                {data.attention.map((item) => (
                  <li key={item.key} className="ov-priority">
                    <span className={`ov-prio-num ${item.severity === "medium" || item.severity === "info" ? "med" : "high"}`}>{item.count.toLocaleString("en-US")}</span>
                    <div>
                      <strong>{item.title}</strong>
                      <p>{item.detail}</p>
                      {item.key === "pending-approvals" && data.approvals.length ? (
                        <ul className="ov-sublist" aria-label="Pending approvals">
                          {data.approvals.slice(0, 3).map((approval) => (
                            <li key={approval.id}>
                              <span><b>{approval.title}</b> {approval.detail}</span>
                              {isAdmin ? <Button size="sm" onClick={() => { setReviewError(""); setReviewing(approval); }}>Review</Button> : null}
                            </li>
                          ))}
                        </ul>
                      ) : null}
                    </div>
                    <Button size="sm" variant="secondary" onClick={() => openAttention(item)}>{item.action}</Button>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="ov-calm" role="status"><CheckCircle2 size={18} /><div><strong>Nothing needs attention</strong><small>No pending approvals, overdue tasks, unowned active leads or failures were found in stored records.</small></div></div>
            )}
          </section>

          <IntelligencePanel
            state={insights.state}
            onRetry={insights.retry}
            coveredKeys={data.attention.map((item) => item.key)}
            onOpen={onOpenIntelligence}
          />
        </div>

        <section className="ov-lower">
          <div className="ov-analytics">
            <DealMixCard pipeline={data.pipeline.openByCurrency} openCount={data.pipeline.openCount} onOpen={() => onOpenCrm(crmTargets.openOpportunities())} />
            <ClosedCard closed={data.pipeline.closed} onWon={() => onOpenCrm({ section: "Opportunities", filters: { stage: ["won"] } })} onLost={() => onOpenCrm({ section: "Opportunities", filters: { stage: ["lost"] } })} />
            <InsightSeverityCard state={insights.state} onOpen={() => onOpenIntelligence()} />
            <WinRateCard outcomes={data.leadOutcomes} onOpen={() => onOpenCrm({ section: "Leads" })} />
          </div>
          <section className="ov-panel ov-activity" aria-labelledby="ov-activity-title">
            <div className="ov-block-head">
              <h2 id="ov-activity-title">Recent activity</h2>
              <p>Latest stored records.</p>
            </div>
            {data.events.length ? (
              <ul className="ov-activity-list">
                {data.events.map((event) => (
                  <li key={event.id}>
                    <button type="button" className="ov-act" onClick={() => openEvent(event)}>
                      <time dateTime={event.at}>{relativeTime(event.at)}</time>
                      <span>
                        <span className={`ov-tag ${event.tone === "warn" ? "warn" : ""}`}>{event.category ?? (event.kind === "agent_run" ? "Agent" : event.kind === "approval" ? "Approval" : "CRM")}</span>
                        <strong>{event.title}</strong>
                        <small>{event.detail}</small>
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="ov-calm"><div><strong>No recorded activity yet</strong><small>Interactions, agent runs and approvals appear here as they are stored.</small></div></div>
            )}
          </section>
        </section>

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

function MetricLink({ icon: Icon, label, value, detail, extra, onClick }: { icon: typeof Users; label: string; value: number; detail: string; extra?: string; onClick: () => void }) {
  return (
    <button type="button" className="ov-metric" onClick={onClick}>
      <span className="ov-metric-icon" aria-hidden="true"><Icon size={17} /></span>
      <span>
        <span className="ov-metric-label">{label}</span>
        <strong>{value.toLocaleString("en-US")}</strong>
        <small>{detail}</small>
        {extra ? <small>{extra}</small> : null}
      </span>
    </button>
  );
}

function CurrencySummary({ item }: { item: CurrencyPipeline }) {
  const tone = currencyTone(item.currency);
  return (
    <div className={`ov-money-item ${tone}`}>
      <div className="ov-money-label"><span><i className={`ov-swatch ${tone}`} />{item.currency} open</span><span>{item.count} {item.count === 1 ? "deal" : "deals"}</span></div>
      <strong>{formatMoneyDisplay({ currency: item.currency, amount: item.amount })}</strong>
      <p>
        {item.weighted != null
          ? `Weighted ${formatMoneyDisplay({ currency: item.currency, amount: item.weighted })} · covers ${item.weightedCount} of ${item.valuedCount}`
          : `${item.valuedCount} of ${item.count} ${item.count === 1 ? "deal has" : "deals have"} a recorded value`}
      </p>
    </div>
  );
}

function PipelineChart({
  stages,
  currency,
  currencies,
  onCurrency,
  onOpenStage,
  onOpenPipeline,
}: {
  stages: OverviewSnapshot["pipeline"]["open"];
  currency: string;
  currencies: string[];
  onCurrency: (currency: string) => void;
  onOpenStage: (stage: string) => void;
  onOpenPipeline: () => void;
}) {
  const peak = Math.max(0, ...stages.map((stage) => stageValue(stage, currency)));
  const axis = chartAxis(peak);
  return (
    <div className="ov-chart-panel">
      <div className="ov-panel-head ov-chart-head">
        <div>
          <h2>Open value by stage</h2>
          <p>{currency} recorded value. Axis maximum {formatMoneyDisplay({ currency, amount: axis.max })}.</p>
        </div>
        <div className="ov-chart-tools">
          {currencies.length > 1 ? (
            <div className="ov-seg" role="tablist" aria-label="Currency">
              {currencies.map((item) => (
                <button key={item} type="button" role="tab" aria-selected={item === currency} className={item === currency ? "on" : ""} onClick={() => onCurrency(item)}>{item}</button>
              ))}
            </div>
          ) : null}
          <button type="button" className="text-button" onClick={onOpenPipeline}>Open in CRM</button>
        </div>
      </div>
      {stages.length ? (
        <div className="ov-plot">
          <div className="ov-yaxis" aria-hidden="true">{axis.ticks.map((tick) => <span key={tick}>{formatAxisTick(currency, tick)}</span>)}</div>
          <div className="ov-plot-area">
            <div className="ov-gridlines" aria-hidden="true">{axis.ticks.map((tick) => <i key={tick} />)}</div>
            <div className="ov-cols" style={{ gridTemplateColumns: `repeat(${Math.max(stages.length, 1)}, minmax(0, 1fr))` }}>
              {stages.map((stage) => {
                const value = stageValue(stage, currency);
                return (
                  <button key={stage.stage} type="button" className="ov-stage" onClick={() => onOpenStage(stage.stage)}>
                    <span className="ov-bars"><i className={`ov-bar ${currencyTone(currency)}`} style={{ height: `${Math.max(value > 0 ? 4 : 0, (value / axis.max) * 100)}%` }} /></span>
                    <b>{stage.label}</b>
                    <span className="ov-stage-val">{formatMoneyDisplay({ currency, amount: value })}</span>
                    <small>{stage.count} open</small>
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      ) : (
        <div className="ov-calm"><div><strong>No open opportunities</strong><small>Stage values appear here when an opportunity is open.</small></div></div>
      )}
      <div className="ov-chart-foot">
        <span><i className={`ov-swatch ${currencyTone(currency)}`} />{currency} open value by stage</span>
        <span>Current stage values, not a conversion funnel.</span>
      </div>
    </div>
  );
}

function Donut({ slices, total, label }: { slices: { value: number; color: string }[]; total: number; label: string }) {
  const radius = 48;
  const circumference = 2 * Math.PI * radius;
  let offset = 0;
  return (
    <svg className="ov-donut" viewBox="0 0 132 132" role="img" aria-label={label}>
      <circle cx="66" cy="66" r={radius} fill="none" stroke="var(--muted)" strokeWidth="14" />
      {slices.filter((slice) => slice.value > 0 && total > 0).map((slice) => {
        const length = (slice.value / total) * circumference;
        const node = <circle key={`${slice.color}-${offset}`} cx="66" cy="66" r={radius} fill="none" stroke={slice.color} strokeWidth="14" strokeDasharray={`${length} ${circumference}`} strokeDashoffset={-offset} transform="rotate(-90 66 66)" />;
        offset += length;
        return node;
      })}
      <text x="66" y="70" textAnchor="middle" fill="currentColor" fontSize="22" fontWeight="650">{total.toLocaleString("en-US")}</text>
    </svg>
  );
}

function DealMixCard({ pipeline, openCount, onOpen }: { pipeline: CurrencyPipeline[]; openCount: number; onOpen: () => void }) {
  return (
    <article className="ov-panel ov-analytic">
      <h2>Open deals by currency</h2>
      <p className="ov-sub">Count of open opportunities, not converted value.</p>
      <div className="ov-donut-wrap">
        <Donut total={openCount} label="Open deals by currency" slices={pipeline.map((item) => ({ value: item.count, color: item.currency === "EUR" ? "var(--eur)" : item.currency === "USD" ? "var(--primary)" : "var(--highlight-solid)" }))} />
        <div className="ov-donut-meta">
          <strong>{pipeline.map((item) => item.count).join(" / ") || "0"}</strong>
          <span>{pipeline.map((item) => `${item.currency} deals`).join(" / ") || "No open deals"}</span>
        </div>
      </div>
      <ul className="ov-legend">
        {pipeline.map((item) => <li key={item.currency}><span><i className={`ov-swatch ${currencyTone(item.currency)}`} />{item.currency} opportunities</span><b>{item.count}</b></li>)}
      </ul>
      <button type="button" className="text-button" onClick={onOpen}>Open opportunities</button>
    </article>
  );
}

function ClosedCard({ closed, onWon, onLost }: { closed: OverviewSnapshot["pipeline"]["closed"]; onWon: () => void; onLost: () => void }) {
  const total = closed.won + closed.lost;
  return (
    <article className="ov-panel ov-analytic">
      <h2>Closed opportunities</h2>
      <p className="ov-sub">Won and lost deals, counted and valued separately.</p>
      <div className="ov-donut-wrap">
        <Donut total={total} label="Closed opportunities" slices={[{ value: closed.won, color: "var(--success-solid)" }, { value: closed.lost, color: "var(--subtle-foreground)" }]} />
        <div className="ov-donut-meta">
          <strong>{closed.won} won</strong>
          <span>{closed.lost} lost</span>
        </div>
      </div>
      <ul className="ov-legend">
        <li><span>Won value</span><b>{moneyLine(closed.wonValues)}</b></li>
        <li><span>Lost value</span><b>{moneyLine(closed.lostValues)}</b></li>
      </ul>
      <div className="ov-inline-actions">
        <button type="button" className="text-button" onClick={onWon}>Won deals</button>
        <button type="button" className="text-button" onClick={onLost}>Lost deals</button>
      </div>
    </article>
  );
}

function WinRateCard({ outcomes, onOpen }: { outcomes: OverviewSnapshot["leadOutcomes"]; onOpen: () => void }) {
  const rate = outcomes.rate == null ? "—" : `${Math.round(outcomes.rate * 100)}%`;
  const wonWidth = outcomes.closed ? (outcomes.won / outcomes.closed) * 100 : 0;
  return (
    <article className="ov-panel ov-analytic">
      <h2>Lead win rate</h2>
      <p className="ov-sub">Lead outcomes, not opportunity close value.</p>
      <div className="ov-win">
        <strong>{rate}</strong>
        <span>{outcomes.closed ? `${outcomes.won} won of ${outcomes.closed} won or lost` : "No won or lost leads yet"}</span>
        <div className="ov-win-bar" aria-hidden="true"><i style={{ width: `${wonWidth}%` }} /><b style={{ width: `${100 - wonWidth}%` }} /></div>
      </div>
      <ul className="ov-legend">
        <li><span>Won leads</span><b>{outcomes.won}</b></li>
        <li><span>Lost leads</span><b>{outcomes.lost}</b></li>
      </ul>
      <button type="button" className="text-button" onClick={onOpen}>Open leads</button>
    </article>
  );
}

type InsightsState =
  | { status: "loading" }
  | { status: "error"; message: string }
  | { status: "ready"; items: IntelligenceInsight[]; total: number; facets: InsightFacets | null };

function useActiveInsights(organizationId: string) {
  const [state, setState] = useState<InsightsState>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let cancelled = false;
    setState({ status: "loading" });
    loadInsights({ states: ["active"], pageSize: 50 })
      .then((result) => { if (!cancelled) setState({ status: "ready", items: result.items, total: result.total, facets: result.facets ?? null }); })
      .catch((caught: unknown) => { if (!cancelled) setState({ status: "error", message: failureMessage(caught) }); });
    return () => {
      cancelled = true;
    };
  }, [organizationId, attempt]);
  return { state, retry: () => setAttempt((value) => value + 1) };
}

function visibleFindings(items: IntelligenceInsight[], coveredKeys: string[]): IntelligenceInsight[] {
  return items
    .filter((item) => {
      const covered = ATTENTION_DETECTORS[item.detector_id];
      return !(covered && coveredKeys.includes(covered));
    })
    .sort((a, b) => (SEVERITY_RANK[a.severity] ?? 9) - (SEVERITY_RANK[b.severity] ?? 9) || b.affected_record_count - a.affected_record_count);
}

function IntelligencePanel({ state, onRetry, coveredKeys, onOpen }: { state: InsightsState; onRetry: () => void; coveredKeys: string[]; onOpen: (target?: { insightId?: string; detector?: string }) => void }) {
  const findings = state.status === "ready" ? visibleFindings(state.items, coveredKeys) : [];
  const featured = findings[0] ?? null;
  const rest = findings.slice(1, 4);
  const severity = state.status === "ready" ? state.facets?.severity : undefined;
  return (
    <section className="ov-panel ov-intel" aria-labelledby="ov-intel-title">
      <div className="ov-panel-head">
        <div>
          <h2 id="ov-intel-title">Intelligence</h2>
          <p className="ov-sub">
            {state.status === "ready"
              ? `${state.total} active ${state.total === 1 ? "finding" : "findings"}${severity ? ` · ${severity.critical ?? 0} critical · ${severity.high ?? 0} high` : ""}`
              : "Active findings from stored records."}
          </p>
        </div>
        <button className="text-button" type="button" onClick={() => onOpen()}>Open center</button>
      </div>
      {state.status === "loading" ? (
        <div className="ov-calm" role="status"><LoaderCircle size={16} className="ov-spin" /><div><strong>Loading findings…</strong></div></div>
      ) : state.status === "error" ? (
        <div className="ov-calm" role="alert"><AlertCircle size={18} className="ov-warn" /><div><strong>Findings are unavailable</strong><small>{state.message}</small></div><Button size="sm" onClick={onRetry}><RefreshCw size={13} /> Retry</Button></div>
      ) : !featured ? (
        <div className="ov-calm" role="status"><CheckCircle2 size={18} /><div><strong>No active findings</strong><small>The Intelligence Center has no active conditions for this workspace.</small></div></div>
      ) : (
        <>
          <article className={`ov-intel-hero ${featured.severity === "critical" ? "critical" : ""}`}>
            <div className="ov-intel-top">
              <span className="ov-sev-label">{featured.severity} · {detectorLabel(featured.detector_id)}</span>
              <span className="ov-finding-meta">{featured.affected_record_count} {featured.affected_record_count === 1 ? "record" : "records"} · {relativeTime(featured.last_observed_at)}</span>
            </div>
            <h3>{featured.title}</h3>
            <p>{featured.suggested_investigation || featured.description}</p>
            <Button size="sm" variant="secondary" onClick={() => onOpen({ insightId: featured.id })}>Review finding</Button>
          </article>
          {rest.map((finding) => (
            <div key={finding.id} className="ov-finding-row">
              <div>
                <strong>{finding.title}</strong>
                <small>{detectorLabel(finding.detector_id)} · {finding.affected_record_count} {finding.affected_record_count === 1 ? "record" : "records"}</small>
              </div>
              <div className="ov-finding-meta">
                <span>{relativeTime(finding.last_observed_at)}</span>
                <button type="button" className="text-button" onClick={() => onOpen({ insightId: finding.id })}>Review</button>
              </div>
            </div>
          ))}
        </>
      )}
    </section>
  );
}

function InsightSeverityCard({ state, onOpen }: { state: InsightsState; onOpen: () => void }) {
  const facets = state.status === "ready" ? state.facets : null;
  const severity = facets?.severity ?? {};
  const total = state.status === "ready" ? state.total : 0;
  const slices = useMemo(() => [
    { key: "critical", value: severity.critical ?? 0, color: "var(--danger-solid)" },
    { key: "high", value: severity.high ?? 0, color: "var(--warning-solid)" },
    { key: "medium", value: severity.medium ?? 0, color: "var(--primary)" },
    { key: "low", value: severity.low ?? 0, color: "var(--subtle-foreground)" },
  ], [severity.critical, severity.high, severity.medium, severity.low]);
  return (
    <article className="ov-panel ov-analytic">
      <h2>Finding severity</h2>
      <p className="ov-sub">Active findings.</p>
      {state.status === "loading" ? <div className="ov-calm" role="status"><LoaderCircle size={16} className="ov-spin" /><div><strong>Loading findings…</strong></div></div> : null}
      {state.status === "error" ? <div className="ov-calm" role="alert"><div><strong>Findings are unavailable</strong><small>{state.message}</small></div></div> : null}
      {state.status === "ready" ? (
        <>
          <div className="ov-donut-wrap">
            <Donut total={total} label="Finding severity" slices={slices} />
            <div className="ov-donut-meta">
              <strong>{severity.critical ?? 0} critical</strong>
              <span>{severity.high ?? 0} high · {severity.medium ?? 0} medium · {severity.low ?? 0} low</span>
            </div>
          </div>
          <ul className="ov-legend">
            {slices.filter((slice) => slice.value > 0).map((slice) => (
              <li key={slice.key}><span>{slice.key.charAt(0).toUpperCase() + slice.key.slice(1)}</span><b>{slice.value}</b></li>
            ))}
          </ul>
          <button type="button" className="text-button" onClick={onOpen}>Open intelligence</button>
        </>
      ) : null}
    </article>
  );
}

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
