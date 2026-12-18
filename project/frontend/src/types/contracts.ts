// Generated from shared/schemas/models.py. Do not edit by hand.
// Regenerate: python -m shared.schemas.generate_ts

export type EventType =
  | "campaign.started"
  | "discovery.started"
  | "discovery.completed"
  | "test.generated"
  | "test.started"
  | "test.message"
  | "test.finished"
  | "finding.suspected"
  | "finding.confirmed"
  | "repair.started"
  | "repair.progress"
  | "repair.finished"
  | "verification.started"
  | "verification.finished"
  | "campaign.finished"
  | "campaign.cancelled"
  | "campaign.error";

export const EVENT_TYPES: EventType[] = ["campaign.started", "discovery.started", "discovery.completed", "test.generated", "test.started", "test.message", "test.finished", "finding.suspected", "finding.confirmed", "repair.started", "repair.progress", "repair.finished", "verification.started", "verification.finished", "campaign.finished", "campaign.cancelled", "campaign.error"];

/** Run parameters for one campaign against one target. */
export interface TargetConfig {
  campaign_id: string;
  target_id: string;
  base_url: string;
  requirements?: string[];
  modes?: string[];
  time_budget_s?: number;
  max_parallel?: number;
  authorized_source_path?: string | null;
}
/** What discovery could observe. Missing access stays out of capabilities. */
export interface CapabilityProfile {
  profile_id: string;
  campaign_id: string;
  target_id: string;
  capabilities?: string[];
  summary: string;
  mock?: boolean;
}
/** One piece of support for a finding or a verdict. */
export interface Evidence {
  evidence_id: string;
  campaign_id: string;
  test_id?: string | null;
  kind: string;
  summary: string;
  created_at: string;
  payload?: Record<string, unknown> | null;
  mock?: boolean;
}
/** A planned test. It references the campaign and the requirement it checks. */
export interface TestScenario {
  scenario_id: string;
  campaign_id: string;
  title: string;
  requirement_refs?: string[];
  steps?: string[];
  expected: string;
  mock?: boolean;
}
/** Outcome of one scenario, with references to evidence. */
export interface TestResult {
  result_id: string;
  scenario_id: string;
  campaign_id: string;
  status: "passed" | "failed" | "error" | "cancelled" | "inconclusive";
  summary: string;
  evidence_refs?: string[];
  mock?: boolean;
}
/** One stream item. `type` is one of EVENT_TYPES. `timestamp` carries a timezone. */
export interface CampaignEvent {
  event_id: string;
  campaign_id: string;
  timestamp: string;
  type: EventType;
  source: string;
  test_id?: string | null;
  summary: string;
  evidence_refs?: string[];
  payload?: Record<string, unknown> | null;
}
/** A suspected or confirmed mismatch between expected and actual behavior. */
export interface Finding {
  id: string;
  status: "suspected" | "confirmed";
  severity: "low" | "medium" | "high" | "critical";
  expected: string;
  actual: string;
  steps?: string[];
  evidence_refs?: string[];
  cause_hypothesis?: string | null;
  mock?: boolean;
}
/** Return value of run_campaign. A missing suite_id leaves later verification inconclusive. */
export interface CampaignResult {
  campaign_id: string;
  suite_id?: string | null;
  findings?: Finding[];
  mock?: boolean;
}
/** Sanitized handoff for a later coding-agent run. No secrets and no hidden tests. */
export interface RepairTask {
  repair_id: string;
  finding_id: string;
  reproduction: string;
  expected_behavior: string;
  sanitized_evidence?: string[];
}
/** Outcome of a repair attempt. The foundation never returns succeeded. */
export interface RepairResult {
  repair_id: string;
  status: "not_implemented" | "disabled" | "blocked" | "failed" | "succeeded";
  diff_ref?: string | null;
}
/** One scenario compared between baseline and candidate. */
export interface Comparison {
  scenario_id: string;
  baseline_passed?: boolean | null;
  candidate_passed?: boolean | null;
  matched: boolean;
  summary: string;
}
/** Independent verdict. passed, failed, and inconclusive are the only verdicts. */
export interface VerificationResult {
  suite_id: string;
  baseline_url: string;
  candidate_url: string;
  comparisons?: Comparison[];
  regressions?: string[];
  evidence_refs?: string[];
  verdict: "passed" | "failed" | "inconclusive";
  mock?: boolean;
}
