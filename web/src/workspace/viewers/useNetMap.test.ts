import { beforeEach, describe, expect, it, vi } from "vitest";
import type { Artifact } from "../../api/api";

const text = vi.fn<(runId: string, name: string) => Promise<string>>();
vi.mock("./svgCache", () => ({ fetchArtifactText: (r: string, n: string) => text(r, n) }));

import { loadNetIndex, netMapKey } from "./useNetMap";
import { fitBoxOf } from "../SchematicTab";
import { PX_PER_MM } from "./svgProcess";

const art = (sha: string): Artifact => ({ name: "sch/sch_nets", stage_key: "sch", sha256: sha.padEnd(64, "0"), size: 10, media_type: "application/json" });
const good = JSON.stringify({ schema: "hwflow.sch_nets/1", paper: { name: "A4", width_mm: 297, height_mm: 210 }, nets: { A: [{ ref: "R1", pin: "1", x: 10, y: 10 }] }, symbols: [] });

describe("loadNetIndex: a net map that is missing or unusable never breaks the schematic", () => {
  beforeEach(() => text.mockReset());
  it("parses a good file and fetches it once per run and hash", async () => {
    text.mockResolvedValue(good);
    const a = art("aa");
    const [i1, i2] = await Promise.all([loadNetIndex("r1", a), loadNetIndex("r1", a)]);
    expect(i1?.pinsOf("A")).toHaveLength(1);
    expect(i2).toBe(i1);
    expect(text).toHaveBeenCalledTimes(1);
    expect(netMapKey("r1", a)).toBe(`r1|sch/sch_nets|${a.sha256}`);
  });
  it("resolves null on a failed request, invalid JSON and JSON of another kind", async () => {
    text.mockRejectedValueOnce(new Error("404"));
    expect(await loadNetIndex("r2", art("bb"))).toBeNull();
    text.mockResolvedValueOnce("{not json");
    expect(await loadNetIndex("r2", art("cc"))).toBeNull();
    text.mockResolvedValueOnce('{"schema": "something/1"}');
    expect(await loadNetIndex("r2", art("dd"))).toBeNull();
  });
});

describe("fitBoxOf", () => {
  it("is the drawing plus a margin in content px, kept inside the page", () => {
    const b = fitBoxOf({ x: 22.86, y: 22.86, w: 757, h: 417 }, 841, 594)!;
    expect(b.x).toBeCloseTo(18.86 * PX_PER_MM);
    expect(b.w).toBeCloseTo(765 * PX_PER_MM);
    expect(b.h).toBeCloseTo(425 * PX_PER_MM);
    const edge = fitBoxOf({ x: 1, y: 1, w: 900, h: 700 }, 841, 594)!;
    expect(edge).toEqual({ x: 0, y: 0, w: 841 * PX_PER_MM, h: 594 * PX_PER_MM });
  });
  it("falls back to the whole page (undefined) without bounds", () => {
    expect(fitBoxOf(null, 841, 594)).toBeUndefined();
    expect(fitBoxOf({ x: 0, y: 0, w: 0, h: 5 }, 841, 594)).toBeUndefined();
  });
});
