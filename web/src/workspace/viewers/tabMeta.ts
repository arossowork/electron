// What the canvas knows about the viewer tabs without loading them: the figure captions and the stages whose run
// lights the tab's live dot. The tabs themselves are lazy chunks (workspace/tabs.ts), so nothing here may import them.

/** Engineering-drawing captions, one per viewer ("FIG. 0n"), shared by the loaded viewer, its empty state and its skeleton. */
export const FIG = {
  schematic: "FIG. 01 · SCHEMATIC",
  pcb: "FIG. 02 · PCB",
  threeD: "FIG. 03 · BOARD · 3D",
  bom: "FIG. 04 · BILL OF MATERIALS",
  report: "FIG. 05 · REPORT",
  files: "FIG. 06 · FILES",
} as const;

/** Stages whose run shows the live dot on each viewer tab. */
export const SCHEMATIC_STAGES = ["sch", "circuit"];
export const PCB_STAGES = ["layout", "fab"];
export const THREE_D_STAGES = ["fab", "layout"];
export const BOM_STAGES = ["fab", "parts"];
