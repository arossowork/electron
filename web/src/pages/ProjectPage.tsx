import { useEffect, useRef, useState, type DragEvent } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { projects, type DesignVersion } from "../api/api";
import { follow } from "../api/sse";
import { session } from "../api/client";
import { IconTrash, IconUpload } from "../components/icons";
import { Badge, ConfirmDialog, Crumbs, EmptyState, ErrorBox, Segmented, SkeletonRows, Skeleton, fmtAgo, fmtDuration, fmtTime, useLoad } from "../components/ui";
import { isAdmin, useMe } from "../auth";

/** Map dropped files to the multipart parts of POST /design-versions. Exported for tests. */
export function buildUploadForm(files: File[], message: string): { form: FormData; used: string[]; ignored: string[] } {
  const form = new FormData();
  const used: string[] = [];
  const ignored: string[] = [];
  for (const f of files) {
    const n = f.name.toLowerCase();
    if (n === "design.yaml" || n === "design.yml") form.set("design", f, "design.yaml");
    else if (n === "requirements.yaml" || n === "requirements.yml") form.set("requirements", f, "requirements.yaml");
    else if (n.endsWith(".tar.gz") || n.endsWith(".tgz")) form.set("bundle", f, f.name);
    else if (n.endsWith(".md")) form.append("notes", f, f.name);
    else {
      ignored.push(f.name);
      continue;
    }
    used.push(f.name);
  }
  if (message) form.set("message", message);
  return { form, used, ignored };
}

export function ProjectPage() {
  const { projectId = "" } = useParams();
  const me = useMe();
  const nav = useNavigate();
  const project = useLoad(() => projects.get(projectId), `p:${projectId}`);
  const versions = useLoad(() => projects.versions(projectId), `v:${projectId}`);
  const runs = useLoad(() => projects.runs(projectId), `r:${projectId}`);
  const [pick, setPick] = useState("");
  const [kind, setKind] = useState<"build" | "design">("build");
  const [brief, setBrief] = useState("");
  const [err, setErr] = useState<unknown>();
  const [busy, setBusy] = useState(false);

  // Any event of the project (run state, stages) refreshes the runs table.
  const reloadRuns = useRef(runs.reload);
  reloadRuns.current = runs.reload;
  useEffect(() => {
    const ac = new AbortController();
    let t: ReturnType<typeof setTimeout> | undefined;
    void follow({
      path: `/projects/${projectId}/events`,
      signal: ac.signal,
      getToken: session.accessToken,
      refresh: session.refresh,
      onMessage: () => {
        clearTimeout(t);
        t = setTimeout(() => void reloadRuns.current(), 300);
      },
    });
    return () => {
      clearTimeout(t);
      ac.abort();
    };
  }, [projectId]);

  const vlist = versions.data?.items ?? [];
  const chosen = pick || vlist[0]?.id || "";
  const needsBrief = kind === "design";

  async function start() {
    setBusy(true);
    setErr(undefined);
    try {
      // a design run needs the brief (the API answers 422 without it); a build takes no options here
      const options = needsBrief ? { brief: brief.trim() } : {};
      const r = await projects.startRun(projectId, { kind, design_version_id: chosen, options });
      nav(`/runs/${r.id}`);
    } catch (x) {
      setErr(x);
      setBusy(false);
    }
  }

  const [confirmDelete, setConfirmDelete] = useState(false);
  async function remove() {
    try {
      await projects.remove(projectId);
      nav("/projects");
    } catch (x) {
      setErr(x);
      setConfirmDelete(false);
    }
  }

  const p = project.data;
  return (
    <>
      <header className="page-head with-actions">
        <div>
          <Crumbs items={[{ to: "/projects", label: "Projects" }, { label: p?.name ?? "Project" }]} />
          <h1 className="display">{p?.name ?? (project.error ? "Project" : <Skeleton w={260} h={30} />)}</h1>
          {p ? (
            <p className="meta-line">
              <span className="mono-tag">{p.slug}</span>
              <span title={fmtTime(p.created_at)}>created {fmtAgo(p.created_at)}</span>
            </p>
          ) : null}
        </div>
        {isAdmin(me.role) && (
          <button className="danger" onClick={() => setConfirmDelete(true)}>
            <IconTrash />
            Delete project
          </button>
        )}
      </header>
      <ErrorBox error={project.error} />
      {confirmDelete && (
        <ConfirmDialog title="Delete this project?" confirm="Delete project" danger onConfirm={() => void remove()} onClose={() => setConfirmDelete(false)}>
          <p>The project, its design versions and its runs are removed. This cannot be undone.</p>
        </ConfirmDialog>
      )}
      <div className="split">
        <div className="col">
          <section className="card sect">
            <h2 className="label">Start a run</h2>
            <span className="field-label">Kind</span>
            <Segmented
              label="Kind"
              value={kind}
              onChange={setKind}
              options={[
                { value: "build", label: "Build", hint: "check, simulate, layout" },
                { value: "design", label: "Design", hint: "the agent designs from a brief" },
              ]}
            />
            <p className="hint">{kind === "build" ? "Check, simulate and route the design version as it is." : "The agent works from your brief and may ask you questions."}</p>
            <label htmlFor="ver">Design version</label>
            <select id="ver" value={chosen} onChange={(e) => setPick(e.target.value)} disabled={!vlist.length}>
              {vlist.length ? null : <option value="">No version yet</option>}
              {vlist.map((v) => (
                <option key={v.id} value={v.id}>
                  #{v.seq} {v.message || v.content_sha256.slice(0, 8)}
                </option>
              ))}
            </select>
            {needsBrief && (
              <>
                <label htmlFor="run-brief">Brief</label>
                <textarea id="run-brief" rows={4} maxLength={20000} placeholder="What should the agent design or change?" value={brief} onChange={(e) => setBrief(e.target.value)} />
              </>
            )}
            <ErrorBox error={err} />
            <div className="row sect-actions">
              <button className="primary" onClick={start} disabled={busy || !chosen || (needsBrief && !brief.trim())}>
                Start run
              </button>
              {!vlist.length && !versions.loading ? <span className="hint">Upload a version first.</span> : null}
            </div>
          </section>

          <section className="card sect">
            <h2 className="label">Upload a version</h2>
            <Uploader projectId={projectId} onDone={async (v) => (await versions.reload(), setPick(v.id))} />
          </section>
        </div>

        <div className="col">
          <section className="card sect">
            <div className="section-head">
              <h2 className="label">Runs</h2>
              {runs.data ? <span className="label count">{String(runs.data.items.length).padStart(2, "0")}</span> : null}
            </div>
            <ErrorBox error={runs.error} />
            {runs.loading && !runs.data ? (
              <SkeletonRows rows={3} />
            ) : runs.data?.items.length ? (
              <ul className="runs">
                {runs.data.items.map((r) => (
                  <li key={r.id}>
                    <Link className="run-row" to={`/runs/${r.id}`}>
                      <Badge value={r.status} />
                      <span className="run-kind">{r.kind}</span>
                      <Badge value={r.verdict} />
                      <code className="run-id">{r.id.slice(0, 8)}</code>
                      <span className="spacer" />
                      <span className="run-dur num">{fmtDuration(r.started_at, r.ended_at)}</span>
                      <span className="run-when" title={fmtTime(r.created_at)}>
                        {fmtAgo(r.created_at)}
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            ) : runs.error ? null : (
              <EmptyState fig="FIG. 01" title={<>No runs <em>yet</em></>}>
                <p>Start a build or a design run from the panel. It will show up here and update live.</p>
              </EmptyState>
            )}
          </section>

          <section className="card sect">
            <div className="section-head">
              <h2 className="label">Design versions</h2>
              {versions.data ? <span className="label count">{String(vlist.length).padStart(2, "0")}</span> : null}
            </div>
            <ErrorBox error={versions.error} />
            {versions.loading && !versions.data ? (
              <SkeletonRows rows={2} />
            ) : vlist.length ? (
              <div className="table-wrap">
                <table className="tbl compact">
                  <thead>
                    <tr>
                      <th className="num">#</th>
                      <th>Message</th>
                      <th>Hash</th>
                      <th>Created</th>
                    </tr>
                  </thead>
                  <tbody>
                    {vlist.map((v) => (
                      <tr key={v.id} className={v.id === chosen ? "sel" : ""}>
                        <td className="num">{v.seq}</td>
                        <td>{v.message || <span className="muted">-</span>}</td>
                        <td>
                          <code>{v.content_sha256.slice(0, 10)}</code>
                        </td>
                        <td className="muted" title={fmtTime(v.created_at)}>
                          {fmtAgo(v.created_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : versions.error ? null : (
              <p className="muted">No version yet. Drop design.yaml to create the first one.</p>
            )}
          </section>
        </div>
      </div>
    </>
  );
}

function Uploader({ projectId, onDone }: { projectId: string; onDone: (v: DesignVersion) => void | Promise<void> }) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [msg, setMsg] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>();
  const [info, setInfo] = useState("");

  async function send(list: FileList | File[]) {
    const { form, used, ignored } = buildUploadForm(Array.from(list), msg);
    setErr(undefined);
    setInfo("");
    if (!used.length) {
      setErr(new Error("Drop design.yaml, requirements.yaml, notes (.md) or a .tar.gz bundle."));
      return;
    }
    setBusy(true);
    try {
      const v = await projects.upload(projectId, form);
      setInfo(`Version #${v.seq} (${used.join(", ")})${ignored.length ? `; ignored: ${ignored.join(", ")}` : ""}`);
      setMsg("");
      await onDone(v);
    } catch (x) {
      setErr(x);
    }
    setBusy(false);
  }
  function drop(e: DragEvent) {
    e.preventDefault();
    setOver(false);
    if (e.dataTransfer.files.length) void send(e.dataTransfer.files);
  }
  return (
    <div className="uploader">
      <label htmlFor="vmsg">Message (optional)</label>
      <input id="vmsg" maxLength={2000} value={msg} onChange={(e) => setMsg(e.target.value)} />
      <div
        className={`drop${over ? " over" : ""}${busy ? " busy" : ""}`}
        data-testid="dropzone"
        role="button"
        tabIndex={0}
        onClick={() => input.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && input.current?.click()}
        onDragOver={(e) => (e.preventDefault(), setOver(true))}
        onDragLeave={() => setOver(false)}
        onDrop={drop}
      >
        <IconUpload />
        <span className="drop-title">{busy ? "Uploading…" : over ? "Release to upload" : "Drop files here, or click to choose"}</span>
        <span className="drop-sub">design.yaml, requirements.yaml, notes (.md) or a .tar.gz bundle</span>
      </div>
      <input
        ref={input}
        type="file"
        multiple
        hidden
        data-testid="file-input"
        onChange={(e) => {
          if (e.target.files?.length) void send(e.target.files);
          e.target.value = "";
        }}
      />
      {info && <p className="hint ok-text" role="status">{info}</p>}
      <ErrorBox error={err} />
    </div>
  );
}
