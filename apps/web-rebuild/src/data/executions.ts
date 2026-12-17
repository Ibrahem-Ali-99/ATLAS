import { apiFetch } from "./client.ts";
import { orgPath } from "./resources.ts";

export type ExecutionSource = "agent_run" | "action_request" | "studio_run" | "workflow_run";

export type ExecutionState =
  | "queued" | "running" | "awaiting_approval" | "awaiting_execution" | "retry_scheduled"
  | "succeeded" | "failed" | "needs_attention" | "rejected" | "expired" | "cancelled"
  | "delegated" | "not_configured";

export type Execution = {
  source: ExecutionSource;
  id: string;
  title: string;
  trigger: string;
  state: ExecutionState;
  source_state: string;
  started_at: string;
  finished_at: string | null;
  duration_seconds: number | null;
  current_step: string | null;
  steps_done: number | null;
  steps_total: number | null;
  attempts: number;
  approval_ids: string[];
  failure_code: string | null;
  failure_message: string | null;
  records: { type: string; id: string }[];
  recovery: string[];
  workflow_id: string | null;
  version: number | null;
};

export type ExecutionPage = {
  items: Execution[];
  total: number;
  page: number;
  page_size: number;
  state_counts: Partial<Record<ExecutionState, number>>;
};

export type ExecutionQuery = {
  source?: ExecutionSource | "";
  state?: ExecutionState | "";
  needsAction?: boolean;
  workflowId?: string;
  runId?: string;
  startedAfter?: string;
  /** Exclusive. */
  startedBefore?: string;
  page?: number;
};

/** Filters another screen hands to the Executions view. */
export type ExecutionEntry = Pick<ExecutionQuery, "source" | "state" | "needsAction" | "startedAfter" | "startedBefore"> & {
  /** Names the handed-over date range. */
  rangeLabel?: string;
};

export const EXECUTION_PAGE_SIZE = 20;

export function executionPath(query: ExecutionQuery): string {
  const params = new URLSearchParams({ page: String(query.page ?? 1), page_size: String(EXECUTION_PAGE_SIZE) });
  if (query.source) params.set("source", query.source);
  if (query.state) params.set("state", query.state);
  if (query.needsAction) params.set("needs_action", "true");
  if (query.workflowId) params.set("workflow_id", query.workflowId);
  if (query.runId) params.set("run_id", query.runId);
  if (query.startedAfter) params.set("started_after", query.startedAfter);
  if (query.startedBefore) params.set("started_before", query.startedBefore);
  return `/executions?${params.toString()}`;
}

export function listExecutions(query: ExecutionQuery): Promise<ExecutionPage> {
  return apiFetch<ExecutionPage>(orgPath(executionPath(query)));
}

export const SOURCE_LABELS: Record<ExecutionSource, string> = {
  agent_run: "Inquiry agent",
  action_request: "Requested action",
  studio_run: "Studio workflow",
  workflow_run: "Legacy workflow",
};

export const STATE_LABELS: Record<ExecutionState, string> = {
  queued: "Queued",
  running: "Running",
  awaiting_approval: "Awaiting approval",
  awaiting_execution: "Approved, not executed",
  retry_scheduled: "Retry scheduled",
  succeeded: "Succeeded",
  failed: "Failed",
  needs_attention: "Outcome uncertain",
  rejected: "Rejected",
  expired: "Approval expired",
  cancelled: "Cancelled",
  delegated: "Handed to external engine",
  not_configured: "Not configured",
};

export function stateLabel(state: string): string {
  return STATE_LABELS[state as ExecutionState] ?? state.replaceAll("_", " ");
}

export function stateTone(state: string): "green" | "red" | "amber" | "blue" | "neutral" {
  if (state === "succeeded") return "green";
  if (state === "failed" || state === "needs_attention") return "red";
  if (["awaiting_approval", "awaiting_execution", "retry_scheduled", "not_configured"].includes(state)) return "amber";
  if (state === "running" || state === "queued") return "blue";
  return "neutral";
}

export function formatDuration(seconds: number | null): string {
  if (seconds === null) return "—";
  if (seconds < 1) return "under 1 s";
  if (seconds < 60) return `${Math.round(seconds)} s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`;
  return `${Math.floor(seconds / 3600)} h ${Math.round((seconds % 3600) / 60)} min`;
}
