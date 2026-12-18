/** Shared copy for the hosted portfolio demonstration (single disclosure source). */

export const DEMO_WORKSPACE_PILL = "Static showcase";

export function demoWorkspaceHeadline(organizationName = "Summit Lane Group"): string {
  return `${organizationName} · recorded workspace for portfolio review.`;
}

export const DEMO_WORKSPACE_DETAILS: readonly string[] = [
  "This site uses the fictional Summit Lane Group workspace—CRM, inbox, knowledge, assistant threads, workflows, approvals, and analytics from a captured snapshot.",
  "API responses are recorded for reliable playback. Approval decisions and assistant replies update this browser session only; reload restores the snapshot. Customer delivery, billing, and external providers are not connected here.",
  "Run ATLAS locally or self-host for live API access, integrations, and tenant-isolated storage.",
];