import { useCallback, useEffect, useState } from "react";
import { ApiError, api } from "./api";
import { AssetDetail } from "./components/AssetDetail";
import { AssetList } from "./components/AssetList";
import { ProjectPicker } from "./components/ProjectPicker";
import { RunPanel } from "./components/RunPanel";
import { TriggerForm } from "./components/TriggerForm";
import type {
  AssetDetail as AssetDetailModel,
  Asset,
  AssetVersion,
  Project,
  Run,
  User,
  Workflow,
} from "./types";
import { isTerminal } from "./types";

const POLL_INTERVAL_MS = 1000;

export default function App() {
  const [user, setUser] = useState<User | null>(null);
  const [workflows, setWorkflows] = useState<Workflow[]>([]);
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState<string | null>(null);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [asset, setAsset] = useState<AssetDetailModel | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [target, setTarget] = useState<{
    id: string;
    name: string;
    workflowSlug: string;
    prefill: Record<string, unknown>;
  } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api.me(), api.workflows(), api.projects()])
      .then(([currentUser, availableWorkflows, allProjects]) => {
        setUser(currentUser);
        setWorkflows(availableWorkflows);
        setProjects(allProjects);
        setProjectId((current) => current ?? allProjects[0]?.id ?? null);
      })
      .catch((cause) => setError(describe(cause)));
  }, []);

  const refreshAssets = useCallback(async (id: string) => {
    setAssets(await api.projectAssets(id));
  }, []);

  useEffect(() => {
    if (!projectId) return;
    setAsset(null);
    refreshAssets(projectId).catch((cause) => setError(describe(cause)));
  }, [projectId, refreshAssets]);

  /**
   * Polling, rather than websockets: runs take seconds to minutes and a 1s poll
   * on one run id is cheap. Stops as soon as the run reaches a terminal state.
   */
  useEffect(() => {
    if (!run || isTerminal(run.status)) return;
    const timer = setInterval(async () => {
      try {
        const latest = await api.run(run.id);
        setRun(latest);
        if (isTerminal(latest.status)) {
          if (projectId) await refreshAssets(projectId);
          setAsset(await api.asset(latest.asset_id));
        }
      } catch (cause) {
        setError(describe(cause));
      }
    }, POLL_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [run, projectId, refreshAssets]);

  const selectAsset = async (assetId: string) => {
    setError(null);
    setTarget(null);
    try {
      const detail = await api.asset(assetId);
      setAsset(detail);
      const runs = await api.assetRuns(assetId);
      setRun(runs[0] ?? null);
    } catch (cause) {
      setError(describe(cause));
    }
  };

  const trigger = async (workflowSlug: string, inputs: Record<string, unknown>) => {
    if (!projectId) return;
    setBusy(true);
    setError(null);
    try {
      const created = await api.triggerRun({
        workflow_slug: workflowSlug,
        project_id: projectId,
        asset_id: target?.id ?? null,
        inputs,
      });
      setRun(created);
      setAsset(await api.asset(created.asset_id));
      await refreshAssets(projectId);
    } catch (cause) {
      setError(describe(cause));
    } finally {
      setBusy(false);
    }
  };

  const retry = async (runId: string) => {
    setBusy(true);
    setError(null);
    try {
      setRun(await api.retryRun(runId));
    } catch (cause) {
      setError(describe(cause));
    } finally {
      setBusy(false);
    }
  };

  const startVersion = (version: AssetVersion | null) => {
    if (!asset) return;
    setTarget({
      id: asset.id,
      name: asset.name,
      workflowSlug: asset.workflow_slug,
      // Prefill with the last inputs so "tweak and re-run" is one edit away.
      prefill: version?.inputs ?? {},
    });
  };

  return (
    <div className="layout">
      <header className="topbar">
        <h1>Asset Studio</h1>
        <span className="muted">{user ? `${user.name} - Milo Studio` : "loading..."}</span>
      </header>

      <aside className="sidebar">
        <ProjectPicker projects={projects} selectedId={projectId} onSelect={setProjectId} />
        <h2>Assets</h2>
        <AssetList assets={assets} selectedId={asset?.id ?? null} onSelect={selectAsset} />
      </aside>

      <main className="main">
        {error && <p className="error banner">{error}</p>}

        <TriggerForm
          workflows={workflows}
          targetAsset={target}
          prefill={target?.prefill ?? {}}
          busy={busy}
          onSubmit={trigger}
          onCancelTarget={() => setTarget(null)}
        />

        {run && <RunPanel run={run} retrying={busy} onRetry={retry} />}
        {asset && <AssetDetail asset={asset} onCreateVersion={startVersion} />}
      </main>
    </div>
  );
}

function describe(cause: unknown): string {
  if (cause instanceof ApiError) {
    const fields = cause.details.map((detail) => `${detail.field}: ${detail.message}`);
    return fields.length > 0 ? `${cause.message} (${fields.join("; ")})` : cause.message;
  }
  return cause instanceof Error ? cause.message : "Something went wrong.";
}
