import type { Asset } from "../types";

interface Props {
  assets: Asset[];
  selectedId: string | null;
  onSelect: (assetId: string) => void;
}

export function AssetList({ assets, selectedId, onSelect }: Props) {
  if (assets.length === 0) {
    return <p className="muted">No assets yet. Generate one to get started.</p>;
  }

  return (
    <ul className="asset-list">
      {assets.map((asset) => (
        <li key={asset.id}>
          <button
            type="button"
            className={asset.id === selectedId ? "asset selected" : "asset"}
            onClick={() => onSelect(asset.id)}
          >
            <span className="asset-name">{asset.name}</span>
            <span className="asset-meta">
              <span className={`badge kind-${asset.kind}`}>{asset.kind}</span>
              {asset.version_count > 0 ? (
                <span className="muted">v{asset.latest_version_number}</span>
              ) : (
                <span className={`badge status-${asset.latest_run_status ?? "queued"}`}>
                  {asset.latest_run_status === "failed" ? "failed" : "generating"}
                </span>
              )}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}
