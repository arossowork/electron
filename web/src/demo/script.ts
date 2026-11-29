// What the scripted runs say and do, as data: stages, progress lines, agent messages, one question, artifacts. The
// World (world.ts) turns a Plan into timed steps; the live run of the fixtures and the runs a person starts in the UI
// go through the same machinery.

import type { QuestionItem } from "../api/api";

export interface AskSpec {
  /** Fixed id (the live run keeps one the tests and the e2e know); generated otherwise. */
  id?: string;
  questions: QuestionItem[];
  /** The agent's message after the answer, without the opening ("Thanks, noted." or the default notice). */
  thanks: string;
  /** How long the question waits before the recommended options are used, as the real platform does. */
  timeoutMs: number;
}
export type Beat = { line: string } | { say: string } | { ask: AskSpec };
export interface StageSpec {
  key: string;
  /** Seconds the stage reports when it ends. */
  seconds: number;
  beats: Beat[];
  /** Artifacts that exist once the stage ended (each announced with `artifact.created`). */
  artifacts?: string[];
  /** Already running when the script starts (the live run is seeded in the middle of its `parts` stage). */
  running?: boolean;
}
export interface Plan {
  stages: StageSpec[];
  /** The agent's closing message (design runs only). */
  final: string;
}

/** Pace of the script, in ms. A design run lasts about 65 s when the question is answered at once, 90 s when it runs into its timeout. */
export const PACE = { queued: 1500, start: 800, line: 2000, say: 1400, ask: 1000, end: 1700, finish: 1200 } as const;
export const USER_QUESTION_TIMEOUT_MS = 25_000;
export const LIVE_QUESTION_TIMEOUT_MS = 90_000;

const l = (line: string): Beat => ({ line });
const say = (text: string): Beat => ({ say: text });

const VIEWER = ["fab/fab", "fab/bom_csv", "fab/sch_svg", "fab/pcb_layer_f_cu", "fab/pcb_layer_b_cu", "fab/pcb_layer_f_silk", "fab/pcb_layer_b_silk", "fab/pcb_layer_edge", "fab/board_glb"];
const PCB_VIEWER = VIEWER.filter((n) => n !== "fab/sch_svg");
export const SUMMARY_ARTIFACTS = ["REPORT.md", "status.json", "score.json"];

/** The live run of the fixtures, from the middle of its `parts` stage (the tube preamp). */
export function livePlan(): Plan {
  return {
    stages: [
      {
        key: "parts",
        seconds: 71.4,
        running: true,
        beats: [
          l("lib_sym: searching KiCad symbols for the 12AX7 and the Noval socket"),
          l("parts: 3 candidates for the heater regulator (LM1085, LM317, LT1086)"),
          l("datasheet: LM1085 dropout 1.5 V at 3 A, headroom at 207 V mains is 1.7 V"),
          say("Two choices change the hum and the mute behaviour, so I would rather ask than guess. I preselected what I recommend; change it if your product needs something else."),
          {
            ask: {
              id: "q-live-1",
              timeoutMs: LIVE_QUESTION_TIMEOUT_MS,
              thanks: "Selecting the regulator, the relay and the heater parts on that basis.",
              questions: [
                { id: "heater", text: "How are the tube heaters supplied?", options: ["DC, regulated 12.6 V", "AC winding, 6.3 V"], recommended: "DC, regulated 12.6 V", why: "Lower hum; the regulator keeps 1.5 V headroom down to 207 V mains." },
                { id: "mute", text: "How long do the outputs stay muted after power-on?", options: ["10 s", "30 to 60 s", "2 min"], recommended: "30 to 60 s" },
                { id: "note", text: "Anything the chassis forces on the board?", default: "no constraint" },
              ],
            },
          },
          l("stock check: Belton VT9-PT sockets and WIMA MKP film capacitors available"),
        ],
      },
      { key: "circuit", seconds: 88.2, artifacts: ["sch/schematic", "sch/sch_nets", "fab/sch_svg"], beats: [l("design.yaml: 211 parts, 380 nets"), l("build: check OK, ERC 0 errors"), l("sim: 226/226 measures pass")] },
      { key: "review", seconds: 29.0, beats: [l("reviewer: C9 sits 22 mm of copper from the regulator output, moved it")] },
      { key: "layout", seconds: 204.6, artifacts: ["layout_select/board", ...PCB_VIEWER], beats: [l("attempt 1: placement cost 42870, 0 unrouted"), l("attempt 2: router pass 5, DRC 0 errors")] },
      { key: "firmware", seconds: 40.3, beats: [l("fw: headers generated, host tests 12/12")] },
    ],
    final: "All stages passed: 0 DRC errors, 0 unrouted nets, 211 parts for **$309.29**. The schematic, the board, the 3D model and the BOM are on the canvas.",
  };
}

/** A shortened, one-line quote of what the person wrote. */
export function snippet(text: string, max = 90): string {
  const t = text.replace(/\s+/g, " ").trim();
  return t.length > max ? `${t.slice(0, max - 1).trimEnd()}…` : t;
}

const SAMPLE = "This demo shows a sample board (the tube preamp from the fixtures), not a design made from your brief; nothing here leaves your browser.";

/** A design run started from the UI: the stages of a design run, with messages that quote the brief. */
function designPlan(brief: string): Plan {
  const q = snippet(brief);
  const of = q ? ` from your brief (“${q}”)` : "";
  return {
    stages: [
      { key: "requirements", seconds: 41.8, beats: [l("requirements: reading the brief"), l("requirements: 14 requirements drafted, each with a number"), say(`Requirements are written${of}: **14 requirements**, each measurable. Cost, size and supply voltage are the ones that constrain each other most.`)] },
      { key: "partition", seconds: 22.4, beats: [l("partition: 9 functions assigned, 3 of them to firmware"), l("partition: interface.yaml written"), say("Partition is done: timing and protection stay in hardware, the user-facing behaviour is firmware. Now choosing parts.")] },
      {
        key: "parts",
        seconds: 38.2,
        beats: [
          l("lib_sym: searching KiCad symbols for the main controller and the regulator"),
          l("parts: 4 candidates for the regulator, 2 for the connector"),
          l("stock check: all candidates in stock"),
          say("One choice changes the board and the cost, so I would rather ask than guess. I preselected what I recommend; change it if your product needs something else."),
          {
            ask: {
              timeoutMs: USER_QUESTION_TIMEOUT_MS,
              thanks: "Selecting the regulator and the connector on that basis.",
              questions: [
                { id: "supply", text: "How is the board supplied?", options: ["USB-C, 5 V", "Li-ion cell, 3.7 V", "12 V barrel jack"], recommended: "USB-C, 5 V", why: "One connector for power and data, and the cheapest regulator stage." },
                { id: "note", text: "Anything the enclosure forces on the board?", default: "no constraint" },
              ],
            },
          },
          l("datasheet: regulator dropout and quiescent current checked against the budget"),
        ],
      },
      { key: "circuit", seconds: 96.5, artifacts: ["sch/schematic", "sch/sch_nets", "fab/sch_svg"], beats: [l("design.yaml: parts and nets written"), l("build: check OK, ERC 0 errors"), l("sim: all measures pass")] },
      { key: "review", seconds: 31.0, beats: [l("reviewer: decoupling moved next to the supply pins"), say("The review found one placement issue and fixed it. No product decision is needed.")] },
      {
        key: "layout",
        seconds: 112.7,
        artifacts: ["layout_select/board", ...PCB_VIEWER],
        beats: [l("attempt 1: placement cost 42870, 0 unrouted"), l("attempt 2: router pass 5, DRC 0 errors"), l("fab: schematic, board layers, 3D model and BOM exported"), say(`Layout passed with 0 DRC errors and 0 unrouted nets. ${SAMPLE}`)],
      },
      { key: "firmware", seconds: 54.3, beats: [l("fw: headers generated"), l("fw: host tests pass")] },
    ],
    final: `All stages passed. ${SAMPLE} The schematic, the board, the 3D model and the BOM on the canvas are that sample.`,
  };
}

/** A build run: the stages of a build, no agent and no chat. */
function buildPlan(): Plan {
  return {
    stages: [
      { key: "check", seconds: 3.1, beats: [l("check: design.yaml loaded"), l("check: libraries and footprints resolved"), l("check: 0 errors, 0 warnings")] },
      { key: "sch", seconds: 8.4, artifacts: ["sch/schematic", "sch/sch_nets"], beats: [l("sch: schematic written"), l("sch: ERC 0 errors"), l("sch: netlist exported")] },
      { key: "sim", seconds: 64.9, beats: [l("sim: ngspice testbenches"), l("sim: 41/41 measures pass"), l("sim: Monte Carlo, 50 runs"), l("sim: derating checked")] },
      { key: "layout_attempt.1", seconds: 120.2, beats: [l("placement: cost 42870"), l("router: pass 5, 0 unrouted"), l("DRC: 0 errors"), l("post-layout: extraction within limits")] },
      { key: "layout_select", seconds: 0.8, artifacts: ["layout_select/board"], beats: [l("layout: attempt 1 selected"), l("layout: board written"), l("layout: verdict pass")] },
      { key: "fab", seconds: 14.5, artifacts: VIEWER, beats: [l("fab: Gerbers and drill files"), l("fab: schematic and layer SVGs"), l("fab: 3D model and BOM"), l("fab: done")] },
    ],
    final: "",
  };
}

export function userPlan(kind: "design" | "build", brief: string): Plan {
  return kind === "design" ? designPlan(brief) : buildPlan();
}

/** Total scripted time in ms, with an unanswered question running to its timeout (tests and the docs). */
export function planDuration(plan: Plan, withQueue = true): number {
  let t = withQueue ? PACE.queued : 0;
  for (const s of plan.stages) {
    if (!s.running) t += PACE.start;
    for (const b of s.beats) t += "line" in b ? PACE.line : "say" in b ? PACE.say : PACE.ask + b.ask.timeoutMs;
    t += PACE.end;
  }
  return t + PACE.finish;
}

export const REPLY = (text: string): string => {
  const q = snippet(text, 60);
  return `Read it${q ? ` (“${q}”)` : ""}. I will take that into account from the next stage on. This is a scripted demo reply; the demo does not change the design.`;
};

