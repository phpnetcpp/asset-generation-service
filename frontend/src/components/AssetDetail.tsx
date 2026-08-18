import { useEffect, useState } from "react";
import type { AssetDetail as AssetDetailModel, AssetVersion } from "../types";

interface Props {
  asset: AssetDetailModel;
  onCreateVersion: (version: AssetVersion | null) => void;
}

function VersionContent({ version }: { version: AssetVersion }) {
  const content = version.content;

  if (content.format === "image" && typeof content.data_uri === "string") {
    return (
      <figure className="preview">
        <img src={content.data_uri} alt={String(content.prompt_echo || "generated asset")} />
        <figcaption className="muted">
          {content.width}x{content.height}
        </figcaption>
      </figure>
    );
  }

  if (content.format === "markdown") {
    return (
      <article className="preview copy">
        <h3>{String(content.headline)}</h3>
        <p>{String(content.body)}</p>
        <p className="cta">{String(content.call_to_action)}</p>
      </article>
    );
  }

  // Unknown workflow output: show it rather than pretending we can render it.
  return <pre className="preview">{JSON.stringify(content, null, 2)}</pre>;
}

export function AssetDetail({ asset, onCreateVersion }: Props) {
  const [selectedVersion, setSelectedVersion] = useState<number | null>(
    asset.versions[0]?.version_number ?? null,
  );

  useEffect(() => {
    setSelectedVersion(asset.versions[0]?.version_number ?? null);
  }, [asset.id, asset.version_count]);

  const version =
    asset.versions.find((candidate) => candidate.version_number === selectedVersion) ?? null;

  return (
    <section className="card">
      <header className="card-header">
        <div>
          <h2>{asset.name}</h2>
          <span className="muted">
            {asset.workflow_slug} &middot; {asset.version_count} version
            {asset.version_count === 1 ? "" : "s"}
          </span>
        </div>
        <button type="button" className="primary" onClick={() => onCreateVersion(version)}>
          New version
        </button>
      </header>

      {asset.versions.length === 0 ? (
        <p className="muted">
          No content yet. The run that created this asset has not succeeded.
        </p>
      ) : (
        <>
          <div className="version-tabs">
            {asset.versions.map((candidate) => (
              <button
                type="button"
                key={candidate.id}
                className={
                  candidate.version_number === selectedVersion ? "chip selected" : "chip"
                }
                onClick={() => setSelectedVersion(candidate.version_number)}
              >
                v{candidate.version_number}
              </button>
            ))}
          </div>

          {version && (
            <>
              <VersionContent version={version} />
              <details>
                <summary>Inputs that produced v{version.version_number}</summary>
                <pre>{JSON.stringify(version.inputs, null, 2)}</pre>
              </details>
            </>
          )}
        </>
      )}
    </section>
  );
}
