// In-memory fixtures for demo mode. Every object is typed with the generated API types (src/api/schema.d.ts), so a
// change of the contract breaks `npm run typecheck` here too.
//
// Artifact names follow what the platform records for a build (docs/web.md, "Artifacts of a run"): run level
// `REPORT.md`, `status.json`, `score.json`, then `<stage>/<output>`. The viewers read flat `fab/<name>` artifacts
// (src/workspace/viewers/artifactNames.ts).
//
// One board runs through the whole demo: the tube preamp (300 x 200 mm, 2 layers, 211 parts). `status.json` and
// `REPORT.md` (committed) carry the numbers of the real build, with the requirement gate shown closed so that the run
// reads PASS. Its schematic, layer SVGs, GLB, net map and BOM are real exports that are not in git (`npm run
// demo:assets`, assets.ts): a run lists and serves only the ones that exist, and the viewers show "not available" for
// the others.

import type {
  Artifact,
  Baseline,
  ChatMessage,
  DesignVersion,
  EvalDetail,
  EvalSummary,
  LlmKey,
  Me,
  Member,
  Project,
  Question,
  Run,
  RunSummary,
  Stage,
  Tenant,
} from "../api/api";
import { assetText, assetUrl } from "./assets";
import reportMd from "./assets/REPORT.md?raw";
import statusJson from "./assets/status.json?raw";

export const T1 = "01900000-0000-7000-8000-0000000000a1";
export const T2 = "01900000-0000-7000-8000-0000000000a2";
export const USER = "01900000-0000-7000-8000-0000000000b1";
export const P1 = "01900000-0000-7000-8000-0000000000c1";
export const P2 = "01900000-0000-7000-8000-0000000000c2";
export const RUN_LIVE = "0191c7a2-5e10-7000-8000-00000000d001";
export const RUN_PASS = "0191a3e8-9b44-7000-8000-00000000d002";
export const RUN_FAIL = "0191b0d5-31c9-7000-8000-00000000d003";
export const EVAL_OK = "01900000-0000-7000-8000-00000000e001";
export const EVAL_BAD = "01900000-0000-7000-8000-00000000e002";

const now = Date.now();
export const ago = (sec: number): string => new Date(now - sec * 1000).toISOString();

export const me: Me = {
  user_id: USER,
  email: "ada@example.com",
  display_name: "Ada Demo",
  tenant_id: T1,
  role: "owner",
  tenants: [
    { id: T1, name: "Northwind Hardware", role: "owner" },
    { id: T2, name: "Personal", role: "owner" },
  ],
};

export const tenant: Tenant = { id: T1, name: "Northwind Hardware", slug: "northwind", max_concurrent_runs: 4, created_at: ago(86400 * 40) };

export const members: Member[] = [
  { user_id: USER, email: "ada@example.com", display_name: "Ada Demo", role: "owner", created_at: ago(86400 * 40) },
  { user_id: "01900000-0000-7000-8000-0000000000b2", email: "grace@example.com", display_name: "Grace Hopper", role: "admin", created_at: ago(86400 * 21) },
  { user_id: "01900000-0000-7000-8000-0000000000b3", email: "linus@example.com", display_name: "Linus Member", role: "member", created_at: ago(86400 * 3) },
];

export const llmKey: LlmKey = {
  provider: "anthropic",
  last4: "x9Qz",
  status: "valid",
  created_at: ago(86400 * 12),
  rotated_at: null,
  last_validated_at: ago(3600),
  credential_type: "api_key",
};

export const projects: Project[] = [
  { id: P1, tenant_id: T1, name: "Tube preamp", slug: "tube-preamp", created_by: USER, created_at: ago(86400 * 9) },
  { id: P2, tenant_id: T1, name: "USB-C audio hub", slug: "usb-c-audio-hub", created_by: USER, created_at: ago(86400 * 4) },
];

const ver = (id: string, project: string, seq: number, message: string, age: number): DesignVersion => ({
  id,
  project_id: project,
  seq,
  content_sha256: id.replace(/-/g, "").padEnd(64, "a").slice(0, 64),
  design_sha256: id.replace(/-/g, "").padEnd(64, "b").slice(0, 64),
  requirements_sha256: null,
  source: seq === 1 ? "upload" : "agent",
  parent_id: null,
  message,
  created_by: USER,
  created_at: ago(age),
});
export const versions: DesignVersion[] = [
  ver("01900000-0000-7000-8000-0000000000f2", P1, 2, "agent: circuit", 3600 * 5),
  ver("01900000-0000-7000-8000-0000000000f1", P1, 1, "first cut", 86400 * 9),
  ver("01900000-0000-7000-8000-0000000000f3", P2, 1, "hub brief", 86400 * 4),
];

export const stage = (key: string, status: string, seq: number, over: Partial<Stage> = {}): Stage => ({
  key,
  stage: key.split(".")[0],
  seq,
  status,
  verdict: status === "succeeded" ? "pass" : status === "failed" ? "fail" : null,
  cached: false,
  attempt: 1,
  started_at: null,
  ended_at: null,
  seconds: null,
  summary: {},
  error: null,
  ...over,
});

export function run(over: Partial<Run> & Pick<Run, "id" | "project_id" | "kind" | "status">): Run {
  return {
    design_version_id: versions[0].id,
    verdict: null,
    options_hash: "9f2c41d0a7be",
    parent_run_id: null,
    created_at: ago(600),
    started_at: ago(590),
    ended_at: null,
    workflow_id: `run-${over.id}`,
    options: {},
    error: null,
    artifacts: [],
    stages: [],
    ...over,
  };
}

const DESIGN_STAGES = ["requirements", "partition", "parts", "circuit", "review", "layout", "firmware"];
const SECONDS = [41.8, 22.4, 38.2, 96.5, 31.0, 212.7, 54.3];

export const runPass: Run = run({
  id: RUN_PASS,
  project_id: P1,
  kind: "design",
  status: "succeeded",
  verdict: "PASS",
  created_at: ago(86400 * 2 + 1800),
  started_at: ago(86400 * 2 + 1790),
  ended_at: ago(86400 * 2),
  artifacts: ["REPORT.md", "status.json", "score.json"],
  stages: DESIGN_STAGES.map((k, i) => stage(k, "succeeded", i + 1, { seconds: SECONDS[i], started_at: ago(86400 * 2 + 1790 - i * 240), ended_at: ago(86400 * 2 + 1750 - i * 240) })),
});

const BUILD = ["check", "sch", "sim", "layout_attempt.1", "layout_select"];
export const runFail: Run = run({
  id: RUN_FAIL,
  project_id: P2,
  kind: "build",
  status: "failed",
  verdict: "FAIL",
  design_version_id: versions[2].id,
  created_at: ago(7200),
  started_at: ago(7190),
  ended_at: ago(6500),
  error: { type: "LayoutBlocked", message: "layout blocked, go back to parts: no escape for U1 pad 14 (QFN-32) within 0.1 mm rules", retryable: false },
  artifacts: ["REPORT.md", "status.json", "score.json"],
  stages: [
    stage(BUILD[0], "succeeded", 1, { seconds: 3.1 }),
    stage(BUILD[1], "succeeded", 2, { seconds: 8.4 }),
    stage(BUILD[2], "succeeded", 3, { seconds: 64.9 }),
    stage(BUILD[3], "failed", 4, { seconds: 301.2, error: { type: "StageException", message: "6 nets unrouted", retryable: false } }),
    stage(BUILD[4], "failed", 5, { verdict: "blocked", seconds: 0.8 }),
  ],
});

export const score = (JSON.parse(statusJson) as { score: Record<string, number> }).score;
export const failScore: Record<string, number> = {
  ...score,
  drc_errors: 3,
  unrouted: 6,
  post_pass_ratio: 0,
  req_total: 18,
  req_unverified: 4,
  area_mm2: 3100,
  parts: 64,
  vias: 48,
  sim_measures: 41,
  cost_usd: 11.4,
  derating_issues: 0,
  generic_models: 2,
};

export const failReport = `# usb_c_audio_hub: build report
Verdict: FAIL

- check: OK (0 errors, 0 warnings)
- SPICE: 41/41 measures pass
- layout: **blocked**; board [62, 48] mm; router 6 unrouted, krt 4 pass(es); DRC 3 errors
  - blocked: no escape for U1 pad 14 (QFN-32) within the 0.1 mm rules
  - go back to **parts**: choose a package with room to fan out, or relax the rules with the product person
`;

export const evalReport = `# Evaluation: smoke
Verdict: PASS

| fixture | verdict | cost | time |
|---|---|---|---|
| tube-preamp | PASS | $27.94 | 14 min |
| usb-c-audio-hub | FAIL | $41.10 | 9 min |

Baseline: none promoted yet.
`;

const sum = (r: Run): RunSummary => {
  const { workflow_id: _w, options: _o, error: _e, artifacts: _a, stages: _s, ...rest } = r;
  return rest;
};
export const summaries = (project: string, live: Run): RunSummary[] =>
  [live, runPass, runFail].filter((r) => r.project_id === project).map(sum);

export const evals: EvalSummary[] = [
  { ...sum(runPass), id: EVAL_OK, kind: "eval", suite: "smoke", created_at: ago(86400), verdict: "PASS", status: "succeeded" },
  { ...sum(runFail), id: EVAL_BAD, kind: "eval", suite: "regression", created_at: ago(86400 * 3), verdict: "FAIL", status: "failed" },
];
export const evalDetail = (id: string): EvalDetail | undefined => {
  const e = evals.find((x) => x.id === id);
  return e ? { ...e, workflow_id: `eval-${id}`, options: {}, error: null, artifacts: [], stages: [], children: [sum(runPass), sum(runFail)] } : undefined;
};
export const baselines: Baseline[] = [];

// ---- finished-run chat and questions ----
export const passChat: ChatMessage[] = [
  { id: "m-p1", run_id: RUN_PASS, role: "user", body: "Stereo tube preamplifier: line, phono, microphone and guitar inputs, tone and balance, stepped volume, one unit under 1000 EUR. The mains transformer sits on the chassis.", user_id: USER, stage: null, created_at: ago(86400 * 2 + 1800), delivered_at: ago(86400 * 2 + 1790) },
  { id: "m-p2", run_id: RUN_PASS, role: "agent", body: "Requirements are written: **38 requirements**, all measurable. The 4.0 mm gap between high-voltage nets and every other net, and the cost ceiling, are the two that drive the board and the parts.", user_id: null, stage: "requirements", created_at: ago(86400 * 2 + 1700), delivered_at: null },
  { id: "m-p3", run_id: RUN_PASS, role: "agent", body: "Layout passed with 0 DRC errors and 0 unrouted nets on a 300 x 200 mm two-layer board with 211 parts. The parts on the board cost **$309.29**.", user_id: null, stage: "layout", created_at: ago(86400 * 2 + 60), delivered_at: null },
];
export const passQuestions: Question[] = [
  {
    id: "q-pass",
    run_id: RUN_PASS,
    stage: "parts",
    status: "answered",
    questions: [{ id: "heater", text: "How are the tube heaters supplied?", options: ["DC, regulated 12.6 V", "AC winding, 6.3 V"], recommended: "DC, regulated 12.6 V" }],
    answers: { heater: "DC, regulated 12.6 V" },
    answered_by: USER,
    asked_at: ago(86400 * 2 + 1500),
    answered_at: ago(86400 * 2 + 1450),
    auto_answered: false,
    default_answers: null,
    overridden_at: null,
  },
];

// ---- artifacts ----
export interface DemoFile {
  media_type: string;
  /** Text body, or a URL of a bundled asset (binary). */
  text?: string;
  url?: string;
}
const bomCsv = assetText("bom.csv");
const tree = JSON.stringify({
  schema: "hwflow.tree/1",
  files: {
    ...(bomCsv === undefined ? {} : { "bom.csv": { sha256: "0".repeat(64), size: bomCsv.length, mode: 420 } }),
    ...(assetUrl("board.glb") ? { "board.glb": { sha256: "1".repeat(64), size: 7_085_720, mode: 420 } } : {}),
  },
});
/** A file of the generated assets, or nothing when it was not generated. */
const generated = (asset: string, name: string, f: (url: string) => DemoFile): [string, DemoFile][] => {
  const url = assetUrl(asset);
  return url === undefined ? [] : [[name, f(url)]];
};
const svg = (asset: string, name: string) => generated(asset, name, (url) => ({ media_type: "image/svg+xml", url }));
export const files = new Map<string, DemoFile>([
  ["REPORT.md", { media_type: "text/markdown", text: reportMd }],
  ["status.json", { media_type: "application/json", text: statusJson }],
  ["score.json", { media_type: "application/json", text: JSON.stringify(score, null, 2) }],
  ["fab/fab", { media_type: "application/vnd.hwflow.tree+json", text: tree }],
  // viewers: SVGs exported with kicad-cli from the real board (names as in src/workspace/viewers/artifactNames.ts)
  ...(bomCsv === undefined ? [] : [["fab/bom_csv", { media_type: "text/csv", text: bomCsv }] as [string, DemoFile]]),
  ...svg("sch.svg", "fab/sch_svg"),
  ...svg("pcb_f_cu.svg", "fab/pcb_layer_f_cu"),
  ...svg("pcb_b_cu.svg", "fab/pcb_layer_b_cu"),
  ...svg("pcb_f_silks.svg", "fab/pcb_layer_f_silk"),
  ...svg("pcb_b_silks.svg", "fab/pcb_layer_b_silk"),
  ...svg("pcb_edge_cuts.svg", "fab/pcb_layer_edge"),
  // 3D viewer: GLB from `kicad-cli pcb export glb --subst-models --include-silkscreen --include-soldermask`
  ...generated("board.glb", "fab/board_glb", (url) => ({ media_type: "model/gltf-binary", url })),
  // the net map of the same sheet (hwflow.schematic.netmap): the schematic viewer's net highlight and search
  ...generated("sch_nets.json", "sch/sch_nets", (url) => ({ media_type: "application/json", url })),
  ["sch/schematic", { media_type: "application/octet-stream", text: "(demo: a KiCad schematic file)" }],
  ["layout_select/board", { media_type: "application/octet-stream", text: "(demo: a KiCad board file)" }],
]);

const art = (name: string, stage_key: string | null, size: number, media_type: string): Artifact => ({
  name,
  stage_key,
  sha256: name.replace(/\W/g, "").padEnd(64, "0").slice(0, 64),
  size,
  media_type,
});
const passAll: Artifact[] = [
  art("REPORT.md", null, reportMd.length, "text/markdown"),
  art("status.json", null, statusJson.length, "application/json"),
  art("score.json", null, 400, "application/json"),
  art("layout_select/board", "layout_select", 1_840_000, "application/octet-stream"),
  art("fab/fab", "fab", tree.length, "application/vnd.hwflow.tree+json"),
  art("fab/bom_csv", "fab", bomCsv?.length ?? 0, "text/csv"),
  art("fab/sch_svg", "fab", 3167466, "image/svg+xml"),
  art("fab/pcb_layer_f_cu", "fab", 1083258, "image/svg+xml"),
  art("fab/pcb_layer_b_cu", "fab", 817460, "image/svg+xml"),
  art("fab/pcb_layer_f_silk", "fab", 762927, "image/svg+xml"),
  art("fab/pcb_layer_b_silk", "fab", 27632, "image/svg+xml"),
  art("fab/pcb_layer_edge", "fab", 27841, "image/svg+xml"),
  art("fab/board_glb", "fab", 7085720, "model/gltf-binary"),
  art("sch/schematic", "sch", 643047, "application/octet-stream"),
  art("sch/sch_nets", "sch", 149937, "application/json"),
];
/** The finished run's artifacts: the ones whose file exists (a generated asset that is absent is not listed). */
export const passArtifacts: Artifact[] = passAll.filter((a) => files.has(a.name));
export const failArtifacts: Artifact[] = [
  art("REPORT.md", null, failReport.length, "text/markdown"),
  art("status.json", null, 900, "application/json"),
  art("score.json", null, 400, "application/json"),
];
export const failFiles = new Map<string, DemoFile>([
  ["REPORT.md", { media_type: "text/markdown", text: failReport }],
  ["status.json", { media_type: "application/json", text: JSON.stringify({ score: failScore }) }],
  ["score.json", { media_type: "application/json", text: JSON.stringify(failScore, null, 2) }],
]);
