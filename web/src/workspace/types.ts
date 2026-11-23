import type { Artifact, Run } from "../api/api";

/**
 * What every canvas tab receives. A tab lives in its own file under `src/workspace/` and is listed once in `tabs.ts`;
 * filling a placeholder (Schematic, PCB, 3D, BOM) means editing only that tab's file.
 */
export interface TabProps {
  /** The run with its stages (`run.stages`), refreshed on every non-progress event. */
  run: Run;
  /**
   * Run-level artifacts from `GET /runs/{id}/artifacts`. Empty until the run ends (the platform records them when the
   * run is rendered); names are listed in docs/web.md ("Artifacts of a run").
   */
  artifacts: Artifact[];
}

export type TabId = "overview" | "schematic" | "pcb" | "3d" | "bom" | "report" | "files" | "log";

/** `.../artifacts/{name}` entry by exact name, if the run has it. */
export const findArtifact = (artifacts: Artifact[], name: string): Artifact | undefined => artifacts.find((a) => a.name === name);
