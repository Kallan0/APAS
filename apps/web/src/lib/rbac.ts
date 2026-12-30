export type ApasRole = "org_admin" | "agent_owner" | "hr_reviewer" | "approver" | "auditor";

export type ApasCapability =
  | "manage_org"
  | "manage_agents"
  | "manage_scenarios"
  | "execute_runs"
  | "review_evidence"
  | "submit_reviews"
  | "decide_probation"
  | "view_audit"
  | "manage_secrets";

const ROLE_CAPABILITIES: Record<ApasRole, readonly ApasCapability[]> = {
  org_admin: [
    "manage_org",
    "manage_agents",
    "manage_scenarios",
    "execute_runs",
    "review_evidence",
    "submit_reviews",
    "decide_probation",
    "view_audit",
    "manage_secrets",
  ],
  agent_owner: [
    "manage_agents",
    "manage_scenarios",
    "execute_runs",
    "review_evidence",
    "submit_reviews",
    "view_audit",
    "manage_secrets",
  ],
  hr_reviewer: ["manage_scenarios", "review_evidence", "submit_reviews", "view_audit"],
  approver: ["review_evidence", "submit_reviews", "decide_probation", "view_audit"],
  auditor: ["review_evidence", "view_audit"],
};

export const ROLE_LABELS: Record<string, string> = {
  org_admin: "Org Admin",
  agent_owner: "Agent Owner",
  hr_reviewer: "HR Reviewer",
  approver: "Approver",
  auditor: "Read-Only Auditor",
};

export function hasCapability(role: string | null | undefined, cap: ApasCapability): boolean {
  if (!role) return false;
  const caps = ROLE_CAPABILITIES[role as ApasRole];
  return Array.isArray(caps) && caps.includes(cap);
}

export function getRoleLabel(role: string | null | undefined): string {
  if (!role) return "Member";
  return ROLE_LABELS[role] ?? role;
}
