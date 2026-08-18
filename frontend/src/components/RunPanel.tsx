import type { Run } from "../types";

interface Props {
  run: Run;
  retrying: boolean;
  onRetry: (runId: string) => void;
}

const formatCost = (usd: number) => `$${usd.toFixed(4)}`;
const formatLatency = (ms: number | null) => (ms === null ? "-" : `${(ms / 1000).toFixed(1)}s`);

export function RunPanel({ run, retrying, onRetry }: Props) {
  const failed = run.status === "failed";
  const lastError = [...run.attempts].reverse().find((attempt) => attempt.error)?.error;

  return (
    <section className="card">
      <header className="card-header">
        <h2>
          Run <span className={`badge status-${run.status}`}>{run.status}</span>
        </h2>
        <span className="muted">
          {run.attempt_count} attempt{run.attempt_count === 1 ? "" : "s"} &middot;{" "}
          {formatCost(run.total_cost_usd)} &middot; {formatLatency(run.total_latency_ms)}
        </span>
      </header>

      {failed && (
        <div className="failure">
          <p className="error">{lastError}</p>
          <button
            type="button"
            className="primary"
            disabled={retrying}
            onClick={() => onRetry(run.id)}
          >
            {retrying ? "Retrying..." : "Retry with the same inputs"}
          </button>
        </div>
      )}

      <table className="attempts">
        <thead>
          <tr>
            <th>#</th>
            <th>Status</th>
            <th>Latency</th>
            <th>Cost</th>
            <th>Error</th>
          </tr>
        </thead>
        <tbody>
          {run.attempts.map((attempt) => (
            <tr key={attempt.attempt_number}>
              <td>{attempt.attempt_number}</td>
              <td>
                <span className={`badge status-${attempt.status}`}>{attempt.status}</span>
              </td>
              <td>{formatLatency(attempt.latency_ms)}</td>
              <td>{formatCost(attempt.cost_usd)}</td>
              <td className="error-cell">{attempt.error ?? "-"}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <details>
        <summary>Inputs on this run</summary>
        <pre>{JSON.stringify(run.inputs, null, 2)}</pre>
      </details>
    </section>
  );
}
