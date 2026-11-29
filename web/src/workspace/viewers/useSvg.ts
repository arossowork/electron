import { useCallback, useEffect, useMemo, useState } from "react";
import type { Artifact } from "../../api/api";
import { loadSvg, peekSvg, svgKey, type Phase, type Prepared } from "./svgCache";
import type { SvgMode } from "./svgProcess";

export interface SvgState {
  status: "idle" | "loading" | "ready" | "error";
  phase?: Phase;
  data?: Prepared;
  error?: unknown;
}

export interface SvgRequest {
  id: string;
  artifact: Artifact;
  mode: SvgMode;
}

const IDLE: SvgState = { status: "idle" };

/** Loads several SVG artifacts (each ready on its own) and exposes `retry` for the failed ones. */
export function useSvgList(runId: string, reqs: SvgRequest[]): { states: Record<string, SvgState>; retry: () => void } {
  const sig = reqs.map((r) => svgKey(runId, r.artifact, r.mode)).join("\n");
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const list = useMemo(() => reqs, [sig]);
  const [tries, setTries] = useState(0);
  const [states, setStates] = useState<Record<string, SvgState>>({});

  useEffect(() => {
    let alive = true;
    const init: Record<string, SvgState> = {};
    for (const r of list) {
      const hit = peekSvg(svgKey(runId, r.artifact, r.mode));
      init[r.id] = hit ? { status: "ready", data: hit } : { status: "loading", phase: "download" };
    }
    setStates(init);
    const set = (id: string, s: SvgState) => alive && setStates((old) => ({ ...old, [id]: s }));
    for (const r of list) {
      if (init[r.id].status === "ready") continue;
      loadSvg(runId, r.artifact, r.mode, (phase) => set(r.id, { status: "loading", phase })).then(
        (data) => set(r.id, { status: "ready", data }),
        (error) => set(r.id, { status: "error", error }),
      );
    }
    return () => {
      alive = false;
    };
  }, [runId, list, tries]);

  const retry = useCallback(() => setTries((n) => n + 1), []);
  return { states, retry };
}

/** One SVG artifact. */
export function useSvg(runId: string, artifact: Artifact | undefined, mode: SvgMode): { state: SvgState; retry: () => void } {
  const reqs = useMemo(() => (artifact ? [{ id: "one", artifact, mode }] : []), [artifact, mode]);
  const { states, retry } = useSvgList(runId, reqs);
  return { state: states.one ?? IDLE, retry };
}
