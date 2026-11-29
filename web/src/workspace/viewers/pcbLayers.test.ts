import { describe, expect, it } from "vitest";
import type { Artifact } from "../../api/api";
import { ART } from "./artifactNames";
import { activePreset, applyPreset, layerDefs, stackOrder } from "./pcbLayers";

const art = (name: string): Artifact => ({ name, stage_key: "fab", sha256: "0".repeat(64), size: 1, media_type: "image/svg+xml" }) as Artifact;
const all = [ART.fCu, ART.bCu, ART.fSilk, ART.bSilk, ART.edge, "fab/pcb_layer_in2_cu", "fab/pcb_layer_in1_cu"].map(art);

describe("layers", () => {
  const defs = layerDefs(all);
  it("lists the layers present, front to back, inner copper numbered", () => {
    expect(defs.map((d) => d.id)).toEqual(["fcu", "in1", "in2", "bcu", "fsilk", "bsilk", "edge"]);
    expect(layerDefs([art(ART.fCu)]).map((d) => d.id)).toEqual(["fcu"]);
    expect(layerDefs([])).toEqual([]);
  });
  it("stacks the viewed side on top", () => {
    expect(stackOrder(defs, false).map((d) => d.id)).toEqual(["bcu", "in2", "in1", "fcu", "bsilk", "fsilk", "edge"]);
    expect(stackOrder(defs, true).map((d) => d.id)).toEqual(["fcu", "in1", "in2", "bcu", "fsilk", "bsilk", "edge"]);
  });
  it("presets", () => {
    const top = applyPreset("top", defs);
    expect(top.flipped).toBe(false);
    expect(Object.entries(top.visible).filter(([, v]) => v).map(([k]) => k)).toEqual(["fcu", "fsilk", "edge"]);
    const bottom = applyPreset("bottom", defs);
    expect(bottom.flipped).toBe(true);
    expect(bottom.visible.bcu && bottom.visible.bsilk && bottom.visible.edge && !bottom.visible.fcu).toBe(true);
    const cu = applyPreset("copper", defs);
    expect(cu.flipped).toBeUndefined();
    expect(cu.visible.fsilk).toBe(false);
    expect(cu.visible.in1).toBe(true);
  });
  it("recognises the active preset", () => {
    expect(activePreset(applyPreset("top", defs).visible, false, defs)).toBe("top");
    expect(activePreset(applyPreset("bottom", defs).visible, true, defs)).toBe("bottom");
    expect(activePreset(applyPreset("bottom", defs).visible, false, defs)).toBeNull();
    expect(activePreset(applyPreset("copper", defs).visible, true, defs)).toBe("copper");
    // missing keys default to visible, matching PcbTab
    const { fcu: _, ...copperMissingFcu } = applyPreset("copper", defs).visible;
    expect(activePreset(copperMissingFcu, true, defs)).toBe("copper");
  });
});
