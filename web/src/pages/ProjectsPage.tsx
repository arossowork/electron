import { useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { projects, type Project } from "../api/api";
import { IconArrowUp, IconPlus } from "../components/icons";
import { EmptyState, ErrorBox, Skeleton, fmtAgo, useLoad } from "../components/ui";
import { buildUploadForm } from "./ProjectPage";

const EXAMPLES = [
  "A battery-powered desk thermostat with a BLE report every 5 minutes, under $30",
  "A USB-C audio hub with two line-in jacks and a headphone amplifier",
  "A 4-channel LED driver with PWM dimming, powered from 12 V",
];

/** A project name from the first words of a brief: at most 6 words and 60 characters, first letter upper case. */
export function nameFromBrief(brief: string): string {
  const words = brief.trim().split(/\s+/).filter(Boolean).slice(0, 6).join(" ");
  const cut = words.length > 60 ? words.slice(0, 60).replace(/\s+\S*$/, "") : words;
  const name = cut.replace(/[.,;:!?]+$/, "");
  return name ? name[0].toUpperCase() + name.slice(1) : "";
}

const slugOf = (s: string) =>
  s
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 48) || "board";

/**
 * Projects: the start area (describe a board: project, first design version, design run) and the list.
 *
 * "Start a design" uses three calls of the existing API, as the evaluation harness does: create the project, upload a
 * first design version (a stub `design.yaml` the agent replaces, and the brief as `brief.md`; the API requires a
 * version and a valid design.yaml for every run), then start a run of kind `design` with `options.brief` (required
 * by the API for a design run).
 */
export function ProjectsPage() {
  const list = useLoad(projects.list, "projects");
  return (
    <>
      <header className="page-head">
        <span className="caption">Workspace</span>
        <h1 className="display">
          What should we <em>build</em>?
        </h1>
        <p className="lede">Describe the product. The agent interviews you, picks parts, simulates, and routes a board you can verify.</p>
      </header>
      <Starter />
      <section aria-labelledby="your-projects" className="section">
        <div className="section-head">
          <h2 id="your-projects" className="label">
            Your projects
          </h2>
          {list.data ? <span className="label count">{String(list.data.length).padStart(2, "0")}</span> : null}
        </div>
        <ErrorBox error={list.error} />
        {list.loading && !list.data ? (
          <div className="pgrid" role="status" aria-busy="true">
            <span className="sr-only">Loading</span>
            {[0, 1, 2].map((i) => (
              <div className="pcard skeleton" key={i} aria-hidden="true">
                <div className="pthumb" />
                <div className="pmeta">
                  <Skeleton w="60%" h={14} />
                  <Skeleton w="40%" h={10} />
                </div>
              </div>
            ))}
          </div>
        ) : list.data?.length ? (
          <ul className="pgrid">
            {list.data.map((p) => (
              <li key={p.id}>
                <ProjectCard p={p} />
              </li>
            ))}
          </ul>
        ) : list.error ? null : (
          <EmptyState fig="FIG. 00" title={<>No boards <em>yet</em></>}>
            <p>Describe the first one above. It appears here as soon as the project exists.</p>
          </EmptyState>
        )}
      </section>
    </>
  );
}

function ProjectCard({ p }: { p: Project }) {
  return (
    <Link className="pcard" to={`/projects/${p.id}`}>
      <Thumb seed={p.slug || p.id} />
      <div className="pmeta">
        <span className="pname">{p.name}</span>
        <span className="pslug">{p.slug}</span>
        <span className="pwhen" title={new Date(p.created_at).toLocaleString()}>
          {fmtAgo(p.created_at)}
        </span>
      </div>
    </Link>
  );
}

/** A small, deterministic board drawing (outline, parts, traces, vias) on a dot grid: one per project, from its slug. */
export function Thumb({ seed }: { seed: string }) {
  let h = 2166136261;
  for (let i = 0; i < seed.length; i++) h = Math.imul(h ^ seed.charCodeAt(i), 16777619) >>> 0;
  const rnd = () => {
    h = (Math.imul(h, 1664525) + 1013904223) >>> 0;
    return h / 4294967296;
  };
  const W = 200;
  const H = 120;
  // one part per column slot, so the parts never overlap; at least 3 of 4 slots are used
  const skip = Math.floor(rnd() * 5);
  const parts = [0, 1, 2, 3]
    .filter((i) => i !== skip)
    .map((i) => {
      const w = 16 + Math.floor(rnd() * 14);
      const hh = 12 + Math.floor(rnd() * 24);
      return { x: 26 + i * 37 + Math.floor((34 - w) / 2), y: 24 + Math.floor(rnd() * (H - 48 - hh)), w, h: hh };
    });
  const traces = parts.slice(1).map((b, i) => {
    const a = parts[i];
    const ax = a.x + a.w / 2;
    const ay = a.y + a.h / 2;
    const bx = b.x + b.w / 2;
    const by = b.y + b.h / 2;
    return `M${ax} ${ay}H${bx}V${by}`;
  });
  return (
    <div className="pthumb" aria-hidden="true">
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="xMidYMid meet">
        <rect x="14" y="10" width={W - 28} height={H - 20} rx="6" className="t-board" />
        {traces.map((d, i) => (
          <path key={i} d={d} className="t-trace" />
        ))}
        {parts.map((b, i) => (
          <rect key={i} x={b.x} y={b.y} width={b.w} height={b.h} rx="2" className="t-part" />
        ))}
        {parts.map((b, i) => (
          <circle key={i} cx={b.x + b.w / 2} cy={b.y + b.h / 2} r="2" className="t-via" />
        ))}
      </svg>
    </div>
  );
}

function Starter() {
  const nav = useNavigate();
  const [brief, setBrief] = useState("");
  const [name, setName] = useState("");
  const [err, setErr] = useState<unknown>();
  const [busy, setBusy] = useState<"design" | "empty" | null>(null);
  const [made, setMade] = useState<Project>();
  const area = useRef<HTMLTextAreaElement>(null);
  const version = useRef<{ id: string; brief: string }>(undefined);
  const finalName = name.trim() || nameFromBrief(brief);

  async function startDesign(e?: FormEvent) {
    e?.preventDefault();
    if (!brief.trim() || busy) return;
    setBusy("design");
    setErr(undefined);
    try {
      // a retry after a failed step continues with the project (and version) already made instead of duplicating them
      const p = made ?? (await projects.create(finalName || "Untitled board"));
      setMade(p);
      let v = version.current;
      if (!v || v.brief !== brief) {
        const stub = `name: ${slugOf(p.name)}\ncomponents: {}\nnets: {}\n`;
        const { form } = buildUploadForm([new File([stub], "design.yaml"), new File([brief], "brief.md")], "Brief");
        v = { id: (await projects.upload(p.id, form)).id, brief };
        version.current = v;
      }
      const r = await projects.startRun(p.id, { kind: "design", design_version_id: v.id, options: { brief: brief.trim() } });
      nav(`/runs/${r.id}`);
    } catch (x) {
      setErr(x);
      setBusy(null);
    }
  }

  async function createEmpty() {
    if (!finalName || busy) return;
    setBusy("empty");
    setErr(undefined);
    try {
      const p = await projects.create(finalName);
      nav(`/projects/${p.id}`);
    } catch (x) {
      setErr(x);
      setBusy(null);
    }
  }

  function onKey(e: KeyboardEvent) {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) void startDesign();
  }

  return (
    <form className="starter" onSubmit={startDesign} aria-label="Start a design">
      <label htmlFor="brief" className="sr-only">
        Describe the board you want to build
      </label>
      <textarea
        id="brief"
        ref={area}
        className="starter-text"
        rows={4}
        maxLength={20000}
        placeholder="Describe the board you want to build"
        value={brief}
        onChange={(e) => setBrief(e.target.value)}
        onKeyDown={onKey}
      />
      <div className="starter-bar">
        <div className="starter-name">
          <label htmlFor="pname" className="label">
            Project name (optional)
          </label>
          <input id="pname" maxLength={120} placeholder={nameFromBrief(brief) || "Derived from the description"} value={name} onChange={(e) => setName(e.target.value)} />
        </div>
        <div className="starter-actions">
          <button type="button" className="ghost" title="Create an empty project and add the design files yourself" onClick={() => void createEmpty()} disabled={!finalName || busy !== null}>
            <IconPlus />
            Create project
          </button>
          <button className="primary" disabled={!brief.trim() || busy !== null}>
            {busy === "design" ? "Starting…" : "Start design"}
            <IconArrowUp />
          </button>
        </div>
      </div>
      <ErrorBox error={err} />
      {made && err ? (
        <p className="starter-note">
          The project was created. <Link to={`/projects/${made.id}`}>Open it</Link> to finish from there.
        </p>
      ) : null}
      <div className="chips" aria-label="Examples">
        <span className="label">Try</span>
        {EXAMPLES.map((x) => (
          <button
            type="button"
            key={x}
            className="chip"
            onClick={() => {
              setBrief(x);
              area.current?.focus();
            }}
          >
            {x.split(",")[0].split(" with ")[0]}
          </button>
        ))}
      </div>
    </form>
  );
}
