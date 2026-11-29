import { describe, expect, it } from "vitest";
import {
  angleDelta,
  boardSizeMm,
  bomMatches,
  boxCorners,
  dirFromAngles,
  PRESET_ANGLES,
  PRESET_IDS,
  surfaceFor,
  explodeOffset,
  extractRef,
  faceOf,
  fitDistance,
  formatDims,
  heightRanks,
  partsByRef,
  presetForKey,
  unitToMm,
  viewerMode,
} from "./threeLogic";

const unitVec = (v: [number, number, number]): [number, number, number] => {
  const l = Math.hypot(...v);
  return [v[0] / l, v[1] / l, v[2] / l];
};

describe("extractRef", () => {
  it("accepts designators and rejects shape nodes", () => {
    for (const r of ["R128", "C201", "U3", "TP12", "SW1", "J5", "HS1", "D13", "Q2"]) expect(extractRef(r)).toBe(r);
    expect(extractRef("=>[0:1:1:3]")).toBeNull();
    expect(extractRef("=>0113")).toBeNull();
    expect(extractRef("")).toBeNull();
    expect(extractRef(undefined)).toBeNull();
    expect(extractRef("tube_preamp_PCB")).toBeNull();
    expect(extractRef("Object3D")).toBeNull();
  });
  it("strips duplicate suffixes and spaces", () => {
    expect(extractRef(" R7 ")).toBe("R7");
    expect(extractRef("R7.001")).toBe("R7");
    expect(extractRef("C12_1")).toBe("C12");
  });
});

describe("units", () => {
  it("treats KiCad's glTF as metres and anything large as millimetres", () => {
    expect(unitToMm(0.3)).toBe(1000);
    expect(unitToMm(1.9)).toBe(1000);
    expect(unitToMm(300)).toBe(1);
    expect(unitToMm(0)).toBe(1);
  });
  it("converts the board size and formats it", () => {
    const d = boardSizeMm({ x: 0.3, y: 0.00151, z: 0.2 });
    expect(d.w).toBeCloseTo(300);
    expect(d.h).toBeCloseTo(200);
    expect(d.t).toBeCloseTo(1.51);
    expect(formatDims(d)).toBe("300 × 200 × 1.5 mm");
    expect(formatDims({ w: 92.04, h: 61.5, t: 1.6 })).toBe("92.0 × 61.5 × 1.6 mm");
    expect(boardSizeMm({ x: 92, y: 1.6, z: 61 }).w).toBe(92);
  });
});

describe("framing", () => {
  const tv = Math.tan((30 * Math.PI) / 360);
  it("fits a flat board seen from above by its limiting axis", () => {
    const pts = boxCorners([-10, 0, -2], [10, 0, 2]);
    // top view, square viewport: the 20 mm width limits; z = 0 for every corner
    expect(fitDistance(pts, [0, 0, 0], [0, 1, 0], 30, 1, 1)).toBeCloseTo(10 / tv, 5);
    // a narrow viewport is limited by the width even more
    expect(fitDistance(pts, [0, 0, 0], [0, 1, 0], 30, 0.5, 1)).toBeCloseTo(10 / (tv * 0.5), 5);
    // the padding scales the extent
    expect(fitDistance(pts, [0, 0, 0], [0, 1, 0], 30, 1, 1.2)).toBeCloseTo((10 / tv) * 1.2, 5);
  });
  it("needs more distance when the box has depth towards the camera", () => {
    const flat = boxCorners([-5, 0, -5], [5, 0, 5]);
    const deep = boxCorners([-5, -5, -5], [5, 5, 5]);
    const dir = unitVec([1, 0.8, 1]);
    expect(fitDistance(deep, [0, 0, 0], dir, 30, 1.5)).toBeGreaterThan(fitDistance(flat, [0, 0, 0], dir, 30, 1.5));
  });
  it("yields the same distance from opposite sides of a symmetric box", () => {
    const pts = boxCorners([-8, -1, -4], [8, 1, 4]);
    expect(fitDistance(pts, [0, 0, 0], [0, 1, 0], 30, 1.4)).toBeCloseTo(fitDistance(pts, [0, 0, 0], [0, -1, 0], 30, 1.4), 5);
  });
  it("gives unit direction vectors for the presets", () => {
    for (const id of PRESET_IDS) {
      const d = dirFromAngles(PRESET_ANGLES[id].azimuth, PRESET_ANGLES[id].polar);
      expect(Math.hypot(...d)).toBeCloseTo(1);
    }
    expect(dirFromAngles(0, 0)[1]).toBeCloseTo(1);
    expect(dirFromAngles(0, Math.PI)[1]).toBeCloseTo(-1);
  });
});

describe("surfaceFor", () => {
  it("polishes pale and copper-like colours, leaves plastics", () => {
    expect(surfaceFor(0.645, 0.638, 0.572).metalness).toBe(1); // pin steel
    expect(surfaceFor(0.754, 0.464, 0.207).metalness).toBe(1); // copper
    expect(surfaceFor(0.019, 0.018, 0.018).metalness).toBe(0); // black body
    expect(surfaceFor(0.448, 0.01, 0.004).metalness).toBe(0); // red
    expect(surfaceFor(0.619, 0.152, 0.019).metalness).toBe(0); // orange ceramic
    expect(surfaceFor(0, 0.356, 0.519).metalness).toBe(0); // blue
    expect(surfaceFor(0.435, 0.398, 0.316).metalness).toBe(0); // brown
  });
});

describe("explode", () => {
  it("ranks heights between 0 and 1 and keeps ties stable", () => {
    expect(heightRanks([])).toEqual([]);
    expect(heightRanks([5])).toEqual([0]);
    expect(heightRanks([3, 1, 2])).toEqual([1, 0, 0.5]);
    expect(heightRanks([1, 1, 1])).toEqual([0, 0.5, 1]);
  });
  it("is zero when assembled and clamps the slider", () => {
    const base = { boardSize: 10, rank: 0.5, height: 0.3, side: 1 as const };
    expect(explodeOffset({ ...base, amount: 0 })).toBe(0);
    expect(explodeOffset({ ...base, amount: 2 })).toBeCloseTo(explodeOffset({ ...base, amount: 1 }));
    expect(explodeOffset({ ...base, amount: -1 })).toBe(0);
  });
  it("lifts taller parts higher and bottom parts the other way", () => {
    const o = (rank: number, side: 1 | -1) => explodeOffset({ amount: 1, boardSize: 10, rank, height: 0.2, side });
    expect(o(1, 1)).toBeGreaterThan(o(0, 1));
    expect(o(0.5, -1)).toBeCloseTo(-o(0.5, 1));
    expect(o(0, 1)).toBeGreaterThan(0);
  });
  it("tells the board faces apart", () => {
    expect(faceOf(0.002, 0.0008)).toBe(1);
    expect(faceOf(-0.003, 0.0008)).toBe(-1);
    expect(faceOf(0.0008, 0.0008)).toBe(1);
  });
});

describe("presets and angles", () => {
  it("maps keys 1-4", () => {
    expect(presetForKey("1")).toBe("iso");
    expect(presetForKey("2")).toBe("top");
    expect(presetForKey("3")).toBe("bottom");
    expect(presetForKey("4")).toBe("front");
    expect(presetForKey("5")).toBeNull();
    expect(presetForKey("0")).toBeNull();
    expect(presetForKey("r")).toBeNull();
    expect(presetForKey("12")).toBeNull();
  });
  it("takes the short way round", () => {
    expect(angleDelta(0, Math.PI / 2)).toBeCloseTo(Math.PI / 2);
    expect(angleDelta(Math.PI * 0.9, -Math.PI * 0.9)).toBeCloseTo(Math.PI * 0.2);
    expect(angleDelta(0, 2 * Math.PI)).toBeCloseTo(0);
  });
});

describe("partsByRef", () => {
  const csv = [
    "Comment,Designator,Footprint,MPN,LCSC,Qty",
    '"2xAAA holder, wire leads",BT1,BatteryHolder,Keystone 2469,,1',
    '10u,"C4,C5, C7",C_0603,CL10A106KP8NNNC,C19702,3',
    "100k,R1,R_0603,,C25803,1",
    "",
  ].join("\n");
  it("maps every reference of a group to the value and part", () => {
    const m = partsByRef(csv);
    expect(m.get("C5")).toEqual({ value: "10u", part: "CL10A106KP8NNNC", footprint: "C_0603" });
    expect(m.get("C7")?.value).toBe("10u");
    expect(m.get("BT1")?.value).toBe("2xAAA holder, wire leads");
    expect(m.get("R1")?.part).toBe("C25803"); // no MPN: the LCSC number
    expect(m.size).toBe(5);
  });
  it("handles CRLF, other layouts and junk", () => {
    expect(partsByRef('Reference,Value\r\nR1,4k7\r\n').get("R1")).toEqual({ value: "4k7", part: undefined, footprint: undefined });
    expect(partsByRef("a,b\n1,2").size).toBe(0);
    expect(partsByRef("").size).toBe(0);
  });
});

describe("viewerMode", () => {
  it("picks the viewer, the static render or an explanation", () => {
    const base = { hasGlb: false, hasPng: false, webgl: true, runEnded: true };
    expect(viewerMode({ ...base, hasGlb: true })).toBe("viewer");
    expect(viewerMode({ ...base, hasGlb: true, webgl: false })).toBe("no-webgl");
    expect(viewerMode({ ...base, hasGlb: true, webgl: false, hasPng: true })).toBe("png");
    expect(viewerMode({ ...base, hasPng: true })).toBe("png");
    expect(viewerMode(base)).toBe("missing");
    expect(viewerMode({ ...base, runEnded: false })).toBe("pending");
  });
});

describe("bomMatches", () => {
  const bom = partsByRef("Designator,Value\n\"R1,R2,R3\",1k\nC1,1u\n");
  it("accepts a BOM of this design and rejects another one", () => {
    expect(bomMatches(bom, ["R1", "R2", "C1", "U1"])).toBe(true);
    expect(bomMatches(bom, ["R1", "U1", "U2", "U3"])).toBe(false);
    expect(bomMatches(bom, [])).toBe(false);
    expect(bomMatches(new Map(), ["R1"])).toBe(false);
  });
});
