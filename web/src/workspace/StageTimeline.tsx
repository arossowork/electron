import type { Run, Stage } from "../api/api";
import { Badge } from "../components/ui";
import { FINISHED_STAGE } from "./stages";

function dotTone(s: Stage): string {
  if (s.status === "running") return "run";
  if (s.status === "succeeded") return s.verdict === "FAIL" ? "bad" : "ok";
  if (s.status === "failed") return "bad";
  if (s.status === "cancelled") return "warn";
  return "";
}

/** The stages of a run as a vertical timeline with a progress bar. `compact` drops the badges (the rail of a build run). */
export function StageTimeline({ run, compact = false }: { run: Run; compact?: boolean }) {
  const st = run.stages;
  if (!st.length)
    return (
      <p className="muted" data-testid={compact ? "rail-no-stages" : "no-stages"}>
        {run.status === "queued" ? "Queued: waiting for a worker." : "No stage has started yet."}
      </p>
    );
  const finished = st.filter((s) => FINISHED_STAGE.has(s.status)).length;
  return (
    <div className="timeline">
      <div className="timeline-head">
        <span className="label">Stages</span>
        <span className="label" data-testid="stage-count">
          {finished}/{st.length}
        </span>
      </div>
      <div className="bar" role="progressbar" aria-label="Stages finished" aria-valuemin={0} aria-valuemax={st.length} aria-valuenow={finished}>
        <div style={{ width: `${(100 * finished) / st.length}%` }} />
      </div>
      <ol className="steps">
        {st.map((s) => (
          <li key={s.key} className={`step ${dotTone(s)}`}>
            <span className={`step-dot${s.status === "running" ? " live" : ""}`} aria-hidden="true" />
            <span className="step-name">{s.key}</span>
            {s.cached && <span className="label">cached</span>}
            <span className="step-time">{s.seconds != null ? `${s.seconds.toFixed(1)} s` : ""}</span>
            {!compact && <Badge value={s.verdict ?? s.status} />}
          </li>
        ))}
      </ol>
    </div>
  );
}
