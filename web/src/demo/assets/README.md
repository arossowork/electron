# Demo assets

Demo mode (`npm run dev:demo`, `npm run e2e:demo`) shows one sample board in the Schematic, PCB, 3D and BOM tabs. Its files
are real exports of a built hwflow project and about 13 MB, so they are **not in git**. Generate them once:

```
cd web
npm run demo:assets -- <project>/build      # for example ../projects/tube_preamp/build after `uv run hwflow build projects/tube_preamp`
```

The script copies the files the build's `fab/` folder already has and otherwise runs the same `kicad-cli` exports as
`export_fab()` in `src/hwflow/layout/board/kicad.py` (it finds `kicad-cli` like hwflow does: `$KICAD_CLI`, `PATH`, the macOS
app). It writes only into this folder.

| File | From |
|---|---|
| `board.glb` | `fab/pcb.glb`, or `kicad-cli pcb export glb --subst-models --include-silkscreen --include-soldermask` |
| `pcb_f_cu.svg`, `pcb_b_cu.svg`, `pcb_f_silks.svg`, `pcb_b_silks.svg`, `pcb_edge_cuts.svg` | `fab/pcb_<layer>.svg`, or `kicad-cli pcb export svg --layers <layer>` |
| `sch.svg` | `fab/schematic.svg`, or `kicad-cli sch export svg` |
| `sch_nets.json` | `build/<name>.sch_nets.json` (the net map of the `sch` stage) |
| `bom.csv` | `build/fab/bom.csv` |

`REPORT.md` and `status.json` are committed: the numbers are those of the tube preamp build and the requirement gate is
edited to read PASS, so the script leaves them alone (`--text` copies the build's own). The demo fixtures
(`../fixtures.ts`) read them when they load. The sample board is the tube preamp (211 parts, USD 309.29); the BOM, the
report and the status describe the same board, so keep them together if you build a demo around another one.

If `npm run test` keeps skipping the asset tests right after generating them, clear Vitest's cache once: `npx vitest run --clearCache`.

Without the generated files demo mode still runs: the tabs show "not available" with a hint to run this script, and the unit
tests and the e2e tests that need the files skip.
