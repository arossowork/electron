// Fetching and preparing a viewer SVG once per artifact. A 3 MB KiCad SVG takes a while to parse, sanitize and convert,
// so the result (a DOM node, ready to be adopted by the page) is kept per artifact id and content hash, and shared by
// everything that asks for it while the page lives. A failed attempt is forgotten, so "retry" really retries.

import { artifactPath, type Artifact } from "../../api/api";
import { rawFetch } from "../../api/client";
import { processSvg, type ProcessedSvg, type SvgMode } from "./svgProcess";

export interface Timing {
  /** ms to download the text. */
  fetchMs: number;
  /** ms to parse, sanitize and convert it. */
  processMs: number;
  bytes: number;
}
export interface Prepared extends ProcessedSvg {
  timing: Timing;
}

export type Phase = "download" | "prepare";

interface Entry {
  promise: Promise<Prepared>;
  value?: Prepared;
}
const MAX = 14;
const cache = new Map<string, Entry>();

export const svgKey = (runId: string, a: Pick<Artifact, "name" | "sha256">, mode: SvgMode): string => `${runId}|${a.name}|${a.sha256}|${mode}`;

/** The prepared SVG when it is already cached (no flash of the loading state when a tab is shown again). */
export const peekSvg = (key: string): Prepared | undefined => cache.get(key)?.value;

/** Let the loading state paint before the long synchronous step. */
const yieldToPaint = (): Promise<void> => new Promise((r) => setTimeout(r, 30));

export async function fetchArtifactText(runId: string, name: string, signal?: AbortSignal): Promise<string> {
  const r = await rawFetch("GET", artifactPath(runId, name), { signal });
  return r.text();
}

export function loadSvg(runId: string, a: Artifact, mode: SvgMode, onPhase?: (p: Phase) => void): Promise<Prepared> {
  const key = svgKey(runId, a, mode);
  const hit = cache.get(key);
  if (hit) {
    cache.delete(key); // refresh the order: the map is a small LRU
    cache.set(key, hit);
    return hit.promise;
  }
  const entry = {} as Entry;
  entry.promise = (async () => {
      onPhase?.("download");
      const t0 = performance.now();
      const text = await fetchArtifactText(runId, a.name);
      const t1 = performance.now();
      onPhase?.("prepare");
      await yieldToPaint();
      const t2 = performance.now();
      const p = processSvg(text, mode);
      const t3 = performance.now();
      const out: Prepared = { ...p, timing: { fetchMs: t1 - t0, processMs: t3 - t2, bytes: text.length } };
      entry.value = out;
      // readable from the console and from tests: performance.getEntriesByName("viewer-svg")
      performance.mark("viewer-svg", { detail: { name: a.name, ...out.timing } });
      return out;
    })();
  cache.set(key, entry);
  for (const k of cache.keys()) {
    if (cache.size <= MAX) break;
    cache.delete(k);
  }
  entry.promise.catch(() => {
    if (cache.get(key) === entry) cache.delete(key);
  });
  return entry.promise;
}

