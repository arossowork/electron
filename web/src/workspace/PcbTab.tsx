import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { runs, type Artifact, type Run } from "../api/api";
import { useLoad } from "../components/ui";
import { findArtifact, type TabProps } from "./types";
import { ART, EXPORT_STAGE } from "./viewers/artifactNames";
import { availability } from "./viewers/availability";
import { PanZoomView } from "./viewers/PanZoomView";
import { activePreset, applyPreset, layerDefs, stackOrder, type LayerDef, type PresetId } from "./viewers/pcbLayers";
import { PX_PER_MM } from "./viewers/svgProcess";
import { useSvg, useSvgList, type SvgRequest } from "./viewers/useSvg";
import { ViewerError, ViewerLoading } from "./CanvasStates";
import { DownloadMenu, SvgMount, ViewerEmpty, type MenuItem } from "./viewers/ViewerStates";
import { FIG, PCB_STAGES } from "./viewers/tabMeta";
import { IconFlip, IconLayers } from "../components/icons";

const PRESETS: Array<{ id: PresetId; label: string }> = [
  { id: "top", label: "Top" },
  { id: "bottom", label: "Bottom" },
  { id: "copper", label: "All copper" },
];

export function PcbTab({ run, artifacts }: TabProps) {
  const layers = useMemo(() => layerDefs(artifacts), [artifacts]);
  const avail = availability({
    run,
    artifacts,
    wanted: [ART.fCu, ART.bCu, ART.edge, ART.fSilk, ART.bSilk, ART.pcbSvg, ART.pcbBottomSvg, ...layers.map((l) => l.artifact.name)],
    stages: [EXPORT_STAGE, ...PCB_STAGES.filter((s) => s !== EXPORT_STAGE)],
    label: "board drawing",
    raw: ART.pcbRaw,
  });
  if (avail.kind === "empty") return <ViewerEmpty fig={FIG.pcb} title="Board layout" run={run} avail={avail} rawLabel=".kicad_pcb" />;
  if (layers.length) return <LayerViewer run={run} artifacts={artifacts} layers={layers} />;
  return <WholeBoardViewer run={run} artifacts={artifacts} />;
}

function menuItems(artifacts: Artifact[], name: string): MenuItem[] {
  const base = name || "board";
  return [
    { key: "raw", label: "KiCad board", hint: ".kicad_pcb", artifact: findArtifact(artifacts, ART.pcbRaw), filename: `${base}.kicad_pcb` },
    { key: "top", label: "Board SVG, top", hint: ".svg", artifact: findArtifact(artifacts, ART.pcbSvg), filename: `${base}-top.svg` },
    { key: "bottom", label: "Board SVG, bottom", hint: ".svg", artifact: findArtifact(artifacts, ART.pcbBottomSvg), filename: `${base}-bottom.svg` },
  ].filter((i) => i.artifact || i.key === "raw");
}

/** Board facts from the run's score card, when it has them. */
function useBoardFacts(run: Run, artifacts: Artifact[]): { vias?: number } {
  const has = !!findArtifact(artifacts, ART.score);
  const score = useLoad(() => (has ? runs.artifactJson<{ vias?: number }>(run.id, ART.score) : Promise.resolve({} as { vias?: number })), `pcb-score:${run.id}:${has}`);
  const v = score.data?.vias;
  return { vias: typeof v === "number" ? v : undefined };
}

function LayerViewer({ run, artifacts, layers }: { run: Run; artifacts: Artifact[]; layers: LayerDef[] }) {
  const [visible, setVisible] = useState<Record<string, boolean>>(() => Object.fromEntries(layers.map((l) => [l.id, true])));
  const [flipped, setFlipped] = useState(false);
  const [copper, setCopper] = useState(0.9);
  // pours (zone fills) cover most of a board: off by default so that tracks and pads read first
  const [pours, setPours] = useState(false);
  const [open, setOpen] = useState(() => typeof window === "undefined" || window.innerWidth >= 760);
  const facts = useBoardFacts(run, artifacts);

  const reqs: SvgRequest[] = useMemo(
    () => layers.filter((l) => visible[l.id] !== false).map((l) => ({ id: l.id, artifact: l.artifact, mode: "layer" as const })),
    [layers, visible],
  );
  const { states, retry } = useSvgList(run.id, reqs);
  const ready = layers.filter((l) => states[l.id]?.status === "ready" && states[l.id].data);
  const first = ready[0] ? states[ready[0].id].data : undefined;
  const failed = layers.filter((l) => visible[l.id] !== false && states[l.id]?.status === "error");
  const pending = layers.filter((l) => visible[l.id] !== false && (!states[l.id] || states[l.id].status === "loading"));

  const lastSize = useRef<{ w: number; h: number; name: string | null } | null>(null);
  if (first) lastSize.current = { w: first.vbW, h: first.vbH, name: first.name };

  if (!first) {
    if (failed.length) return <ViewerError fig={FIG.pcb} what="board" error={states[failed[0].id].error} onRetry={retry} />;
    if (layers.some((l) => visible[l.id] !== false))
      return <ViewerLoading fig={FIG.pcb} what="board" phase={states[pending[0]?.id ?? ""]?.phase} />;
  }

  const order = stackOrder(layers, flipped);
  const z = (id: string) => order.findIndex((l) => l.id === id);
  return (
    <PcbShell
      run={run}
      artifacts={artifacts}
      layers={layers}
      visible={visible}
      setVisible={setVisible}
      flipped={flipped}
      setFlipped={setFlipped}
      copper={copper}
      setCopper={setCopper}
      pours={pours}
      setPours={setPours}
      open={open}
      setOpen={setOpen}
      facts={facts}
      size={lastSize.current}
      nothing={!first}
      busy={pending.length > 0}
      failed={failed.length > 0}
      retry={retry}
    >
      {layers.map((l) => {
        const st = states[l.id];
        if (visible[l.id] === false || st?.status !== "ready" || !st.data) return null;
        return (
          <div key={l.id} className={`pcb-layer kind-${l.kind}`} data-layer={l.id} data-side={l.side} style={{ zIndex: z(l.id) + 1, ["--layer" as string]: `var(${l.color})` } as CSSProperties}>
            <SvgMount svg={st.data.svg} />
          </div>
        );
      })}
    </PcbShell>
  );
}

interface ShellProps {
  run: Run;
  artifacts: Artifact[];
  layers: LayerDef[];
  visible: Record<string, boolean>;
  setVisible: (v: Record<string, boolean>) => void;
  flipped: boolean;
  setFlipped: (f: boolean) => void;
  copper: number;
  setCopper: (n: number) => void;
  pours: boolean;
  setPours: (p: boolean) => void;
  open: boolean;
  setOpen: (o: boolean) => void;
  facts: { vias?: number };
  size: { w: number; h: number; name: string | null } | null;
  busy?: boolean;
  failed?: boolean;
  retry?: () => void;
  nothing?: boolean;
  children?: React.ReactNode;
}

/** The canvas is wide enough for the layer panel to sit beside the board instead of over it. */
function useWideEnough(px: number): boolean {
  const [ok, setOk] = useState(() => typeof window === "undefined" || window.innerWidth >= px);
  useEffect(() => {
    const on = () => setOk(window.innerWidth >= px);
    window.addEventListener("resize", on);
    return () => window.removeEventListener("resize", on);
  }, [px]);
  return ok;
}

function PcbShell(p: ShellProps) {
  const { layers, visible, setVisible, flipped, setFlipped, copper, setCopper, pours, setPours, open, setOpen, size } = p;
  const active = activePreset(visible, flipped, layers);
  const panelFits = useWideEnough(760);
  const cuCount = layers.filter((l) => l.kind === "cu").length;
  const hasSilk = layers.some((l) => l.kind === "silk");
  const panel = (
    <aside className={`layer-panel${open ? " open" : ""}`} aria-label="Layers">
      <button type="button" className="ghost layer-head" aria-expanded={open} onClick={() => setOpen(!open)}>
        <IconLayers />
        <span className="label">Layers</span>
        <span className="layer-count">{layers.filter((l) => visible[l.id] !== false).length}/{layers.length}</span>
      </button>
      {open && (
        <div className="layer-body">
          <div className="presets" role="group" aria-label="Presets">
            {PRESETS.map((pr) => (
              <button
                key={pr.id}
                type="button"
                className={`chip${active === pr.id ? " on" : ""}`}
                aria-pressed={active === pr.id}
                onClick={() => {
                  const next = applyPreset(pr.id, layers);
                  setVisible(next.visible);
                  if (next.flipped !== undefined) setFlipped(next.flipped);
                }}
              >
                {pr.label}
              </button>
            ))}
          </div>
          <ul className="layer-list">
            {layers.map((l) => (
              <li key={l.id}>
                <label className="layer-row">
                  <input type="checkbox" checked={visible[l.id] !== false} onChange={(e) => setVisible({ ...visible, [l.id]: e.target.checked })} />
                  <span className="swatch" style={{ background: `var(${l.color})` }} aria-hidden="true" />
                  <span className="layer-name">{l.label}</span>
                  <span className="layer-sub">{l.sub}</span>
                </label>
              </li>
            ))}
          </ul>
          <div className="layer-opacity">
            <label htmlFor="cu-opacity">Copper opacity</label>
            <input id="cu-opacity" type="range" min={0.1} max={1} step={0.05} value={copper} onChange={(e) => setCopper(Number(e.target.value))} />
            <output htmlFor="cu-opacity">{Math.round(copper * 100)}%</output>
          </div>
          <label className="pours-row">
            <input type="checkbox" checked={pours} onChange={(e) => setPours(e.target.checked)} />
            Copper pours
          </label>
          <button type="button" className={`vbtn flip${flipped ? " on" : ""}`} aria-pressed={flipped} onClick={() => setFlipped(!flipped)}>
            <IconFlip />
            Flip board
            <span className="flip-state">{flipped ? "bottom view" : "top view"}</span>
          </button>
          <dl className="board-facts">
            {size && (
              <div>
                <dt className="label">Size</dt>
                <dd>
                  {size.w.toFixed(1)} × {size.h.toFixed(1)} mm
                </dd>
              </div>
            )}
            <div>
              <dt className="label">Copper</dt>
              <dd>{cuCount} {cuCount === 1 ? "layer" : "layers"}</dd>
            </div>
            {p.facts.vias !== undefined && (
              <div>
                <dt className="label">Vias</dt>
                <dd>{p.facts.vias}</dd>
              </div>
            )}
            {!hasSilk && (
              <div>
                <dt className="label">Silk</dt>
                <dd>not exported</dd>
              </div>
            )}
          </dl>
        </div>
      )}
    </aside>
  );
  const note = p.nothing ? "All layers are hidden" : p.busy ? "Loading layers…" : p.failed ? "A layer failed to load" : null;
  const name = size?.name ?? null;
  return (
    <PanZoomView
      className="pcb-viewer"
      stageClassName="pcb-board"
      label={`Board ${name ?? ""}${flipped ? ", bottom view" : ", top view"}`.trim()}
      width={(size?.w ?? 100) * PX_PER_MM}
      height={(size?.h ?? 60) * PX_PER_MM}
      resetKey={`${layers.map((l) => l.artifact.sha256).join("")}`}
      flipped={flipped}
      maxFit={3}
      insets={{ t: 44, b: 56, l: open && panelFits ? 296 : 0 }}
      caption={
        <>
          {FIG.pcb} · {flipped ? "BOTTOM" : "TOP"}
          {name ? ` · ${name}` : ""}
          {note && <span className="viewer-note"> · {note}</span>}
          {p.failed && p.retry && (
            <button type="button" className="ghost viewer-retry" onClick={p.retry}>
              Retry
            </button>
          )}
        </>
      }
      panel={panel}
      actions={<DownloadMenu run={p.run} items={menuItems(p.artifacts, name ?? "")} label="Download" />}
    >
      <div className="pcb-layers" data-view={flipped ? "bottom" : "top"} data-pours={pours ? "on" : "off"} style={{ ["--cu-op" as string]: copper } as CSSProperties}>
        {p.children}
      </div>
    </PanZoomView>
  );
}

/** No per-layer SVGs: the whole-board SVGs, with a Top / Bottom switch. */
function WholeBoardViewer({ run, artifacts }: { run: Run; artifacts: Artifact[] }) {
  const top = findArtifact(artifacts, ART.pcbSvg);
  const bottom = findArtifact(artifacts, ART.pcbBottomSvg);
  const [side, setSide] = useState<"top" | "bottom">(top ? "top" : "bottom");
  const artifact = side === "top" ? (top ?? bottom) : (bottom ?? top);
  const { state, retry } = useSvg(run.id, artifact, "plain");
  if (state.status === "error") return <ViewerError fig={FIG.pcb} what="board" error={state.error} onRetry={retry} />;
  if (state.status !== "ready" || !state.data) return <ViewerLoading fig={FIG.pcb} what="board" phase={state.phase} />;
  const { svg, vbW, vbH, name } = state.data;
  const panel =
    top && bottom ? (
      <div className="side-switch" role="group" aria-label="Board side">
        {(["top", "bottom"] as const).map((s) => (
          <button key={s} type="button" className={`chip${side === s ? " on" : ""}`} aria-pressed={side === s} onClick={() => setSide(s)}>
            {s === "top" ? "Top" : "Bottom"}
          </button>
        ))}
      </div>
    ) : undefined;
  return (
    <PanZoomView
      className="pcb-viewer"
      stageClassName="pcb-board"
      label={`Board ${name ?? ""}, ${side} view`.trim()}
      width={vbW * PX_PER_MM}
      height={vbH * PX_PER_MM}
      resetKey={`${artifact?.name}:${artifact?.sha256}`}
      insets={{ t: 44, b: 56, l: panel ? 150 : 0 }}
      maxFit={3}
      caption={
        <>
          {FIG.pcb} · {side === "top" ? "TOP" : "BOTTOM"}
          {name ? ` · ${name}` : ""}
        </>
      }
      panel={panel}
      actions={<DownloadMenu run={run} items={menuItems(artifacts, name ?? "")} label="Download" />}
    >
      <SvgMount svg={svg} />
    </PanZoomView>
  );
}
