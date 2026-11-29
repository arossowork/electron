// The BOM table model: columns found by name, optional grouping of identical parts, filter, sort and totals.
// `bom.csv` of hwflow: Comment,Designator,Footprint,MPN,LCSC,Qty,UnitPriceUSD (the names are matched loosely).

import { parseCsv } from "./csv";

export interface BomColumns {
  header: string[];
  designator: number;
  qty: number;
  price: number;
  comment: number;
  footprint: number;
  mpn: number;
  lcsc: number;
}

export interface BomRow {
  /** Cell text per column of `header`. */
  cells: string[];
  designators: string[];
  qty: number;
  /** Unit price, undefined when empty or not a number. */
  price?: number;
  /** Source lines merged into this row. */
  lines: number;
}

export interface Bom {
  columns: BomColumns;
  rows: BomRow[];
}

const find = (header: string[], ...res: RegExp[]): number => {
  for (const re of res) {
    const i = header.findIndex((h) => re.test(h.trim()));
    if (i >= 0) return i;
  }
  return -1;
};

export function bomColumns(header: string[]): BomColumns {
  return {
    header,
    designator: find(header, /^(designators?|references?|refs?)$/i),
    qty: find(header, /^(qty|quantity|count)$/i),
    price: find(header, /(unit.?price|price|cost)/i),
    comment: find(header, /^(comment|value|description|name)$/i),
    footprint: find(header, /^footprint$/i),
    mpn: find(header, /^(mpn|manufacturer.?part|part.?number)$/i),
    lcsc: find(header, /^(lcsc|jlc|supplier.?part)/i),
  };
}

export const num = (s: string | undefined): number | undefined => {
  if (s === undefined) return undefined;
  const t = s.trim().replace(/^[$€£]/, "");
  if (t === "" || !/^[+-]?(\d+\.?\d*|\.\d+)(e[+-]?\d+)?$/i.test(t)) return undefined;
  return Number(t);
};

/** Natural order: R2 before R10. */
export const naturalCompare = (a: string, b: string): number => a.localeCompare(b, "en", { numeric: true, sensitivity: "base" });

export const splitRefs = (s: string): string[] =>
  s
    .split(/[,\s]+/)
    .map((x) => x.trim())
    .filter(Boolean);

export function parseBom(text: string): Bom {
  const table = parseCsv(text);
  const header = (table[0] ?? []).map((h) => h.trim());
  const columns = bomColumns(header);
  const rows: BomRow[] = [];
  for (const r of table.slice(1)) {
    if (r.every((c) => c.trim() === "")) continue;
    const cells = header.map((_, i) => (r[i] ?? "").trim());
    const designators = columns.designator >= 0 ? splitRefs(cells[columns.designator]) : [];
    const q = columns.qty >= 0 ? num(cells[columns.qty]) : undefined;
    rows.push({
      cells,
      designators,
      qty: q ?? (designators.length || 1),
      price: columns.price >= 0 ? num(cells[columns.price]) : undefined,
      lines: 1,
    });
  }
  return { columns, rows };
}

/**
 * Merge rows that are the same part: same MPN (or comment when there is no MPN), same footprint and same price.
 * Quantities add up and designators are joined in natural order. Other cells keep the first row's text.
 */
export function groupRows(bom: Bom): BomRow[] {
  const c = bom.columns;
  const map = new Map<string, BomRow>();
  for (const r of bom.rows) {
    const mpn = c.mpn >= 0 ? r.cells[c.mpn] : "";
    const key = [
      (mpn || (c.comment >= 0 ? r.cells[c.comment] : "")).toLowerCase(),
      c.footprint >= 0 ? r.cells[c.footprint].toLowerCase() : "",
      c.lcsc >= 0 ? r.cells[c.lcsc] : "",
      r.price ?? "",
    ].join("\u0001");
    const g = map.get(key);
    if (!g) {
      map.set(key, { ...r, cells: [...r.cells], designators: [...r.designators] });
      continue;
    }
    g.qty += r.qty;
    g.lines += r.lines;
    g.designators.push(...r.designators);
  }
  const out = [...map.values()];
  for (const g of out) {
    if (g.lines > 1) {
      g.designators.sort(naturalCompare);
      if (c.designator >= 0) g.cells[c.designator] = g.designators.join(",");
      if (c.qty >= 0) g.cells[c.qty] = String(g.qty);
    }
  }
  return out;
}

export interface Totals {
  lines: number;
  parts: number;
  /** Sum of qty * price; undefined when the BOM has no price column. */
  cost?: number;
  /** Lines without a price (not counted in `cost`). */
  unpriced: number;
}

export function totals(rows: BomRow[], hasPrice: boolean): Totals {
  let parts = 0;
  let cost = 0;
  let unpriced = 0;
  for (const r of rows) {
    parts += r.qty;
    if (r.price === undefined) unpriced++;
    else cost += r.qty * r.price;
  }
  return { lines: rows.length, parts, cost: hasPrice ? cost : undefined, unpriced: hasPrice ? unpriced : 0 };
}

export function filterRows(rows: BomRow[], query: string): BomRow[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (!words.length) return rows;
  return rows.filter((r) => {
    const hay = r.cells.join("\u0001").toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

export type SortDir = "asc" | "desc";
export interface Sort {
  /** Column index of `header`; -1 sorts by extended price. */
  col: number;
  dir: SortDir;
}

export const EXT_COL = -1;

export const extPrice = (r: BomRow): number | undefined => (r.price === undefined ? undefined : r.price * r.qty);

/** Sort a copy. Numbers compare as numbers, text naturally; empty cells go last in both directions. */
export function sortRows(rows: BomRow[], sort: Sort | null, columns: BomColumns): BomRow[] {
  if (!sort) return rows;
  const numeric = (r: BomRow): number | undefined => (sort.col === EXT_COL ? extPrice(r) : sort.col === columns.qty ? r.qty : sort.col === columns.price ? r.price : undefined);
  const isNum = sort.col === EXT_COL || sort.col === columns.qty || sort.col === columns.price;
  const sign = sort.dir === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => {
    if (isNum) {
      const x = numeric(a);
      const y = numeric(b);
      if (x === undefined || y === undefined) return x === y ? 0 : x === undefined ? 1 : -1;
      return (x - y) * sign;
    }
    const x = a.cells[sort.col] ?? "";
    const y = b.cells[sort.col] ?? "";
    if (x === "" || y === "") return x === y ? 0 : x === "" ? 1 : -1;
    return naturalCompare(x, y) * sign;
  });
}
