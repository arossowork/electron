import { describe, expect, it } from "vitest";
import { mmToStage, rectToStage } from "./overlay";
import { PX_PER_MM } from "./svgProcess";

describe("overlay seam", () => {
  it("maps schematic mm to stage px", () => {
    expect(mmToStage(10, 20)).toEqual({ x: 10 * PX_PER_MM, y: 20 * PX_PER_MM });
    expect(mmToStage(10, 20, { x: 4, y: 5, w: 100, h: 100 })).toEqual({ x: 6 * PX_PER_MM, y: 15 * PX_PER_MM });
    expect(rectToStage({ x: 1, y: 2, w: 3, h: 4 })).toEqual({ left: PX_PER_MM, top: 2 * PX_PER_MM, width: 3 * PX_PER_MM, height: 4 * PX_PER_MM });
  });
});
