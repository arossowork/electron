import type { Artifact } from "../../api/api";
import { ART } from "./artifactNames";

export type LayerKind = "cu" | "silk" | "edge";

export interface LayerDef {
  id: string;
  /** KiCad layer name. */
  label: string;
  /** Plain description. */
  sub: string;
  kind: LayerKind;
  side: "front" | "back" | "inner" | "both";
  /** CSS custom property that holds the layer colour (styles/viewers.css). */
  color: string;
  artifact: Artifact;
}

const find = (artifacts: Artifact[], name: string) => artifacts.find((a) => a.name === name);

/** The layers this run has SVGs for, in panel order (front to back). Missing layers are simply absent. */
export function layerDefs(artifacts: Artifact[]): LayerDef[] {
  const out: LayerDef[] = [];
  const add = (name: string, d: Omit<LayerDef, "artifact">) => {
    const artifact = find(artifacts, name);
    if (artifact) out.push({ ...d, artifact });
  };
  add(ART.fCu, { id: "fcu", label: "F.Cu", sub: "Front copper", kind: "cu", side: "front", color: "--pcb-fcu" });
  const inner = artifacts
    .map((a) => ({ a, m: ART.innerCu.exec(a.name) }))
    .filter((x): x is { a: Artifact; m: RegExpExecArray } => !!x.m)
    .sort((x, y) => Number(x.m[1]) - Number(y.m[1]));
  for (const { a, m } of inner) {
    const n = Number(m[1]);
    out.push({ id: `in${n}`, label: `In${n}.Cu`, sub: `Inner copper ${n}`, kind: "cu", side: "inner", color: `--pcb-in${((n - 1) % 4) + 1}`, artifact: a });
  }
  add(ART.bCu, { id: "bcu", label: "B.Cu", sub: "Back copper", kind: "cu", side: "back", color: "--pcb-bcu" });
  add(ART.fSilk, { id: "fsilk", label: "F.Silk", sub: "Front silkscreen", kind: "silk", side: "front", color: "--pcb-fsilk" });
  add(ART.bSilk, { id: "bsilk", label: "B.Silk", sub: "Back silkscreen", kind: "silk", side: "back", color: "--pcb-bsilk" });
  add(ART.edge, { id: "edge", label: "Edge", sub: "Board outline", kind: "edge", side: "both", color: "--pcb-edge" });
  return out;
}

/** Paint order, first is the bottom of the stack. The side being looked at ends up on top of the other. */
export function stackOrder(defs: LayerDef[], flipped: boolean): LayerDef[] {
  const by = (side: LayerDef["side"], kind: LayerKind) => defs.filter((d) => d.side === side && d.kind === kind);
  const front = by("front", "cu");
  const back = by("back", "cu");
  const inner = by("inner", "cu");
  const cu = flipped ? [...front, ...inner, ...back] : [...back, ...[...inner].reverse(), ...front];
  const silk = flipped ? [...by("front", "silk"), ...by("back", "silk")] : [...by("back", "silk"), ...by("front", "silk")];
  return [...cu, ...silk, ...defs.filter((d) => d.kind === "edge")];
}

export type PresetId = "top" | "bottom" | "copper";
export interface Preset {
  visible: Record<string, boolean>;
  flipped?: boolean;
}

/** Layer visibility for a preset. `copper` keeps the current side. */
export function applyPreset(id: PresetId, defs: LayerDef[]): Preset {
  const visible: Record<string, boolean> = {};
  for (const d of defs) {
    visible[d.id] =
      id === "top"
        ? d.side === "front" || d.side === "both"
        : id === "bottom"
          ? d.side === "back" || d.side === "both"
          : d.kind === "cu" || d.kind === "edge";
  }
  return id === "copper" ? { visible } : { visible, flipped: id === "bottom" };
}

/** The preset that matches the current state, if any (for the active chip). */
export function activePreset(visible: Record<string, boolean>, flipped: boolean, defs: LayerDef[]): PresetId | null {
  for (const id of ["top", "bottom", "copper"] as PresetId[]) {
    const p = applyPreset(id, defs);
    if (p.flipped !== undefined && p.flipped !== flipped) continue;
    if (defs.every((d) => (visible[d.id] !== false) === p.visible[d.id])) return id;
  }
  return null;
}
