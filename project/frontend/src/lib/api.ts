import type { CampaignResult } from "../types/contracts";

export interface HealthResponse {
  status: string;
  service: string;
  mock: boolean;
  intelligence_mode: string;
  target_mode: string;
  repair_mode: string;
  max_parallel_tests: number;
  max_repair_attempts: number;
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

async function readError(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") {
      return body.detail;
    }
  } catch {
    // The body was not JSON.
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

export async function startCampaign(): Promise<CampaignResponse> {
  const response = await fetch("/api/campaigns", {
    method: "POST",
    headers: { "content-type": "application/json", accept: "application/json" },
    body: JSON.stringify({}),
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
