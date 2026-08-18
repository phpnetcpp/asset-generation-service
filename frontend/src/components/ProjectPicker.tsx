import type { Project } from "../types";

interface Props {
  projects: Project[];
  selectedId: string | null;
  onSelect: (projectId: string) => void;
}

export function ProjectPicker({ projects, selectedId, onSelect }: Props) {
  return (
    <label className="field">
      <span>Project</span>
      <select value={selectedId ?? ""} onChange={(event) => onSelect(event.target.value)}>
        {projects.map((project) => (
          <option key={project.id} value={project.id}>
            {project.name} ({project.asset_count})
          </option>
        ))}
      </select>
    </label>
  );
}
