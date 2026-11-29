import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { ART, EXPORT_STAGE } from "./viewers/artifactNames";
import { availability } from "./viewers/availability";
import { PanZoomView, type PanZoomHandle } from "./viewers/PanZoomView";
import { FIG } from "./viewers/tabMeta";
import { PX_PER_MM, type Bounds } from "./viewers/svgProcess";
import { useSvg, type SvgState } from "./viewers/useSvg";
import { useNetIndex } from "./viewers/useNetMap";
import {
  chipOf,
  highlightOf,
  hitKey,
  selectionKey,
  selectionOf,
  selectionRect,
  type ChipData,
  type Hit,
  type Rect,
  type SearchResult,
  type Selection,
} from "./viewers/netmap";
import { SchOverlay } from "./viewers/SchOverlay";
import { SchChip } from "./viewers/SchChip";
import { SchSearch } from "./viewers/SchSearch";
import type { ViewBox } from "./viewers/overlay";
import type { View } from "./viewers/panzoom";
import { ViewerError, ViewerLoading } from "./CanvasStates";
import { DownloadMenu, SvgMount, ViewerEmpty, type MenuItem } from "./viewers/ViewerStates";
import { findArtifact, type TabProps } from "./types";
import type { Artifact, Run } from "../api/api";


export function SchematicTab({ run, artifacts }: TabProps) {
  const avail = availability({
    run,
    artifacts,
    wanted: [ART.schSvg],
    stages: [EXPORT_STAGE],
    label: "schematic drawing",
    raw: ART.schRaw,
  });
  if (avail.kind === "empty") return <ViewerEmpty fig={FIG.schematic} title="Schematic" run={run} avail={avail} rawLabel=".kicad_sch" />;
  return <SchematicViewer run={run} artifacts={artifacts} artifact={avail.artifact} />;
}

/** Room round the drawing in "fit", in mm (the dashed group frames and their titles are part of the drawing). */
const FIT_MARGIN_MM = 4;
/** Reach of the pointer in screen px: a pin is hit within PIN_PX, a wire within 0.7 of it (see NetIndex.hit). */
const PIN_PX = 7;
const CLICK_SLOP_PX = 4;
/** Below this zoom (1 = 100 %) the highlight marks are drawn bolder. */
const FAR_SCALE = 0.9;
const ORIGIN: ViewBox = { x: 0, y: 0, w: 0, h: 0 }; // kicad-cli writes viewBox="0 0 W H"

/** The part of the sheet that "fit" shows, in content px: the drawing plus a margin, else the whole page. */
export function fitBoxOf(bounds: Bounds | null, vbW: number, vbH: number): Rect | undefined {
  if (!bounds || bounds.w <= 0 || bounds.h <= 0) return undefined;
  const x0 = Math.max(0, bounds.x - FIT_MARGIN_MM);
  const y0 = Math.max(0, bounds.y - FIT_MARGIN_MM);
  const x1 = Math.min(vbW, bounds.x + bounds.w + FIT_MARGIN_MM);
  const y1 = Math.min(vbH, bounds.y + bounds.h + FIT_MARGIN_MM);
  return { x: x0 * PX_PER_MM, y: y0 * PX_PER_MM, w: (x1 - x0) * PX_PER_MM, h: (y1 - y0) * PX_PER_MM };
}

const mmRectToPx = (r: Rect, grow: number): Rect => ({ x: (r.x - grow) * PX_PER_MM, y: (r.y - grow) * PX_PER_MM, w: (r.w + 2 * grow) * PX_PER_MM, h: (r.h + 2 * grow) * PX_PER_MM });

function SchematicViewer({ run, artifacts, artifact }: { run: Run; artifacts: Artifact[]; artifact: Artifact }) {
  const { state, retry } = useSvg(run.id, artifact, "schematic");
  if (state.status === "error") return <ViewerError fig={FIG.schematic} what="schematic" error={state.error} onRetry={retry} />;
  if (state.status !== "ready" || !state.data) return <ViewerLoading fig={FIG.schematic} what="schematic" phase={state.phase} />;
  return <SchematicCanvas run={run} artifacts={artifacts} artifact={artifact} data={state.data} />;
}

function SchematicCanvas({ run, artifacts, artifact, data }: { run: Run; artifacts: Artifact[]; artifact: Artifact; data: NonNullable<SvgState["data"]> }) {
  const { svg, vbW, vbH, name, bounds } = data;
  const index = useNetIndex(run.id, findArtifact(artifacts, ART.schNets));
  const handle = useRef<PanZoomHandle>(null);
  const chipRef = useRef<HTMLDivElement>(null);
  const overlayRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const pointer = useRef<{ x: number; y: number } | null>(null); // viewport px, for the chip under the pointer
  const [hover, setHover] = useState<Hit | null>(null);
  const [pinned, setPinned] = useState<Selection | null>(null);
  const fitBox = useMemo(() => fitBoxOf(bounds, vbW, vbH), [bounds, vbW, vbH]);

  // a different drawing or net map starts without a selection
  useEffect(() => {
    setHover(null);
    setPinned(null);
  }, [artifact.sha256, index]);

  const hoverSel = useMemo(() => (hover && hover.kind !== "symbol" ? selectionOf(hover) : null), [hover]);
  const shown = hoverSel ?? pinned;
  const highlight = useMemo(() => (index ? highlightOf(index, shown) : null), [index, shown]);

  // what the chip says: the hovered thing under the pointer, else the pinned selection docked at the top
  const chip = useMemo<{ data: ChipData; mode: "hover" | "pinned" } | null>(() => {
    if (!index) return null;
    if (hover?.kind === "symbol") {
      const sym = index.symbolsOf(hover.ref).find((x) => x.unit === hover.unit);
      return { data: { title: index.name(hover.ref, hover.unit), sub: sym?.value ?? "", pins: [], more: 0 }, mode: "hover" };
    }
    if (hoverSel) {
      const d = chipOf(index, hoverSel);
      return d && { data: d, mode: "hover" };
    }
    const d = chipOf(index, pinned);
    return d && { data: d, mode: "pinned" };
  }, [index, hover, hoverSel, pinned]);

  const placeChip = useCallback(() => {
    const el = chipRef.current;
    const vp = handle.current?.viewport();
    const p = pointer.current;
    if (!el || !vp) return;
    if (el.dataset.mode !== "hover" || !p) {
      el.style.transform = "";
      return;
    }
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    const left = p.x + 16 + w > vp.clientWidth - 8 ? Math.max(8, p.x - 16 - w) : p.x + 16;
    const top = p.y + 20 + h > vp.clientHeight - 64 ? Math.max(8, p.y - 18 - h) : p.y + 20;
    el.style.transform = `translate(${left.toFixed(0)}px, ${top.toFixed(0)}px)`;
  }, []);
  useLayoutEffect(placeChip, [chip, placeChip]);

  // hit testing: pointer moves are applied once per animation frame; a drag is a pan, not a hover
  useEffect(() => {
    const h = handle.current;
    const vp = h?.viewport();
    if (!h || !vp || !index) return;
    let raf = 0;
    let dragging = false;
    let down: { x: number; y: number } | null = null;
    const test = (clientX: number, clientY: number): { hit: Hit | null; local: { x: number; y: number } } => {
      const r = vp.getBoundingClientRect();
      const v = h.view();
      const k = v.scale * PX_PER_MM; // px per mm on screen
      const local = { x: clientX - r.left, y: clientY - r.top };
      return { hit: index.hit((local.x - v.x) / k, (local.y - v.y) / k, PIN_PX / k), local };
    };
    const apply = () => {
      raf = 0;
      const p = pointer.current;
      if (!p || dragging) return;
      const r = vp.getBoundingClientRect();
      const { hit } = test(p.x + r.left, p.y + r.top);
      setHover((prev) => (hitKey(prev) === hitKey(hit) ? prev : hit));
      placeChip();
    };
    const schedule = () => {
      if (!raf) raf = requestAnimationFrame(apply);
    };
    const onMove = (e: PointerEvent) => {
      if (e.pointerType === "touch") return;
      pointer.current = { x: e.clientX - vp.getBoundingClientRect().left, y: e.clientY - vp.getBoundingClientRect().top };
      if (dragging) return;
      schedule();
    };
    const onLeave = () => {
      pointer.current = null;
      setHover(null);
    };
    const onDown = (e: PointerEvent) => {
      if (e.button !== 0) return;
      dragging = true;
      down = { x: e.clientX, y: e.clientY };
      setHover(null);
    };
    const onUp = (e: PointerEvent) => {
      dragging = false;
      if (!down || e.button !== 0) return;
      const moved = Math.hypot(e.clientX - down.x, e.clientY - down.y);
      down = null;
      if (moved > CLICK_SLOP_PX) return;
      const sel = selectionOf(test(e.clientX, e.clientY).hit);
      setPinned((prev) => (!sel || selectionKey(prev) === selectionKey(sel) ? null : sel));
      if (e.pointerType !== "touch") schedule();
    };
    const onCancel = () => {
      dragging = false;
      down = null;
    };
    const onWheel = () => schedule();
    vp.addEventListener("pointermove", onMove);
    vp.addEventListener("pointerleave", onLeave);
    vp.addEventListener("pointerdown", onDown);
    vp.addEventListener("pointerup", onUp);
    vp.addEventListener("pointercancel", onCancel);
    vp.addEventListener("wheel", onWheel, { passive: true });
    return () => {
      cancelAnimationFrame(raf);
      vp.removeEventListener("pointermove", onMove);
      vp.removeEventListener("pointerleave", onLeave);
      vp.removeEventListener("pointerdown", onDown);
      vp.removeEventListener("pointerup", onUp);
      vp.removeEventListener("pointercancel", onCancel);
      vp.removeEventListener("wheel", onWheel);
    };
  }, [index, placeChip]);

  // keys of the viewer: Escape clears the selection, / goes to the search box (only while this tab is on screen)
  useEffect(() => {
    if (!index) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      const root = handle.current?.root();
      if (!root || root.getClientRects().length === 0) return;
      const t = e.target as HTMLElement | null;
      const typing = !!t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA");
      if (e.key === "Escape" && !typing) setPinned(null);
      else if (e.key === "/" && !typing) {
        e.preventDefault();
        searchRef.current?.focus();
        searchRef.current?.select();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [index]);

  const pick = useCallback(
    (r: SearchResult) => {
      if (!index) return;
      const sel: Selection = r.kind === "net" ? { kind: "net", net: r.name } : { kind: "symbol", ref: r.ref ?? r.name, unit: r.unit ?? 1 };
      const rect = selectionRect(index, sel);
      setHover(null);
      setPinned(sel);
      searchRef.current?.blur(); // Escape then clears the selection
      if (rect) handle.current?.flyTo(mmRectToPx(rect, sel.kind === "net" ? 10 : 28), { maxScale: 4 });
    },
    [index],
  );

  // zoomed out, the sheet is a few px per part: the highlight gets bolder marks (CSS, `data-far`), set on one node
  const onView = useCallback((v: View) => overlayRef.current?.toggleAttribute("data-far", v.scale < FAR_SCALE), []);

  const menu: MenuItem[] = [
    { key: "pdf", label: "PDF", hint: ".pdf", artifact: findArtifact(artifacts, ART.schPdf), filename: `${name ?? "schematic"}.pdf` },
    { key: "svg", label: "SVG", hint: ".svg", artifact, filename: `${name ?? "schematic"}.svg` },
    {
      key: "raw",
      label: "KiCad schematic",
      hint: ".kicad_sch",
      artifact: findArtifact(artifacts, ART.schRaw),
      filename: `${name ?? "schematic"}.kicad_sch`,
    },
  ].filter((i) => i.artifact || i.key === "pdf" || i.key === "raw");
  return (
    <PanZoomView
      className="sch-viewer"
      stageClassName="sch-paper"
      label={`Schematic ${name ?? ""}`.trim()}
      width={vbW * PX_PER_MM}
      height={vbH * PX_PER_MM}
      fitBox={fitBox}
      handleRef={handle}
      onView={onView}
      resetKey={`${artifact.name}:${artifact.sha256}`}
      insets={{ t: 44, b: 56 }}
      caption={
        <>
          {FIG.schematic}
          {name ? ` · ${name}` : ""}
        </>
      }
      panel={
        index && (
          <>
            <SchSearch index={index} inputRef={searchRef} onPick={pick} />
            {chip && <SchChip ref={chipRef} data={chip.data} mode={chip.mode} onClear={() => setPinned(null)} />}
          </>
        )
      }
      actions={<DownloadMenu run={run} items={menu} label="Download" />}
    >
      <SvgMount svg={svg} />
      {/* the net highlight: same box as the drawing, inside the transformed wrapper (see viewers/overlay.ts) */}
      <div ref={overlayRef} className="sch-overlay" data-overlay="schematic" data-hot={hover ? "" : undefined}>
        {index && <SchOverlay vb={ORIGIN} size={{ w: vbW, h: vbH }} highlight={highlight} />}
      </div>
    </PanZoomView>
  );
}
