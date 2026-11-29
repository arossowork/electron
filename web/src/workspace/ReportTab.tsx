import { runs } from "../api/api";
import { Markdown } from "../components/Markdown";
import { errText, useLoad } from "../components/ui";
import { TERMINAL_RUN } from "../api/api";
import { CanvasEmpty } from "./CanvasStates";
import type { TabProps } from "./types";
import { FIG } from "./viewers/tabMeta";

export function ReportTab({ run }: TabProps) {
  const done = TERMINAL_RUN.has(run.status);
  const report = useLoad(() => (done ? runs.report(run.id) : Promise.resolve("")), `report:${run.id}:${done}`);
  if (!done) return <CanvasEmpty fig={FIG.report} title="Report" message="Written when the run ends" />;
  return (
    <div className="tab-scroll pad">
      <article className="doc">
        {report.loading && report.data === undefined ? (
          <p className="muted">Loading…</p>
        ) : report.error ? (
          <p className="muted">No report: {errText(report.error)}</p>
        ) : (
          <Markdown text={String(report.data ?? "")} />
        )}
      </article>
    </div>
  );
}
