// Pure derivations for the Overview. Everything here maps persisted API data to display
// structures; nothing is estimated or invented. No imports from the app so it can be unit tested.

export type Severity = "critical" | "high" | "medium" | "info";

export type AttentionDestination =
  | { kind: "approvals" }
  | { kind: "crm"; view: "unassignedLeads" | "overdueTasks" }
  | { kind: "campaigns" }
  | { kind: "executions" };

export type AttentionItem = {
  key: string;
  severity: Severity;
  title: string;
  detail: string;
  count: number;
  action: string;
  destination: AttentionDestination;
};

export type AttentionInput = {
  pendingApprovals: number;
  overdueTasks: number;
  unassignedActiveLeads: number;
  /** True when the lead page was smaller than the total, so the count is a lower bound. */
  unassignedPartial: boolean;
  failedRuns: number;
  failedDeliveries: number;
};

function plural(count: number, one: string, many: string): string {
  return `${count.toLocaleString("en-US")} ${count === 1 ? one : many}`;
}

export const SEVERITY_RANK: Record<Severity, number> = { critical: 0, high: 1, medium: 2, info: 3 };

/** Operational conditions that need a person. Zero-count conditions are omitted. */
export function buildAttention(input: AttentionInput): AttentionItem[] {
  const items: AttentionItem[] = [];
  if (input.failedRuns > 0) {
    items.push({
      key: "failed-runs",
      severity: "critical",
      title: `${plural(input.failedRuns, "run", "runs")} failed or ${input.failedRuns === 1 ? "has" : "have"} an unknown outcome`,
      detail: "Agent runs, actions and workflows that need a person to look at them.",
      count: input.failedRuns,
      action: "Open runs that need a person",
      destination: { kind: "executions" },
    });
  }
  if (input.failedDeliveries > 0) {
    items.push({
      key: "failed-deliveries",
      severity: "high",
      title: `${plural(input.failedDeliveries, "campaign delivery", "campaign deliveries")} failed`,
      detail: "Recorded delivery failures for campaigns created in the selected period.",
      count: input.failedDeliveries,
      action: "Open campaigns",
      destination: { kind: "campaigns" },
    });
  }
  if (input.overdueTasks > 0) {
    items.push({
      key: "overdue-tasks",
      severity: "high",
      title: `${plural(input.overdueTasks, "task is", "tasks are")} overdue`,
      detail: "Open tasks whose due date has passed.",
      count: input.overdueTasks,
      action: "Open tasks",
      destination: { kind: "crm", view: "overdueTasks" },
    });
  }
  if (input.pendingApprovals > 0) {
    items.push({
      key: "pending-approvals",
      severity: "medium",
      title: `${plural(input.pendingApprovals, "approval", "approvals")} waiting for review`,
      detail: "Consequential actions stay blocked until someone approves or rejects them.",
      count: input.pendingApprovals,
      action: "Review approvals",
      destination: { kind: "approvals" },
    });
  }
  if (input.unassignedActiveLeads > 0) {
    const atLeast = input.unassignedPartial ? "At least " : "";
    items.push({
      key: "unassigned-leads",
      severity: "medium",
      title: `${atLeast}${plural(input.unassignedActiveLeads, "active lead has", "active leads have")} no owner`,
      detail: "New, contacted or qualified leads with nobody responsible for them.",
      count: input.unassignedActiveLeads,
      action: "Open leads",
      destination: { kind: "crm", view: "unassignedLeads" },
    });
  }
  return items.sort((a, b) => SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity]);
}

// --- Pipeline -----------------------------------------------------------------------------

export type OpportunityInput = { stage: string; value: number | null; currency: string; probability?: number | null };
export type MoneyTotal = { currency: string; amount: number };
export type StageSummary = { stage: string; label: string; count: number; values: MoneyTotal[]; unvalued: number };
export type CurrencyPipeline = {
  currency: string;
  count: number;
  valuedCount: number;
  amount: number;
  weighted: number | null;
  weightedCount: number;
};
export type ClosedSummary = { won: number; lost: number; wonValues: MoneyTotal[]; lostValues: MoneyTotal[] };
export type PipelineSummary = {
  open: StageSummary[];
  openCount: number;
  openValues: MoneyTotal[];
  openByCurrency: CurrencyPipeline[];
  closed: ClosedSummary;
  won: number;
  lost: number;
};

export const TERMINAL_STAGES = new Set(["won", "lost"]);
const CANONICAL_STAGES = ["new", "contacted", "qualified", "proposal", "negotiation"];

export function stageLabel(stage: string): string {
  const spaced = stage.replaceAll(/[-_]+/g, " ").trim();
  return spaced ? spaced.charAt(0).toUpperCase() + spaced.slice(1) : "Unknown";
}

function addMoney(target: MoneyTotal[], currency: string, amount: number) {
  const existing = target.find((item) => item.currency === currency);
  if (existing) existing.amount += amount;
  else target.push({ currency, amount });
}

/** Same rule as the API: stored 0–1 is a fraction, 1–100 is a percentage, anything else is ignored. */
export function probabilityFraction(value: number | null | undefined): number | null {
  if (value == null || !Number.isFinite(value) || value < 0 || value > 100) return null;
  return value <= 1 ? value : value / 100;
}

/**
 * Groups opportunities by stage. Amounts are summed per currency and never converted or
 * combined across currencies. Open value is pipeline, not revenue. Closed deals are counted
 * and valued separately so they are never mixed into the open pipeline total.
 */
export function buildPipeline(opportunities: OpportunityInput[], configuredOrder: string[] = []): PipelineSummary {
  const byStage = new Map<string, StageSummary>();
  const openValues: MoneyTotal[] = [];
  const openByCurrency = new Map<string, CurrencyPipeline>();
  const wonValues: MoneyTotal[] = [];
  const lostValues: MoneyTotal[] = [];
  let won = 0;
  let lost = 0;
  for (const item of opportunities) {
    const key = item.stage.trim().toLowerCase();
    const currency = item.currency.trim().toUpperCase() || "USD";
    if (key === "won" || key === "lost") {
      if (key === "won") won += 1;
      else lost += 1;
      if (item.value != null && Number.isFinite(item.value)) addMoney(key === "won" ? wonValues : lostValues, currency, item.value);
      continue;
    }
    const current = byStage.get(key) ?? { stage: key, label: stageLabel(key), count: 0, values: [], unvalued: 0 };
    current.count += 1;
    const bucket = openByCurrency.get(currency) ?? { currency, count: 0, valuedCount: 0, amount: 0, weighted: null, weightedCount: 0 };
    bucket.count += 1;
    if (item.value == null || !Number.isFinite(item.value)) current.unvalued += 1;
    else {
      addMoney(current.values, currency, item.value);
      addMoney(openValues, currency, item.value);
      bucket.valuedCount += 1;
      bucket.amount += item.value;
      const chance = probabilityFraction(item.probability);
      if (chance != null) {
        bucket.weighted = (bucket.weighted ?? 0) + item.value * chance;
        bucket.weightedCount += 1;
      }
    }
    openByCurrency.set(currency, bucket);
    byStage.set(key, current);
  }
  const rank = (stage: string): number => {
    const canonical = CANONICAL_STAGES.indexOf(stage);
    if (canonical >= 0) return canonical;
    const configured = configuredOrder.indexOf(stage);
    return configured >= 0 ? 50 + configured : 99;
  };
  const open = [...byStage.values()].sort((a, b) => rank(a.stage) - rank(b.stage) || a.stage.localeCompare(b.stage));
  const sortMoney = (list: MoneyTotal[]) => list.sort((a, b) => a.currency.localeCompare(b.currency));
  open.forEach((stage) => sortMoney(stage.values));
  return {
    open,
    openCount: open.reduce((sum, stage) => sum + stage.count, 0),
    openValues: sortMoney(openValues),
    openByCurrency: [...openByCurrency.values()].sort((a, b) => a.currency.localeCompare(b.currency)),
    closed: { won, lost, wonValues: sortMoney(wonValues), lostValues: sortMoney(lostValues) },
    won,
    lost,
  };
}

export function formatMoney(total: MoneyTotal): string {
  return `${total.currency} ${Math.round(total.amount).toLocaleString("en-US")}`;
}

export function formatMoneyDisplay(total: MoneyTotal): string {
  const amount = Math.round(total.amount).toLocaleString("en-US");
  if (total.currency === "EUR") return `€${amount}`;
  if (total.currency === "USD") return `$${amount}`;
  return `${total.currency} ${amount}`;
}

export function stageValue(stage: StageSummary, currency: string): number {
  return stage.values.find((item) => item.currency === currency)?.amount ?? 0;
}

/** Axis maximum is a readable step above the largest recorded stage value. */
export function chartAxis(peak: number): { max: number; ticks: number[] } {
  if (!(peak > 0)) return { max: 1, ticks: [1, 0.75, 0.5, 0.25, 0] };
  const rough = peak / 4;
  const magnitude = 10 ** Math.floor(Math.log10(rough));
  const residual = rough / magnitude;
  const nice = residual <= 1 ? 1 : residual <= 2 ? 2 : residual <= 2.5 ? 2.5 : residual <= 5 ? 5 : 10;
  const step = nice * magnitude;
  const max = Math.ceil(peak / step) * step;
  return { max, ticks: [max, max * 0.75, max * 0.5, max * 0.25, 0] };
}

export function formatAxisTick(currency: string, value: number): string {
  const compact = value >= 1000 && value % 1000 === 0 ? `${value / 1000}k` : Math.round(value).toLocaleString("en-US");
  if (currency === "EUR") return `€${compact}`;
  if (currency === "USD") return `$${compact}`;
  return `${currency} ${compact}`;
}

export function leadWinRate(won: number, lost: number): { won: number; lost: number; closed: number; rate: number | null } {
  const closed = won + lost;
  return { won, lost, closed, rate: closed === 0 ? null : won / closed };
}

// --- Intelligence -------------------------------------------------------------------------

export type InsightInput = {
  id: string;
  detector_id: string;
  severity: "low" | "medium" | "high" | "critical";
  title: string;
  affected_entities?: { label: string }[];
  suggested_investigation?: string;
};

export type InsightGroup = {
  detector: string;
  label: string;
  severity: Severity;
  count: number;
  affected: string[];
  nextAction: string;
  insightId: string;
};

/** Detectors whose condition is already counted as an operational item under Needs attention. */
export const ATTENTION_DETECTORS: Record<string, string> = {
  unassigned_lead: "unassigned-leads",
  overdue_operational_task: "overdue-tasks",
  // Both overdue-task detectors partition the one overdue-task count shown under Needs attention.
  overdue_opportunity_follow_up: "overdue-tasks",
};

function insightSeverity(value: InsightInput["severity"]): Severity {
  return value === "low" ? "info" : value;
}

export function detectorLabel(detector: string): string {
  return stageLabel(detector);
}

/**
 * One row per detector, ranked by severity then volume. Findings whose condition appears in
 * `coveredKeys` (an attention item that is currently shown) are left out and counted in
 * `hiddenAsDuplicate`, so the same problem is not presented twice.
 */
export type InsightTotals = { total: number; byDetector: Record<string, number> };

export function groupInsights(
  items: InsightInput[],
  coveredKeys: string[] = [],
  limit = 4,
  /** Complete server-side counts. Without them, counts are those of the items passed in. */
  totals?: InsightTotals,
): { groups: InsightGroup[]; hiddenAsDuplicate: number; total: number } {
  const buckets = new Map<string, InsightInput[]>();
  for (const item of items) buckets.set(item.detector_id, [...(buckets.get(item.detector_id) ?? []), item]);
  let hidden = 0;
  const groups: InsightGroup[] = [];
  for (const [detector, members] of buckets) {
    const count = totals?.byDetector[detector] ?? members.length;
    const covered = ATTENTION_DETECTORS[detector];
    if (covered && coveredKeys.includes(covered)) {
      hidden += count;
      continue;
    }
    const top = [...members].sort((a, b) => SEVERITY_RANK[insightSeverity(a.severity)] - SEVERITY_RANK[insightSeverity(b.severity)])[0];
    const affected = [...new Set(members.flatMap((member) => (member.affected_entities ?? []).map((entity) => entity.label)).filter(Boolean))];
    const groupedLabel =
      count > 1 && (detector === "workflow_failure" || detector === "studio_run_failure")
        ? `${top.title} · ${count} distinct runs`
        : count > 1
          ? `${detectorLabel(detector)} · ${count} records`
          : top.title;
    groups.push({
      detector,
      label: groupedLabel,
      severity: insightSeverity(top.severity),
      count,
      affected: affected.slice(0, 3),
      nextAction: top.suggested_investigation?.trim() || "Open the finding to review its evidence.",
      insightId: top.id,
    });
  }
  groups.sort((a, b) => SEVERITY_RANK[a.severity] - SEVERITY_RANK[b.severity] || b.count - a.count);
  return { groups: groups.slice(0, limit), hiddenAsDuplicate: hidden, total: totals?.total ?? items.length };
}

// --- Activity -----------------------------------------------------------------------------

export type ActivityEvent = {
  id: string;
  kind: "interaction" | "agent_run" | "approval";
  title: string;
  detail: string;
  at: string;
  target: "lead" | "agentRuns" | "approvals";
  leadId?: string;
  leadTitle?: string;
  category?: string;
  tone?: "warn" | "accent";
};

export type ApprovalTiming = {
  run_id?: string | null;
  status: string;
  expires_at?: string;
  context?: { effective_status?: string; expired?: boolean };
};

export function approvalHasExpired(approval: ApprovalTiming, now = Date.now()): boolean {
  if (approval.context?.expired || approval.context?.effective_status === "expired" || approval.status === "expired") return true;
  if (approval.status !== "pending" || !approval.expires_at) return false;
  const expires = Date.parse(approval.expires_at);
  return Number.isFinite(expires) && expires <= now;
}

export function describeAgentActivity(
  status: string,
  approvals: ApprovalTiming[],
  now = Date.now(),
): { category: string; detail: string; tone: "warn" | "accent" } {
  const linked = approvals;
  const expired = linked.find((item) => approvalHasExpired(item, now));
  if (status === "awaiting_approval" && expired) {
    const when = expired.expires_at ? new Date(expired.expires_at) : null;
    const deadline = when && !Number.isNaN(when.getTime())
      ? when.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })
      : null;
    return {
      category: "Agent · expired",
      detail: deadline ? `Approval deadline passed on ${deadline}.` : "The approval deadline has passed.",
      tone: "warn",
    };
  }
  if (status === "awaiting_approval") {
    return { category: "Agent · awaiting approval", detail: "Waiting for a person to approve or reject the proposed action.", tone: "warn" };
  }
  const label = status.replaceAll("_", " ");
  return { category: "Agent", detail: label.charAt(0).toUpperCase() + label.slice(1), tone: "accent" };
}

export function mergeActivity(events: ActivityEvent[], limit = 8): ActivityEvent[] {
  return events
    .filter((event) => Number.isFinite(new Date(event.at).getTime()))
    .sort((a, b) => new Date(b.at).getTime() - new Date(a.at).getTime())
    .slice(0, limit);
}

export function relativeTime(iso: string, now = Date.now()): string {
  const minutes = Math.max(0, Math.round((now - new Date(iso).getTime()) / 60000));
  if (minutes < 1) return "Just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return hours === 1 ? "1 hr ago" : `${hours} hr ago`;
  const days = Math.round(hours / 24);
  return days === 1 ? "1 day ago" : `${days} days ago`;
}
