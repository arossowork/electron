import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { follow, type SseMessage } from "../api/sse";
import { netFetch } from "../api/transport";
import { demoFetch, resetWorld } from "./fetch";
import * as fx from "./fixtures";
import { planDuration, userPlan } from "./script";
import { STORE_KEY, type Store } from "./store";
import { World } from "./world";

const api = (p: string) => `/api/v1${p}`;
const get = async <T>(p: string) => (await demoFetch(api(p))).json() as Promise<T>;

let w: World;
beforeEach(() => {
  w = new World({ autoplay: false });
  resetWorld(w);
});
afterEach(() => {
  resetWorld();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("the fetch seam", () => {
  it("serves the fixtures instead of the network when VITE_DEMO=1, and the real fetch otherwise", async () => {
    const real = vi.fn(async () => new Response("real"));
    vi.stubGlobal("fetch", real);
    expect(await (await netFetch(api("/auth/me"))).text()).toBe("real");
    vi.stubEnv("VITE_DEMO", "1");
    const me = (await (await netFetch(api("/auth/me"))).json()) as { email: string };
    expect(me.email).toBe(fx.me.email);
    expect(real).toHaveBeenCalledTimes(1);
  });
  it("answers like the API: 404 detail for unknown paths, lists, the two projects", async () => {
    const r = await demoFetch(api("/nope"));
    expect(r.status).toBe(404);
    expect(((await r.json()) as { detail: string }).detail).toContain("not found");
    expect((await get<unknown[]>("/projects")).length).toBe(2);
    expect((await get<{ items: unknown[] }>("/evals")).items.length).toBeGreaterThan(0);
    expect((await get<unknown[]>("/tenant/members")).length).toBe(3);
  });
  it("serves a finished PASS run, a FAILED run and the running design run", async () => {
    const pass = await get<{ status: string; verdict: string; stages: unknown[] }>(`/runs/${fx.RUN_PASS}`);
    expect([pass.status, pass.verdict, pass.stages.length]).toEqual(["succeeded", "PASS", 7]);
    const fail = await get<{ status: string; verdict: string; kind: string }>(`/runs/${fx.RUN_FAIL}`);
    expect([fail.status, fail.verdict, fail.kind]).toEqual(["failed", "FAIL", "build"]);
    const live = await get<{ status: string }>(`/runs/${fx.RUN_LIVE}`);
    expect(live.status).toBe("running");
  });
  it("lists run artifacts only after the run ended and serves their bytes", async () => {
    expect(await get<unknown[]>(`/runs/${fx.RUN_LIVE}/artifacts`)).toEqual([]);
    const arts = await get<{ name: string }[]>(`/runs/${fx.RUN_PASS}/artifacts`);
    expect(arts.map((a) => a.name)).toEqual(expect.arrayContaining(["REPORT.md", "status.json", "score.json", "fab/fab"]));
    if (fx.files.has("fab/bom_csv")) {
      const bom = await (await demoFetch(api(`/runs/${fx.RUN_PASS}/artifacts/fab/bom_csv`))).text();
      expect(bom.split("\n")[0]).toContain("Designator");
    } else {
      expect(arts.map((a) => a.name)).not.toContain("fab/bom_csv"); // generated asset absent: not listed, not served
      expect((await demoFetch(api(`/runs/${fx.RUN_PASS}/artifacts/fab/bom_csv`))).status).toBe(404);
    }
    const score = (await (await demoFetch(api(`/runs/${fx.RUN_PASS}/artifacts/score.json`))).json()) as { drc_errors: number };
    expect(score.drc_errors).toBe(0);
    expect((await demoFetch(api(`/runs/${fx.RUN_LIVE}/artifacts/score.json`))).status).toBe(404);
  });
});

describe("the scripted run", () => {
  it("advances stages, asks an open question and waits for the answer", async () => {
    let guard = 0;
    while (w.advance() && guard++ < 50);
    const qs = await get<{ id: string; status: string }[]>(`/runs/${fx.RUN_LIVE}/questions`);
    expect(qs.map((q) => q.status)).toEqual(["open"]);
    expect(w.advance()).toBe(false); // blocked until answered
    const post = await demoFetch(api(`/questions/${qs[0].id}/answer`), { method: "POST", body: JSON.stringify({ answers: { heater: "DC, regulated 12.6 V" } }) });
    expect(post.status).toBe(200);
    expect((await get<{ status: string }[]>(`/runs/${fx.RUN_LIVE}/questions`))[0].status).toBe("answered");
    guard = 0;
    while (w.advance() && guard++ < 80);
    const run = await get<{ status: string; verdict: string; stages: { key: string; status: string }[] }>(`/runs/${fx.RUN_LIVE}`);
    expect(run.stages.map((s) => s.key)).toEqual(["requirements", "partition", "parts", "circuit", "review", "layout", "firmware"]);
    expect(run.status).toBe("succeeded");
    expect(run.verdict).toBe("PASS");
  });
  it("streams its events as SSE through the real reader, replaying after Last-Event-ID", async () => {
    const ac = new AbortController();
    const got: SseMessage[] = [];
    const done = follow({
      path: `/runs/${fx.RUN_LIVE}/events`,
      signal: ac.signal,
      getToken: () => null,
      fetchImpl: ((u: string, i?: RequestInit) => demoFetch(u as string, i)) as typeof fetch,
      onMessage: (m) => got.push(m),
    });
    await vi.waitFor(() => expect(got.length).toBeGreaterThanOrEqual(7)); // the history is replayed
    const before = got.length;
    w.advance();
    await vi.waitFor(() => expect(got.length).toBe(before + 1));
    expect(got.at(-1)?.event).toBe("stage.progress");
    ac.abort();
    await done;
    // a reconnect with Last-Event-ID only gets what it missed
    const r = await demoFetch(api(`/runs/${fx.RUN_LIVE}/events`), { headers: { "last-event-id": String(w.hub(fx.RUN_LIVE).events.length - 1) } });
    const reader = r.body!.getReader();
    const chunk = new TextDecoder().decode((await reader.read()).value);
    expect(chunk.match(/^id: /gm)).toHaveLength(1);
    await reader.cancel();
  });
  it("ends the stream of a finished run with its terminal event", async () => {
    const ac = new AbortController();
    const names: string[] = [];
    await follow({
      path: `/runs/${fx.RUN_FAIL}/events`,
      signal: ac.signal,
      getToken: () => null,
      isTerminal: (m) => ["run.completed", "run.failed", "run.cancelled"].includes(m.event),
      fetchImpl: ((u: string, i?: RequestInit) => demoFetch(u as string, i)) as typeof fetch,
      onMessage: (m) => names.push(m.event),
    });
    expect(names.at(-1)).toBe("run.failed");
  });
  it("rejects a request whose signal is already aborted, like fetch", async () => {
    const ac = new AbortController();
    ac.abort();
    await expect(demoFetch(api(`/runs/${fx.RUN_LIVE}/events`), { signal: ac.signal })).rejects.toMatchObject({ name: "AbortError" });
  });
  it("answers chat on the live run and refuses it on an ended one", async () => {
    const ok = await demoFetch(api(`/runs/${fx.RUN_LIVE}/chat`), { method: "POST", body: JSON.stringify({ text: "use a 5 V rail" }) });
    expect(ok.status).toBe(201);
    const chat = await get<{ role: string; body: string }[]>(`/runs/${fx.RUN_LIVE}/chat`);
    expect(chat.at(-1)).toMatchObject({ role: "user", body: "use a 5 V rail" });
    const late = await demoFetch(api(`/runs/${fx.RUN_PASS}/chat`), { method: "POST", body: JSON.stringify({ text: "late" }) });
    expect(late.status).toBe(409);
  });
});

// ---- runs started from the UI ----
type RunT = { id: string; status: string; verdict: string | null; kind: string; started_at: string | null; stages: { key: string; status: string }[]; artifacts: string[] };
type MsgT = { role: string; body: string };
type QT = { id: string; status: string; auto_answered: boolean; answers: Record<string, string> | null; default_answers: unknown };

const post = (p: string, body: unknown) => demoFetch(api(p), { method: "POST", body: JSON.stringify(body) });
const memoryStore = (seed: Record<string, string> = {}): Store & { data: Map<string, string> } => {
  const data = new Map(Object.entries(seed));
  return { data, getItem: (k) => data.get(k) ?? null, setItem: (k, v) => void data.set(k, v), removeItem: (k) => void data.delete(k) };
};
const BRIEF = "A battery-powered desk thermostat with a BLE report every 5 minutes, under $30";

/** Create a project, upload a brief and start a run, as the Projects page does. */
async function startFromUi(kind: "design" | "build" = "design", brief = BRIEF): Promise<RunT> {
  const project = (await (await post("/projects", { name: "Desk thermostat" })).json()) as { id: string };
  const form = new FormData();
  form.set("design", new File(["name: thermostat\n"], "design.yaml"));
  form.append("notes", new File(["SECRET-BRIEF-FILE-CONTENT"], "brief.md"));
  form.set("message", "Brief");
  const v = (await (await demoFetch(api(`/projects/${project.id}/design-versions`), { method: "POST", body: form })).json()) as { id: string };
  const res = await post(`/projects/${project.id}/runs`, { kind, design_version_id: v.id, options: kind === "design" ? { brief } : {} });
  expect(res.status).toBe(202);
  return (await res.json()) as RunT;
}
const run = (id: string) => get<RunT>(`/runs/${id}`);
const questions = (id: string) => get<QT[]>(`/runs/${id}/questions`);
const chat = (id: string) => get<MsgT[]>(`/runs/${id}/chat`);
/** Advance the fake clock in 500 ms steps until `done()`; returns the ms it took. */
async function until(done: () => Promise<boolean>, limit = 200_000): Promise<number> {
  let t = 0;
  while (!(await done())) {
    if (t >= limit) throw new Error(`not done after ${limit} ms`);
    vi.advanceTimersByTime(500);
    t += 500;
  }
  return t;
}

describe("a run started from the UI", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    w = new World({ storage: memoryStore() });
    resetWorld(w);
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("is queued for a moment, then plays a design run to PASS in about 60 to 90 seconds with one question", async () => {
    const t0 = Date.now();
    const r = await startFromUi();
    expect(r.status).toBe("queued");
    expect(r.started_at).toBeNull();
    vi.advanceTimersByTime(1000);
    expect((await run(r.id)).status).toBe("queued");
    vi.advanceTimersByTime(1000);
    const started = await run(r.id);
    expect(started.status).toBe("running");
    expect(started.stages.map((s) => s.key)).toEqual(["requirements"]);

    // the question is asked and nobody answers: after its timeout the recommended options are used
    await until(async () => (await questions(r.id)).some((q) => q.status === "open"));
    const asked = (await questions(r.id))[0];
    vi.advanceTimersByTime(24_000);
    expect((await questions(r.id))[0].status).toBe("open");
    vi.advanceTimersByTime(1500);
    const auto = (await questions(r.id))[0];
    expect([auto.status, auto.auto_answered, auto.answers]).toEqual(["answered", true, auto.default_answers]);
    expect(auto.answers).toMatchObject({ supply: "USB-C, 5 V" });

    await until(async () => (await run(r.id)).status === "succeeded");
    const done = await run(r.id);
    expect(done.verdict).toBe("PASS");
    expect(done.stages.map((s) => s.key)).toEqual(["requirements", "partition", "parts", "circuit", "review", "layout", "firmware"]);
    expect(done.stages.every((s) => s.status === "succeeded")).toBe(true);
    // the whole run, queue and the timed-out question included
    const total = Date.now() - t0;
    expect(total).toBeGreaterThanOrEqual(60_000);
    expect(total).toBeLessThanOrEqual(95_000);
    expect(planDuration(userPlan("design", BRIEF))).toBeLessThanOrEqual(95_000);
    expect(asked.id).toBe(auto.id);
  });

  it("finishes sooner when the person answers, and the agent quotes the brief and says the board is a sample", async () => {
    const r = await startFromUi();
    await until(async () => (await questions(r.id)).some((q) => q.status === "open"));
    const q = (await questions(r.id))[0];
    expect((await post(`/questions/${q.id}/answer`, { answers: { supply: "12 V barrel jack" } })).status).toBe(200);
    const t0 = Date.now();
    await until(async () => (await run(r.id)).status === "succeeded");
    const messages = await chat(r.id);
    expect(messages[0]).toMatchObject({ role: "user", body: BRIEF });
    const agent = messages.filter((m) => m.role === "agent").map((m) => m.body);
    expect(agent.some((b) => b.includes("battery-powered desk thermostat"))).toBe(true);
    expect(agent.some((b) => /sample board/.test(b) && /not a design made from your brief/.test(b))).toBe(true);
    expect(agent.at(-1)).toMatch(/PASS|All stages passed/);
    expect((await questions(r.id))[0]).toMatchObject({ status: "answered", auto_answered: false, answers: { supply: "12 V barrel jack" } });
    expect(Date.now() - t0).toBeLessThan(60_000);
  });

  it("releases the artifacts at the stages that produce them and ends with the report and the score", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("<svg/>"))); // the bundled SVG and GLB assets
    const r = await startFromUi();
    const hub = w.hub(r.id);
    expect(await get<unknown[]>(`/runs/${r.id}/artifacts`)).toEqual([]);
    expect((await demoFetch(api(`/runs/${r.id}/artifacts/fab/sch_svg`))).status).toBe(404);
    await until(async () => (await run(r.id)).stages.some((s) => s.key === "circuit" && s.status === "succeeded"));
    const mid = (await get<{ name: string }[]>(`/runs/${r.id}/artifacts`)).map((a) => a.name);
    // the generated assets (npm run demo:assets) are announced and served only when they exist
    expect([...mid].sort()).toEqual(["fab/sch_svg", "sch/sch_nets", "sch/schematic"].filter((n) => n === "sch/schematic" || fx.files.has(n)));
    if (fx.files.has("fab/sch_svg")) expect((await demoFetch(api(`/runs/${r.id}/artifacts/fab/sch_svg`))).status).toBe(200);
    expect((await demoFetch(api(`/runs/${r.id}/artifacts/fab/board_glb`))).status).toBe(404);
    expect((await demoFetch(api(`/runs/${r.id}/report`))).status).toBe(404);
    vi.advanceTimersByTime(26_000); // the question times out
    await until(async () => (await run(r.id)).status === "succeeded");
    const all = (await get<{ name: string }[]>(`/runs/${r.id}/artifacts`)).map((a) => a.name);
    expect(all).toEqual(expect.arrayContaining(["REPORT.md", "score.json", "status.json", "layout_select/board", ...["fab/board_glb", "fab/bom_csv"].filter((n) => fx.files.has(n))]));
    const created = hub.events.filter((e) => e.type === "artifact.created").map((e) => e.data.name);
    expect(new Set(created).size).toBe(created.length);
    expect(created).toEqual(expect.arrayContaining(all));
    const report = await (await demoFetch(api(`/runs/${r.id}/report`))).text();
    expect(report).toContain("sample board");
    const score = (await (await demoFetch(api(`/runs/${r.id}/artifacts/score.json`))).json()) as { drc_errors: number };
    expect(score.drc_errors).toBe(0);
    expect(hub.events.at(-1)).toMatchObject({ type: "run.completed", data: { verdict: "PASS" } });
  });

  it("plays a build run with the stages of a build, no question and no chat", async () => {
    const r = await startFromUi("build");
    const t = await until(async () => (await run(r.id)).status === "succeeded");
    const done = await run(r.id);
    expect(done.stages.map((s) => s.key)).toEqual(["check", "sch", "sim", "layout_attempt.1", "layout_select", "fab"]);
    expect(done.verdict).toBe("PASS");
    expect(await questions(r.id)).toEqual([]);
    expect(await chat(r.id)).toEqual([]);
    expect(t).toBeGreaterThanOrEqual(50_000);
    expect(t).toBeLessThanOrEqual(95_000);
    expect((await post(`/runs/${r.id}/chat`, { text: "hello" })).status).toBe(409);
  });

  it("answers a chat message with a short scripted reply", async () => {
    const r = await startFromUi();
    vi.advanceTimersByTime(3000);
    expect((await post(`/runs/${r.id}/chat`, { text: "please keep it under 5 mm thick" })).status).toBe(201);
    const before = (await chat(r.id)).length;
    vi.advanceTimersByTime(2000);
    const after = await chat(r.id);
    expect(after.length).toBeGreaterThan(before);
    expect(after.some((m) => m.role === "agent" && m.body.includes("please keep it under 5 mm thick"))).toBe(true);
  });

  it("can be cancelled: the simulation ends and nothing more happens", async () => {
    const r = await startFromUi();
    await until(async () => (await questions(r.id)).some((q) => q.status === "open"));
    expect((await post(`/runs/${r.id}/cancel`, {})).status).toBe(202);
    const c = await run(r.id);
    expect(c.status).toBe("cancelled");
    expect(c.stages.at(-1)?.status).toBe("cancelled");
    expect((await questions(r.id))[0].status).toBe("cancelled");
    const n = w.hub(r.id).events.length;
    vi.advanceTimersByTime(120_000);
    expect(w.hub(r.id).events.length).toBe(n);
    expect((await run(r.id)).status).toBe("cancelled");
    expect((await post(`/runs/${r.id}/cancel`, {})).status).toBe(409);
  });

  it("cancels a run that is still queued", async () => {
    const r = await startFromUi();
    expect((await post(`/runs/${r.id}/cancel`, {})).status).toBe(202);
    vi.advanceTimersByTime(60_000);
    const c = await run(r.id);
    expect([c.status, c.stages.length]).toEqual(["cancelled", 0]);
  });
});

describe("persistence in sessionStorage", () => {
  let store: ReturnType<typeof memoryStore>;
  beforeEach(() => {
    vi.useFakeTimers();
    store = memoryStore();
    w = new World({ storage: store });
    resetWorld(w);
  });
  afterEach(() => {
    vi.useRealTimers();
  });
  /** A reload: the old page's timers die with it, a new World reads the storage. */
  const reload = (s: Store = store) => {
    w = new World({ storage: s });
    resetWorld(w);
    return w;
  };

  it("keeps projects, versions, runs, chat and answers under one versioned key, and no file contents", async () => {
    const r = await startFromUi();
    await until(async () => (await questions(r.id)).some((q) => q.status === "open"));
    const q = (await questions(r.id))[0];
    await post(`/questions/${q.id}/answer`, { answers: { supply: "Li-ion cell, 3.7 V" } });
    await post(`/runs/${r.id}/chat`, { text: "no cloud please" });
    vi.advanceTimersByTime(3000);
    expect([...store.data.keys()]).toEqual([STORE_KEY]);
    expect(STORE_KEY).toMatch(/\/v\d+$/);
    expect(store.data.get(STORE_KEY)).not.toContain("SECRET-BRIEF-FILE-CONTENT");

    const before = await run(r.id);
    reload();
    const projects = await get<{ name: string }[]>("/projects");
    expect(projects.map((p) => p.name)).toEqual(["Desk thermostat", "Tube preamp", "USB-C audio hub"]);
    const after = await run(r.id);
    expect(after.stages.map((s) => s.key)).toEqual(before.stages.map((s) => s.key));
    expect((await questions(r.id))[0]).toMatchObject({ status: "answered", answers: { supply: "Li-ion cell, 3.7 V" } });
    const msgs = await chat(r.id);
    expect(msgs[0].body).toBe(BRIEF);
    expect(msgs.some((m) => m.body === "no cloud please")).toBe(true);
    const projectId = (projects[0] as unknown as { id: string }).id;
    expect((await get<{ items: unknown[] }>(`/projects/${projectId}/design-versions`)).items).toHaveLength(1);
    expect((await get<{ items: { id: string }[] }>(`/projects/${projectId}/runs`)).items.map((x) => x.id)).toEqual([r.id]);
  });

  it("resumes a run that was mid-simulation from the step it had reached, and finishes it", async () => {
    const r = await startFromUi();
    await until(async () => (await run(r.id)).stages.some((s) => s.key === "parts"));
    vi.advanceTimersByTime(4500);
    const before = await run(r.id);
    const eventsBefore = w.hub(r.id).events.length;
    expect(before.status).toBe("running");

    reload();
    const same = await run(r.id);
    expect(same.stages.map((s) => s.key)).toEqual(before.stages.map((s) => s.key));
    expect(w.hub(r.id).events).toHaveLength(eventsBefore); // the log is restored, ids continue
    await until(async () => (await run(r.id)).status === "succeeded");
    const done = await run(r.id);
    expect(done.stages).toHaveLength(7);
    expect(new Set(done.stages.map((s) => s.key)).size).toBe(7); // no stage played twice
    expect(done.verdict).toBe("PASS");
    const ids = w.hub(r.id).events.map((e) => e.id);
    expect(ids).toEqual(ids.map((_, i) => i + 1));
  });

  it("resumes a run waiting on its question with the time that is left", async () => {
    const r = await startFromUi();
    await until(async () => (await questions(r.id)).some((q) => q.status === "open"));
    vi.advanceTimersByTime(10_000);
    reload();
    expect((await questions(r.id))[0].status).toBe("open");
    vi.advanceTimersByTime(14_000);
    expect((await questions(r.id))[0].status).toBe("open");
    vi.advanceTimersByTime(1500);
    expect((await questions(r.id))[0]).toMatchObject({ status: "answered", auto_answered: true });
    await until(async () => (await run(r.id)).status === "succeeded");
  });

  it("restores a finished run as finished and a cancelled run as cancelled", async () => {
    const a = await startFromUi("build");
    await until(async () => (await run(a.id)).status === "succeeded");
    const b = await startFromUi();
    await post(`/runs/${b.id}/cancel`, {});
    reload();
    expect((await run(a.id)).status).toBe("succeeded");
    expect((await get<{ name: string }[]>(`/runs/${a.id}/artifacts`)).length).toBeGreaterThan(5);
    expect((await run(b.id)).status).toBe("cancelled");
    const n = w.hub(a.id).events.length;
    vi.advanceTimersByTime(120_000);
    expect(w.hub(a.id).events.length).toBe(n);
  });

  it("starts from the fixtures when the entry is corrupt, of another version or empty", () => {
    for (const raw of ["{not json", JSON.stringify({ v: 99, projects: [], versions: [], runs: [] }), JSON.stringify({ v: 1, projects: [] }), "null"]) {
      const s = memoryStore({ [STORE_KEY]: raw });
      const world = reload(s);
      expect(world.projects).toHaveLength(2);
      expect(world.extra.size).toBe(0);
    }
  });

  it("does not break when the storage throws", async () => {
    const broken: Store = {
      getItem: () => {
        throw new Error("denied");
      },
      setItem: () => {
        throw new DOMException("quota", "QuotaExceededError");
      },
      removeItem: () => {
        throw new Error("denied");
      },
    };
    reload(broken);
    const r = await startFromUi("build");
    await until(async () => (await run(r.id)).status === "succeeded");
    expect((await get<unknown[]>("/projects")).length).toBe(3);
  });
});
