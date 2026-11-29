import { beforeAll, describe, expect, it } from "vitest";
import { assetText } from "../../demo/assets";
import { chipOf, disjointBoxes, highlightOf, hitKey, NetIndex, parseNetMap, selectionOf, selectionRect, type NetMap } from "./netmap";
import { mmToStage, mmToSvg } from "./overlay";
import { PX_PER_MM, svgContentBounds, viewBoxOf } from "./svgProcess";

// The demo net map is the real one of the tube preamp sheet (hwflow.schematic.netmap), the demo SVG the real export of the
// same schematic: the tests below check the map against the drawing, not against a hand-made fixture.
// Both are generated assets (npm run demo:assets): the tests on them run when they are there.
const netsText = assetText("sch_nets.json") ?? "";
const svgText = assetText("sch.svg") ?? "";
const demo = netsText !== "" && svgText !== "";
const describeDemo = describe.skipIf(!demo);
let map: NetMap;
let index: NetIndex;
beforeAll(() => {
  if (!demo) return;
  map = parseNetMap(JSON.parse(netsText))!;
  index = new NetIndex(map);
});

// every point that a path of the SVG starts or ends at, in 0.01 mm
const svgPoints = (): Set<string> => {
  const pts = new Set<string>();
  for (const m of svgText.matchAll(/[ML]\s*(-?[\d.]+)[\s,]+(-?[\d.]+)/g)) pts.add(`${(+m[1]).toFixed(2)},${(+m[2]).toFixed(2)}`);
  return pts;
};
const pin = (ref: string, p: string) => Object.values(map.nets).flat().find((x) => x.ref === ref && x.pin === p)!;

describe("parseNetMap", () => {
  it.skipIf(!demo)("reads the demo map: 133 nets, units of multi-unit parts, wires, labels and power symbols", () => {
    expect(map.paper).toEqual({ name: "A1", width: 841, height: 594 });
    expect(Object.keys(map.nets)).toHaveLength(133);
    expect(map.symbols.length).toBeGreaterThan(200);
    expect(Object.keys(map.wires)).toHaveLength(131);
    expect(Object.keys(map.labels).length).toBeGreaterThan(100);
    expect(map.powers.GND.length).toBeGreaterThan(10);
  });
  it("rejects what is not a net map and reads an older map without labels", () => {
    expect(parseNetMap(null)).toBeNull();
    expect(parseNetMap({ schema: "other/1" })).toBeNull();
    expect(parseNetMap({ schema: "hwflow.sch_nets/1", paper: { width_mm: 10 }, nets: {}, symbols: [] })).toBeNull();
    const old = parseNetMap({ schema: "hwflow.sch_nets/1", paper: { name: "A4", width_mm: 297, height_mm: 210 }, nets: { A: [{ ref: "R1", pin: "1", x: 1, y: 2 }, { bad: true }] }, symbols: [] });
    expect(old?.nets.A).toEqual([{ ref: "R1", pin: "1", x: 1, y: 2 }]);
    expect(old?.labels).toEqual({});
    expect(old?.powers).toEqual({});
  });
});

describeDemo("mm to the SVG", () => {
  it("puts three known pins on SVG path ends and the viewBox is the page", () => {
    expect(svgText).toContain('viewBox="0.0000 0.0000 840.9940 594.0044"'); // so mm and SVG user units are the same numbers
    expect(viewBoxOf(new DOMParser().parseFromString('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0.0000 0.0000 840.9940 594.0044"/>', "image/svg+xml").documentElement)).toEqual({ w: 840.994, h: 594.0044 });
    const pts = svgPoints();
    for (const [ref, p, x, y] of [
      ["R128", "1", 622.3, 124.46],
      ["C1", "2", 74.93, 123.19],
      ["J11", "2", 379.73, 346.71],
    ] as const) {
      const q = pin(ref, p);
      expect([q.x, q.y]).toEqual([x, y]);
      const s = mmToSvg(q.x, q.y); // identity: kicad-cli's viewBox starts at 0 0
      expect(pts.has(`${s.x.toFixed(2)},${s.y.toFixed(2)}`)).toBe(true);
      const st = mmToStage(q.x, q.y);
      expect(st.x).toBeCloseTo(x * PX_PER_MM, 9);
      expect(st.y).toBeCloseTo(y * PX_PER_MM, 9);
    }
  });
  it("every wire end of a net is a path end of the SVG", () => {
    const pts = svgPoints();
    let n = 0;
    for (const segs of Object.values(map.wires)) {
      for (const s of segs) {
        for (const [x, y] of [[s[0], s[1]], [s[2], s[3]]]) {
          n++;
          expect(pts.has(`${x.toFixed(2)},${y.toFixed(2)}`)).toBe(true);
        }
      }
    }
    expect(n).toBeGreaterThan(1000);
  });
  it("label and power boxes hold a drawn text: a stroked glyph path starts inside each of 20 boxes", () => {
    const pts = [...svgPoints()].map((s) => s.split(",").map(Number));
    const boxes = [...Object.values(map.labels).flat().slice(0, 10), ...Object.values(map.powers).flat().slice(0, 10)];
    for (const b of boxes) expect(pts.some(([x, y]) => x >= b[0] && x <= b[2] && y >= b[1] && y <= b[3])).toBe(true);
  });
});

describeDemo("content bounds (fit)", () => {
  it("the drawing is a part of the A1 page and holds every symbol, wire, label and power box", () => {
    const b = svgContentBounds(svgText, { w: 840.994, h: 594.0044 })!;
    expect(b.x).toBeGreaterThan(10);
    expect(b.w).toBeLessThan(0.95 * 841);
    expect(b.h).toBeLessThan(0.8 * 594);
    for (const s of map.symbols) {
      expect(s.bbox[0]).toBeGreaterThanOrEqual(b.x - 0.01);
      expect(s.bbox[2]).toBeLessThanOrEqual(b.x + b.w + 0.01);
      expect(s.bbox[1]).toBeGreaterThanOrEqual(b.y - 0.01);
      expect(s.bbox[3]).toBeLessThanOrEqual(b.y + b.h + 0.01);
    }
  });
  it("ignores a page-sized rect and returns null without geometry", () => {
    expect(svgContentBounds('<rect x="0" y="0" width="100" height="50"/><rect x="10" y="20" width="5" height="5"/>', { w: 100, h: 50 })).toEqual({ x: 10, y: 20, w: 5, h: 5 });
    expect(svgContentBounds("<g/>", { w: 100, h: 50 })).toBeNull();
  });
});

describeDemo("hit testing", () => {
  it("finds a pin within the tolerance, the nearest one, and reports its net", () => {
    const q = pin("R128", "1");
    expect(index.hit(q.x, q.y, 1)).toEqual({ kind: "pin", net: "BASS_W_L", ref: "R128", pin: "1", x: 622.3, y: 124.46 });
    expect(index.hit(q.x + 0.5, q.y + 0.4, 1)).toMatchObject({ kind: "pin", ref: "R128", pin: "1" });
    const other = pin("R128", "2");
    expect(index.hit(other.x - 0.3, other.y, 1)).toMatchObject({ kind: "pin", ref: "R128", pin: "2", net: "TONE_OUT_L" });
  });
  it("finds a wire mid segment (not a pin), a label, a power symbol and a part body", () => {
    const [x0, y0, x1, y1] = map.wires.HV_PH2_A_R.find((s) => Math.hypot(s[2] - s[0], s[3] - s[1]) > 40)!;
    expect(index.hit((x0 + x1) / 2, (y0 + y1) / 2 + 0.2, 1)).toEqual({ kind: "wire", net: "HV_PH2_A_R" });
    const lb = map.labels.BASS_W_L[1];
    expect(index.hit((lb[0] + lb[2]) / 2, (lb[1] + lb[3]) / 2, 1)).toEqual({ kind: "label", net: "BASS_W_L" });
    const pw = map.powers.GND[0];
    const at = index.hit((pw[0] + pw[2]) / 2, (pw[1] + pw[3]) / 2, 1);
    expect(at && at.kind !== "symbol" && at.net).toBe("GND");
    const body = map.symbols.find((s) => s.ref === "R128")!;
    expect(index.hit(body.x, body.y, 0.1)).toEqual({ kind: "symbol", ref: "R128", unit: 1 });
  });
  it("misses empty paper and far points, also off the sheet", () => {
    expect(index.hit(5, 5, 1)).toBeNull();
    expect(index.hit(-40, -40, 1)).toBeNull();
    expect(index.hit(900, 700, 1)).toBeNull();
    const q = pin("R128", "1");
    expect(index.hit(q.x + 0.5, q.y - 8, 1)).not.toMatchObject({ kind: "pin" });
  });
  it("a pin wins over the wire and the label it sits on", () => {
    for (const net of ["BASS_W_L", "HTR_ELEV", "HV_B0"]) {
      const q = map.nets[net][0];
      expect(index.hit(q.x, q.y, 1)).toMatchObject({ kind: "pin", net });
    }
  });
  it("keys are stable per target", () => {
    const h = index.hit(622.3, 124.46, 1);
    expect(hitKey(h)).toBe("pin|BASS_W_L|R128|1");
    expect(hitKey(null)).toBe("");
    expect(hitKey({ kind: "symbol", ref: "V4", unit: 1 })).toBe("symbol|V4|1");
  });
});

describeDemo("units of multi-unit parts", () => {
  it("names V4A, V4B, V4C and puts each pin in its unit", () => {
    expect([1, 2, 3].map((u) => index.name("V4", u))).toEqual(["V4A", "V4B", "V4C"]);
    expect(index.name("R128", 1)).toBe("R128");
    const a = index.pinsOfRef("V4", 1);
    expect(a.length).toBeGreaterThan(0);
    expect(a.map((p) => index.pinLabel(p)).every((l) => l.startsWith("V4A."))).toBe(true);
    expect(index.pinsOfRef("V4").length).toBeGreaterThan(a.length);
  });
});

describeDemo("highlight and chip", () => {
  it("a net lights its wires, pins, labels and power symbols, with a hole for each part on it", () => {
    const h = highlightOf(index, { kind: "net", net: "BASS_W_L", pin: { ref: "R128", pin: "1" } })!;
    expect(h.segments).toEqual(map.wires.BASS_W_L);
    expect(h.pins).toHaveLength(4);
    expect(h.pins.filter((p) => p.hot)).toEqual([{ x: 622.3, y: 124.46, hot: true }]);
    expect(h.boxes).toEqual(map.labels.BASS_W_L);
    expect(h.holes).toHaveLength(4);
    const g = highlightOf(index, { kind: "net", net: "GND" })!;
    expect(g.pins).toHaveLength(81);
    expect(g.boxes.length).toBeGreaterThan(80);
  });
  it("a part lights its body and pins; no selection lights nothing", () => {
    const h = highlightOf(index, { kind: "symbol", ref: "V4", unit: 2 })!;
    expect(h.boxes).toHaveLength(1);
    expect(h.pins.length).toBeGreaterThan(0);
    expect(highlightOf(index, null)).toBeNull();
  });
  it("disjointBoxes drops overlapping boxes so the even-odd veil has no double holes", () => {
    expect(disjointBoxes([[0, 0, 10, 10], [5, 5, 15, 15], [30, 30, 40, 40]], 0)).toEqual([[0, 0, 10, 10], [30, 30, 40, 40]]);
  });
  it("the chip names the net, the pin under the pointer and lists R128.1, C122.2, ... with the hot pin first", () => {
    const c = chipOf(index, selectionOf(index.hit(622.3, 124.46, 1)))!;
    expect(c.title).toBe("BASS_W_L");
    expect(c.sub).toBe("R128.1 · 4.7k · 4 pins");
    expect(c.pins).toEqual(["R128.1", "C122.2", "C123.1", "J11.2"]);
    expect(c.more).toBe(0);
    const g = chipOf(index, { kind: "net", net: "GND" })!;
    expect(g.pins).toHaveLength(12);
    expect(g.more).toBe(69);
    const v = chipOf(index, { kind: "symbol", ref: "V4", unit: 1 })!;
    expect(v.title).toBe("V4A");
    expect(v.sub).toBe("ECC83");
  });
});

describeDemo("search", () => {
  it("finds a part by reference, exact first", () => {
    const r = index.search("r128");
    expect(r[0]).toMatchObject({ kind: "ref", name: "R128", detail: "4.7k" });
    expect(r.every((x) => x.name.toLowerCase().includes("r128"))).toBe(true);
  });
  it("finds a unit of a multi-unit part by its drawn name", () => {
    expect(index.search("V4A")[0]).toMatchObject({ kind: "ref", name: "V4A", ref: "V4", unit: 1 });
    expect(index.search("v4").map((r) => r.name).slice(0, 3)).toEqual(["V4A", "V4B", "V4C"]);
  });
  it("finds a net by name, with its pin count, prefix before substring", () => {
    const r = index.search("bass_w");
    expect(r[0]).toMatchObject({ kind: "net", name: "BASS_W_L", detail: "4 pins" });
    const gnd = index.search("gnd");
    expect(gnd[0]).toMatchObject({ kind: "net", name: "GND", detail: "81 pins" });
    expect(gnd.map((x) => x.name)).toContain("GND_PSU");
  });
  it("sorts parts naturally, limits the list and returns nothing for an empty or unknown query", () => {
    const r = index.search("c1", 5);
    expect(r).toHaveLength(5);
    expect(index.search("c1", 50).filter((x) => x.kind === "ref").slice(0, 3).map((x) => x.name)).toEqual(["C1", "C10", "C11"]);
    expect(index.search("")).toEqual([]);
    expect(index.search("   ")).toEqual([]);
    expect(index.search("zzzzqq")).toEqual([]);
  });
  it("a search result flies to the whole net or to the part", () => {
    const net = selectionRect(index, { kind: "net", net: "BASS_W_L" })!;
    for (const p of map.nets.BASS_W_L) {
      expect(p.x).toBeGreaterThanOrEqual(net.x);
      expect(p.x).toBeLessThanOrEqual(net.x + net.w);
      expect(p.y).toBeGreaterThanOrEqual(net.y);
      expect(p.y).toBeLessThanOrEqual(net.y + net.h);
    }
    const part = selectionRect(index, { kind: "symbol", ref: "V4", unit: 1 })!;
    expect(part).toEqual({ x: index.symbolsOf("V4")[0].bbox[0], y: index.symbolsOf("V4")[0].bbox[1], w: expect.any(Number), h: expect.any(Number) });
  });
});
