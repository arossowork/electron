import { useCallback, useEffect, useMemo, useRef, useState, type CSSProperties, type KeyboardEvent } from "react";
import { artifactPath, runs as runsApi, TERMINAL_RUN, type Artifact, type Run } from "../api/api";
import { rawFetch } from "../api/client";
import { demoNotice } from "../api/transport";
import { errText } from "../components/ui";
import { IconChip, IconDownload, IconExitFullscreen, IconFlip, IconFullscreen, IconLayers, IconReset, IconX } from "../components/icons";
import "../styles/three.css";
import { CanvasEmpty, stageMessage, ViewerError, ViewerLoading } from "./CanvasStates";
import { findArtifact, type TabProps } from "./types";
import { ART } from "./viewers/artifactNames";
import { DownloadButton } from "./viewers/ViewerStates";
import { FIG, THREE_D_STAGES } from "./viewers/tabMeta";
import { bomMatches, formatDims, partsByRef, PRESET_IDS, PRESET_LABELS, presetForKey, viewerMode, type PartInfo, type PresetId } from "./viewers/threeLogic";
import type { BoardViewer, HoverInfo, ModelInfo } from "./viewers/threeScene";

const MAX_BOM_BYTES = 1_500_000;

// ---- data ------------------------------------------------------------------------------------------------------------

/** The last model, so that coming back to the tab does not download and parse again. */
let cache: { key: string; buffer: ArrayBuffer } | null = null;

interface Progress {
  stage: "download" | "parse" | "prepare";
  loaded: number;
  total: number;
}

async function fetchGlb(runId: string, art: Artifact, signal: AbortSignal, onProgress: (p: Progress) => void): Promise<ArrayBuffer> {
  const key = `${runId}:${art.sha256}`;
  if (cache?.key === key) return cache.buffer;
  const res = await rawFetch("GET", artifactPath(runId, art.name), { signal });
  const total = Number(res.headers.get("content-length")) || art.size || 0;
  let buffer: ArrayBuffer;
  const reader = res.body?.getReader();
  if (reader) {
    const chunks: Uint8Array[] = [];
    let loaded = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      loaded += value.length;
      onProgress({ stage: "download", loaded, total: Math.max(total, loaded) });
    }
    const all = new Uint8Array(loaded);
    let at = 0;
    for (const c of chunks) {
      all.set(c, at);
      at += c.length;
    }
    buffer = all.buffer;
  } else {
    buffer = await res.arrayBuffer();
  }
  cache = { key, buffer };
  return buffer;
}

function webglAvailable(): boolean {
  try {
    const c = document.createElement("canvas");
    const gl = (c.getContext("webgl2") ?? c.getContext("webgl")) as WebGLRenderingContext | null;
    if (!gl) return false;
    gl.getExtension("WEBGL_lose_context")?.loseContext();
    return true;
  } catch {
    return false;
  }
}

const mb = (n: number) => (n / 1_048_576).toFixed(n >= 10_485_760 ? 0 : 1);

// ---- the tab ---------------------------------------------------------------------------------------------------------

export function ThreeDTab({ run, artifacts }: TabProps) {
  const glb = findArtifact(artifacts, ART.boardGlb);
  const png = findArtifact(artifacts, ART.boardPng);
  const webgl = useMemo(webglAvailable, []);
  const mode = viewerMode({ hasGlb: !!glb, hasPng: !!png, webgl, runEnded: TERMINAL_RUN.has(run.status) });

  if (mode === "viewer" && glb) return <ThreeViewer run={run} glb={glb} artifacts={artifacts} />;
  if (mode === "png" && png) return <StaticRender run={run} png={png} glb={webgl ? undefined : glb} reason={glb ? "WebGL is not available in this browser" : "The 3D model is not available on this build"} />;
  if (mode === "no-webgl" && glb) {
    return (
      <CanvasEmpty fig={FIG.threeD} title="Three dimensions" state="failed" message="WebGL is not available in this browser, so the 3D model cannot be drawn. Turn on hardware acceleration or try another browser.">
        <div className="canvas-actions">
          <DownloadButton run={run} artifact={glb} filename={glb.name.split("/").pop() ?? "board.glb"}>
            Download GLB
          </DownloadButton>
        </div>
      </CanvasEmpty>
    );
  }
  if (mode === "missing") {
    return (
      <CanvasEmpty
        fig={FIG.threeD}
        title="No 3D model"
        state="failed"
        message={`This run did not record ${ART.boardGlb}: the fab stage exports it with kicad-cli 10, which the worker did not have or which failed. The Files tab lists what the run has.${demoNotice.assets ? ` ${demoNotice.assets}` : ""}`}
      />
    );
  }
  const { state, message } = stageMessage(run, THREE_D_STAGES, "Waiting for the run to finish and record its files");
  return <CanvasEmpty fig={FIG.threeD} title="Three dimensions" state={state} message={state === "done" ? message : state === "pending" ? `3D model: ${message.charAt(0).toLowerCase()}${message.slice(1)}` : message} />;
}

async function saveArtifact(runId: string, art: Artifact): Promise<void> {
  const r = await rawFetch("GET", artifactPath(runId, art.name));
  saveBlob(await r.blob(), art.name.split("/").pop() ?? "board.glb");
}

function saveBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/** The static top render, shown when the viewer cannot run. The CSP allows data: URIs for images but not blob:. */
function StaticRender({ run, png, glb, reason }: { run: Run; png: Artifact; glb?: Artifact; reason: string }) {
  const [src, setSrc] = useState<string | null>(null);
  const [err, setErr] = useState<unknown>(null);
  useEffect(() => {
    const ac = new AbortController();
    setSrc(null);
    setErr(null);
    (async () => {
      const blob = await (await rawFetch("GET", artifactPath(run.id, png.name), { signal: ac.signal })).blob();
      const url = await new Promise<string>((res, rej) => {
        const fr = new FileReader();
        fr.onload = () => res(String(fr.result));
        fr.onerror = () => rej(fr.error);
        fr.readAsDataURL(blob);
      });
      if (!ac.signal.aborted) setSrc(url);
    })().catch((e) => {
      if (!ac.signal.aborted) setErr(e);
    });
    return () => ac.abort();
  }, [run.id, png.name, png.sha256]);
  return (
    <div className="three-stage three-static" data-state={err ? "error" : src ? "ready" : "loading"}>
      <div className="viewer-fig label">{FIG.threeD}</div>
      {src && <img className="three-png" src={src} alt="Top view render of the board" />}
      {err ? <p className="viewer-fig label three-note err">Could not load the render: {errText(err)}</p> : null}
      <p className="viewer-fig label three-note">{reason}: showing the static top render{glb ? "" : "."}</p>
      {glb && (
        <div className="viewer-toolbar" role="toolbar" aria-label="3D view controls">
          <button type="button" className="ghost vbtn" onClick={() => void saveArtifact(run.id, glb).catch(setErr)}>
            <IconDownload /> GLB
          </button>
        </div>
      )}
    </div>
  );
}

// ---- the viewer ------------------------------------------------------------------------------------------------------

type Phase = { k: "loading"; p: Progress } | { k: "ready" } | { k: "error"; error: unknown } | { k: "lost" };

function ThreeViewer({ run, glb, artifacts }: { run: Run; glb: Artifact; artifacts: Artifact[] }) {
  const hostRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const tipRef = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<BoardViewer | null>(null);
  const bufferRef = useRef<ArrayBuffer | null>(null);

  const [attempt, setAttempt] = useState(0);
  const [phase, setPhase] = useState<Phase>({ k: "loading", p: { stage: "download", loaded: 0, total: glb.size } });
  const [info, setInfo] = useState<ModelInfo | null>(null);
  const [bom, setBom] = useState<Map<string, PartInfo>>(new Map());
  const [hover, setHover] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [preset, setPreset] = useState<PresetId | null>("iso");
  const [explode, setExplode] = useState(0);
  const [parts, setParts] = useState(true);
  const [flipped, setFlipped] = useState(false);
  const [full, setFull] = useState(false);

  // the BOM adds value and part number to the selection chip
  const bomFile = findArtifact(artifacts, ART.bomCsv);
  const bomArtifact = bomFile && bomFile.size <= MAX_BOM_BYTES ? bomFile : undefined;
  const bomName = bomArtifact?.name;
  const glbRef = useRef(glb);
  glbRef.current = glb;

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    const curGlb = glbRef.current;
    const ac = new AbortController();
    let viewer: BoardViewer | null = null;
    let dead = false;
    setPhase({ k: "loading", p: { stage: "download", loaded: 0, total: curGlb.size } });
    setInfo(null);
    setHover(null);
    setSelected(null);
    setPreset("iso");
    setExplode(0);
    setParts(true);
    setFlipped(false);
    const stage = (s: Progress["stage"]) => setPhase((cur) => (cur.k === "loading" ? { k: "loading", p: { ...cur.p, stage: s } } : cur));
    (async () => {
      try {
        const [buffer, mod] = await Promise.all([
          fetchGlb(run.id, curGlb, ac.signal, (p) => !dead && setPhase({ k: "loading", p })),
          import("./viewers/threeScene"),
        ]);
        if (dead) return;
        bufferRef.current = buffer;
        viewer = new mod.BoardViewer(host, {
          onHover: (h: HoverInfo | null) => {
            setHover(h?.ref ?? null);
            const tip = tipRef.current;
            if (h && tip) tip.style.transform = `translate(${Math.round(h.x + 14)}px, ${Math.round(h.y + 18)}px)`;
          },
          onSelect: setSelected,
          onInteract: () => setPreset(null),
          onContextLost: () => setPhase({ k: "lost" }),
          onContextRestored: () => setPhase({ k: "ready" }),
        });
        viewerRef.current = viewer;
        const model = await viewer.load(buffer, stage);
        if (dead) return;
        setInfo(model);
        setPhase({ k: "ready" });
      } catch (e) {
        if (!dead) setPhase({ k: "error", error: e });
      }
    })();
    return () => {
      dead = true;
      ac.abort();
      viewerRef.current = null;
      viewer?.dispose();
    };
  }, [run.id, glb.name, glb.sha256, glb.size, attempt]);

  // value and part number for the chip; a failure only means the chip shows the reference alone
  useEffect(() => {
    setBom(new Map());
    if (!bomName) return;
    let dead = false;
    runsApi
      .artifactText(run.id, bomName)
      .then((t) => !dead && setBom(partsByRef(typeof t === "string" ? t : "")))
      .catch(() => undefined);
    return () => {
      dead = true;
    };
  }, [run.id, bomName]);

  useEffect(() => {
    const on = () => setFull(document.fullscreenElement === stageRef.current);
    document.addEventListener("fullscreenchange", on);
    return () => document.removeEventListener("fullscreenchange", on);
  }, []);

  const v = () => viewerRef.current;
  const ready = phase.k === "ready";
  const hasParts = (info?.refs.length ?? 0) > 0;

  const choosePreset = useCallback((p: PresetId) => {
    viewerRef.current?.setPreset(p);
    setPreset(p);
  }, []);
  const changeExplode = useCallback((x: number) => {
    setExplode(x);
    viewerRef.current?.setExplode(x);
  }, []);
  const toggleParts = useCallback((on: boolean) => {
    setParts(on);
    viewerRef.current?.setComponentsVisible(on);
  }, []);
  const doFlip = useCallback(() => {
    setFlipped((f) => {
      viewerRef.current?.setFlipped(!f);
      return !f;
    });
  }, []);
  const reset = useCallback(() => {
    const vw = viewerRef.current;
    vw?.select(null);
    vw?.setComponentsVisible(true);
    vw?.setFlipped(false);
    vw?.setExplode(0);
    vw?.setPreset("iso");
    setSelected(null);
    setParts(true);
    setFlipped(false);
    setExplode(0);
    setPreset("iso");
  }, []);
  const toggleFull = useCallback(() => {
    const el = stageRef.current;
    if (!el) return;
    if (document.fullscreenElement) void document.exitFullscreen();
    else void el.requestFullscreen?.().catch(() => undefined);
  }, []);
  const saveGlb = useCallback(() => {
    const b = bufferRef.current;
    if (b) saveBlob(new Blob([b], { type: "model/gltf-binary" }), `board-${run.id.slice(0, 8)}.glb`);
  }, [run.id]);

  function onKey(e: KeyboardEvent<HTMLDivElement>) {
    if (!ready || e.metaKey || e.ctrlKey || e.altKey) return;
    if ((e.target as HTMLElement).tagName === "INPUT" && (e.target as HTMLInputElement).type === "text") return;
    const p = presetForKey(e.key);
    if (p) choosePreset(p);
    else if (e.key === "r" || e.key === "R") reset();
    else if ((e.key === "e" || e.key === "E") && hasParts && parts) changeExplode(explode > 0.5 ? 0 : 1);
    else if (e.key === "Escape" && selected) {
      v()?.select(null);
      setSelected(null);
    } else return;
    e.preventDefault();
  }

  // a BOM of another design must not label this model's parts
  const bomOk = useMemo(() => (info ? bomMatches(bom, info.refs) : false), [bom, info]);
  const detail = (ref: string) => (bomOk ? bom.get(ref) : undefined);
  const tip = hover && hover !== selected ? hover : null;
  const sel = selected ? { ref: selected, bom: detail(selected), fp: viewerRef.current?.footprintOf(selected) ?? "" } : null;
  const progress = phase.k === "loading" ? phase.p : null;
  const pct = progress && progress.stage === "download" && progress.total ? Math.min(1, progress.loaded / progress.total) : null;

  return (
    <div
      ref={stageRef}
      className="three-stage"
      data-state={phase.k}
      data-full={full}
      tabIndex={0}
      onKeyDown={onKey}
      onPointerDown={(e) => {
        if (!(e.target as HTMLElement).closest("button,input,.viewer-toolbar")) stageRef.current?.focus({ preventScroll: true });
      }}
      aria-label="3D board viewer. Drag to orbit, scroll to zoom, right-drag to pan. Keys: 1 to 4 views, R reset, E explode."
    >
      <div ref={hostRef} className="three-host" />

      <div className="viewer-fig label">{FIG.threeD}</div>
      {info && (
        <div className="viewer-fig label three-dims" role="group" aria-label="Board dimensions">
          <span>{formatDims(info.size)}</span>
          {hasParts && <span>{info.refs.length} parts</span>}
        </div>
      )}

      {sel && ready && (
        <div className="three-chip" role="status">
          <span className="three-chip-ref">{sel.ref}</span>
          <span className="three-chip-body">
            {sel.bom?.value && <span className="three-chip-value">{sel.bom.value}</span>}
            {sel.bom?.part && <span className="three-chip-part label">{sel.bom.part}</span>}
            {!sel.bom?.value && !sel.bom?.part && sel.fp && <span className="three-chip-part label">{sel.fp}</span>}
          </span>
          <button
            type="button"
            className="ghost icon-btn three-chip-x"
            aria-label="Clear selection"
            title="Clear selection (Esc)"
            onClick={() => {
              v()?.select(null);
              setSelected(null);
            }}
          >
            <IconX />
          </button>
        </div>
      )}

      <div ref={tipRef} className="three-tip" data-show={!!tip && ready} aria-hidden="true">
        {tip}
        {tip && detail(tip)?.value ? <span className="three-tip-value"> · {detail(tip)?.value}</span> : null}
      </div>

      {ready && info && !hasParts && (
        <p className="viewer-fig label three-note" role="note">
          Bare board: component models are not available on this build
        </p>
      )}

      {ready && (
        <div className="viewer-toolbar" role="toolbar" aria-label="3D view controls">
          <div className="vgroup" role="group" aria-label="View">
            {PRESET_IDS.map((id, i) => (
              <button key={id} type="button" className="ghost vbtn" aria-pressed={preset === id} title={`${PRESET_LABELS[id]} view (${i + 1})`} onClick={() => choosePreset(id)}>
                {PRESET_LABELS[id]}
              </button>
            ))}
          </div>
          <div className="vgroup">
            <label className="three-explode" title="Lift the components off the board (E)">
              <IconLayers />
              <span>Explode</span>
              <input
                type="range"
                min={0}
                max={100}
                step={1}
                value={Math.round(explode * 100)}
                disabled={!hasParts || !parts}
                aria-label="Explode"
                style={{ "--fill": `${Math.round(explode * 100)}%` } as CSSProperties}
                onChange={(e) => changeExplode(Number(e.target.value) / 100)}
              />
            </label>
          </div>
          <div className="vgroup">
            <button type="button" className="ghost vbtn" aria-pressed={parts} disabled={!hasParts} title="Show or hide the components" onClick={() => toggleParts(!parts)}>
              <IconChip />
              <span className="vbtn-text">Parts</span>
            </button>
            <button type="button" className="ghost vbtn" aria-pressed={flipped} title="Flip the board over" onClick={doFlip}>
              <IconFlip />
              <span className="vbtn-text">Flip</span>
            </button>
            <button type="button" className="ghost vbtn" title="Back to the first view (R)" onClick={reset}>
              <IconReset />
              <span className="vbtn-text">Reset</span>
            </button>
          </div>
          <div className="vgroup">
            <button type="button" className="ghost vbtn icon-btn" title={full ? "Exit full screen" : "Full screen"} aria-label={full ? "Exit full screen" : "Full screen"} aria-pressed={full} onClick={toggleFull}>
              {full ? <IconExitFullscreen /> : <IconFullscreen />}
            </button>
            <button type="button" className="ghost vbtn icon-btn" title="Download the GLB model" aria-label="Download the GLB model" onClick={saveGlb}>
              <IconDownload />
            </button>
          </div>
        </div>
      )}

      {progress && (
        <ViewerLoading
          overlay
          fig={FIG.threeD}
          what="model"
          label={progress.stage === "download" ? `Downloading the model${progress.total ? ` · ${mb(progress.loaded)} / ${mb(progress.total)} MB` : ""}` : progress.stage === "parse" ? "Reading the model" : "Building the scene"}
          progress={pct}
        />
      )}
      {phase.k === "error" && <ViewerError overlay fig={FIG.threeD} what="3D model" error={phase.error} onRetry={() => setAttempt((a) => a + 1)} />}
      {phase.k === "lost" && (
        <CanvasEmpty overlay role="alert" fig={FIG.threeD} title="Graphics context lost" state="failed" message="Waiting for the browser to restore it.">
          <div className="canvas-actions">
            <button type="button" onClick={() => setAttempt((a) => a + 1)}>
              Reload the viewer
            </button>
          </div>
        </CanvasEmpty>
      )}
      <p className="sr-only" aria-live="polite">
        {sel ? `Selected ${sel.ref}${sel.bom?.value ? `, ${sel.bom.value}` : ""}` : ""}
      </p>
    </div>
  );
}
