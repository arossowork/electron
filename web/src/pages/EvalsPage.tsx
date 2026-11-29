import { useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { evals, type Baseline } from "../api/api";
import { useMe } from "../auth";
import { renderMarkdown } from "../components/Markdown";
import { IconCheck } from "../components/icons";
import { Badge, ConfirmDialog, Crumbs, EmptyState, ErrorBox, SkeletonRows, errText, fmtAgo, fmtDuration, fmtTime, useLoad } from "../components/ui";

/**
 * Mark the numbers of a rendered report: table cells that are plain numbers get `num` (mono, right aligned), signed
 * deltas (`+1.5 IMPROVED`, `-3.0 REGRESSION`) get `delta-pos` or `delta-neg`. Runs on the sanitized HTML, so it only
 * adds class names. Exported for tests.
 */
export function annotateReport(html: string): string {
  const doc = new DOMParser().parseFromString(html, "text/html");
  doc.querySelectorAll("td, th").forEach((c) => {
    const t = (c.textContent ?? "").trim();
    const delta = /^([+−-])\s?\d/.exec(t);
    if (/\bREGRESSION\b/.test(t) || (delta && delta[1] !== "+" && !/^[-−]0(\.0+)?(\s|$)/.test(t))) c.classList.add("num", "delta-neg");
    else if (/\bIMPROVED\b/.test(t) || (delta && delta[1] === "+" && !/^\+0(\.0+)?(\s|$)/.test(t))) c.classList.add("num", "delta-pos");
    else if (/^\$?\d[\d.,]*\s?(%|s|min|h|mm²)?$/.test(t)) c.classList.add("num");
  });
  // a column whose cells are all numbers gets a right-aligned header too
  doc.querySelectorAll("table").forEach((t) => {
    const rows = Array.from(t.querySelectorAll("tbody tr"));
    t.querySelectorAll("thead th").forEach((th, i) => {
      if (rows.length && rows.every((r) => r.children[i]?.classList.contains("num"))) th.classList.add("num");
    });
  });
  return doc.body.innerHTML;
}

function EvalReport({ text }: { text: string }) {
  const html = useMemo(() => annotateReport(renderMarkdown(text)), [text]);
  return <div className="md report" dangerouslySetInnerHTML={{ __html: html }} />;
}

/** Evaluations of the tenant, and the report of the selected one (the same Markdown rendering as a run report). */
export function EvalsPage() {
  const { evalId } = useParams();
  return evalId ? <EvalDetail key={evalId} evalId={evalId} /> : <EvalList />;
}

function EvalList() {
  const list = useLoad(evals.list, "evals");
  const bases = useLoad(evals.baselines, "baselines");
  const baseOf = useMemo(() => {
    const m = new Map<string, Baseline>();
    // newest promoted baseline of each suite
    for (const b of [...(bases.data ?? [])].sort((a, b) => a.promoted_at.localeCompare(b.promoted_at))) m.set(b.suite, b);
    return m;
  }, [bases.data]);
  return (
    <>
      <header className="page-head">
        <span className="caption">Measurements</span>
        <h1 className="display">
          Evaluations
          <em> of the agent</em>
        </h1>
        <p className="lede">Each evaluation runs a suite of products through the design agent and scores the result. A promoted baseline is what the next one is compared with.</p>
      </header>
      <ErrorBox error={list.error} />
      <section className="card sect flush">
        {list.loading && !list.data ? (
          <div className="padded">
            <SkeletonRows rows={4} />
          </div>
        ) : list.data?.items.length ? (
          <div className="table-wrap">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Suite</th>
                  <th>Status</th>
                  <th>Verdict</th>
                  <th>Baseline</th>
                  <th className="num">Duration</th>
                  <th className="num">Started</th>
                </tr>
              </thead>
              <tbody>
                {list.data.items.map((e) => {
                  const b = baseOf.get(e.suite);
                  return (
                    <tr key={e.id}>
                      <td>
                        <Link className="strong" to={`/evals/${e.id}`}>
                          {e.suite}
                        </Link>
                        <code className="run-id"> {e.id.slice(0, 8)}</code>
                      </td>
                      <td>
                        <Badge value={e.status} />
                      </td>
                      <td>
                        <Badge value={e.verdict} />
                      </td>
                      <td className="muted">{b ? <span className="mono-tag">{b.name}</span> : "-"}</td>
                      <td className="num muted">{fmtDuration(e.started_at, e.ended_at) || "-"}</td>
                      <td className="num muted" title={fmtTime(e.created_at)}>
                        {fmtAgo(e.created_at)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : list.error ? null : (
          <EmptyState fig="FIG. 00" title={<>No evaluations <em>yet</em></>}>
            <p>
              Start one with <code>POST /api/v1/evals</code> or <code>evals/harness.py platform run</code>.
            </p>
          </EmptyState>
        )}
      </section>
    </>
  );
}

function EvalDetail({ evalId }: { evalId: string }) {
  const me = useMe();
  const detail = useLoad(() => evals.get(evalId), `eval:${evalId}`);
  const report = useLoad(() => evals.report(evalId), `eval-report:${evalId}`);
  const [err, setErr] = useState<unknown>();
  const [done, setDone] = useState<string>();
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);
  const e = detail.data;
  async function promote() {
    setErr(undefined);
    setBusy(true);
    try {
      const b = await evals.promote(evalId, "");
      setDone(b.name);
    } catch (x) {
      setErr(x);
    }
    setBusy(false);
    setAsking(false);
  }
  const canPromote = e?.status === "succeeded" && (me.role === "owner" || me.role === "admin");
  return (
    <>
      <header className="page-head with-actions">
        <div>
          <Crumbs items={[{ to: "/evals", label: "Evals" }, { label: e?.suite ?? "Evaluation" }]} />
          <h1 className="display">
            {e ? <>{e.suite} <em>evaluation</em></> : "Evaluation"}
          </h1>
          {e ? (
            <p className="meta-line">
              <Badge value={e.status} />
              <Badge value={e.verdict} />
              <span title={fmtTime(e.created_at)}>started {fmtAgo(e.created_at)}</span>
              {fmtDuration(e.started_at, e.ended_at) ? <span className="num">{fmtDuration(e.started_at, e.ended_at)}</span> : null}
            </p>
          ) : null}
        </div>
        {canPromote ? (
          <div className="head-actions">
            <button onClick={() => setAsking(true)} disabled={!!done}>
              {done ? <IconCheck /> : null}
              {done ? "Promoted" : "Promote as baseline"}
            </button>
            {done ? <span className="hint ok-text">Promoted as “{done}”.</span> : null}
          </div>
        ) : null}
      </header>
      <ErrorBox error={detail.error} />
      <ErrorBox error={err} />
      {asking && (
        <ConfirmDialog title="Promote as baseline?" confirm="Promote" busy={busy} onConfirm={() => void promote()} onClose={() => setAsking(false)}>
          <p>
            The next evaluation of <strong>{e?.suite}</strong> is compared with this one.
          </p>
        </ConfirmDialog>
      )}
      <section className="card sect flush">
        <div className="section-head padded">
          <h2 className="label">Design runs</h2>
          {e ? <span className="label count">{String(e.children.length).padStart(2, "0")}</span> : null}
        </div>
        {detail.loading && !e ? (
          <div className="padded">
            <SkeletonRows rows={2} />
          </div>
        ) : e?.children.length ? (
          <div className="table-wrap">
            <table className="tbl">
              <thead>
                <tr>
                  <th>Run</th>
                  <th>Status</th>
                  <th>Verdict</th>
                  <th className="num">Duration</th>
                  <th className="num">Started</th>
                </tr>
              </thead>
              <tbody>
                {e.children.map((c) => (
                  <tr key={c.id}>
                    <td>
                      <Link className="strong" to={`/runs/${c.id}`}>
                        <code>{c.id.slice(0, 8)}</code>
                      </Link>
                    </td>
                    <td>
                      <Badge value={c.status} />
                    </td>
                    <td>
                      <Badge value={c.verdict} />
                    </td>
                    <td className="num muted">{fmtDuration(c.started_at, c.ended_at) || "-"}</td>
                    <td className="num muted" title={fmtTime(c.created_at)}>
                      {fmtAgo(c.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : e ? (
          <p className="muted padded">No design runs yet.</p>
        ) : null}
      </section>
      <section className="card sect">
        <h2 className="label">Report</h2>
        {report.loading && report.data === undefined ? (
          <SkeletonRows rows={4} />
        ) : report.error ? (
          <p className="muted">No report: {errText(report.error)}</p>
        ) : (
          <EvalReport text={String(report.data ?? "")} />
        )}
      </section>
    </>
  );
}
