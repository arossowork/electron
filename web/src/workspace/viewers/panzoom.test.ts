import { describe, expect, it } from "vitest";
import { centerView, fitView, formatPercent, limitPan, panBy, pinchView, toContent, toScreen, wheelFactor, zoomAt, zoomTo } from "./panzoom";

const vp = { w: 800, h: 600 };
const content = { w: 400, h: 200 };

describe("fitView", () => {
  it("fits the whole content with padding and centres it", () => {
    const v = fitView(vp, content, 20);
    expect(v.scale).toBeCloseTo((800 - 40) / 400); // width-bound: 1.9
    expect(v.x).toBeCloseTo((800 - 400 * v.scale) / 2);
    expect(v.y).toBeCloseTo((600 - 200 * v.scale) / 2);
    // the content corners lie inside the padded viewport
    const br = toScreen(v, content.w, content.h);
    expect(br.x).toBeLessThanOrEqual(vp.w - 20 + 1e-9);
    expect(br.y).toBeLessThanOrEqual(vp.h - 20 + 1e-9);
  });
  it("is height-bound for tall content and respects maxFit", () => {
    expect(fitView(vp, { w: 100, h: 1000 }, 0).scale).toBeCloseTo(0.6);
    expect(fitView(vp, content, 0, 1).scale).toBe(1);
  });
  it("leaves room for overlays", () => {
    const v = fitView(vp, content, 0, Infinity, { l: 200, t: 50, r: 0, b: 50 });
    // available region: x 200..800 (600 wide), y 50..550 (500 high): width-bound, scale 1.5, centred in it
    expect(v.scale).toBeCloseTo(1.5);
    expect(v.x).toBeCloseTo(200);
    expect(v.y).toBeCloseTo(50 + (500 - 300) / 2);
    // overlays larger than the viewport are ignored
    expect(fitView({ w: 100, h: 100 }, content, 4, Infinity, { l: 90, t: 0, r: 90, b: 0 }).scale).toBeGreaterThan(0);
  });
  it("survives an empty or tiny viewport without recursing", () => {
    expect(fitView({ w: 0, h: 0 }, content)).toEqual({ scale: 1, x: 0, y: 0 });
    const tiny = fitView({ w: 6, h: 500 }, { w: 100, h: 100 });
    expect(tiny.scale).toBeCloseTo(0.06);
    expect(tiny.x).toBeCloseTo(0);
    const tinyInset = fitView({ w: 6, h: 6 }, { w: 100, h: 100 }, 24, Infinity, { l: 10, t: 10, r: 0, b: 0 });
    expect(tinyInset.scale).toBeCloseTo(0.06);
  });
});

describe("zoomAt", () => {
  it("keeps the content point under the cursor fixed", () => {
    const v = { scale: 1, x: 30, y: -10 };
    const px = 250;
    const py = 140;
    const before = toContent(v, px, py);
    const z = zoomAt(v, 2.5, px, py, 0.1, 50);
    expect(z.scale).toBeCloseTo(2.5);
    const after = toContent(z, px, py);
    expect(after.x).toBeCloseTo(before.x);
    expect(after.y).toBeCloseTo(before.y);
  });
  it("clamps the scale and still keeps the point fixed", () => {
    const v = { scale: 4, x: 0, y: 0 };
    const z = zoomAt(v, 100, 100, 100, 0.1, 5);
    expect(z.scale).toBe(5);
    expect(toContent(z, 100, 100).x).toBeCloseTo(toContent(v, 100, 100).x);
    expect(zoomAt(v, 0.0001, 0, 0, 0.5, 5).scale).toBe(0.5);
  });
  it("zoomTo reaches an absolute scale", () => {
    expect(zoomTo({ scale: 0.3, x: 0, y: 0 }, 1, 10, 10, 0.1, 10).scale).toBeCloseTo(1);
  });
});

describe("pan, limit, centre", () => {
  it("pans by a delta", () => {
    expect(panBy({ scale: 2, x: 1, y: 2 }, 5, -3)).toEqual({ scale: 2, x: 6, y: -1 });
  });
  it("keeps part of the content visible", () => {
    const far = limitPan({ scale: 1, x: 5000, y: -5000 }, vp, content, 80);
    expect(far.x).toBe(vp.w - 80);
    expect(far.y).toBe(80 - content.h);
    const ok = limitPan({ scale: 1, x: 100, y: 100 }, vp, content, 80);
    expect(ok).toEqual({ scale: 1, x: 100, y: 100 });
  });
  it("centres at a scale", () => {
    const v = centerView(vp, content, 1);
    expect(toScreen(v, 200, 100)).toEqual({ x: 400, y: 300 });
  });
});

describe("pinch and wheel", () => {
  it("scales by the distance ratio around the first midpoint and follows the midpoint", () => {
    const v = { scale: 1, x: 0, y: 0 };
    const out = pinchView(v, { cx: 100, cy: 100, dist: 50 }, { cx: 120, cy: 100, dist: 100 }, 0.1, 10);
    expect(out.scale).toBeCloseTo(2);
    // the content point that was under the first midpoint is now under the second one
    expect(toScreen(out, 100, 100).x).toBeCloseTo(120);
    expect(toScreen(out, 100, 100).y).toBeCloseTo(100);
  });
  it("wheel up zooms in, down zooms out, ctrl is faster per delta", () => {
    expect(wheelFactor(-100, 0, false)).toBeGreaterThan(1);
    expect(wheelFactor(100, 0, false)).toBeLessThan(1);
    expect(wheelFactor(-4, 0, true)).toBeGreaterThan(wheelFactor(-4, 0, false));
    expect(wheelFactor(-3, 1, false)).toBeCloseTo(wheelFactor(-48, 0, false));
  });
  it("formats the percentage", () => {
    expect(formatPercent(0.256)).toBe("26%");
    expect(formatPercent(12)).toBe("1200%");
  });
});
