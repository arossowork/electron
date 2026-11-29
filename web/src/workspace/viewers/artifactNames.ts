// Every artifact name the 2D viewers read, in one place. The engine exports them from the fab stage
// (`kicad-cli ... export svg`) and the platform records them as flat run artifacts; if a name shifts, change it here.

export const ART = {
  /** Schematic sheet, SVG from `kicad-cli sch export svg`. */
  schSvg: "fab/sch_svg",
  schPdf: "fab/sch_pdf",
  /** The net map of the sheet (JSON, schematic mm): the hover highlight. Optional; runs from before it have none. */
  schNets: "sch/sch_nets",
  /** Raw KiCad schematic (download fallback). */
  schRaw: "sch/schematic",
  /** Whole board, top and bottom view (fallback when the per-layer SVGs are missing). */
  pcbSvg: "fab/pcb_svg",
  pcbBottomSvg: "fab/pcb_bottom_svg",
  /** Per-layer SVGs, identical framing (`pcb export svg --mode-multi --page-size-mode 2`; the keys of `spec.FAB_OUTPUTS`). */
  fCu: "fab/pcb_layer_f_cu",
  bCu: "fab/pcb_layer_b_cu",
  fSilk: "fab/pcb_layer_f_silk",
  bSilk: "fab/pcb_layer_b_silk",
  edge: "fab/pcb_layer_edge",
  /** Inner copper layers: `fab/pcb_layer_in1_cu`, `fab/pcb_layer_in2_cu`, ... */
  innerCu: /^fab\/pcb_layer_in(\d+)_cu$/,
  /** Raw KiCad board (download fallback). */
  pcbRaw: "layout_select/board",
  /** 3D model (GLB from `kicad-cli pcb export glb`) and the static top render, the 3D tab's fallback. */
  boardGlb: "fab/board_glb",
  boardPng: "fab/board_png",
  bomCsv: "fab/bom_csv",
  cplCsv: "fab/cpl_csv",
  score: "score.json",
} as const;

/** The stage that exports the viewer files. */
export const EXPORT_STAGE = "fab";
