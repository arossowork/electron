import type { Run, Stage } from "../api/api";

export type StageState = "pending" | "running" | "done" | "failed";

const DONE = new Set(["succeeded"]);
const FAILED = new Set(["failed", "cancelled"]);
/** Stages that no longer change. */
export const FINISHED_STAGE = new Set(["succeeded", "failed", "skipped", "cancelled"]);

/** Stages of the run whose name is `name` or `name_<suffix>` (`layout` also matches `layout_attempt`, `layout_select`). */
export function stagesNamed(run: Run, ...names: string[]): Stage[] {
  return run.stages.filter((s) => names.some((n) => s.stage === n || s.stage.startsWith(`${n}_`)));
}

/** The combined state of the stages with these names: running if one runs, failed if one failed, done when all ran. */
export function stageState(run: Run, ...names: string[]): StageState {
  const st = stagesNamed(run, ...names);
  if (!st.length) return "pending";
  if (st.some((s) => s.status === "running")) return "running";
  if (st.some((s) => FAILED.has(s.status))) return "failed";
  return st.every((s) => DONE.has(s.status) || s.status === "skipped") ? "done" : "pending";
}

/** The stage name to show in "Available when the X stage completes": the first one this run has, else the first. */
export function waitingOn(run: Run, names: string[]): string {
  return names.find((n) => stagesNamed(run, n).length) ?? names[0];
}
