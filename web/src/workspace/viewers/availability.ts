import { TERMINAL_RUN, type Artifact, type Run } from "../../api/api";
import { demoNotice } from "../../api/transport";
import { findArtifact } from "../types";
import { stageState, waitingOn, type StageState } from "../stages";

export type Availability =
  | { kind: "ready"; artifact: Artifact; name: string }
  | { kind: "empty"; state: StageState; message: string; raw?: Artifact };

export interface AvailabilityInput {
  run: Run;
  artifacts: Artifact[];
  /** Artifact names that satisfy the viewer, first match wins. */
  wanted: string[];
  /** Stage names that produce them. */
  stages: string[];
  /** What the user is waiting for, e.g. "schematic". */
  label: string;
  /** Raw KiCad file to offer when the export is missing. */
  raw?: string;
}

/** What a viewer shows for this run: its artifact, or a precise reason there is none yet. */
export function availability({ run, artifacts, wanted, stages, label, raw }: AvailabilityInput): Availability {
  for (const name of wanted) {
    const artifact = findArtifact(artifacts, name);
    if (artifact) return { kind: "ready", artifact, name };
  }
  const rawArt = raw ? findArtifact(artifacts, raw) : undefined;
  const stage = waitingOn(run, stages);
  const st = stageState(run, ...stages);
  const ended = TERMINAL_RUN.has(run.status);
  if (!ended) {
    switch (st) {
      case "running":
        return { kind: "empty", state: "running", message: `The ${stage} stage is running` };
      case "failed":
        return { kind: "empty", state: "failed", message: `The ${stage} stage did not complete`, raw: rawArt };
      case "done":
        return { kind: "empty", state: "running", message: `The ${stage} stage is done. The ${label} appears when the run ends`, raw: rawArt };
      default:
        return { kind: "empty", state: "pending", message: `Available when the ${stage} stage completes` };
    }
  }
  // demo mode with missing generated files (npm run demo:assets): the same states, plus what to run
  const note = demoNotice.assets ? `. ${demoNotice.assets}` : "";
  if (st === "failed")
    return { kind: "empty", state: "failed", message: `The ${stage} stage did not complete, so this run has no ${label}${note}`, raw: rawArt };
  if (st === "done")
    return {
      kind: "empty",
      state: "failed",
      message: `The ${stage} stage finished but did not produce the ${label} (${wanted[0]})${rawArt ? ". The KiCad source file can be downloaded instead" : ""}${note}`,
      raw: rawArt,
    };
  return { kind: "empty", state: "failed", message: `The run ${run.status} before the ${stage} stage ran, so there is no ${label}${note}`, raw: rawArt };
}
