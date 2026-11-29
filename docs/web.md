# Web UI on the platform API (#16)

`web/` is a Vite + React + TypeScript single-page app for the hosted platform (`services/platform`, API under `/api/v1`). It has no UI kit and no Tailwind: plain CSS files with custom-property tokens (light, dark, system). Runtime dependencies besides React: `react-router-dom`, `marked` and `dompurify` (the REPORT.md view), `three` (the 3D viewer, its own chunk) and the self-hosted fonts (`@fontsource-variable/geist`, `@fontsource-variable/geist-mono`, `@fontsource/instrument-serif`). The browser never gets a shell or an agent: everything goes through the API.

## Views

| Route | What |
|---|---|
| `/login`, `/signup`, `/verify?token=` | Sign in; sign up (with `HWPLATFORM_DEV_AUTO_VERIFY=true` the account exists at once and the UI signs in, otherwise it asks for the e-mailed token); verify |
| top bar | Projects, Evals, Settings, tenant switch (exchanges the current session via `/auth/switch-tenant` for a token scoped to the selected tenant), theme toggle, sign out |
| `/projects`, `/projects/:id` | Project list and create; design versions (drag and drop or choose `design.yaml`, `requirements.yaml`, `*.md` notes, a `.tar.gz` bundle), start a run, runs with status and verdict (refreshed from the project SSE stream) |
| `/evals`, `/evals/:id` | Evaluations of the tenant (suite, status, verdict); the selected one lists its design runs, owners and admins can promote a succeeded one as the baseline, and its `report` renders as Markdown (the same sanitizing as a run report) |
| `/runs/:id` | The run workspace (below): conversation rail and a tabbed canvas, live over SSE |
| `/settings` | Owner/admin only: Anthropic key for BYOK (store, status as `...last4`, delete; the key is cleared from the page after the request and never read back), members and invitations |
| `/accept-invite?token=` | Join a tenant from an invitation |

## Shell, theme, tokens

`components/Shell.tsx` is the signed-in frame: a compact top bar (brand, Projects, Evals, Settings, tenant, theme toggle, sign out) over the content. A top bar and not an icon rail, because the run workspace already has two columns (conversation, canvas) and should not lose a third strip of width; labels stay readable and the bar folds to icons under 720 px. Links resolve against the router `basename` (`BASE_URL`), so a path prefix such as `/platform/` works. Ordinary pages scroll in a centred 1000 px column; `/runs/:id` fills the area below the bar.

Styles are plain class-based CSS in `src/styles/`, imported by `main.tsx` in this order: `tokens.css` (custom properties), `base.css` (reset, type, focus ring, `.label` and `.caption` mono captions, `.display` serif headlines), `components.css` (card, buttons, inputs, tables, badge with status dot, dialog, markdown, notices), `shell.css` (top bar, theme toggle, page column), `pages.css` (auth, project and settings pages), `workspace.css` (rail, canvas, tabs, timeline, tiles), `overlay.css`, `viewers.css` (schematic, PCB and BOM) and `three.css` (3D only).

`overlay.css` is the one shared language of the four viewers, so that they look like parts of one product: the `FIG. 0n` caption at the top left, the `viewer-toolbar` (a glass strip made of `vgroup` groups of `ghost vbtn` buttons, `icon-btn` for icon-only ones), the download menu, the empty, loading (skeleton sheet and optional progress bar) and error states of the canvas, and the focus ring of the focusable viewer surfaces (`.pz-viewport`, `.three-stage`, `.bom-scroll`, `.canvas-panel`). Under 720 px a `vbtn` with a text label folds to a square icon button. A new viewer uses these classes and adds no toolbar CSS of its own.

- Palette. Monochrome zinc and one blue accent. Light: `--bg #fff`, `--raised #fafafa`, `--border #e4e4e7`, `--text #09090b`, `--muted #63636b`, `--faint #6e6e78`, `--accent #1d5be3`. Dark: `--bg #0a0a0c`, `--panel #0d0d10`, `--raised #131317`, `--elevated #1a1a1f`, `--composer #202025`, `--border #27272d`, `--text #f4f4f5`, `--muted #a1a1aa`, `--faint #8a8a94`, `--accent #60a5fa`. Status colours `--ok --bad --warn --run` (each with `-bg`) are tuned per theme. `--glass` is the translucent panel colour of the viewer overlays. Radius `--radius` 10 px, `--radius-lg` 16 px, `--radius-pill` 999 px; hairline 1 px borders, light shadows. `--surface` and `--surface-2` remain as aliases of `--panel` and `--elevated` for older markup.
- Contrast. Text and status colours meet WCAG AA (4.5:1 for text, 3:1 for large text and UI parts) in both themes on the surfaces they are used on. The muted and faint greys were darkened (light) or lightened (dark) for this. Check a changed token with a contrast script before you commit it; do not tune colours by eye.
- Type. Geist Sans for the UI (13 px body), Geist Mono for labels and data (10-11 px, uppercase, tracked), Instrument Serif for display headlines (page titles, empty states). Fonts come from fontsource and are imported in `main.tsx`; the CSP already has `font-src 'self'` and `vite.config.ts` sets `assetsInlineLimit: 0` so no font is inlined as a `data:` URI (which `font-src` would block). System fonts are the fallback.
- Theme. `light`, `dark` or `system`, chosen with the toggle in the top bar and stored in `localStorage` (`hwflow.theme`). `src/theme.ts` writes `data-theme` on `<html>` and `initTheme()` runs in `main.tsx` before the first render (the CSP forbids an inline script). Until it runs, `tokens.css` falls back to `prefers-color-scheme` for an `<html>` without the attribute, so "system" users do not see a flash. A change of the OS preference is followed while the choice is `system`. The PCB viewer keeps a dark board surface in both themes, by design.
- Motion and focus. `prefers-reduced-motion` turns animations and transitions off, including the accent frame of a running canvas, the skeleton shimmer and the intro turn of the 3D camera. Every control has a visible `:focus-visible` ring and is a real button, link or input. Icon-only buttons have an `aria-label` (`e2e/demo.spec.ts` checks this on every tab).
- Icons. Inline SVG in `components/icons.tsx`, shared by the shell and the viewers; no icon library.

## The run workspace

`/runs/:id` (`pages/RunPage.tsx`, which only wires `workspace/useRunData.ts` to `workspace/Workspace.tsx`) is two panes under the top bar.

Rail (left, about 380 px, drag or arrow keys on the separator to resize 280-640 px, double click resets, collapsible; width and state are in `localStorage`). Run title and status badge, the live state of the stream (`live`, `reconnecting (...)`), then
- a *design* run: the conversation (`workspace/Conversation.tsx`): the person's messages (queued until the agent's next turn), the agent's replies (Markdown, sanitized), open question cards answered inline (a select for options, an input otherwise; the recommended option preselected; critical questions flagged), the "answered by default" card with the form to replace a default, and the composer docked at the bottom with a gradient fade above it (Enter sends, Shift+Enter adds a line; read-only with the reason once the run has ended);
- a *build* run: no chat, so the stage timeline and a note; the composer is hidden.

Canvas (right). A tab bar and the selected tab; the tab is `?tab=` in the URL (`overview` is the default and has no parameter). The tab bar is a `tablist` (`role=tab`, `aria-selected`, `aria-controls`; Left and Right move and select, Home and End jump). A tab shows a small pulsing dot while its stages run. While the run is `running` an animated accent frame circles the canvas (not under reduced motion).

| Tab | File | Content |
|---|---|---|
| Overview | `workspace/OverviewTab.tsx` | verdict, status, times, error, score tiles (from `score.json`), stage timeline with progress, cancel button |
| Schematic | `SchematicTab.tsx` | the sheet as SVG on a pan and zoom surface (`viewers/PanZoomView.tsx`), recoloured for the theme, fitted to the drawing; net highlight, part tooltip and search from the net map (see Schematic net highlight); PDF download |
| PCB | `PcbTab.tsx` | per-layer SVGs stacked with identical framing: layer panel with presets, top and bottom side switch, copper pours off by default; falls back to the whole-board SVG |
| 3D | `ThreeDTab.tsx` | the GLB model (three.js), orbit, view presets, explode, parts on and off, flip, click a part for a chip with its value and part number (from the BOM); falls back to the static PNG |
| BOM | `BomTab.tsx` | `bom.csv` as a sortable, filterable table with totals; every column fits at 1440 px, long footprints are truncated with a `title` tooltip, and the table scrolls sideways only under about 900 px |
| Report | `ReportTab.tsx` | `REPORT.md`, sanitized Markdown, after the run ends |
| Files | `FilesTab.tsx` | the artifact table with downloads |
| Log | `LogTab.tsx` | the live event log, last 200 lines |

`workspace/CanvasStates.tsx` holds the shared states: `CanvasEmpty` (dot grid, `FIG. 0n` caption, headline, one line), `ViewerLoading` (skeleton sheet) and `ViewerError`. The captions and the stage lists of each viewer are in `viewers/tabMeta.ts`.

### Code splitting and tab state

The four viewer tabs are `React.lazy` components (`workspace/tabs.ts`). `Canvas.tsx` wraps each in an error boundary and `Suspense` with a `ViewerLoading` skeleton. If a chunk fails to load, the tab shows `ViewerError` and a retry that reloads the page. The three.js engine (`viewers/threeScene.ts`, the only file that imports `three`) is a further dynamic import, fetched when the 3D tab opens.

Production build chunks (`npm run build`, raw and gzip):

| Chunk | Before | After |
|---|---|---|
| main (`index-*.js`) | 468.00 kB, 148.13 kB gz | 419.65 kB, 132.27 kB gz |
| `threeScene` (three.js) | 667.17 kB, 167.23 kB gz | 667.17 kB, 167.24 kB gz |
| `useSvg` (shared by schematic and PCB) | in main | 15.12 kB, 6.33 kB gz |
| `ThreeDTab` | in main | 14.56 kB, 5.72 kB gz |
| `PcbTab` | in main | 9.40 kB, 3.44 kB gz |
| `BomTab` | in main | 7.92 kB, 3.09 kB gz |
| `ViewerStates` (shared) | in main | 3.60 kB, 1.44 kB gz |
| `SchematicTab` (with the net map index, highlight, chip and search) | in main | 17.04 kB, 6.42 kB gz |
| CSS (`index-*.css`, plus `ViewerStates` and `ThreeDTab` CSS) | 58.59 kB, 12.39 kB gz | 42.77 kB, 9.36 kB gz, plus 9.53 kB and 4.05 kB loaded with the tabs |

The first load drops by about 48 kB raw (16 kB gzip) and by 16 kB of CSS; the viewers load when their tab opens, and three.js was already a separate chunk. Vite still warns that `threeScene` is over 500 kB; that is expected and the warning is accepted.

Tabs keep their state. The Schematic, PCB, 3D and BOM tabs have `keepAlive`: once opened, a tab stays mounted and is only hidden (the `hidden` attribute) when another tab is selected. Zoom and pan, the PCB layer choice, the 3D camera and selection and the BOM filter and sort therefore survive a tab switch. A hidden tab costs nothing: the 3D scene renders on demand and also pauses through an `IntersectionObserver` and the page visibility, and the pan and zoom surface ignores a zero-size resize. A tab that was never opened is not mounted. `Workspace` keys the canvas by run id, so another run starts clean.

Every tab gets `TabProps` from `workspace/types.ts`: `{ run: Run; artifacts: Artifact[] }` (`artifacts` is empty until the run ends). `workspace/tabs.ts` lists the tabs once (label, icon, live-dot rule, render); a viewer author edits the tab's own file and adds a caption to `viewers/tabMeta.ts`. `findArtifact(artifacts, name)` and the stage helpers in `workspace/stages.ts` (`stageState`, `stagesNamed`) are there to use.

Under 900 px the rail and the canvas are two full-width views with a switch at the top (a design run opens on the conversation, a build run on the canvas). The page keeps what the old run page did: SSE with reconnect, questions and answers, chat, cancel, the report and artifacts after the terminal state, a 200-line log cap.

### Artifacts of a run (what exists on the platform)

`GET /runs/{id}/artifacts` lists run-level artifacts, recorded when the run is rendered (`activities/run.py: render_run`), so the list is empty while the run is active:

- `REPORT.md` (text/markdown), `status.json` (the full status), `score.json` (the `score` card of `status.json`, only if present), `manifest.json` (stored after the terminal transition);
- one `<stage key>/<output name>` per output of each non-attempt stage (`layout_attempt.*` files reach the run through `layout_select`), from `hwflow/pipeline/spec.py`: `sch/schematic` (`<name>.kicad_sch`), `sch/project`, `sim/sim` (tree), `layout_select/board` (`<name>.kicad_pcb`), `layout_select/drc`, `layout_select/placement`, `layout_select/krt_log`, `layout_select/auto` (tree), `post/post` (tree). A stage that crashed also has `<key>/logs`.
- the fab stage emits one flat artifact per viewer file, `fab/<key>` (`FAB_OUTPUTS` in `spec.py`, ADR 0001 section 2.3.1), so the viewers fetch a file with one request and no tree lookup.

The viewers read these names, all in `workspace/viewers/artifactNames.ts` (`ART`). If a name shifts, change it there and nowhere else.

| Artifact | Read by | Content |
|---|---|---|
| `fab/sch_svg` | Schematic | the sheet, SVG from `kicad-cli sch export svg` |
| `fab/sch_pdf` | Schematic | the PDF, download only |
| `sch/sch_nets` | Schematic | the net map (`hwflow.sch_nets/1`, JSON, schematic mm): pins, wires, labels and power symbols per net, symbol boxes. Optional: a run from before it has none and the sheet shows without highlight |
| `fab/pcb_svg`, `fab/pcb_bottom_svg` | PCB | whole board top and bottom; the fallback when the layer SVGs are missing |
| `fab/pcb_layer_f_cu`, `fab/pcb_layer_b_cu` | PCB | front and back copper |
| `fab/pcb_layer_f_silk`, `fab/pcb_layer_b_silk` | PCB | front and back silkscreen |
| `fab/pcb_layer_edge` | PCB | board outline |
| `fab/pcb_layer_in1_cu`, `fab/pcb_layer_in2_cu`, ... | PCB | inner copper layers (pattern `fab/pcb_layer_in<n>_cu`) |
| `fab/board_glb` | 3D | the model, from `kicad-cli pcb export glb` |
| `fab/board_png` | 3D | the static top render, the fallback when WebGL or the GLB is missing |
| `fab/bom_csv` | BOM, 3D | the bill of materials; the 3D tab joins it by reference designator to show value and part number |
| `fab/cpl_csv` | Files | the pick and place file |
| `sch/schematic`, `layout_select/board` | Schematic, PCB | the raw KiCad files, offered as a download when no SVG exists |
| `score.json` | Overview | the score tiles |

All per-layer SVGs share one framing (`pcb export svg --mode-single --page-size-mode 2`), so the viewer stacks them without any alignment. `viewers/availability.ts` decides from the stage state and the artifact list whether a viewer shows its file, waits ("Available when the layout stage completes") or explains that the file is missing.

KiCad writes `style="..."` attributes on nearly every SVG element. The viewers never insert the raw text: `viewers/svgProcess.ts` renames the attribute to `data-hw-style` in the text before `DOMParser` sees it, then converts the declarations to presentation attributes and classes and sanitizes the tree (see CSP below).

### Schematic net highlight

The SVG of `kicad-cli sch export svg` has no ids, so the viewer finds what is under the pointer from `sch/sch_nets` (`docs/schematic.md`, written by `hwflow.schematic.netmap`): per net the pins `{ref, pin, x, y}`, the wire segments, the boxes of labels and power symbols, and per symbol `{ref, unit, value, bbox}`, all in sheet mm. The map and the SVG are the same coordinate system (the SVG viewBox is `0 0 W H` in mm), so `overlay.ts` maps mm to the stage with a scale only (`mmToSvg`, `mmToStage`).

- `viewers/netmap.ts` (pure): `parseNetMap` validates the JSON, `NetIndex` is a bucket grid (6 mm cells) with `hit(x, y, tol)` (pin within the tolerance, else label box, power box, wire within 0.7 of it, else the part body), `search`, the units of multi-unit parts (`V4A`), and `highlightOf` and `chipOf` for a selection (a net, or one part). `viewers/useNetMap.ts` loads and caches one index per run and artifact hash; a missing, failed or invalid map resolves to null and the viewer behaves as it did before the map existed (no highlight, no search box, no error).
- Hovering a pin, wire, label or power symbol highlights the whole net: wires and pins glow in the accent colour (`--sch-hl`, the pin under the pointer in `--sch-hl-hot`), a veil of paper colour dims the rest with a hole over each part on the net, and a chip next to the pointer shows the net name, the pin and its value, the pin count and the pins (`R128.1, C122.2, ...`, twelve, then `+N more`). Hovering a part body shows its reference and value. A click pins the selection (the chip then docks at the top, with a clear button); Escape or a click on empty paper clears it. The pointer reach is 7 screen px (3 mm at most). Below 90 % zoom the marks are bolder (`data-far` on the overlay).
- The highlight is one SVG in mm inside `.sch-overlay` (`SchOverlay.tsx`): a few paths with `non-scaling-stroke`, not a restyle of the 48 000 paths of the drawing. The overlay is its own compositing layer, and the cursor is set on it rather than on the viewport: `cursor` is inherited, so a change on an ancestor of the drawing restyles every node (it cost about 500 ms per change in headless Chromium). All hit testing runs once per animation frame; a drag is a pan, not a hover.
- Search (`SchSearch.tsx`, `/` focuses it from anywhere on the tab, Escape clears): a part by reference (also a unit, `V4A`) or a net by name, exact, then prefix, then substring. Enter takes the first match, the arrows move. The pick pins the net or the part and flies to it (`PanZoomHandle.flyTo`, 420 ms, none under reduced motion).
- Fit and the first view show the drawing, not the page: `svgContentBounds` reads the box of rects, circles and path points from the SVG text (a page-sized rect is ignored) and `fitBoxOf` adds 4 mm. An A1 sheet with a drawing on a part of it now fills the view. It needs no net map.
- The dashed group frames are a role of their own (`#969696`, `--sch-frame`); wires and junctions (`#009600`) are `--sch-wire`, the group titles (`#0000C2`) `--sch-note`.

## Demo mode

There is no way to run the UI without the backend except this: `npm run dev:demo` (http://localhost:5174, `VITE_DEMO=1`) serves in-memory fixtures instead of the network, auth is bypassed (any sign-in works) and a banner says so. The seam is `src/api/transport.ts`: `client.ts` (requests, refresh) and `sse.ts` (streams) call `netFetch`, which in demo mode dynamically imports `src/demo/fetch.ts` (`demoFetch`, a function with the shape of `fetch`). `import.meta.env.VITE_DEMO` is replaced at build time, so the branch and the demo chunks are dropped from a production build (`npm run build` has none of it). A `VITE_DEMO=1 npm run build` bundles the generated demo assets when they exist (about 13 MB, most of it the GLB and the SVGs) and is meant for the CSP check below, not for deployment.

### Demo assets

The sample board's files are real exports of a built project and about 13 MB, so they are not in git. `src/demo/assets/` holds only what is committed: `README.md`, and `REPORT.md` and `status.json` (the numbers of the real tube preamp build, with the requirement gate edited to read PASS; the fixtures read them when they load, for the score and the report). Generate the rest once with `cd web && npm run demo:assets -- <project>/build` (a project after `uv run hwflow build <project>`): `board.glb`, `sch.svg`, `pcb_{f_cu,b_cu,f_silks,b_silks,edge_cuts}.svg`, `sch_nets.json` (the net map of the same sheet, served as `sch/sch_nets`) and `bom.csv`. `scripts/demo-assets.mjs` copies each file from the build's `fab/` folder when it is there, and otherwise runs the same `kicad-cli` export with the same flags as `export_fab()` in `src/hwflow/layout/board/kicad.py` (`kicad-cli` is found like hwflow does: `$KICAD_CLI`, `PATH`, the macOS app); the net map and the BOM are copied from `build/<name>.sch_nets.json` and `build/fab/bom.csv` and skipped with a message when the build has none; `--text` also copies the build's own report and status; it writes only inside the assets folder. The generated files are ignored by `web/.gitignore`.

`src/demo/assets.ts` finds them with `import.meta.glob`, so a missing file breaks neither `npm run build`, `npm run typecheck` nor `npm run test`. Fixtures list and serve only the files that exist. A viewer whose file is missing shows its normal "not available" state with the hint to run `npm run demo:assets` (`demoNotice` in `api/transport.ts`, set when the demo chunk loads). The unit tests on the demo BOM and net map and the e2e tests that open a viewer skip without their files (the skip message names them); the last e2e test runs only when something is missing and checks the hint. Vitest may need `npx vitest run --clearCache` once after the files first appear.

The demo is one coherent product, the tube preamp (`projects/tube_preamp`). The finished PASS run, its BOM, report, status, schematic, PCB layers and 3D model all describe the same board: 211 parts, 202 of them with a model in the GLB, a unit price per line and a total of USD 309.29. Keep it that way when you change a fixture.

`src/demo/`: `fixtures.ts` (typed with the generated schema: 2 projects, versions, members, evals, a finished PASS design run with its conversation, a FAILED build run), `world.ts` (the mutable state and a scripted live design run that starts when it is first opened: stages advance, agent messages arrive, an open question waits for the answer, then the run passes; reload to replay), `hub.ts` (event log and SSE `Response`s with `Last-Event-ID` replay), `fetch.ts` (the router, shapes as in ADR 0001 section 7), `assets.ts` and `assets/` (see Demo assets below). The demo run exposes them under the flat names of the table above (`fab/sch_svg`, `fab/pcb_layer_*`, `fab/board_glb`, `fab/bom_csv`, and so on). Actions work against the in-memory state (answer, chat, cancel, create project, upload, start run). A run started from the UI is queued for 1.5 s and then plays a scripted run through the same machine as the live run (`script.ts` holds what it says, `world.ts` plays it): about 65 s for a design run (stages, agent messages that quote the brief, one question that falls back to the recommended options after 25 s, `artifact.created` at the stages that produce the files, PASS with report and score; a message and the report say the board is the tube preamp sample, not a design from the brief) and about 60 s for a build run (the build stages, no agent, no chat). A chat message gets a short scripted reply; cancel ends the simulation. What the person creates (projects, version metadata without file contents, runs with their stage, chat, questions and event log) is kept in `sessionStorage` under `hwflow-demo/v1` (`store.ts`) and restored on load; a run in the middle of its script resumes at the step it had reached, and the open question keeps its remaining time. The live run of the fixtures is not saved and replays on a reload. A storage that throws or an entry that is corrupt or of another version is ignored. Clear the key (or close the tab) to start from the fixtures again; the demo banner has no reset control.

The demo schematic is the real output of the engine's schematic generator for the tube preamp (wires, junctions, power symbols; 3.2 MB SVG with `--no-background-color` as `export_fab` writes it, 150 kB net map, regenerated from `projects/tube_preamp` with `hwflow.schematic.sch.write_schematic` and `kicad-cli sch export svg --exclude-drawing-sheet --no-background-color`). Regenerate both files together when the generator changes: the e2e and unit tests check the net map against the SVG (pins and wire ends are path ends). `sch/schematic` is still a one-line placeholder, not the real `.kicad_sch`.

## Auth and the XSS trade-off

Login returns an access JWT (15 min) and an opaque refresh token in the JSON body; the API sets no cookie. The access token lives only in memory. The refresh token is kept in memory and in `sessionStorage` (per tab, gone when the tab closes), so a reload keeps the session. Refresh is single-flight: the token is single-use and a second use revokes the whole family on the server. A 401 triggers one refresh and one retry.

The cost: script running on the page (XSS) could read `sessionStorage`. The defences are the strict CSP set by nginx (`script-src 'self'`, no inline script, no `unsafe-eval`, `frame-ancestors 'none'`), React escaping, and DOMPurify on the only place that renders HTML (reports; raw HTML, images, forms and `javascript:` links are removed). A stolen refresh token is also detected when the real client refreshes next (reuse detection). An httpOnly cookie would need API changes (CSRF protection included); not done in M1.

## CSP and the production build

The nginx CSP (`web/nginx.conf.template`) is strict: `default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self' ${CSP_CONNECT_EXTRA}; base-uri 'none'; form-action 'self'; frame-ancestors 'none'; object-src 'none'`. The app needs no change to it. These are the rules that keep the code inside it:

- No inline `<script>` and no `eval`. The theme is set from `main.tsx`, not from `index.html`.
- No `style="..."` attribute in markup that the browser parses. React `style={{}}` props are fine (React sets them through the CSSOM). Parsed text is not: Chrome reports a `style-src-attr` violation for every `style` attribute that `DOMParser` sees, even in a detached document, and a KiCad SVG has thousands. `hideStyleAttrs` in `svgProcess.ts` solves it (`data-hw-style`, unit tested).
- No `blob:` or `data:` fonts, and no workers or WASM. three.js runs without Draco. Images are same origin or `data:`.
- Downloads of presigned S3 URLs need `WEB_CSP_CONNECT_EXTRA` (see Downloads).

How to check a build against the real CSP, with a scratch server outside the repo:

1. `VITE_DEMO=1 npm run build -- --outDir /tmp/electron-ui-csp/dist-demo` (use `--base /platform/` and another folder for the prefix case).
2. Serve that folder with a small static server in `/tmp/electron-ui-csp/` that adds the header above and falls back to `index.html` for unknown paths (the SPA routes). Do not point it at the repo.
3. Open the app in Playwright, listen for `securitypolicyviolation` events and console errors, and visit every tab of the finished run (Schematic, PCB with the layer panel and the side switch, 3D with a click on a part, BOM with a filter). The expected result is zero violations.
4. `E2E_DEMO_URL=http://127.0.0.1:<port> npm run e2e:demo` runs the demo spec against that server, so the same assertions run under the CSP.

Result of the last check: zero CSP violations on every tab, for the build at `/` and the build with `--base /platform/` (routing, fonts, the demo assets and the GLB all load). The only console output left is the SwiftShader GPU-stall warning of headless Chromium, which is a warning and not an error.

For a path prefix, build with `vite build --base /platform/` (the `WEB_BASE` build arg of `web/Dockerfile`). The router `basename`, the font URLs and the demo asset URLs all follow `BASE_URL`.

## SSE

`EventSource` cannot send an `Authorization` header, so `src/api/sse.ts` reads the stream with `fetch` and a small spec-conforming parser. It sends `Last-Event-ID` on reconnect (the API replays from the outbox), reconnects with exponential backoff and jitter (0.5 s doubling to 15 s, 50-100 %) after a network error, a 5xx or a clean end of stream, refreshes the token once on a 401, gives up on 403 and 404, and stops at `run.completed|failed|cancelled`.

## Downloads

Artifact downloads use `fetch` (so the bearer token is sent) and save the blob. The API either streams the object (no `HWPLATFORM_S3_PUBLIC_URL`, the dev default) or answers 302 to a presigned URL. In the second case the browser follows the redirect with a plain cross-origin request, so two things must allow it. (1) The bucket needs a CORS rule for `GET`/`HEAD` from the web origin: `hwplatform-migrate` sets it (idempotently, replacing the rule set of the bucket) from `HWPLATFORM_WEB_ORIGINS` (comma separated; the compose stack defaults it to `http://127.0.0.1:${WEB_PORT}`; empty means no rule). SeaweedFS supports `PutBucketCors`; check it with a preflight: `curl -i -X OPTIONS -H 'Origin: <web origin>' -H 'Access-Control-Request-Method: GET' '<presigned url>'` answers 200 with `Access-Control-Allow-Origin`. (2) The CSP of the web container needs the S3 origin in `connect-src`: set `WEB_CSP_CONNECT_EXTRA=https://s3.example.com` (compose; several origins separated by a space) or the `CSP_CONNECT_EXTRA` env of the image. Without it the browser blocks the redirected request even when the CORS rule is right.

## Typed API client

`src/api/schema.d.ts` is generated from `services/platform/openapi.json` (`npm run gen:api`, openapi-typescript) and committed. CI runs `npm run check:api`, which regenerates it and fails on a diff, so an API change cannot land without updating the types. `src/api/client.ts` is the thin fetch wrapper (bearer token, refresh, `ApiError`), `src/api/api.ts` the typed endpoint functions.

## Develop

```
cd web
npm ci
npm run dev            # http://localhost:5173, /api proxied to 127.0.0.1:8080 (hwplatform-api, see services/platform/README.md)
npm run dev:demo       # http://localhost:5174, no backend: fixtures and a scripted run (see Demo mode)
npm run typecheck && npm test && npm run build
npm run demo:assets -- <project>/build   # once: fills src/demo/assets/ from a built project (see Demo assets)
npm run e2e:demo       # Playwright against the demo, no backend (see Tests)
npm run shots          # screenshots of the demo (see Screenshots)
```

## Serve: the compose stack

`deploy/compose/platform.yaml` has a `web` profile with `api` (image from `deploy/compose/api.Dockerfile`: `python:3.12-slim` and `uv sync --frozen --package hwplatform`; it runs `hwplatform-migrate`, which also registers the Temporal search attributes the API sets (`HwTenantId`, `HwProjectId`, `HwRunId`, `HwRunKind`) and the bucket CORS rule, and then `hwplatform-api`), and `web` (`web/Dockerfile`: node build, then `nginxinc/nginx-unprivileged:1.29.3-alpine-slim`, about 20 MB). nginx serves the SPA, proxies `/api/` to the API with buffering off for SSE, and sets CSP, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `nosniff` and a restrictive `Permissions-Policy`.

```
cp deploy/compose/.env.example deploy/compose/.env
# in .env: HWPLATFORM_JWT_SECRET=$(openssl rand -hex 32)
#          HWPLATFORM_MASTER_KEY=$(openssl rand -base64 32)
#          HWPLATFORM_DEV_AUTO_VERIFY=true     # local trial only, skips e-mail proof
COMPOSE_PROFILES=web scripts/platform.sh up    # then http://127.0.0.1:8088 (WEB_PORT)
```

No worker runs in this stack (workflows are #9/#15), so a started run stays `queued`; cancel of a `queued` run (no workflow has started it) turns it `cancelled` at once; a `running` one changes only when its workflow has stopped. Several stacks can coexist with `COMPOSE_PROJECT_NAME` and different `*_PORT`/`WEB_PORT`.

## Tests

- Unit (vitest, in CI, 17 files and 171 tests at the time of writing): the SSE parser (chunk boundaries, CRLF, comments), reconnect with `Last-Event-ID` and backoff, 401 refresh, single-flight token refresh, error mapping, upload part mapping, Markdown sanitizing, event lines, the theme logic (`theme.test.ts`), the shared UI parts (`pages/ui.test.tsx`), the composer, question cards and defaulted answers (`workspace/Conversation.test.tsx`), the demo fetch seam, its scripted run and its SSE replay (`demo/demo.test.ts`), and the viewer logic in `workspace/viewers/*.test.ts` (SVG processing and the CSP rename, content bounds, pan and zoom maths, PCB layers, BOM parsing and totals, 3D selection logic, artifact availability, overlay coordinates, and for the schematic `netmap.test.ts` against the real demo net map and SVG: three pins on SVG path ends, hit testing, units, highlight, chip, search; `schUi.test.tsx`; `useNetMap.test.ts` for a missing or invalid map).
- e2e with the stack (Playwright, local only; a browser download and the full stack are too heavy for CI): `cd web && npx playwright install chromium && E2E_BASE_URL=http://127.0.0.1:8088 npm run e2e`. It signs up, creates a project, uploads a design version, starts a run and sees it queued, switches canvas tabs, cancels it, checks settings and a reload, and drives the question card against mocked API answers. The question card test needs no stack: `E2E_BASE_URL=http://localhost:5173 npx playwright test -g "question card"` against `npm run dev` runs it alone, and it is the only test of `smoke.spec.ts` that runs without a backend. `E2E_SHOTS=../docs/screenshots/web` also writes screenshots.
- e2e on the demo (`npm run e2e:demo`, `e2e/demo.spec.ts`, config `playwright.demo.config.ts`): no backend. It starts its own Vite server with `VITE_DEMO=1` on port 5183 (set `E2E_DEMO_URL` to test an already served build instead). It needs the generated demo assets (a test skips with a reason when its files are missing, see Demo assets). It opens each workspace tab of the finished run and asserts that the schematic SVG, the PCB layers, the BOM rows and totals and the 3D canvas render, that the schematic fits the drawing, that hovering a known pin shows its net chip, that a click pins and Escape or a click on empty paper clears, that the search flies to a part and a net, that a bad net map leaves a plain sheet, that tabs keep their state and follow the arrow keys, that the running and failed runs render, that every icon-only control has a name, and that there are no console errors. WebGL goes through SwiftShader in headless Chromium; the config passes the flags.

## Screenshots

`npm run shots` runs `scripts/screenshots.mjs [outDir] [baseUrl]` (defaults `/tmp/hwflow-shots` and `http://localhost:5174`) against a demo server (`npm run dev:demo`). It writes PNGs at 1440 by 900 with reduced motion, so the 3D camera and the frame animation do not make shots differ between runs: every workspace tab of the finished run in dark, Overview, Schematic, PCB and 3D in light, the running run, the projects list, a project, settings and login, and three views at 600 px. It fails on any console error. Look at the files after a UI change; that is how the layout problems of this pass (a cut off BOM column, pours that covered the board) were found.

## The local UI (`ui/`)

`ui/server.py` and `ui/static/` remain the local single-user UI (no login, drives local `claude -p` and covers both the PCB flow and the `icflow` chip side; see `README.md` and `docs/architecture.md`). `web/` is the multi-tenant hosted platform UI on `/api/v1`; the local shell and direct agent process access of `ui/server.py` are deliberately not ported here.
