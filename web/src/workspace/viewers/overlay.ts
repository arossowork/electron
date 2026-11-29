// Coordinates of the schematic net map (`sch/sch_nets`, see netmap.ts): per net a list of {ref, pin, x, y} in schematic mm,
// per symbol {ref, value, x, y, bbox}. The highlight (SchOverlay.tsx) is drawn in the `.sch-overlay` layer with them.
//
// The KiCad SVG has viewBox "0 0 W H" in mm, so schematic mm and SVG user space are the same numbers. The stage is the
// SVG at actual size (PX_PER_MM css px per mm) and the overlay layer sits inside the transformed wrapper, so an
// overlay element placed with `mmToStage` pans and zooms with the drawing and needs no extra maths.

import { PX_PER_MM } from "./svgProcess";

export interface ViewBox {
  x: number;
  y: number;
  w: number;
  h: number;
}

/** Schematic mm (as in the net map) to SVG user space. Identity while the viewBox starts at 0,0 (kicad-cli output). */
export const mmToSvg = (x: number, y: number, vb: ViewBox = { x: 0, y: 0, w: 0, h: 0 }): { x: number; y: number } => ({ x: x - vb.x, y: y - vb.y });

/** Schematic mm to a position in the stage, in css px at 100 % (what an absolutely positioned overlay child needs). */
export function mmToStage(x: number, y: number, vb?: ViewBox): { x: number; y: number } {
  const p = mmToSvg(x, y, vb);
  return { x: p.x * PX_PER_MM, y: p.y * PX_PER_MM };
}

/** A rectangle in schematic mm to stage px. */
export function rectToStage(r: { x: number; y: number; w: number; h: number }, vb?: ViewBox): { left: number; top: number; width: number; height: number } {
  const p = mmToStage(r.x, r.y, vb);
  return { left: p.x, top: p.y, width: r.w * PX_PER_MM, height: r.h * PX_PER_MM };
}
