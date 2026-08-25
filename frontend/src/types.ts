export type RunStatus = "queued" | "running" | "succeeded" | "failed";
export type AssetKind = "text" | "image";

export interface User {
  id: string;
  name: string;
  email: string;
  org_id: string;
}

export interface Project {
  id: string;
  name: string;
  description: string | null;
  created_at: string;
  asset_count: number;
}

/** A single property from a workflow's input JSON Schema. */
export interface JsonSchemaProperty {
  type?: string;
  title?: string;
  description?: string;
  enum?: string[];
  default?: unknown;
  maxLength?: number;
  examples?: string[];
  anyOf?: JsonSchemaProperty[];
  // pydantic emits a reference into `$defs` for Enum-typed fields rather than
  // inlining them the way it does for `Literal`.
  $ref?: string;
  allOf?: JsonSchemaProperty[];
}

export interface JsonSchema {
  properties?: Record<string, JsonSchemaProperty>;
  required?: string[];
  $defs?: Record<string, JsonSchemaProperty>;
}

export interface Workflow {
  slug: string;
  name: string;
  description: string;
  kind: AssetKind;
  timeout_seconds: number;
  input_schema: JsonSchema;
}

export interface AssetVersion {
  id: string;
  version_number: number;
  run_id: string;
  content: Record<string, any>;
  created_at: string;
  inputs: Record<string, unknown>;
}

export interface Asset {
  id: string;
  project_id: string;
  name: string;
  kind: AssetKind;
  workflow_slug: string;
  created_at: string;
  updated_at: string;
  version_count: number;
  latest_version_number: number | null;
  latest_run_status: RunStatus | null;
}

export interface AssetDetail extends Asset {
  versions: AssetVersion[];
}

export interface RunAttempt {
  attempt_number: number;
  status: RunStatus;
  started_at: string | null;
  finished_at: string | null;
  latency_ms: number | null;
  cost_micro_usd: number | null;
  cost_usd: number;
  error: string | null;
}

export interface Run {
  id: string;
  workflow_slug: string;
  project_id: string;
  asset_id: string;
  inputs: Record<string, unknown>;
  status: RunStatus;
  attempt_count: number;
  total_cost_micro_usd: number;
  total_cost_usd: number;
  total_latency_ms: number;
  produced_version_id: string | null;
  created_at: string;
  updated_at: string;
  attempts: RunAttempt[];
}

export const isTerminal = (status: RunStatus): boolean =>
  status === "succeeded" || status === "failed";
