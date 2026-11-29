import { useEffect, useMemo, useState } from "react";
import type { Artifact } from "../../api/api";
import { fetchArtifactText } from "./svgCache";
import { NetIndex, parseNetMap } from "./netmap";

// One parsed index per net map artifact (id and content hash), shared while the page lives. A failure is remembered as
// null for the same key, so a bad or missing file costs one request and never an error on screen: the viewer then
// works as it did before the net map existed (no highlight, no search).
const cache = new Map<string, Promise<NetIndex | null>>();
const MAX = 6;

export const netMapKey = (runId: string, a: Pick<Artifact, "name" | "sha256">): string => `${runId}|${a.name}|${a.sha256}`;

export function loadNetIndex(runId: string, a: Artifact): Promise<NetIndex | null> {
  const key = netMapKey(runId, a);
  let p = cache.get(key);
  if (p) return p;
  p = fetchArtifactText(runId, a.name).then(
    (text) => {
      try {
        const map = parseNetMap(JSON.parse(text));
        return map ? new NetIndex(map) : null;
      } catch {
        return null;
      }
    },
    () => null,
  );
  cache.set(key, p);
  for (const k of cache.keys()) {
    if (cache.size <= MAX) break;
    cache.delete(k);
  }
  return p;
}

/** The net index of a run, or null while it loads, when the run has no net map and when the file is unusable. */
export function useNetIndex(runId: string, artifact: Artifact | undefined): NetIndex | null {
  const key = artifact ? netMapKey(runId, artifact) : "";
  const [loaded, setLoaded] = useState<{ key: string; index: NetIndex | null }>({ key: "", index: null });
  useEffect(() => {
    if (!artifact) return;
    let alive = true;
    void loadNetIndex(runId, artifact).then((index) => alive && setLoaded({ key, index }));
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return useMemo(() => (loaded.key === key ? loaded.index : null), [loaded, key]);
}
