// The mutable demo "backend": the projects, the runs and the scripted runs that advance by themselves (stages, agent
// messages, an open question, artifacts) and stream their events through Hubs. The scripted runs are the live run of the
// fixtures and every run started from the UI; they share one machine (script.ts holds what they say). What a person
// creates survives a reload through store.ts.

import type { Artifact, ChatMessage, DesignVersion, Project, Question, QuestionItem, Run, RunSummary, Stage } from "../api/api";
import * as fx from "./fixtures";
import { Hub } from "./hub";
import { livePlan, PACE, REPLY, snippet, SUMMARY_ARTIFACTS, userPlan, type AskSpec, type Plan } from "./script";
import { readSnapshot, writeSnapshot, type Snapshot, type Store, type StoredRun } from "./store";

type Step = { delayMs: number; run: () => void };
type Kind = "design" | "build";

/** One scripted run: the steps still to play and where the machine stands. */
interface Sim {
  kind: Kind;
  brief: string;
  plan: Plan;
  script: Step[];
  /** Steps already played (the script is rebuilt and cut at it after a reload). */
  cursor: number;
  blocked: boolean;
  started: boolean;
  /** When the last step ran: the next one is due `delayMs` after it. */
  lastAt: number;
  /** When the open question falls back to the recommended options. */
  deadline?: number;
  timer?: ReturnType<typeof setTimeout>;
  qtimer?: ReturnType<typeof setTimeout>;
}

export interface WorldOptions {
  /** Run the script on timers (default). Tests turn it off and call `advance()`. */
  autoplay?: boolean;
  /** Where to keep what the person creates; none by default (tests). The app passes `sessionStorage`. */
  storage?: Store;
}

const iso = () => new Date().toISOString();
let seq = 0;
const uid = (p: string) => `${p}-${Date.now().toString(36)}-${(++seq).toString(36)}`;
const ENDED = new Set(["succeeded", "failed", "cancelled"]);
const activeRun = (r?: Run) => !!r && !ENDED.has(r.status);

export class World {
  projects: Project[] = [...fx.projects];
  versions: DesignVersion[] = [...fx.versions];
  /** The scripted run of the fixtures. */
  live: Run;
  chats = new Map<string, ChatMessage[]>();
  questions = new Map<string, Question[]>();
  /** Runs started from the UI ("Start run", "Start design"): scripted like the live run, and saved. */
  extra = new Map<string, Run>();
  hubs = new Map<string, Hub>();
  projectHubs = new Map<string, Hub>();
  hasKey = true;
  key = fx.llmKey;
  tenantId = fx.T1;

  private sims = new Map<string, Sim>();
  private timers = new Set<ReturnType<typeof setTimeout>>();
  private autoplay: boolean;
  private storage?: Store;

  constructor(o: WorldOptions = {}) {
    this.autoplay = o.autoplay ?? true;
    this.storage = o.storage;
    this.live = fx.run({
      id: fx.RUN_LIVE,
      project_id: fx.P1,
      kind: "design",
      status: "running",
      created_at: fx.ago(420),
      started_at: fx.ago(410),
      stages: [
        fx.stage("requirements", "succeeded", 1, { seconds: 41.8, started_at: fx.ago(410), ended_at: fx.ago(368) }),
        fx.stage("partition", "succeeded", 2, { seconds: 22.4, started_at: fx.ago(368), ended_at: fx.ago(345) }),
        fx.stage("parts", "running", 3, { started_at: fx.ago(345) }),
      ],
    });
    this.hubs.set(fx.RUN_LIVE, new Hub());
    this.chats.set(fx.RUN_LIVE, [
      { id: "m-l1", run_id: fx.RUN_LIVE, role: "user", body: "Stereo tube preamplifier: line, phono, microphone and guitar inputs, tone and balance, stepped volume, one unit under 1000 EUR. The mains transformer sits on the chassis.", user_id: fx.USER, stage: null, created_at: fx.ago(420), delivered_at: fx.ago(410) },
      { id: "m-l2", run_id: fx.RUN_LIVE, role: "agent", body: "Requirements are written: **38 requirements**, each with a number. Two of them constrain each other: 4.0 mm between the 250 V nets and every other net, and a 300 x 200 mm two-layer board.", user_id: null, stage: "requirements", created_at: fx.ago(370), delivered_at: null },
      { id: "m-l3", run_id: fx.RUN_LIVE, role: "agent", body: "Partition is done: the output mute after power-on is hardware (a timer and a relay), the source selector is on the panel. Now choosing parts.", user_id: null, stage: "partition", created_at: fx.ago(345), delivered_at: null },
    ]);
    this.questions.set(fx.RUN_LIVE, []);
    this.replayHistory();
    const plan = livePlan();
    this.sims.set(fx.RUN_LIVE, this.newSim(fx.RUN_LIVE, "design", "", plan));
    const snap = this.storage && readSnapshot(this.storage);
    if (snap) this.restore(snap);
  }

  // ---- reads ----
  allRuns(): Run[] {
    return [this.live, fx.runPass, fx.runFail, ...this.extra.values()];
  }
  getRun(id: string): Run | undefined {
    return this.allRuns().find((r) => r.id === id);
  }
  summaries(project: string): RunSummary[] {
    return this.allRuns()
      .filter((r) => r.project_id === project)
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
      .map((r) => {
        const { workflow_id: _w, options: _o, error: _e, artifacts: _a, stages: _s, ...rest } = r;
        return rest;
      });
  }
  chat(id: string): ChatMessage[] {
    return this.chats.get(id) ?? (id === fx.RUN_PASS ? fx.passChat : []);
  }
  qs(id: string): Question[] {
    return this.questions.get(id) ?? (id === fx.RUN_PASS ? fx.passQuestions : []);
  }
  /** The artifacts a run has so far (a scripted run releases them stage by stage). */
  artifactsOf(id: string): Artifact[] {
    if (id === fx.RUN_PASS) return fx.passArtifacts;
    if (id === fx.RUN_FAIL) return fx.failArtifacts;
    const r = this.getRun(id);
    return r ? fx.passArtifacts.filter((a) => r.artifacts.includes(a.name)) : [];
  }
  /** True for runs whose files are the sample board, not a design of the person (scripted, started from the UI). */
  isSample(id: string): boolean {
    return this.extra.has(id);
  }
  hub(id: string): Hub {
    let h = this.hubs.get(id);
    if (!h) {
      h = new Hub();
      this.hubs.set(id, h);
      this.replayFinished(id, h);
    }
    return h;
  }
  projectHub(id: string): Hub {
    let h = this.projectHubs.get(id);
    if (!h) this.projectHubs.set(id, (h = new Hub()));
    return h;
  }

  // ---- events ----
  private emit(id: string, type: string, data: Record<string, unknown> = {}): void {
    this.hub(id).emit(type, data);
    const project = this.getRun(id)?.project_id;
    if (project && type !== "stage.progress") this.projectHub(project).emit(type, { run_id: id, ...data });
  }

  /** Events that led to the initial state, so the Log tab of the live run is not empty. */
  private replayHistory(): void {
    const h = this.hub(fx.RUN_LIVE);
    h.emit("run.started", { kind: "design" });
    for (const s of this.live.stages) {
      h.emit("stage.started", { key: s.key, stage: s.stage });
      if (s.status === "succeeded") h.emit("stage.completed", { key: s.key, stage: s.stage, verdict: "pass", seconds: s.seconds });
    }
    h.emit("user.message", { message_id: "m-l1" });
    h.emit("agent.message", { message_id: "m-l2", stage: "requirements" });
    h.emit("agent.message", { message_id: "m-l3", stage: "partition" });
  }

  /** The Log tab of a finished run: its stages as events. */
  private replayFinished(id: string, h: Hub): void {
    const r = this.getRun(id);
    if (!r || r.id === fx.RUN_LIVE) return;
    h.emit("run.started", { kind: r.kind });
    for (const s of r.stages) {
      h.emit("stage.started", { key: s.key, stage: s.stage });
      if (s.status === "failed") h.emit("stage.failed", { key: s.key, stage: s.stage, error: s.error ?? { message: "failed" } });
      else h.emit("stage.completed", { key: s.key, stage: s.stage, verdict: s.verdict ?? "pass", seconds: s.seconds });
    }
    if (r.status === "succeeded") h.emit("run.completed", { status: r.status, verdict: r.verdict });
    else if (r.status === "failed") h.emit("run.failed", { error: r.error });
  }

  // ---- run state ----
  private putRun(r: Run): void {
    if (r.id === fx.RUN_LIVE) this.live = r;
    else this.extra.set(r.id, r);
  }
  private patchRun(id: string, over: Partial<Run>): void {
    const r = this.getRun(id);
    if (r) this.putRun({ ...r, ...over });
  }
  private patchStage(id: string, key: string, over: Partial<Stage>): void {
    const r = this.getRun(id);
    if (r) this.putRun({ ...r, stages: r.stages.map((s) => (s.key === key ? { ...s, ...over } : s)) });
  }
  private startStage(id: string, key: string): void {
    const r = this.getRun(id)!;
    this.putRun({ ...r, stages: [...r.stages, fx.stage(key, "running", r.stages.length + 1, { started_at: iso() })] });
    this.emit(id, "stage.started", { key, stage: key });
  }
  private endStage(id: string, key: string, scripted: number): void {
    // the live run keeps the numbers of its history; a run started here reports the time it really took
    const began = this.getRun(id)?.stages.find((s) => s.key === key)?.started_at;
    const seconds = this.isSample(id) && began ? Math.round((Date.now() - new Date(began).getTime()) / 100) / 10 : scripted;
    this.patchStage(id, key, { status: "succeeded", verdict: "pass", seconds, ended_at: iso() });
    this.emit(id, "stage.completed", { key, stage: key, verdict: "pass", seconds });
  }
  private progress(id: string, key: string, line: string): void {
    this.emit(id, "stage.progress", { key, line });
  }
  private agent(id: string, stage: string, body: string): void {
    const m: ChatMessage = { id: uid("m"), run_id: id, role: "agent", body, user_id: null, stage, created_at: iso(), delivered_at: null };
    this.chats.set(id, [...this.chat(id), m]);
    this.emit(id, "agent.message", { message_id: m.id, text: body, stage });
  }
  private release(id: string, names: string[]): void {
    const r = this.getRun(id)!;
    // a generated asset that is absent (npm run demo:assets) is not announced: the viewer shows "not available"
    const fresh = names.filter((n) => fx.files.has(n) && !r.artifacts.includes(n));
    if (!fresh.length) return;
    this.patchRun(id, { artifacts: [...r.artifacts, ...fresh] });
    for (const name of fresh) this.emit(id, "artifact.created", { name });
  }

  // ---- the scripts ----
  private newSim(id: string, kind: Kind, brief: string, plan: Plan): Sim {
    return { kind, brief, plan, script: this.buildScript(id, kind, plan), cursor: 0, blocked: false, started: false, lastAt: Date.now() };
  }

  /** The timed steps of a plan. Deterministic, so a restored run rebuilds it and skips what it already played. */
  private buildScript(id: string, kind: Kind, plan: Plan): Step[] {
    const steps: Step[] = [];
    const at = (delayMs: number, run: () => void) => steps.push({ delayMs, run });
    plan.stages.forEach((stage, i) => {
      const key = stage.key;
      if (!stage.running) {
        const first = i === 0;
        at(first ? PACE.queued : PACE.start, () => {
          if (first) {
            this.patchRun(id, { status: "running", started_at: iso() });
            this.emit(id, "run.started", { kind, project_id: this.getRun(id)?.project_id });
          }
          this.startStage(id, key);
          if (first && kind === "design") this.agent(id, key, this.introFor(id));
        });
      }
      for (const beat of stage.beats) {
        if ("line" in beat) at(PACE.line, () => this.progress(id, key, beat.line));
        else if ("say" in beat) at(PACE.say, () => this.agent(id, key, beat.say));
        else {
          at(PACE.ask, () => this.ask(id, key, beat.ask));
          at(PACE.say, () => {
            const auto = this.qs(id).at(-1)?.auto_answered;
            this.agent(id, key, `${auto ? "" : "Thanks, noted. "}${beat.ask.thanks}`);
          });
        }
      }
      at(PACE.end, () => {
        this.endStage(id, key, stage.seconds);
        if (stage.artifacts) this.release(id, stage.artifacts);
      });
    });
    at(PACE.finish, () => this.finish(id, plan));
    return steps;
  }

  private introFor(id: string): string {
    const brief = (this.getRun(id)?.options as { brief?: string } | undefined)?.brief ?? "";
    if (!this.isSample(id)) return "";
    const q = snippet(brief);
    return `${q ? `Starting from your brief: “${q}”. ` : ""}This is a scripted demo run: it takes about a minute and shows a **sample board** (a stereo tube preamp), not a design made from your brief.`;
  }

  private ask(id: string, stage: string, spec: AskSpec): void {
    const q: Question = {
      id: spec.id ?? uid("q"),
      run_id: id,
      stage,
      status: "open",
      questions: spec.questions as unknown as Question["questions"],
      answers: null,
      answered_by: null,
      asked_at: iso(),
      answered_at: null,
      auto_answered: false,
      default_answers: null,
      overridden_at: null,
    };
    this.questions.set(id, [...this.qs(id), q]);
    this.emit(id, "question.asked", { question_id: q.id, stage, questions: q.questions });
    const sim = this.sims.get(id)!;
    sim.blocked = true; // waits for the answer, or for the timeout
    sim.deadline = Date.now() + spec.timeoutMs;
    this.armQuestion(id);
  }

  private finish(id: string, plan: Plan): void {
    this.halt(id);
    this.patchRun(id, { status: "succeeded", verdict: "PASS", ended_at: iso() });
    this.release(id, SUMMARY_ARTIFACTS);
    const last = this.getRun(id)?.stages.at(-1)?.key ?? "layout";
    if (plan.final) this.agent(id, last, plan.final);
    this.emit(id, "run.completed", { status: "succeeded", verdict: "PASS" });
  }

  // ---- script control ----
  /** Begin the live run (first look at it), once. */
  start(id: string = fx.RUN_LIVE): void {
    const sim = this.sims.get(id);
    if (!sim || sim.started) return;
    sim.started = true;
    sim.lastAt = Date.now();
    if (this.autoplay) this.schedule(id);
  }
  /** Run the next script step of a run now. Returns false when the script waits for an answer or is over. */
  advance(id: string = fx.RUN_LIVE): boolean {
    const sim = this.sims.get(id);
    if (!sim || sim.blocked || !sim.script.length || !activeRun(this.getRun(id))) return false;
    const step = sim.script.shift()!;
    sim.cursor++;
    sim.lastAt = Date.now();
    step.run();
    this.save(id);
    return true;
  }
  private schedule(id: string): void {
    const sim = this.sims.get(id);
    if (!sim) return;
    clearTimeout(sim.timer);
    if (sim.blocked || !sim.script.length || !activeRun(this.getRun(id))) return;
    const wait = Math.max(0, sim.lastAt + sim.script[0].delayMs - Date.now());
    sim.timer = setTimeout(() => {
      this.advance(id);
      this.schedule(id);
    }, wait);
  }
  private armQuestion(id: string): void {
    const sim = this.sims.get(id);
    if (!sim || !this.autoplay || sim.deadline === undefined) return;
    clearTimeout(sim.qtimer);
    sim.qtimer = setTimeout(() => this.autoAnswer(id), Math.max(0, sim.deadline - Date.now()));
  }
  private halt(id: string): void {
    const sim = this.sims.get(id);
    if (!sim) return;
    clearTimeout(sim.timer);
    clearTimeout(sim.qtimer);
    sim.blocked = false;
    sim.deadline = undefined;
  }
  private unblock(id: string): void {
    const sim = this.sims.get(id);
    if (!sim) return;
    clearTimeout(sim.qtimer);
    sim.blocked = false;
    sim.deadline = undefined;
    sim.lastAt = Date.now();
    if (this.autoplay && sim.started) this.schedule(id);
  }
  stop(): void {
    for (const sim of this.sims.values()) {
      clearTimeout(sim.timer);
      clearTimeout(sim.qtimer);
    }
    this.timers.forEach(clearTimeout);
    this.timers.clear();
  }
  private later(ms: number, fn: () => void): void {
    const t = setTimeout(() => {
      this.timers.delete(t);
      fn();
    }, ms);
    this.timers.add(t);
  }

  // ---- actions ----
  private findQuestion(qid: string): { run: string; q: Question } | undefined {
    for (const [run, list] of this.questions) {
      const q = list.find((x) => x.id === qid);
      if (q) return { run, q };
    }
    return undefined;
  }
  private setQuestion(run: string, qid: string, over: Partial<Question>): void {
    this.questions.set(
      run,
      this.qs(run).map((x) => (x.id === qid ? { ...x, ...over } : x)),
    );
  }

  answer(qid: string, answers: Record<string, string>): boolean {
    const f = this.findQuestion(qid);
    if (!f) return false;
    if (f.q.status === "open") {
      this.setQuestion(f.run, qid, { status: "answered", answers, answered_by: fx.USER, answered_at: iso() });
      this.emit(f.run, "question.answered", { question_id: qid, answers, answered_by: fx.USER });
      this.unblock(f.run);
      this.save(f.run);
      return true;
    }
    if (f.q.status === "answered" && f.q.auto_answered) {
      const now = iso();
      this.setQuestion(f.run, qid, { answers, answered_by: fx.USER, answered_at: now, auto_answered: false, overridden_at: now });
      this.emit(f.run, "question.answered", {
        question_id: qid,
        answers,
        answered_by: fx.USER,
        overrides_default: true,
        default_answers: f.q.default_answers ?? {},
      });
      this.save(f.run);
      return true;
    }
    return false;
  }

  /** Nobody answered in time: the recommended options are used and the run continues (ADR 0001, `question.auto_answered`). */
  autoAnswer(runId: string): boolean {
    const q = this.qs(runId).find((x) => x.status === "open");
    if (!q) return false;
    const answers: Record<string, string> = {};
    for (const raw of q.questions) {
      const it = raw as unknown as QuestionItem;
      answers[it.id] = it.recommended ?? it.default ?? it.options?.[0] ?? "";
    }
    this.setQuestion(runId, q.id, { status: "answered", answers, answered_by: null, answered_at: iso(), auto_answered: true, default_answers: answers });
    this.emit(runId, "question.auto_answered", { question_id: q.id, stage: q.stage, answers });
    this.agent(runId, q.stage, "No answer came in time, so I used the options I recommended.");
    this.unblock(runId);
    this.save(runId);
    return true;
  }

  sendChat(runId: string, text: string): ChatMessage | undefined {
    const r = this.getRun(runId);
    if (!r) return undefined;
    const m: ChatMessage = { id: uid("m"), run_id: runId, role: "user", body: text, user_id: fx.USER, stage: null, created_at: iso(), delivered_at: null };
    this.chats.set(runId, [...this.chat(runId), m]);
    if (this.sims.has(runId)) {
      this.emit(runId, "user.message", { message_id: m.id, text, user_id: fx.USER });
      this.later(1800, () => {
        if (!activeRun(this.getRun(runId))) return;
        this.chats.set(
          runId,
          this.chat(runId).map((x) => (x.id === m.id ? { ...x, delivered_at: iso() } : x)),
        );
        this.agent(runId, this.getRun(runId)?.stages.at(-1)?.key ?? "requirements", this.isSample(runId) ? REPLY(text) : "Read it. I will take that into account from the next stage on.");
        this.save(runId);
      });
    }
    this.save(runId);
    return m;
  }

  cancel(runId: string): "ok" | "missing" | { conflict: string } {
    const r = this.getRun(runId);
    if (!r) return "missing";
    if (ENDED.has(r.status)) return { conflict: `run already ${r.status}` };
    if (!this.sims.has(runId)) return { conflict: "run cannot be cancelled" };
    this.halt(runId);
    const ended_at = iso();
    this.putRun({ ...r, status: "cancelled", ended_at, stages: r.stages.map((s) => (s.status === "running" ? { ...s, status: "cancelled", ended_at } : s)) });
    for (const q of this.qs(runId)) if (q.status === "open") this.setQuestion(runId, q.id, { status: "cancelled" });
    this.emit(runId, "run.cancelled", { by: fx.USER });
    this.save(runId);
    return "ok";
  }

  /** A design version uploaded from the UI: the next number of its project, newest first. Only metadata is kept. */
  addVersion(projectId: string, message: string): DesignVersion {
    const seq = Math.max(0, ...this.versions.filter((v) => v.project_id === projectId).map((v) => v.seq)) + 1;
    const id = uid("v");
    const v: DesignVersion = { ...fx.versions[0], id, project_id: projectId, seq, message, source: "upload", content_sha256: id.padEnd(64, "0"), design_sha256: id.padEnd(64, "1"), created_at: iso() };
    this.versions = [v, ...this.versions];
    this.save();
    return v;
  }

  createProject(name: string): Project {
    const p: Project = {
      id: uid("p"),
      tenant_id: this.tenantId,
      name,
      slug: name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, ""),
      created_by: fx.USER,
      created_at: iso(),
    };
    this.projects = [p, ...this.projects];
    this.save();
    return p;
  }

  removeProject(id: string): void {
    this.projects = this.projects.filter((p) => p.id !== id);
    this.save();
  }

  /** A run started from the UI: queued for a moment, then it plays a scripted run (design or build). */
  startRun(projectId: string, kind: Run["kind"], versionId: string, brief = ""): Run {
    const k: Kind = kind === "design" ? "design" : "build";
    const id = uid("r");
    const text = brief.trim();
    const r = fx.run({ id, project_id: projectId, kind, status: "queued", design_version_id: versionId, created_at: iso(), started_at: null, options: text ? { brief: text } : {} });
    this.extra.set(id, r);
    this.hubs.set(id, new Hub());
    this.chats.set(id, []);
    this.questions.set(id, []);
    this.emit(id, "run.queued", { kind, project_id: projectId, design_version_id: versionId });
    if (k === "design" && text) {
      const m: ChatMessage = { id: uid("m"), run_id: id, role: "user", body: text, user_id: fx.USER, stage: null, created_at: iso(), delivered_at: iso() };
      this.chats.set(id, [m]);
      this.emit(id, "user.message", { message_id: m.id });
    }
    this.sims.set(id, this.newSim(id, k, text, userPlan(k, text)));
    this.start(id);
    this.save();
    return r;
  }

  // ---- persistence ----
  /** Write the persisted state. The live run is not part of it: it replays on a reload. */
  private save(id?: string): void {
    if (!this.storage || id === fx.RUN_LIVE) return;
    const runs: StoredRun[] = [...this.extra.values()].map((run) => {
      const sim = this.sims.get(run.id);
      return {
        run,
        chat: this.chats.get(run.id) ?? [],
        questions: this.questions.get(run.id) ?? [],
        events: this.hubs.get(run.id)?.events ?? [],
        sim: sim && activeRun(run) ? { kind: sim.kind, brief: sim.brief, cursor: sim.cursor, lastAt: sim.lastAt, deadline: sim.deadline } : undefined,
      };
    });
    writeSnapshot(this.storage, { v: 1, projects: this.projects, versions: this.versions, runs });
  }

  /** Bring back what the person created. A run that was playing resumes at the step it had reached. */
  private restore(snap: Snapshot): void {
    this.projects = snap.projects;
    this.versions = snap.versions;
    for (const sr of snap.runs) {
      const id = sr.run.id;
      this.extra.set(id, sr.run);
      this.hubs.set(id, new Hub(sr.events));
      // a message sent just before the reload is delivered; its scripted reply is not replayed
      this.chats.set(id, sr.chat.map((m) => (m.role === "user" && !m.delivered_at ? { ...m, delivered_at: iso() } : m)));
      this.questions.set(id, sr.questions);
      if (!sr.sim || !activeRun(sr.run)) continue;
      const { kind, brief } = sr.sim;
      const sim = this.newSim(id, kind, brief, userPlan(kind, brief));
      sim.script = sim.script.slice(sr.sim.cursor);
      sim.cursor = sr.sim.cursor;
      sim.lastAt = sr.sim.lastAt;
      sim.started = true;
      sim.blocked = sr.questions.some((q) => q.status === "open");
      sim.deadline = sim.blocked ? (sr.sim.deadline ?? Date.now()) : undefined;
      this.sims.set(id, sim);
      if (!this.autoplay) continue;
      if (sim.blocked) this.armQuestion(id);
      else this.schedule(id);
    }
  }
}
