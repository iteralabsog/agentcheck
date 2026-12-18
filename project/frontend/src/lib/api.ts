import type {
  CampaignEvent,
  CampaignResult,
  Finding,
  RepairTask,
  VerificationResult,
} from "../types/contracts";

export interface HealthResponse {
  status: string;
  service: string;
  mock: boolean;
  intelligence_mode: string;
  target_mode: string;
  repair_mode: string;
  max_parallel_tests: number;
  max_repair_attempts: number;
  repair_provider?: string;
  repair_provider_available?: boolean;
  database_mode?: string;
  ai_execution_mode?: string;
  grok_state?: string;
  demo_target_url?: string | null;
  demo_source_path?: string | null;
}

export type GrokState =
  | "not_installed"
  | "installed"
  | "auth_required"
  | "authenticated"
  | "auth_unknown"
  | "ready"
  | "usage_limit"
  | "execution_failed"
  | "disabled";

export interface HarnessActiveRun {
  run_id: string;
  role: string;
  permissions: string;
  label?: string | null;
  state: "queued" | "running" | string;
  started_at: string;
  elapsed_ms: number;
  last_activity?: string | null;
  events?: number;
}

export interface HarnessRecentRun {
  run_id: string;
  role?: string | null;
  permissions?: string | null;
  label?: string | null;
  success?: boolean | null;
  error?: string | null;
  error_kind?: string | null;
  duration_ms?: number | null;
  finished_at?: string | null;
  real_execution?: boolean;
}

export interface HarnessActivity {
  active?: HarnessActiveRun[];
  recent?: HarnessRecentRun[];
  last_error?: HarnessRecentRun | null;
  usage_limited_at?: string | null;
  totals?: { runs?: number; succeeded?: number; failed?: number };
}

export interface HarnessStatus {
  execution_mode: string;
  state: GrokState | string;
  binary_found: boolean;
  version?: string | null;
  detail: string;
  instructions?: string[];
  checked_at?: string | null;
  check_kind?: string;
  max_concurrent?: number;
  timeout_s?: number;
  output_format?: string;
  api_key_required?: boolean;
  activity?: HarnessActivity;
}

export interface HarnessCheckResponse {
  check: {
    state: string;
    detail: string;
    instructions?: string[];
    checked_at?: string | null;
    check_kind?: string;
  };
  status: HarnessStatus;
}

export interface TargetCreate {
  name: string;
  base_url?: string;
  description?: string;
  control_url?: string;
  requirements: string[];
  modes: string[];
  authorized_source_path?: string | null;
}

export interface TargetView {
  target_id: string;
  name: string;
  base_url: string;
  description?: string;
  control_url?: string | null;
  requirements: string[];
  modes: string[];
  authorized_source_path: string | null;
  mock: boolean;
  available_modes?: string[];
  repair_eligible?: boolean;
}

export interface CampaignCreate {
  target_id?: string;
  requirements?: string[];
  modes?: string[];
  time_budget_s?: number;
  max_parallel?: number;
  authorized_source_path?: string | null;
}

export interface CampaignResponse {
  campaign_id: string;
  target_id: string;
  status: "running" | "finished" | "cancelled" | "error";
  mock: boolean;
  intelligence_mode: string;
  target_mode: string;
  repair_mode: string;
  base_url: string;
  time_budget_s: number;
  max_parallel: number;
  result: CampaignResult | null;
  error: string | null;
}

export interface RepairDetail {
  repair_id: string;
  finding_id: string;
  campaign_id?: string | null;
  status: "not_implemented" | "disabled" | "blocked" | "failed" | "succeeded";
  provider?: string;
  attempt?: number;
  max_attempts?: number;
  diff_ref?: string | null;
  summary?: string;
  error?: string | null;
  candidate_url?: string | null;
  baseline_url?: string | null;
  task?: RepairTask | null;
  verification?: VerificationResult | null;
  /** Optional: independent re-test confirmed the fix (not just "patch produced"). */
  verified?: boolean | null;
  verdict?: string | null;
  attempts?: number | unknown[] | null;
}

export interface RepairDiffResponse {
  repair_id: string;
  diff: string;
  files_changed: string[];
  empty: boolean;
}

export interface LedgerTransaction {
  transaction_id: string;
  order_id: string;
  amount_cents: number;
}

export interface LedgerResponse {
  case_id: string;
  mock?: boolean;
  transactions: LedgerTransaction[];
}

export interface VerifyRepairRequest {
  suite_id?: string | null;
  baseline_url?: string;
  candidate_url?: string;
}

async function readError(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as {
      detail?: unknown;
      error?: unknown;
      summary?: unknown;
    };
    if (typeof body.detail === "string" && body.detail.trim()) {
      return body.detail;
    }
    if (typeof body.error === "string" && body.error.trim()) {
      return body.error;
    }
    if (typeof body.summary === "string" && body.summary.trim()) {
      return body.summary;
    }
  } catch {
    // Response body was not valid JSON.
  }
  return `Anfrage fehlgeschlagen (${response.status}).`;
}

export async function fetchHealth(): Promise<HealthResponse> {
  const response = await fetch("/health", { headers: { accept: "application/json" } });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<HealthResponse>;
}

export async function listTargets(): Promise<TargetView[]> {
  const response = await fetch("/api/targets", { headers: { accept: "application/json" } });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<TargetView[]>;
}

export async function createTarget(payload: TargetCreate): Promise<TargetView> {
  const body: Record<string, unknown> = {
    name: payload.name,
    requirements: payload.requirements,
    modes: payload.modes,
  };
  if (payload.base_url && payload.base_url.trim()) {
    body.base_url = payload.base_url.trim();
  }
  if (payload.description && payload.description.trim()) {
    body.description = payload.description.trim();
  }
  if (payload.control_url && payload.control_url.trim()) {
    body.control_url = payload.control_url.trim();
  }
  if (payload.authorized_source_path && payload.authorized_source_path.trim()) {
    body.authorized_source_path = payload.authorized_source_path.trim();
  }

  const response = await fetch("/api/targets", {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<TargetView>;
}

export async function startCampaign(payload: CampaignCreate = {}): Promise<CampaignResponse> {
  const body: Record<string, unknown> = {};
  if (payload.target_id) {
    body.target_id = payload.target_id;
  }
  if (payload.requirements && payload.requirements.length > 0) {
    body.requirements = payload.requirements;
  }
  if (payload.modes && payload.modes.length > 0) {
    body.modes = payload.modes;
  }
  if (typeof payload.time_budget_s === "number") {
    body.time_budget_s = payload.time_budget_s;
  }
  if (typeof payload.max_parallel === "number") {
    body.max_parallel = payload.max_parallel;
  }
  if (payload.authorized_source_path !== undefined) {
    body.authorized_source_path = payload.authorized_source_path;
  }

  const response = await fetch("/api/campaigns", {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<CampaignResponse>;
}

export async function cancelCampaign(campaignId: string): Promise<CampaignResponse> {
  const response = await fetch(`/api/campaigns/${campaignId}/cancel`, { method: "POST" });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<CampaignResponse>;
}

export async function fetchCampaign(campaignId: string): Promise<CampaignResponse> {
  const response = await fetch(`/api/campaigns/${campaignId}`, {
    headers: { accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<CampaignResponse>;
}

export async function fetchCampaignFindings(campaignId: string): Promise<Finding[]> {
  const response = await fetch(`/api/campaigns/${campaignId}/findings`, {
    headers: { accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<Finding[]>;
}

export async function fetchCampaignEvents(campaignId: string): Promise<CampaignEvent[]> {
  const response = await fetch(`/api/campaigns/${campaignId}/events?view=json`, {
    headers: { accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<CampaignEvent[]>;
}

export async function fetchTargetLedger(
  targetId: string,
  caseId: string,
): Promise<LedgerResponse> {
  const response = await fetch(
    `/api/targets/${encodeURIComponent(targetId)}/ledger/${encodeURIComponent(caseId)}`,
    { headers: { accept: "application/json" } },
  );
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<LedgerResponse>;
}

export async function prepareRepair(findingId: string): Promise<RepairTask> {
  const response = await fetch(`/api/repairs/prepare/${encodeURIComponent(findingId)}`, {
    method: "POST",
    headers: { accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<RepairTask>;
}

export async function createRepair(
  task: RepairTask,
  campaignId?: string,
): Promise<RepairDetail> {
  const query = campaignId ? `?campaign_id=${encodeURIComponent(campaignId)}` : "";
  const response = await fetch(`/api/repairs${query}`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify(task),
  });

  if (response.status === 501) {
    const body = (await response.json().catch(() => ({}))) as {
      detail?: string;
      status?: string;
    };
    return {
      repair_id: task.repair_id,
      finding_id: task.finding_id,
      campaign_id: campaignId ?? null,
      status: "not_implemented",
      summary: body.detail ?? "Reparatur-Endpunkt ist nicht implementiert (HTTP 501).",
      error: body.detail ?? null,
      task,
    };
  }

  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<RepairDetail>;
}

export async function fetchRepair(repairId: string): Promise<RepairDetail> {
  const response = await fetch(`/api/repairs/${encodeURIComponent(repairId)}`, {
    headers: { accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<RepairDetail>;
}

export async function fetchRepairDiff(repairId: string): Promise<RepairDiffResponse> {
  const response = await fetch(`/api/repairs/${encodeURIComponent(repairId)}/diff`, {
    headers: { accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<RepairDiffResponse>;
}

export async function verifyRepair(
  repairId: string,
  body?: VerifyRepairRequest,
): Promise<VerificationResult> {
  const response = await fetch(`/api/repairs/${encodeURIComponent(repairId)}/verify`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify(body ?? {}),
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  const data = (await response.json()) as VerificationResult | { verification?: VerificationResult };
  if ("verdict" in data) {
    return data;
  }
  if (data.verification) {
    return data.verification;
  }
  throw new Error("Verifikationsantwort enthält kein Urteil.");
}

/** Detection only: never sends a model request (not billable). */
export async function fetchHarnessStatus(): Promise<HarnessStatus> {
  const response = await fetch("/api/harness/status", { headers: { accept: "application/json" } });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<HarnessStatus>;
}

/** User-triggered only: sends one minimal real Grok request (may consume usage). */
export async function runHarnessCheck(): Promise<HarnessCheckResponse> {
  const response = await fetch("/api/harness/check", {
    method: "POST",
    headers: { accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<HarnessCheckResponse>;
}

// ---------------------------------------------------------------------------
// Agent upload & analysis (own agents uploaded as ZIP or folder)
// ---------------------------------------------------------------------------

export interface AgentUploadResponse {
  agent_id: string;
  name: string;
  file_count: number;
  total_bytes: number;
  source_path: string;
}

export interface AgentUploadFile {
  path: string;
  data_base64: string;
}

export interface EnvVar {
  name: string;
  purpose: string;
  secret: boolean;
  required: boolean;
  dummy_value: string;
}

export type InputChannelKind =
  | "chat_message"
  | "http_request"
  | "function_args"
  | "cli_args"
  | "stdin"
  | "file"
  | "env_var"
  | "tool_result"
  | "webhook_event"
  | "form_field"
  | "other";

export interface InputChannel {
  name: string;
  kind: InputChannelKind;
  description: string;
  required: boolean;
  example: string;
  simulatable: boolean;
  how_to_simulate: string;
}

export interface Invocation {
  kind: "http" | "python_function" | "cli";
  start_command: string[] | null;
  port_env: string | null;
  health_path: string | null;
  method: string;
  path: string;
  request_template: unknown;
  response_path: string | null;
  python_module: string | null;
  python_function: string | null;
  call_style: "message" | "kwargs" | "messages_list";
  cli_command: string[] | null;
  use_stdin: boolean;
}

export interface AgentProfile {
  agent_id: string;
  name: string;
  summary: string;
  language: string;
  framework: string;
  invocation: Invocation;
  inputs: InputChannel[];
  env_vars: EnvVar[];
  external_dependencies: string[];
  capabilities: string[];
  risks: string[];
  install_requirements: boolean;
  analysis_engine: "grok_cli" | "heuristic";
  warnings: string[];
}

export interface AgentTargetCreate {
  name?: string;
  env: Record<string, string>;
  requirements: string[];
  modes: string[];
}

export async function uploadAgentZip(file: File): Promise<AgentUploadResponse> {
  const response = await fetch("/api/agents/upload", {
    method: "POST",
    headers: {
      "content-type": "application/zip",
      "x-filename": file.name,
      accept: "application/json",
    },
    body: file,
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<AgentUploadResponse>;
}

export async function uploadAgentFolder(
  name: string,
  files: AgentUploadFile[],
): Promise<AgentUploadResponse> {
  const response = await fetch("/api/agents/upload", {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify({ name, files }),
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<AgentUploadResponse>;
}

export async function analyzeAgent(agentId: string): Promise<AgentProfile> {
  const response = await fetch(`/api/agents/${encodeURIComponent(agentId)}/analyze`, {
    method: "POST",
    headers: { accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<AgentProfile>;
}

export async function createAgentTarget(
  agentId: string,
  payload: AgentTargetCreate,
): Promise<TargetView> {
  const response = await fetch(`/api/agents/${encodeURIComponent(agentId)}/target`, {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    throw new Error(await readError(response));
  }
  return response.json() as Promise<TargetView>;
}
