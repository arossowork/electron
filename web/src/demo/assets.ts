// The generated demo files in `./assets/` (`npm run demo:assets`, see assets/README.md): the schematic and PCB layer
// SVGs, the GLB, the net map and the BOM of one real board. They are not in git, so every one of them may be absent:
// the globs below are empty then (a static `import x from "./assets/board.glb"` would break the build). Fixtures
// serve the ones that exist; the viewers show their normal "not available" state for the others.

import { demoNotice } from "../api/transport";

const urls = import.meta.glob<string>(["./assets/*.glb", "./assets/*.svg", "./assets/sch_nets.json"], {
  query: "?url",
  import: "default",
  eager: true,
});
const texts = import.meta.glob<string>(["./assets/bom.csv", "./assets/sch_nets.json", "./assets/sch.svg"], {
  query: "?raw",
  import: "default",
  eager: true,
});

/** The URL the dev server or the build serves the asset at, or undefined when the file was not generated. */
export const assetUrl = (name: string): string | undefined => urls[`./assets/${name}`];
/** The text of a small asset (`bom.csv`, `sch_nets.json`, `sch.svg`), or undefined when it was not generated. */
export const assetText = (name: string): string | undefined => texts[`./assets/${name}`];
export const hasAsset = (name: string): boolean => assetUrl(name) !== undefined || assetText(name) !== undefined;

/** Every file the script writes. */
export const ASSET_NAMES = ["board.glb", "sch.svg", "sch_nets.json", "bom.csv", "pcb_f_cu.svg", "pcb_b_cu.svg", "pcb_f_silks.svg", "pcb_b_silks.svg", "pcb_edge_cuts.svg"] as const;
export const missingAssets = (): string[] => ASSET_NAMES.filter((n) => !hasAsset(n));

export const ASSETS_HINT = "Demo mode: a file of the sample board was not generated here. Run `npm run demo:assets -- <project>/build` in web/ (see src/demo/assets/README.md).";

// the viewers say why a file is missing (api/transport.ts): the demo chunk loads before the first request is answered
if (missingAssets().length) demoNotice.assets = ASSETS_HINT;
