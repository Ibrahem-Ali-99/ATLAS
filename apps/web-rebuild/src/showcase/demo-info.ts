/** Shared copy for the hosted portfolio demonstration (single disclosure source). */

export const DEMO_WORKSPACE_PILL = "Demo workspace";

export function demoWorkspaceHeadline(organizationName = "Summit Lane Group"): string {
  return `${organizationName} · sample business data for this hosted demonstration.`;
}

export const DEMO_WORKSPACE_DETAILS: readonly string[] = [
  "This portfolio site demonstrates ATLAS using the fictional Summit Lane Group workspace—representative CRM, knowledge, assistant threads, workflows, and approvals.",
  "Responses are pre-recorded for dependable playback on hosted pages. Approval decisions and Assistant conversations update this browser session only; other changes are not available and say so. Nothing sends customer email, charges cards, or reaches a live backend.",
  "Live integrations—email, messaging, calendar, billing, and external automation—are not connected on this deployment. Run ATLAS locally or self-host for full API access, providers, and tenant isolation.",
];