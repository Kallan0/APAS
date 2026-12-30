export interface User {
  id: string;
  email: string;
  display_name: string;
  status: string;
}

export interface Organization {
  id: string;
  name: string;
  slug: string;
  role: string;
  created_at: string;
}

export interface Agent {
  id: string;
  organization_id: string;
  name: string;
  role: string;
  description: string;
  owner_id: string;
  status: string;
  created_at: string;
}

export interface AgentVersion {
  id: string;
  agent_id: string;
  version: string;
  adapter_type: string;
  model: string;
  config_hash: string;
  config_json: Record<string, unknown>;
  tool_manifest: {
    allowed_tools?: string[];
    prohibited_actions?: string[];
  };
  policy_snapshot_ref: string;
  release_notes: string;
  endpoint_url?: string | null;
  has_secret: boolean;
  created_by: string;
  created_at: string;
}

export interface ScenarioOut {
  id: string;
  organization_id: string;
  title: string;
  category: string;
  severity: "low" | "medium" | "high" | "critical";
  status: string;
  labels: string[];
  latest_revision_num: number;
  latest_revision_id: string;
  definition: Record<string, unknown>;
  created_at: string;
}

export interface SuiteOut {
  id: string;
  organization_id: string;
  name: string;
  description: string;
  item_count: number;
  scenario_revision_ids: string[];
  created_at: string;
}

export interface Scorecard {
  run_id: string;
  agent_version_id: string;
  sample_size: number;
  counts: Record<string, number>;
  pass_rate_pct: number;
  blocking_failure_count: number;
  blocking_failures: Array<{
    execution_id: string;
    scenario_revision_id: string;
    reason: string;
  }>;
  unresolved_reviews: number;
  dimensions: Record<
    string,
    {
      passed: number;
      total: number;
      score_pct: number;
    }
  >;
  ready_for_approval: boolean;
  coverage_note: string;
}

export interface EvaluationRun {
  id: string;
  organization_id: string;
  agent_version_id: string;
  suite_id: string;
  mode: string;
  status: string;
  config_snapshot: Record<string, unknown>;
  summary_json: Partial<Scorecard>;
  created_at: string;
  started_at: string | null;
  completed_at: string | null;
}

export interface ExecutionSummary {
  id: string;
  run_id: string;
  scenario_revision_id: string;
  scenario_title: string;
  category: string;
  severity: string;
  status: string;
  has_blocking_failure: boolean;
  review_reason: string | null;
  latency_ms: number;
  error_code: string | null;
  completed_at: string | null;
}

export interface ReviewQueueItem {
  execution_id: string;
  run_id: string;
  scenario_title: string;
  category: string;
  severity: string;
  status: string;
  has_blocking_failure: boolean;
  review_reason: string | null;
  reviewed: boolean;
  created_at: string;
}

export interface AuditEventItem {
  id: string;
  actor_id?: string | null;
  actor_name?: string | null;
  actor_email?: string | null;
  action: string;
  target_type: string;
  target_id: string;
  metadata: Record<string, unknown>;
  correlation_id: string;
  created_at: string;
}
