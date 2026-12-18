import { CRM_SECTIONS, type CrmSection } from "./crmQuery.ts";

export const WORKSPACE_VIEWS = [
  "Overview",
  "CRM",
  "Inbox",
  "Approvals",
  "Intelligence",
  "Assistant",
  "Knowledge",
  "Analytics",
  "Workflows",
  "Executions",
  "Agent Runs",
  "Campaigns",
  "Monitoring",
  "Integrations",
  "Billing",
  "Platform",
  "Settings",
] as const;

export type WorkspaceView = (typeof WORKSPACE_VIEWS)[number];

export type WorkspaceRoute = {
  view: WorkspaceView;
  crmSection: CrmSection;
};

const VIEW_SLUG: Record<WorkspaceView, string> = {
  Overview: "overview",
  CRM: "crm",
  Inbox: "inbox",
  Approvals: "approvals",
  Intelligence: "intelligence",
  Assistant: "assistant",
  Knowledge: "knowledge",
  Analytics: "analytics",
  Workflows: "workflows",
  Executions: "executions",
  "Agent Runs": "agent-runs",
  Campaigns: "campaigns",
  Monitoring: "monitoring",
  Integrations: "integrations",
  Billing: "billing",
  Platform: "platform",
  Settings: "settings",
};

const SLUG_VIEW = Object.fromEntries(Object.entries(VIEW_SLUG).map(([view, slug]) => [slug, view])) as Record<string, WorkspaceView>;

const CRM_SLUG: Record<CrmSection, string> = {
  Companies: "companies",
  Contacts: "contacts",
  Leads: "leads",
  Opportunities: "opportunities",
  Tasks: "tasks",
  "Customer inquiries": "inquiries",
  "Customer interactions": "interactions",
};

const SLUG_CRM = Object.fromEntries(Object.entries(CRM_SLUG).map(([section, slug]) => [slug, section])) as Record<string, CrmSection>;

export function parseWorkspaceSearch(search: string): WorkspaceRoute {
  const params = new URLSearchParams(search.startsWith("?") ? search.slice(1) : search);
  const view = SLUG_VIEW[params.get("view") ?? ""] ?? "Overview";
  const crmSection = SLUG_CRM[params.get("section") ?? ""] ?? "Companies";
  return { view, crmSection: view === "CRM" ? crmSection : "Companies" };
}

export function workspaceSearch(route: WorkspaceRoute): string {
  const params = new URLSearchParams();
  params.set("view", VIEW_SLUG[route.view]);
  if (route.view === "CRM") params.set("section", CRM_SLUG[route.crmSection] ?? CRM_SLUG.Companies);
  return `?${params.toString()}`;
}

export function isWorkspaceView(value: string): value is WorkspaceView {
  return (WORKSPACE_VIEWS as readonly string[]).includes(value);
}

export function isCrmSection(value: string): value is CrmSection {
  return (CRM_SECTIONS as readonly string[]).includes(value);
}
