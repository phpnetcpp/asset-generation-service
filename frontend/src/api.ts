import type { Asset, AssetDetail, Project, Run, User, Workflow } from "./types";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly details: { field: string; message: string }[] = [],
  ) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: init?.body ? { "Content-Type": "application/json" } : undefined,
  });

  if (!response.ok) {
    // The backend returns {code, message, details} for every handled error.
    const body = await response.json().catch(() => null);
    throw new ApiError(
      body?.message ?? `Request failed with ${response.status}`,
      response.status,
      body?.details ?? [],
    );
  }
  return (await response.json()) as T;
}

export interface TriggerRunPayload {
  workflow_slug: string;
  project_id: string;
  asset_id?: string | null;
  inputs: Record<string, unknown>;
}

export const api = {
  me: () => request<User>("/me"),
  workflows: () => request<Workflow[]>("/workflows"),
  projects: () => request<Project[]>("/projects"),
  projectAssets: (projectId: string) => request<Asset[]>(`/projects/${projectId}/assets`),
  asset: (assetId: string) => request<AssetDetail>(`/assets/${assetId}`),
  assetRuns: (assetId: string) => request<Run[]>(`/assets/${assetId}/runs`),
  run: (runId: string) => request<Run>(`/runs/${runId}`),
  triggerRun: (payload: TriggerRunPayload) =>
    request<Run>("/runs", { method: "POST", body: JSON.stringify(payload) }),
  // No body: the inputs already live on the run, so a retry cannot lose them.
  retryRun: (runId: string) => request<Run>(`/runs/${runId}/retry`, { method: "POST" }),
};
