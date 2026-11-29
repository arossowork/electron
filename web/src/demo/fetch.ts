// The demo transport: answers the API (/api/v1) from in-memory fixtures. It is the same shape as `fetch`, so the typed
// client (api/client.ts) and the SSE reader (api/sse.ts) run unchanged on top of it.

import type { TokenOut } from "../api/client";
import * as fx from "./fixtures";
import { idleSse, sseResponse } from "./hub";
import { browserStore } from "./store";
import { World } from "./world";

const API = `${import.meta.env.BASE_URL}api/v1`;

let world: World | undefined;
/** The shared demo state, created on first use. */
export function getWorld(): World {
  return (world ??= new World({ storage: browserStore() }));
}
/** Drop the demo state (tests). */
export function resetWorld(w?: World): void {
  world?.stop();
  world = w;
}

const json = (body: unknown, status = 200): Response =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
const text = (body: string, type: string): Response => new Response(body, { status: 200, headers: { "content-type": type } });
const err = (status: number, detail: string): Response => json({ detail }, status);

const token = (): TokenOut => ({
  access_token: "demo-access",
  refresh_token: "demo-refresh",
  token_type: "bearer",
  expires_in: 900,
  tenant_id: getWorld().tenantId,
  user_id: fx.USER,
});

function bodyOf(init?: RequestInit): Record<string, unknown> {
  try {
    return typeof init?.body === "string" ? (JSON.parse(init.body) as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}

async function artifact(runId: string, name: string): Promise<Response> {
  const r = getWorld().getRun(runId);
  if (!r) return err(404, "run not found");
  // a finished run has its artifacts (the platform records them when it renders the run); a scripted run releases them stage by stage
  const f = (runId === fx.RUN_FAIL ? fx.failFiles : fx.files).get(name);
  const fixture = runId === fx.RUN_PASS || runId === fx.RUN_FAIL;
  const listed = fixture ? ["succeeded", "failed"].includes(r.status) : r.artifacts.includes(name);
  if (!f || !listed) return err(404, "artifact not found");
  if (f.url) {
    const res = await fetch(f.url);
    if (!res.ok) return err(res.status, "artifact asset unavailable");
    return new Response(await res.blob(), { status: 200, headers: { "content-type": f.media_type } });
  }
  return text(name === "REPORT.md" ? withSampleNote(runId, f.text ?? "") : (f.text ?? ""), f.media_type);
}

/** The report of a scripted run says whose board it describes: the demo's sample, not the person's brief. */
function withSampleNote(runId: string, md: string): string {
  return getWorld().isSample(runId) ? `> Demo: this report and the files of this run belong to the sample board (a stereo tube preamp), not to a design made from your brief.\n\n${md}` : md;
}

/** `fetch` for the demo. Paths and shapes mirror services/platform (docs/adr/0001-platform-contracts.md, section 7). */
export async function demoFetch(input: string, init?: RequestInit): Promise<Response> {
  // like the real fetch: a request whose signal is already aborted rejects (React StrictMode aborts the first stream)
  if (init?.signal?.aborted) throw new DOMException("The operation was aborted.", "AbortError");
  const url = new URL(input, "http://demo.local");
  const path = url.pathname.startsWith(API) ? url.pathname.slice(API.length) : url.pathname;
  const method = (init?.method ?? "GET").toUpperCase();
  const w = getWorld();
  const m = (re: RegExp) => path.match(re);
  let g: RegExpMatchArray | null;

  // ---- auth (bypassed: every call succeeds) ----
  if (path === "/auth/me") return json({ ...fx.me, tenant_id: w.tenantId });
  if (path === "/auth/login" || path === "/auth/refresh" || path === "/auth/verify") return json(token());
  if (path === "/auth/switch-tenant") {
    w.tenantId = String(bodyOf(init).tenant_id ?? w.tenantId);
    return json(token());
  }
  if (path === "/auth/logout") return new Response(null, { status: 204 });
  if (path === "/auth/signup") return json({ detail: "account created" }, 202);
  if (path === "/auth/accept-invite") return json({ tenant_id: fx.T1, role: "member" });

  // ---- tenant ----
  if (path === "/tenant") return json(fx.tenant);
  if (path === "/tenant/members") return method === "POST" ? json({ detail: "invitation sent" }, 202) : json(fx.members);
  if (path === "/tenant/llm-keys/anthropic") {
    if (method === "DELETE") {
      w.hasKey = false;
      return new Response(null, { status: 204 });
    }
    if (method === "PUT") {
      w.hasKey = true;
      return json(w.key);
    }
    return w.hasKey ? json(w.key) : err(404, "no key stored");
  }

  // ---- projects ----
  if (path === "/projects") {
    if (method === "POST") return json(w.createProject(String(bodyOf(init).name ?? "Untitled")), 201);
    return json(w.projects);
  }
  if ((g = m(/^\/projects\/([^/]+)\/design-versions$/))) {
    if (method === "POST") {
      const form = init?.body instanceof FormData ? init.body : undefined;
      return json(w.addVersion(g[1], String(form?.get("message") ?? "")), 201);
    }
    return json({ items: w.versions.filter((v) => v.project_id === g![1]), next_cursor: null });
  }
  if ((g = m(/^\/projects\/([^/]+)\/runs$/))) {
    if (method === "POST") {
      const b = bodyOf(init);
      const brief = (b.options as { brief?: unknown } | undefined)?.brief;
      return json(w.startRun(g[1], (b.kind as "build" | "design") ?? "build", String(b.design_version_id ?? ""), typeof brief === "string" ? brief : ""), 202);
    }
    return json({ items: w.summaries(g[1]), next_cursor: null });
  }
  if ((g = m(/^\/projects\/([^/]+)\/events$/))) return sseResponse(w.projectHub(g[1]), init);
  if ((g = m(/^\/projects\/([^/]+)$/))) {
    const p = w.projects.find((x) => x.id === g![1]);
    if (!p) return err(404, "project not found");
    if (method === "DELETE") {
      w.removeProject(p.id);
      return new Response(null, { status: 204 });
    }
    return json(p);
  }

  // ---- runs ----
  if ((g = m(/^\/runs\/([^/]+)(\/.*)?$/))) {
    const id = g[1];
    const rest = g[2] ?? "";
    const r = w.getRun(id);
    if (!r) return err(404, "run not found");
    if (id === fx.RUN_LIVE) w.start(id);
    if (rest === "" && method === "GET") return json(r);
    if (rest === "/events") return sseResponse(w.hub(id), init);
    if (rest === "/cancel") {
      const out = w.cancel(id);
      return typeof out === "object" ? err(409, out.conflict) : json({ detail: "cancel requested" }, 202);
    }
    if (rest === "/questions") return json(w.qs(id));
    if (rest === "/chat") {
      if (method === "POST") {
        if (["succeeded", "failed", "cancelled"].includes(r.status)) return err(409, `run already ${r.status}`);
        if (r.kind !== "design") return err(409, "only design runs have a conversation");
        return json(w.sendChat(id, String(bodyOf(init).text ?? "")), 201);
      }
      return json(w.chat(id));
    }
    if (rest === "/report") {
      const f = (id === fx.RUN_FAIL ? fx.failFiles : fx.files).get("REPORT.md");
      return r.status === "succeeded" || r.status === "failed" ? text(withSampleNote(id, f?.text ?? ""), "text/markdown") : err(404, "report not found");
    }
    if (rest === "/artifacts") return json(w.artifactsOf(id));
    if ((g = rest.match(/^\/artifacts\/(.+)$/))) return artifact(id, decodeURIComponent(g[1]));
    return err(404, "not found (demo)");
  }
  if ((g = m(/^\/questions\/([^/]+)\/answer$/))) {
    const answers = (bodyOf(init).answers ?? {}) as Record<string, string>;
    return w.answer(g[1], answers) ? json({ detail: "ok" }) : err(409, "question is not open");
  }

  // ---- evals ----
  if (path === "/evals/baselines") return json(fx.baselines);
  if (path === "/evals") return json({ items: fx.evals, next_cursor: null });
  if ((g = m(/^\/evals\/([^/]+)\/report$/))) return text(fx.evalReport, "text/markdown");
  if ((g = m(/^\/evals\/([^/]+)\/promote-baseline$/))) {
    return json({ id: "b1", suite: "smoke", run_id: g[1], sha256: "0".repeat(64), name: String(bodyOf(init).name || "smoke-baseline"), promoted_by: fx.USER, promoted_at: new Date().toISOString() });
  }
  if ((g = m(/^\/evals\/([^/]+)$/))) {
    const d = fx.evalDetail(g[1]);
    return d ? json(d) : err(404, "evaluation not found");
  }
  if (path === "/events") return idleSse(init);

  return err(404, `not found (demo): ${method} ${path}`);
}
