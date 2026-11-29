import { useState } from "react";
import { runs, TERMINAL_RUN, type Run } from "../api/api";
import { Badge, ErrorBox, fmtTime, useLoad } from "../components/ui";
import { StageTimeline } from "./StageTimeline";
import { findArtifact, type TabProps } from "./types";

export interface OverviewTabProps extends TabProps {
  /** Reload the run after an action (cancel). */
  onChanged: () => Promise<void>;
}

type Score = Record<string, number | string | null | undefined>;

const pct = (v: number) => `${Math.round(v * 100)}%`;
/** The score card (`score.json`) as tiles: label, formatter, and whether a non-zero value is a problem. */
const TILES: { key: string; label: string; fmt: (v: number, s: Score) => string; bad?: (v: number) => boolean }[] = [
  { key: "req_total", label: "Requirements verified", fmt: (v, s) => `${v - Number(s.req_unverified ?? 0) - Number(s.req_failing ?? 0)}/${v}` },
  { key: "drc_errors", label: "DRC errors", fmt: String, bad: (v) => v > 0 },
  { key: "unrouted", label: "Unrouted", fmt: String, bad: (v) => v > 0 },
  { key: "sim_pass_ratio", label: "Simulations passing", fmt: pct, bad: (v) => v < 1 },
  { key: "mc_min_yield", label: "Monte Carlo yield", fmt: pct },
  { key: "area_mm2", label: "Board area", fmt: (v) => `${v.toLocaleString("en-US")} mm²` },
  { key: "vias", label: "Vias", fmt: String },
  { key: "parts", label: "Parts", fmt: String },
  { key: "cost_usd", label: "Cost", fmt: (v) => `$${v.toFixed(2)}` },
];

export function Scorecard({ score }: { score: Score }) {
  const tiles = TILES.filter((t) => typeof score[t.key] === "number");
  if (!tiles.length) return null;
  return (
    <dl className="tiles">
      {tiles.map((t) => {
        const v = score[t.key] as number;
        return (
          <div key={t.key} className={`tile${t.bad?.(v) ? " bad" : ""}`}>
            <dt className="label">{t.label}</dt>
            <dd>{t.fmt(v, score)}</dd>
          </div>
        );
      })}
    </dl>
  );
}

function duration(run: Run): string {
  if (!run.started_at) return "";
  const end = run.ended_at ? new Date(run.ended_at).getTime() : Date.now();
  const s = Math.max(0, Math.round((end - new Date(run.started_at).getTime()) / 1000));
  return s >= 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s} s`;
}

export function OverviewTab({ run, artifacts, onChanged }: OverviewTabProps) {
  const [err, setErr] = useState<unknown>();
  const active = !TERMINAL_RUN.has(run.status);
  const hasScore = !!findArtifact(artifacts, "score.json");
  const score = useLoad(() => (hasScore ? runs.artifactJson<Score>(run.id, "score.json") : Promise.resolve(undefined)), `score:${run.id}:${hasScore}`);

  async function cancel() {
    if (!window.confirm("Cancel this run?")) return;
    try {
      await runs.cancel(run.id);
      await onChanged();
    } catch (x) {
      setErr(x);
    }
  }

  return (
    <div className="tab-scroll pad overview">
      <section className="overview-head">
        <div>
          <div className="caption">Run · {run.kind}</div>
          <h2 className="display">
            {run.verdict ? (
              <>
                Verdict <em>{run.verdict}</em>
              </>
            ) : active ? (
              <>
                {run.status === "queued" ? "Waiting for " : "Building the "}
                <em>{run.status === "queued" ? "a worker" : "board"}</em>
              </>
            ) : (
              <>
                Run <em>{run.status}</em>
              </>
            )}
          </h2>
          <div className="row meta">
            <Badge value={run.status} />
            <Badge value={run.verdict} />
            <span className="muted">created {fmtTime(run.created_at)}</span>
            {run.ended_at && <span className="muted">ended {fmtTime(run.ended_at)}</span>}
            {duration(run) && <span className="muted">{duration(run)}</span>}
          </div>
        </div>
        {active && (
          <button className="danger" type="button" onClick={cancel}>
            Cancel run
          </button>
        )}
      </section>
      {run.error && <div className="err">{JSON.stringify(run.error)}</div>}
      <ErrorBox error={err} />
      {score.data && <Scorecard score={score.data} />}
      <section className="panel">
        <StageTimeline run={run} />
      </section>
    </div>
  );
}
