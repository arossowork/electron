// Fills web/src/demo/assets/ for the demo mode (VITE_DEMO=1) from a built hwflow project.
//   npm run demo:assets -- <project>/build [--text] [--force-export]
//
// <project>/build is the `build/` folder of a project after `hwflow build <project>` (it holds <name>.kicad_pcb and
// <name>.kicad_sch). For every file the script copies the matching export of the build's `fab/` folder when it is there
// (what the fab stage of a build wrote) and otherwise runs the same kicad-cli export as export_fab() in
// src/hwflow/layout/board/kicad.py, with the same flags. `--force-export` always runs kicad-cli.
//
//   board.glb            pcb export glb --force --subst-models --include-silkscreen --include-soldermask (plain when over 10 MB)
//   pcb_f_cu.svg, pcb_b_cu.svg, pcb_f_silks.svg, pcb_b_silks.svg, pcb_edge_cuts.svg
//                        pcb export svg --mode-single --layers <layer> --page-size-mode 2 --exclude-drawing-sheet
//   sch.svg              sch export svg --exclude-drawing-sheet --no-background-color
//   sch_nets.json        copied: <name>.sch_nets.json (written by the sch stage of a build)
//   bom.csv              copied: fab/bom.csv
// With --text it also copies REPORT.md and status.json. Those two are committed in the repository (the demo's numbers and
// its closed requirement gate are edited by hand, and the fixtures read them when they load), so leave them out unless
// you build a demo around another board and edit them afterwards.
//
// kicad-cli is found the way hwflow finds it (src/hwflow/core/settings.py): $KICAD_CLI, then PATH, then the macOS app
// in ~/Applications/KiCad and /Applications/KiCad. Nothing is written outside web/src/demo/assets/; the project is only read.
import { spawnSync } from "node:child_process";
import { copyFileSync, existsSync, mkdirSync, mkdtempSync, readdirSync, renameSync, rmSync, statSync } from "node:fs";
import { homedir } from "node:os";
import { basename, delimiter, dirname, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

const ASSETS = resolve(dirname(fileURLToPath(import.meta.url)), "../src/demo/assets");
const GLB_MAX_BYTES = 10_000_000; // the same cap as GLB_MAX_BYTES in kicad.py

const args = process.argv.slice(2);
const flags = new Set(args.filter((a) => a.startsWith("--")));
const positional = args.filter((a) => !a.startsWith("--"));
if (flags.has("--help") || positional.length !== 1) {
  console.error("usage: npm run demo:assets -- <project>/build [--text] [--force-export]\nsee the header of web/scripts/demo-assets.mjs and src/demo/assets/README.md");
  process.exit(flags.has("--help") ? 0 : 2);
}
const unknown = [...flags].filter((f) => !["--text", "--force-export", "--help"].includes(f));
if (unknown.length) fail(`unknown option ${unknown.join(", ")}`);

function fail(msg) {
  console.error(`demo:assets: ${msg}`);
  process.exit(1);
}

/** Every write goes through here: a path outside the assets folder is a bug in this script, not something to do. */
function inAssets(name) {
  const p = resolve(ASSETS, name);
  if (p !== ASSETS && !p.startsWith(ASSETS + sep)) fail(`refusing to write outside ${ASSETS}: ${p}`);
  return p;
}

// ---- the project ----
const build = resolve(positional[0]);
if (!existsSync(build) || !statSync(build).isDirectory()) fail(`${build} is not a folder. Pass the build/ folder of a built project.`);
const pcbs = readdirSync(build).filter((f) => f.endsWith(".kicad_pcb"));
if (pcbs.length !== 1) fail(`expected one .kicad_pcb in ${build}, found ${pcbs.length}. Run: uv run hwflow build <project>`);
const name = basename(pcbs[0], ".kicad_pcb");
const pcb = join(build, pcbs[0]);
const sch = existsSync(join(build, `${name}.kicad_sch`)) ? join(build, `${name}.kicad_sch`) : null;
const fab = join(build, "fab");

// ---- kicad-cli, found as hwflow does ----
function findCli() {
  const first = (c) => (c && existsSync(c) ? c : null);
  const fromEnv = first(process.env.KICAD_CLI);
  if (fromEnv) return fromEnv;
  for (const dir of (process.env.PATH ?? "").split(delimiter)) {
    const p = first(dir && join(dir, "kicad-cli"));
    if (p) return p;
  }
  const mac = "Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli";
  return first(join(homedir(), mac)) ?? first(`/${mac}`);
}
let cliPath;
const cli = () => {
  cliPath ??= findCli();
  if (!cliPath) fail("kicad-cli not found. Install KiCad 10, or set KICAD_CLI=/path/to/kicad-cli (hwflow looks in the same places).");
  return cliPath;
};

/** KICAD10_3DMODEL_DIR defaults to `3dmodels/` of the KiCad share, like _env() in kicad.py. */
function cliEnv() {
  const env = { ...process.env, LANG: "en_US.UTF-8", LC_ALL: "en_US.UTF-8", LANGUAGE: "en" };
  if (!env.KICAD10_3DMODEL_DIR) {
    const bin = resolve(cli());
    const shares = [join(dirname(bin), "../SharedSupport"), "/usr/share/kicad", "/usr/local/share/kicad"];
    const share = shares.find((s) => existsSync(join(s, "3dmodels")));
    if (share) env.KICAD10_3DMODEL_DIR = join(share, "3dmodels");
  }
  return env;
}

function kicad(cmd) {
  const r = spawnSync(cli(), cmd, { env: cliEnv(), encoding: "utf8", timeout: 600_000, maxBuffer: 64 << 20 });
  if (r.status !== 0) fail(`kicad-cli ${cmd.slice(0, 3).join(" ")} failed (${r.status ?? r.signal}):\n${(r.stderr || r.stdout || "").slice(-600)}`);
}

const useFab = !flags.has("--force-export");
const done = [];
const skipped = [];

/** `asset` from `fab/<ready>` when that file exists, else by running `exportTo(destination path)`. */
function make(asset, ready, exportTo) {
  const dest = inAssets(asset);
  const src = useFab && ready ? join(fab, ready) : null;
  if (src && existsSync(src)) {
    copyFileSync(src, dest);
    done.push(`${asset}  (copied fab/${ready})`);
  } else {
    exportTo(dest);
    done.push(`${asset}  (kicad-cli)`);
  }
}

function copyIf(asset, candidates, why) {
  const src = candidates.map((c) => join(build, c)).find((c) => existsSync(c));
  if (!src) return skipped.push(`${asset}  (${why})`);
  copyFileSync(src, inAssets(asset));
  done.push(`${asset}  (copied ${relative(build, src)})`);
}

mkdirSync(ASSETS, { recursive: true });

make("board.glb", "pcb.glb", (dest) => {
  const out = (rich) => ["pcb", "export", "glb", "--force", "--subst-models", ...(rich ? ["--include-silkscreen", "--include-soldermask"] : []), "-o", dest, pcb];
  kicad(out(true));
  if (statSync(dest).size > GLB_MAX_BYTES) kicad(out(false));
});

const LAYERS = [
  ["pcb_f_cu.svg", "F.Cu", "pcb_F_Cu.svg"],
  ["pcb_b_cu.svg", "B.Cu", "pcb_B_Cu.svg"],
  ["pcb_f_silks.svg", "F.SilkS", "pcb_F_SilkS.svg"],
  ["pcb_b_silks.svg", "B.SilkS", "pcb_B_SilkS.svg"],
  ["pcb_edge_cuts.svg", "Edge.Cuts", "pcb_Edge_Cuts.svg"],
];
for (const [asset, layer, ready] of LAYERS) {
  make(asset, ready, (dest) => kicad(["pcb", "export", "svg", "--mode-single", "--layers", layer, "--page-size-mode", "2", "--exclude-drawing-sheet", "-o", dest, pcb]));
}

if (sch) {
  make("sch.svg", "schematic.svg", (dest) => {
    // kicad-cli names the file after the schematic, in a folder: a scratch folder inside the assets folder
    const tmp = mkdtempSync(join(inAssets("."), ".export-"));
    try {
      kicad(["sch", "export", "svg", "--exclude-drawing-sheet", "--no-background-color", "-o", tmp + sep, sch]);
      const svgs = readdirSync(tmp).filter((f) => f.endsWith(".svg"));
      if (svgs.length !== 1) fail(`sch export svg wrote ${svgs.length} files (hwflow writes one flat sheet); expected one`);
      renameSync(join(tmp, svgs[0]), dest);
    } finally {
      rmSync(tmp, { recursive: true, force: true });
    }
  });
} else {
  skipped.push("sch.svg  (no .kicad_sch in the build folder)");
}

copyIf("sch_nets.json", [`${name}.sch_nets.json`], `no ${name}.sch_nets.json in the build folder: build with the current hwflow (stage sch)`);
copyIf("bom.csv", ["fab/bom.csv", "bom.csv"], "no fab/bom.csv in the build folder: build up to the fab stage");
if (flags.has("--text")) {
  copyIf("REPORT.md", ["REPORT.md"], "no REPORT.md in the build folder");
  copyIf("status.json", ["status.json"], "no status.json in the build folder");
}

console.log(`demo assets for ${name} from ${build}\n-> ${ASSETS}`);
for (const d of done) console.log(`  wrote   ${d}`);
for (const s of skipped) console.log(`  skipped ${s}`);
if (!flags.has("--text")) console.log("  REPORT.md and status.json are committed and were not touched (--text copies them)");
