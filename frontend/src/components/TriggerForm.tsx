import { useEffect, useMemo, useState } from "react";
import type { JsonSchemaProperty, Workflow } from "../types";

interface Field {
  name: string;
  label: string;
  description?: string;
  enumValues?: string[];
  required: boolean;
  multiline: boolean;
  placeholder: string;
  initial: string;
}

type Definitions = Record<string, JsonSchemaProperty>;

/**
 * Resolve `$ref: "#/$defs/Tone"`, which is what pydantic emits for an Enum-typed
 * field. Without this, an enum declared as `class Tone(str, Enum)` rather than
 * `Literal[...]` would silently render as a free-text box.
 */
function deref(property: JsonSchemaProperty, defs: Definitions): JsonSchemaProperty {
  const ref = property.$ref ?? property.allOf?.[0]?.$ref;
  if (!ref) return property;
  const target = defs[ref.split("/").pop() ?? ""];
  if (!target) return property;

  const own = { ...property };
  delete own.$ref;
  delete own.allOf;
  // The field's own keys win: pydantic leaves `default` and `description` on the
  // property and puts `title`, `type` and `enum` on the definition.
  return { ...target, ...own };
}

/** Flatten `anyOf: [X, {type: null}]`, which is how pydantic emits optionals. */
function unwrap(property: JsonSchemaProperty, defs: Definitions): JsonSchemaProperty {
  const resolved = deref(property, defs);
  if (!resolved.anyOf) return resolved;
  const concrete = resolved.anyOf
    .map((branch) => deref(branch, defs))
    .find((branch) => branch.type !== "null");
  // Outer keys last so the field's own title and default survive the flattening.
  return { ...(concrete ?? {}), ...resolved };
}

/**
 * Builds the form from the workflow's JSON Schema rather than a hardcoded list
 * of fields, so a new workflow type shows up here with no frontend change.
 */
function toFields(workflow: Workflow, prefill: Record<string, unknown>): Field[] {
  const schema = workflow.input_schema;
  const required = new Set(schema.required ?? []);
  const defs = schema.$defs ?? {};
  return Object.entries(schema.properties ?? {}).map(([name, raw]) => {
    const property = unwrap(raw, defs);
    const fallback = property.default ?? property.enum?.[0] ?? "";
    const value = prefill[name] ?? fallback;
    return {
      name,
      label: property.title ?? name,
      description: property.description,
      enumValues: property.enum,
      required: required.has(name),
      multiline: (property.maxLength ?? 0) > 200,
      placeholder: property.examples?.[0] ?? "",
      initial: value === null || value === undefined ? "" : String(value),
    };
  });
}

interface Props {
  workflows: Workflow[];
  /** Set when adding a version to an existing asset; locks the workflow type. */
  targetAsset?: { id: string; name: string; workflowSlug: string } | null;
  prefill?: Record<string, unknown>;
  busy: boolean;
  error?: string | null;
  onSubmit: (workflowSlug: string, inputs: Record<string, unknown>) => void;
  onCancelTarget?: () => void;
}

export function TriggerForm({
  workflows,
  targetAsset,
  prefill = {},
  busy,
  error,
  onSubmit,
  onCancelTarget,
}: Props) {
  const [slug, setSlug] = useState(workflows[0]?.slug ?? "");
  const [values, setValues] = useState<Record<string, string>>({});

  const lockedSlug = targetAsset?.workflowSlug;
  const activeSlug = lockedSlug ?? slug;
  const workflow = workflows.find((candidate) => candidate.slug === activeSlug) ?? workflows[0];

  // Keyed on the serialised prefill so a re-render with an equivalent object
  // does not rebuild the fields and wipe what the user is typing.
  const prefillKey = JSON.stringify(prefill);
  const fields = useMemo(
    () => (workflow ? toFields(workflow, JSON.parse(prefillKey)) : []),
    [workflow?.slug, prefillKey],
  );

  useEffect(() => {
    setValues(Object.fromEntries(fields.map((field) => [field.name, field.initial])));
  }, [fields]);

  if (!workflow) return <p className="muted">No workflows registered.</p>;

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    const inputs: Record<string, unknown> = {};
    for (const field of fields) {
      const value = values[field.name] ?? "";
      // Omit blank optionals so the backend applies its own defaults.
      if (value === "" && !field.required) continue;
      inputs[field.name] = value;
    }
    onSubmit(workflow.slug, inputs);
  };

  return (
    <form className="card" onSubmit={submit}>
      <header className="card-header">
        <h2>{targetAsset ? "New version" : "Generate an asset"}</h2>
        {targetAsset && (
          <button type="button" className="link" onClick={onCancelTarget}>
            Start fresh instead
          </button>
        )}
      </header>

      {targetAsset ? (
        <p className="muted">
          Adding a version to <strong>{targetAsset.name}</strong> using{" "}
          <strong>{workflow.name}</strong>. Tweak the inputs below.
        </p>
      ) : (
        <label className="field">
          <span>Action</span>
          <select value={activeSlug} onChange={(event) => setSlug(event.target.value)}>
            {workflows.map((option) => (
              <option key={option.slug} value={option.slug}>
                {option.name}
              </option>
            ))}
          </select>
          <small className="muted">{workflow.description}</small>
        </label>
      )}

      {fields.map((field) => (
        <label className="field" key={field.name}>
          <span>
            {field.label}
            {field.required && <em className="req"> *</em>}
          </span>
          {field.enumValues ? (
            <select
              value={values[field.name] ?? ""}
              onChange={(event) =>
                setValues((current) => ({ ...current, [field.name]: event.target.value }))
              }
            >
              {field.enumValues.map((option) => (
                <option key={option} value={option}>
                  {option}
                </option>
              ))}
            </select>
          ) : field.multiline ? (
            <textarea
              rows={3}
              value={values[field.name] ?? ""}
              placeholder={field.placeholder}
              onChange={(event) =>
                setValues((current) => ({ ...current, [field.name]: event.target.value }))
              }
            />
          ) : (
            <input
              value={values[field.name] ?? ""}
              placeholder={field.placeholder}
              onChange={(event) =>
                setValues((current) => ({ ...current, [field.name]: event.target.value }))
              }
            />
          )}
          {field.description && <small className="muted">{field.description}</small>}
        </label>
      ))}

      {error && <p className="error">{error}</p>}

      <button type="submit" className="primary" disabled={busy}>
        {busy ? "Running..." : targetAsset ? "Generate new version" : "Generate"}
      </button>
    </form>
  );
}
