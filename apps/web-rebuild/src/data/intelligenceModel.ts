// Pure presentation rules for the Intelligence Center: labels, which record actions exist for
// which kind of record, and how stored evidence is worded. No application imports, so it is
// unit tested directly. Nothing here decides that a record exists: the server reports that in
// `entities[].available`, and an action is offered only for an available record.

import type { CrmSection } from "./crmQuery.ts";
import type { InsightCategory, InsightEntity, InsightSeverity, InsightState, IntelligenceInsight } from "./resources.ts";

export const SEVERITIES: InsightSeverity[] = ["critical", "high", "medium", "low"];
export const STATES: InsightState[] = ["active", "acknowledged", "dismissed", "resolved"];
export const CATEGORIES: InsightCategory[] = ["sales", "customer", "operations"];

export const SEVERITY_LABEL: Record<InsightSeverity, string> = {
  critical: "Critical",
  high: "High",
  medium: "Medium",
  low: "Low",
};

export const STATE_LABEL: Record<InsightState, string> = {
  active: "Active",
  acknowledged: "Acknowledged",
  dismissed: "Dismissed",
  resolved: "Resolved",
};

export const STATE_MEANING: Record<InsightState, string> = {
  active: "Detected and not yet reviewed.",
  acknowledged: "Someone has seen it. The condition may still exist.",
  dismissed: "Marked not relevant. This does not mean the condition was fixed.",
  resolved: "The condition is gone, as verified by detection.",
};

export const CATEGORY_LABEL: Record<InsightCategory, string> = {
  sales: "Sales",
  customer: "Customer",
  operations: "Operations",
};

export const DETECTOR_LABEL: Record<string, string> = {
  overdue_opportunity_follow_up: "Overdue follow-up",
  stalled_opportunity: "Stalled opportunity",
  unassigned_lead: "Unassigned lead",
  unresolved_customer_inquiry: "Customer awaiting reply",
  workflow_failure: "Failed automation run",
  approval_bottleneck: "Approval waiting",
  pipeline_concentration: "Pipeline concentration",
  overdue_operational_task: "Overdue task",
};

export function readable(value: string): string {
  const spaced = value.replaceAll("_", " ").trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

export function detectorLabel(detector: string): string {
  return DETECTOR_LABEL[detector] ?? readable(detector);
}

/** Surfaces affected records and run references so findings with similar titles stay distinct. */
export function findingDistinctionLine(
  item: Pick<IntelligenceInsight, "detector_id" | "affected_entities" | "evidence" | "deduplication_key">,
): string | null {
  const labels = [...new Set(item.affected_entities.map((entity) => entity.label).filter(Boolean))];
  const evidence = item.evidence.find((row) =>
    ["workflow_run", "studio_run", "workflow_task", "automation_studio_run"].includes(row.record_type),
  );
  const runRef = evidence ? `Run ${evidence.record_id.slice(0, 8)}` : null;
  if (item.detector_id === "workflow_failure" || item.detector_id === "studio_run_failure") {
    const parts = [...labels.slice(0, 2), runRef].filter(Boolean);
    return parts.length ? parts.join(" · ") : item.deduplication_key.replace(/^workflow-failure:/, "Run ").replace(/^studio-run-failure:/, "Run ");
  }
  if (labels.length > 1) return labels.slice(0, 3).join(" · ");
  if (labels.length === 1 && runRef) return `${labels[0]} · ${runRef}`;
  return null;
}

export type BadgeTone = "neutral" | "blue" | "green" | "amber" | "red";

/** Severity colour is semantic and sparing: only critical is red, only high is amber. */
export function severityTone(severity: InsightSeverity): BadgeTone {
  if (severity === "critical") return "red";
  if (severity === "high") return "amber";
  if (severity === "medium") return "blue";
  return "neutral";
}

export function stateTone(state: InsightState): BadgeTone {
  if (state === "resolved") return "green";
  return "neutral";
}

export function relativeAge(iso: string | null | undefined, now: number = Date.now()): string {
  if (!iso) return "";
  const time = new Date(iso).getTime();
  if (!Number.isFinite(time)) return "";
  const seconds = Math.max(0, Math.round((now - time) / 1000));
  if (seconds < 60) return "just now";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours} h ago`;
  const days = Math.floor(hours / 24);
  if (days < 60) return `${days} d ago`;
  return `${Math.floor(days / 30)} mo ago`;
}

// --- Record actions ------------------------------------------------------------------------

export type AssistantKind = "company" | "contact" | "lead" | "opportunity" | "inbox_conversation";

const CRM_SECTION: Record<string, CrmSection> = {
  opportunity: "Opportunities",
  lead: "Leads",
  customer: "Companies",
  contact: "Contacts",
  task: "Tasks",
};

const ASSISTANT_KIND: Record<string, AssistantKind> = {
  opportunity: "opportunity",
  lead: "lead",
  customer: "company",
  contact: "contact",
  conversation: "inbox_conversation",
};

export const ENTITY_LABEL: Record<string, string> = {
  opportunity: "Opportunity",
  lead: "Lead",
  customer: "Customer",
  contact: "Contact",
  task: "Task",
  conversation: "Conversation",
  workflow_run: "Workflow run",
  studio_run: "Automation run",
  approval: "Approval",
  owner: "Owner",
};

export type EntityAction =
  | { kind: "crm"; label: string; section: CrmSection; id: string }
  | { kind: "assistant"; label: string; contextType: AssistantKind; id: string }
  | { kind: "inbox"; label: string }
  | { kind: "navigate"; label: string; destination: "Approvals" }
  | { kind: "execution"; label: string; runId: string };

/**
 * The supported next steps for one affected record. Records the server could not confirm
 * (deleted, archived, another workspace) get none. Investigating, opening and proposing are
 * separate: nothing here sends a message or executes an operation.
 */
export function entityActions(entity: InsightEntity): EntityAction[] {
  if (!entity.id || !entity.available) return [];
  const actions: EntityAction[] = [];
  const section = CRM_SECTION[entity.type];
  if (section) actions.push({ kind: "crm", label: `Open ${ENTITY_LABEL[entity.type]?.toLowerCase() ?? "record"} in CRM`, section, id: entity.id });
  if (entity.type === "conversation") actions.push({ kind: "inbox", label: "Open conversation" });
  const assistant = ASSISTANT_KIND[entity.type];
  if (assistant) actions.push({ kind: "assistant", label: "Investigate in Assistant", contextType: assistant, id: entity.id });
  if (entity.type === "approval") actions.push({ kind: "navigate", label: "Open approvals", destination: "Approvals" });
  if (entity.type === "workflow_run" || entity.type === "studio_run") actions.push({ kind: "execution", label: "Open execution", runId: entity.id });
  return actions;
}

// --- Evidence wording ----------------------------------------------------------------------

const FIELD_LABEL: Record<string, string> = {
  due_at: "Due",
  created_at: "Created",
  updated_at: "Last updated",
  last_recorded_interaction_at: "Last recorded interaction",
  last_incoming_at: "Latest customer message",
  last_staff_response_at: "Latest staff reply",
  open_pipeline_value: "Open pipeline value",
  open_opportunity_count: "Open opportunities",
  failed_steps_total: "Failed steps recorded",
  attempt_count: "Attempts",
  last_error: "Recorded error",
  action_type: "Action",
};

const HIDDEN_FIELDS = new Set(["sampled", "failed_steps", "failed_steps_sampled", "entity_ids", "aggregation_period", "assignee_user_id"]);

export function fieldLabel(key: string): string {
  return FIELD_LABEL[key] ?? readable(key);
}

const DATE_KEY = /(_at|date)$/;

export function formatField(key: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "None recorded";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return Number.isInteger(value) ? String(value) : value.toLocaleString("en-US", { maximumFractionDigits: 2 });
  if (typeof value === "string" && DATE_KEY.test(key)) {
    const time = new Date(value);
    if (!Number.isNaN(time.getTime())) return time.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
  }
  if (typeof value === "string") return readable(value);
  return JSON.stringify(value);
}

export function visibleFields(fields: Record<string, unknown>): [string, unknown][] {
  return Object.entries(fields).filter(([key]) => !HIDDEN_FIELDS.has(key));
}

export type EvidenceNote = { tone: "info" | "warn"; text: string };

/** Honest notes about evidence that is a sample rather than the complete set. */
export function evidenceNotes(metrics: Record<string, unknown>, evidence: { fields: Record<string, unknown> }[]): EvidenceNote[] {
  const notes: EvidenceNote[] = [];
  if (metrics.evidence_sampled === true) {
    notes.push({
      tone: "warn",
      text: `Showing ${String(metrics.contributing_opportunities_shown)} of ${String(metrics.contributing_opportunities_total)} contributing opportunities, largest first. The percentage covers all of them.`,
    });
  }
  for (const record of evidence) {
    if (record.fields.failed_steps_sampled === true) {
      notes.push({ tone: "warn", text: `Showing the first ${(record.fields.failed_steps as unknown[]).length} of ${String(record.fields.failed_steps_total)} failed steps.` });
    }
  }
  return notes;
}

// --- Lifecycle history ---------------------------------------------------------------------

export function describeEvent(eventType: string, detail: Record<string, unknown>): string {
  switch (eventType) {
    case "detected":
      return "Detected by the rule.";
    case "refreshed":
      return detail.severity_from && detail.severity_to
        ? `Severity changed from ${String(detail.severity_from)} to ${String(detail.severity_to)}${detail.reactivated ? " and the finding returned to active" : ""}.`
        : "Evidence refreshed.";
    case "acknowledged":
      return "Acknowledged. The condition was not marked as fixed.";
    case "dismissed":
      return "Dismissed. The condition was not marked as fixed.";
    case "resolved":
      return typeof detail.reason === "string" ? `Resolved: ${detail.reason}` : "Resolved by detection.";
    case "recurred":
      return "The condition came back, so a new active episode started.";
    case "investigation_started":
      return "Investigated: current record state was checked.";
    case "proposal_prepared":
      return "A follow-up draft was prepared. Nothing was executed.";
    default:
      return readable(eventType);
  }
}

// --- Findings coverage ---------------------------------------------------------------------

export type CoverageDetector = { detector_id: string; label: string; enabled: boolean; qualifying: number; limit: number; truncated: boolean; recorded: number; limitation: string | null };

export function coverageNotice(detectors: CoverageDetector[]): { partial: string[]; stale: string[]; unsupported: string[] } {
  const partial = detectors.filter((item) => item.enabled && item.truncated).map((item) => `${item.label}: ${item.qualifying.toLocaleString("en-US")} records qualify, the first ${item.limit.toLocaleString("en-US")} (most severe first) are evaluated per run.`);
  const stale = detectors.filter((item) => item.enabled && !item.truncated && item.qualifying !== item.recorded).map((item) => item.label);
  const unsupported = detectors.filter((item) => item.limitation).map((item) => `${item.label}: ${item.limitation}`);
  return { partial, stale, unsupported };
}

/** A threshold with its unit in words. Shares are shown as percentages. */
export function thresholdText(value: number | string, unit: string): string {
  if (unit.startsWith("share") && typeof value === "number") return `${Math.round(value * 100)}% of the open pipeline`;
  if (unit === "severity") return `${String(value)} or higher`;
  const noun = unit.split(" ")[0];
  return `${String(value)} ${value === 1 && noun.endsWith("s") ? noun.slice(0, -1) : noun}`;
}
