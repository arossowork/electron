import type { ReactNode } from "react";
import type { Run } from "../api/api";
import { errText } from "../components/ui";
import type { StageState } from "./stages";
import { stageState, waitingOn } from "./stages";

export interface CanvasEmptyProps {
  /** Engineering-drawing caption, e.g. "FIG. 02 · PCB TOP". */
  fig: string;
  /** Display headline (serif). */
  title: string;
  /** One line of state, e.g. "Available when the layout stage completes". */
  message: ReactNode;
  /** pending: grey dot; running: pulsing accent dot; failed: red dot; done: green dot. */
  state?: StageState;
  /** `alert` for a failure that interrupts, `status` for a state that changes by itself. */
  role?: "alert" | "status";
  /** Cover the canvas of a viewer that stays mounted underneath (the 3D stage keeps its WebGL context). */
  overlay?: boolean;
  children?: ReactNode;
}

/** The shared empty canvas: dot grid, a FIG caption, a headline and a one-line state. */
export function CanvasEmpty({ fig, title, message, state = "pending", role, overlay, children }: CanvasEmptyProps) {
  return (
    <div className={`canvas-empty${overlay ? " is-overlay" : ""}`} data-state={state} role={role}>
      <div className="viewer-fig label">{fig}</div>
      <div className="canvas-empty-body">
        <h2 className="display">{title}</h2>
        <p className="canvas-state">
          <span className={`dot${state === "running" ? " live" : ""} state-${state}`} aria-hidden="true" />
          <span>{message}</span>
        </p>
        {children}
      </div>
      <div className="canvas-corner label" aria-hidden="true">
        hwflow
      </div>
    </div>
  );
}

/** A viewer file is downloading or being prepared: the sheet skeleton, one line of state and, when known, a progress bar. */
export function ViewerLoading({
  fig,
  what,
  phase,
  label,
  progress,
  overlay,
}: {
  fig: string;
  what: string;
  phase?: "download" | "prepare";
  /** Replaces the line "Downloading the {what}". */
  label?: string;
  /** 0 to 1 for a determinate bar, `null` for an indeterminate one, `undefined` for none. */
  progress?: number | null;
  overlay?: boolean;
}) {
  return (
    <div className={`canvas-empty canvas-skeleton${overlay ? " is-overlay" : ""}`} role="status" aria-live="polite" aria-busy="true">
      <div className="viewer-fig label">{fig}</div>
      <div className="skeleton-sheet" aria-hidden="true">
        <span />
        <span />
        <span />
        <span />
      </div>
      <p className="canvas-state">
        <span className="dot live state-running" aria-hidden="true" />
        {label ?? (phase === "prepare" ? `Preparing the ${what}` : `Downloading the ${what}`)}
        <span aria-hidden="true">…</span>
      </p>
      {progress !== undefined && (
        <span className="canvas-progress" data-indeterminate={progress === null} aria-hidden="true">
          <span style={progress === null ? undefined : { width: `${Math.round(progress * 100)}%` }} />
        </span>
      )}
    </div>
  );
}

/** A failed load, with retry. */
export function ViewerError({ fig, what, error, onRetry, overlay }: { fig: string; what: string; error: unknown; onRetry: () => void; overlay?: boolean }) {
  return (
    <CanvasEmpty fig={fig} title={`Could not load the ${what}`} state="failed" message={errText(error)} role="alert" overlay={overlay}>
      <div className="canvas-actions">
        <button type="button" className="primary" onClick={onRetry}>
          Try again
        </button>
      </div>
    </CanvasEmpty>
  );
}

/** The one-line state of a viewer that waits for stage output: pending, running, failed or ready. */
export function stageMessage(run: Run, names: string[], readyText: string): { state: StageState; message: string } {
  const state = stageState(run, ...names);
  const name = waitingOn(run, names);
  switch (state) {
    case "running":
      return { state, message: `The ${name} stage is running` };
    case "failed":
      return { state, message: `The ${name} stage did not complete` };
    case "done":
      return { state, message: readyText };
    default:
      return { state, message: `Available when the ${name} stage completes` };
  }
}
