import { describe, expect, it } from "vitest";
import { assetText } from "../../demo/assets";
import { EXT_COL, filterRows, groupRows, naturalCompare, num, parseBom, sortRows, totals } from "./bom";
import { csvField, parseCsv, toCsv } from "./csv";

describe("parseCsv", () => {
  it("parses plain rows, CRLF and a trailing newline", () => {
    expect(parseCsv("a,b,c\r\n1,2,3\r\n")).toEqual([
      ["a", "b", "c"],
      ["1", "2", "3"],
    ]);
    expect(parseCsv("a,b\n1,2")).toEqual([
      ["a", "b"],
      ["1", "2"],
    ]);
  });
  it("handles quoted fields with commas, escaped quotes and line breaks", () => {
    expect(parseCsv('"x, y","say ""hi""","l1\nl2",z\n')).toEqual([["x, y", 'say "hi"', "l1\nl2", "z"]]);
  });
  it("keeps empty fields, skips blank lines, strips the BOM", () => {
    expect(parseCsv("﻿a,,c\n\n,,\n1,2,")).toEqual([
      ["a", "", "c"],
      ["", "", ""],
      ["1", "2", ""],
    ]);
  });
  it("tolerates an unterminated quote and a lone CR", () => {
    expect(parseCsv('a,"b\n')).toEqual([["a", "b\n"]]);
    expect(parseCsv("a\rb")).toEqual([["a"], ["b"]]);
  });
  it("round-trips through toCsv", () => {
    const rows = [["a,b", 'q"', "n\nl"], ["", "x", "y"]];
    expect(parseCsv(toCsv(rows))).toEqual(rows);
    expect(csvField("plain")).toBe("plain");
  });
});

// the demo BOM is a generated asset (npm run demo:assets): these tests run when it is there
const demo = assetText("bom.csv") ?? "";
describe.skipIf(!demo)("parseBom on the demo bom.csv", () => {
  const bom = parseBom(demo);
  it("finds the columns", () => {
    expect(bom.columns.header).toEqual(["Comment", "Designator", "Footprint", "MPN", "LCSC", "Qty", "UnitPriceUSD"]);
    expect(bom.columns).toMatchObject({ comment: 0, designator: 1, footprint: 2, mpn: 3, lcsc: 4, qty: 5, price: 6 });
  });
  it("splits designators and reads qty and price", () => {
    const c = bom.rows.find((r) => r.cells[0] === "1k" && r.designators.length === 24)!;
    expect(c.designators).toHaveLength(24);
    expect(c.qty).toBe(24);
    expect(c.price).toBe(0.11);
    expect(bom.rows.find((r) => r.cells[1] === "V1,V2")?.qty).toBe(2);
  });
  it("totals match a hand sum", () => {
    const t = totals(bom.rows, true);
    expect(t.lines).toBe(bom.rows.length);
    const manual = bom.rows.reduce((s, r) => s + r.qty * (r.price ?? 0), 0);
    expect(t.cost).toBeCloseTo(manual, 9);
    expect(t.parts).toBe(bom.rows.reduce((s, r) => s + r.qty, 0));
    expect(t.parts).toBe(211);
    expect(t.cost).toBeCloseTo(309.29, 2);
    expect(t.unpriced).toBe(0);
  });
});

const csv = [
  "Comment,Designator,Footprint,MPN,Qty,Price",
  '100n,"C2,C10",C_0603,CC0603,2,0.003',
  '100n,"C1,C3",C_0603,CC0603,2,0.003',
  "100n,C4,C_0402,CC0402,1,0.004",
  "10k,R1,R_0603,,1,",
].join("\n");

describe("grouping, filter, sort", () => {
  const bom = parseBom(csv);
  it("merges identical parts and joins designators naturally", () => {
    const g = groupRows(bom);
    expect(g).toHaveLength(3);
    const c = g.find((r) => r.cells[3] === "CC0603")!;
    expect(c.qty).toBe(4);
    expect(c.lines).toBe(2);
    expect(c.designators).toEqual(["C1", "C2", "C3", "C10"]);
    expect(c.cells[1]).toBe("C1,C2,C3,C10");
    expect(c.cells[4]).toBe("4");
  });
  it("does not merge a different footprint or price", () => {
    expect(groupRows(parseBom("Comment,Designator,Footprint,Qty,Price\nx,A1,F1,1,1\nx,A2,F1,1,2\nx,A3,F2,1,1"))).toHaveLength(3);
  });
  it("totals with and without a price column", () => {
    expect(totals(groupRows(bom), true)).toEqual({ lines: 3, parts: 6, cost: 4 * 0.003 + 0.004, unpriced: 1 });
    expect(totals(bom.rows, false).cost).toBeUndefined();
  });
  it("filters by all words across cells", () => {
    expect(filterRows(bom.rows, "0603 c3")).toHaveLength(1);
    expect(filterRows(bom.rows, "")).toBe(bom.rows);
    expect(filterRows(bom.rows, "nothing")).toHaveLength(0);
  });
  it("sorts text naturally, numbers numerically, empties last", () => {
    const byDes = sortRows(bom.rows, { col: 1, dir: "asc" }, bom.columns).map((r) => r.cells[1]);
    expect(byDes).toEqual(["C1,C3", "C2,C10", "C4", "R1"]);
    const byPrice = sortRows(bom.rows, { col: bom.columns.price, dir: "desc" }, bom.columns).map((r) => r.price);
    expect(byPrice).toEqual([0.004, 0.003, 0.003, undefined]);
    const asc = sortRows(bom.rows, { col: EXT_COL, dir: "asc" }, bom.columns);
    expect(asc[asc.length - 1].cells[0]).toBe("10k");
  });
  it("number and natural helpers", () => {
    expect(num("$1.50")).toBe(1.5);
    expect(num("")).toBeUndefined();
    expect(num("3V3")).toBeUndefined();
    expect(["R10", "R2", "R1"].sort(naturalCompare)).toEqual(["R1", "R2", "R10"]);
  });
});
