// The schematic net map (`sch/sch_nets`, schema `hwflow.sch_nets/1`, written by hwflow.schematic.netmap): where every
// pin, wire, label and symbol of the sheet is, in schematic mm. The SVG of the sheet has no ids, so the viewer finds
// what is under the pointer from these coordinates. Everything here is pure: parsing, a bucket index for hit testing,
// the geometry of a highlight and the search. The drawing and the events are in SchematicTab and SchOverlay.

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface NetPin {
  ref: string;
  pin: string;
  x: number;
  y: number;
}

export interface NetSymbol {
  ref: string;
  unit: number;
  value: string;
  x: number;
  y: number;
  /** x0, y0, x1, y1 */
  bbox: [number, number, number, number];
}

type Seg = [number, number, number, number];

export interface NetMap {
  paper: { name: string; width: number; height: number };
  nets: Record<string, NetPin[]>;
  symbols: NetSymbol[];
  wires: Record<string, Seg[]>;
  /** Boxes (x0, y0, x1, y1) of global labels and power symbols; older maps have none. */
  labels: Record<string, Seg[]>;
  powers: Record<string, Seg[]>;
}

const num = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);
const isSeg = (v: unknown): v is Seg => Array.isArray(v) && v.length === 4 && v.every(num);

function segMap(v: unknown): Record<string, Seg[]> {
  const out: Record<string, Seg[]> = {};
  if (!v || typeof v !== "object") return out;
  for (const [net, list] of Object.entries(v as Record<string, unknown>)) {
    if (Array.isArray(list)) out[net] = list.filter(isSeg);
  }
  return out;
}

/** Validates the JSON of a net map. Returns null for anything that is not one (the viewer then has no highlight). */
export function parseNetMap(json: unknown): NetMap | null {
  if (!json || typeof json !== "object") return null;
  const j = json as Record<string, unknown>;
  if (typeof j.schema !== "string" || !j.schema.startsWith("hwflow.sch_nets/")) return null;
  const paper = j.paper as Record<string, unknown> | undefined;
  if (!paper || !num(paper.width_mm) || !num(paper.height_mm)) return null;
  if (!j.nets || typeof j.nets !== "object" || !Array.isArray(j.symbols)) return null;
  const nets: Record<string, NetPin[]> = {};
  for (const [net, pins] of Object.entries(j.nets as Record<string, unknown>)) {
    if (!Array.isArray(pins)) continue;
    nets[net] = pins.filter(
      (p): p is NetPin => !!p && typeof p.ref === "string" && typeof p.pin === "string" && num(p.x) && num(p.y),
    );
  }
  const symbols = (j.symbols as unknown[]).filter(
    (s): s is NetSymbol => !!s && typeof (s as NetSymbol).ref === "string" && isSeg((s as NetSymbol).bbox),
  );
  return {
    paper: { name: String(paper.name ?? ""), width: paper.width_mm, height: paper.height_mm },
    nets,
    symbols: symbols.map((s) => ({ ...s, value: typeof s.value === "string" ? s.value : "" })),
    wires: segMap(j.wires),
    labels: segMap(j.labels),
    powers: segMap(j.powers),
  };
}

// ---------------------------------------------------------------------------------------------------- hit testing

export type Hit =
  | { kind: "pin"; net: string; ref: string; pin: string; x: number; y: number }
  | { kind: "wire"; net: string }
  | { kind: "label"; net: string }
  | { kind: "power"; net: string }
  | { kind: "symbol"; ref: string; unit: number };

/** The net a hit belongs to, if it does (a symbol body has none). */
export const hitNet = (h: Hit | null | undefined): string | null => (h && h.kind !== "symbol" ? h.net : null);

/** Same thing under the pointer: lets the caller skip a re-render. */
export const hitKey = (h: Hit | null | undefined): string => (!h ? "" : h.kind === "pin" ? `pin|${h.net}|${h.ref}|${h.pin}` : h.kind === "symbol" ? `symbol|${h.ref}|${h.unit}` : `${h.kind}|${h.net}`);

const CELL = 6; // mm; a sheet is a few hundred mm wide, so about a hundred buckets a side
const MAX_TOL = 3; // mm; the largest tolerance a query may use, items are registered this far beyond their box

interface Item {
  kind: "pin" | "wire" | "label" | "power" | "symbol";
  net: string;
  box: Seg;
  seg?: Seg;
  pin?: NetPin;
  sym?: NetSymbol;
}

function distToSeg(px: number, py: number, s: Seg): number {
  const [x0, y0, x1, y1] = s;
  const dx = x1 - x0;
  const dy = y1 - y0;
  const len2 = dx * dx + dy * dy;
  const t = len2 === 0 ? 0 : Math.max(0, Math.min(1, ((px - x0) * dx + (py - y0) * dy) / len2));
  return Math.hypot(px - (x0 + t * dx), py - (y0 + t * dy));
}

const inBox = (px: number, py: number, b: Seg, pad = 0): boolean => px >= b[0] - pad && px <= b[2] + pad && py >= b[1] - pad && py <= b[3] + pad;

/** `R12` < `R100` < `U1`: letters first, then the number. */
export function natCompare(a: string, b: string): number {
  const pa = a.match(/^(\D*)(\d*)(.*)$/)!;
  const pb = b.match(/^(\D*)(\d*)(.*)$/)!;
  return pa[1].localeCompare(pb[1]) || (Number(pa[2] || -1) - Number(pb[2] || -1)) || pa[3].localeCompare(pb[3]);
}

export interface SearchResult {
  kind: "ref" | "net";
  /** The reference of a part as drawn (`R12`, `V4A` for one unit of a multi-unit part) or the net name. */
  name: string;
  /** Of a part: its reference and unit (a selection takes them). */
  ref?: string;
  unit?: number;
  /** The value of a part, the pin count of a net. */
  detail: string;
}

export class NetIndex {
  readonly map: NetMap;
  private readonly buckets = new Map<number, Item[]>();
  private readonly bySymbol = new Map<string, NetSymbol[]>();
  private readonly pinsByRef = new Map<string, Array<NetPin & { net: string }>>();
  private readonly multi = new Set<string>();

  constructor(map: NetMap) {
    this.map = map;
    for (const s of map.symbols) {
      const list = this.bySymbol.get(s.ref);
      if (list) list.push(s);
      else this.bySymbol.set(s.ref, [s]);
      this.add({ kind: "symbol", net: "", box: s.bbox, sym: s });
    }
    for (const [ref, list] of this.bySymbol) if (list.length > 1) this.multi.add(ref);
    for (const [net, pins] of Object.entries(map.nets)) {
      for (const p of pins) {
        const list = this.pinsByRef.get(p.ref);
        const e = { ...p, net };
        if (list) list.push(e);
        else this.pinsByRef.set(p.ref, [e]);
        this.add({ kind: "pin", net, box: [p.x, p.y, p.x, p.y], pin: p });
      }
    }
    for (const [net, segs] of Object.entries(map.wires)) {
      for (const s of segs) this.add({ kind: "wire", net, box: [Math.min(s[0], s[2]), Math.min(s[1], s[3]), Math.max(s[0], s[2]), Math.max(s[1], s[3])], seg: s });
    }
    for (const [net, boxes] of Object.entries(map.labels)) for (const b of boxes) this.add({ kind: "label", net, box: b });
    for (const [net, boxes] of Object.entries(map.powers)) for (const b of boxes) this.add({ kind: "power", net, box: b });
  }

  private key(cx: number, cy: number): number {
    return (cy + 1024) * 4096 + (cx + 1024); // a pointer may be off the sheet: negative cells are fine
  }

  private add(it: Item): void {
    const [x0, y0, x1, y1] = it.box;
    const pad = it.kind === "symbol" ? 0 : MAX_TOL;
    const c0 = Math.floor((x0 - pad) / CELL);
    const c1 = Math.floor((x1 + pad) / CELL);
    const r0 = Math.floor((y0 - pad) / CELL);
    const r1 = Math.floor((y1 + pad) / CELL);
    for (let r = r0; r <= r1; r++) {
      for (let c = c0; c <= c1; c++) {
        const k = this.key(c, r);
        const list = this.buckets.get(k);
        if (list) list.push(it);
        else this.buckets.set(k, [it]);
      }
    }
  }

  /**
   * What is at (x, y) in mm. `tol` is the reach of a pointer in mm (a few screen px at the current zoom). Priority: a pin
   * (the nearest within `tol`), a label, a power symbol, a wire (within 0.7 `tol`), a symbol body.
   */
  hit(x: number, y: number, tol = 1): Hit | null {
    tol = Math.min(tol, MAX_TOL);
    const items = this.buckets.get(this.key(Math.floor(x / CELL), Math.floor(y / CELL)));
    if (!items) return null;
    let pin: Item | undefined;
    let pinD = Infinity;
    let label: Item | undefined;
    let power: Item | undefined;
    let wire: Item | undefined;
    let wireD = Infinity;
    let sym: Item | undefined;
    let symArea = Infinity;
    for (const it of items) {
      if (it.kind === "pin") {
        const d = Math.hypot(x - it.pin!.x, y - it.pin!.y);
        if (d <= tol && d < pinD) [pin, pinD] = [it, d];
      } else if (it.kind === "label") {
        if (inBox(x, y, it.box, tol * 0.3)) label = it;
      } else if (it.kind === "power") {
        if (inBox(x, y, it.box, tol * 0.3)) power = it;
      } else if (it.kind === "wire") {
        const d = distToSeg(x, y, it.seg!);
        if (d <= tol * 0.7 && d < wireD) [wire, wireD] = [it, d];
      } else if (inBox(x, y, it.box)) {
        const area = (it.box[2] - it.box[0]) * (it.box[3] - it.box[1]);
        if (area < symArea) [sym, symArea] = [it, area];
      }
    }
    if (pin) return { kind: "pin", net: pin.net, ref: pin.pin!.ref, pin: pin.pin!.pin, x: pin.pin!.x, y: pin.pin!.y };
    if (label) return { kind: "label", net: label.net };
    if (power) return { kind: "power", net: power.net };
    if (wire) return { kind: "wire", net: wire.net };
    if (sym) return { kind: "symbol", ref: sym.sym!.ref, unit: sym.sym!.unit };
    return null;
  }

  pinsOf(net: string): NetPin[] {
    return this.map.nets[net] ?? [];
  }

  symbolsOf(ref: string): NetSymbol[] {
    return this.bySymbol.get(ref) ?? [];
  }

  /** The unit of a part that holds a pin (the one whose box has the pin tip on it or in it). */
  unitOfPin(p: NetPin): number {
    const list = this.symbolsOf(p.ref);
    return (list.find((s) => inBox(p.x, p.y, s.bbox, 0.05)) ?? list[0])?.unit ?? 1;
  }

  /** `R12`, or `V4A` for a unit of a part drawn in several units, as the reference reads on the sheet. */
  name(ref: string, unit: number): string {
    return this.multi.has(ref) ? `${ref}${unit >= 1 && unit <= 26 ? String.fromCharCode(64 + unit) : `/${unit}`}` : ref;
  }

  /** `R12.1`, `V4A.2`: the pin as the chip lists it. */
  pinLabel(p: NetPin): string {
    return `${this.name(p.ref, this.unitOfPin(p))}.${p.pin}`;
  }

  /** The pins of a part, or of one unit of it. */
  pinsOfRef(ref: string, unit?: number): Array<NetPin & { net: string }> {
    const all = this.pinsByRef.get(ref) ?? [];
    return unit === undefined || !this.multi.has(ref) ? all : all.filter((p) => this.unitOfPin(p) === unit);
  }

  /** The area that holds everything of a net (pins, wires, labels, power symbols), in mm. */
  netRect(net: string): Rect | null {
    const pts: Seg[] = [];
    for (const p of this.pinsOf(net)) pts.push([p.x, p.y, p.x, p.y]);
    pts.push(...(this.map.wires[net] ?? []), ...(this.map.labels[net] ?? []), ...(this.map.powers[net] ?? []));
    return unionRect(pts);
  }

  symbolRect(ref: string, unit?: number): Rect | null {
    return unionRect(this.symbolsOf(ref).filter((s) => unit === undefined || s.unit === unit).map((s) => s.bbox));
  }

  /** Refs and net names that contain `q` (case-insensitive), the best matches first: exact, prefix, then substring. */
  search(q: string, limit = 8): SearchResult[] {
    const needle = q.trim().toLowerCase();
    if (!needle) return [];
    const found: Array<{ r: SearchResult; rank: number }> = [];
    const rank = (name: string): number => {
      const n = name.toLowerCase();
      return n === needle ? 0 : n.startsWith(needle) ? 1 : n.includes(needle) ? 2 : -1;
    };
    for (const [ref, list] of this.bySymbol) {
      for (const s of list) {
        const name = this.name(ref, s.unit);
        const k = Math.min(...[rank(name), rank(ref)].filter((r) => r >= 0), 3);
        if (k < 3) found.push({ r: { kind: "ref", name, ref, unit: s.unit, detail: s.value }, rank: k });
      }
    }
    for (const [net, pins] of Object.entries(this.map.nets)) {
      const k = rank(net);
      if (k >= 0) found.push({ r: { kind: "net", name: net, detail: `${pins.length} pin${pins.length === 1 ? "" : "s"}` }, rank: k });
    }
    found.sort((a, b) => a.rank - b.rank || (a.r.kind === b.r.kind ? natCompare(a.r.name, b.r.name) : a.r.kind === "ref" ? -1 : 1));
    return found.slice(0, limit).map((f) => f.r);
  }
}

function unionRect(boxes: Seg[]): Rect | null {
  if (!boxes.length) return null;
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  for (const b of boxes) {
    x0 = Math.min(x0, b[0]);
    y0 = Math.min(y0, b[1]);
    x1 = Math.max(x1, b[2]);
    y1 = Math.max(y1, b[3]);
  }
  return { x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
}

// -------------------------------------------------------------------------------------------------- selection

/** What is highlighted: a net (from a pin, wire, label, power symbol or a search) or one part (search by ref). */
export type Selection = { kind: "net"; net: string; pin?: { ref: string; pin: string } } | { kind: "symbol"; ref: string; unit: number };

export function selectionOf(h: Hit | null): Selection | null {
  if (!h) return null;
  if (h.kind === "symbol") return { kind: "symbol", ref: h.ref, unit: h.unit };
  return h.kind === "pin" ? { kind: "net", net: h.net, pin: { ref: h.ref, pin: h.pin } } : { kind: "net", net: h.net };
}

export const selectionKey = (s: Selection | null): string => (!s ? "" : s.kind === "net" ? `net|${s.net}|${s.pin ? `${s.pin.ref}.${s.pin.pin}` : ""}` : `symbol|${s.ref}|${s.unit}`);

export interface Highlight {
  segments: Seg[];
  /** Pin dots. */
  pins: Array<{ x: number; y: number; hot: boolean }>;
  /** Outlines: labels and power symbols of the net, or the body of the part. */
  boxes: Seg[];
  /** Parts that stay undimmed (the ones on the net, or the selected part); none of them overlap. */
  holes: Seg[];
}

/** Boxes grown by `grow` mm, without those that overlap one already taken (the dimming path is filled even-odd). */
export function disjointBoxes(boxes: Seg[], grow = 0.6): Seg[] {
  const out: Seg[] = [];
  for (const b of boxes) {
    const g: Seg = [b[0] - grow, b[1] - grow, b[2] + grow, b[3] + grow];
    if (!out.some((o) => g[0] < o[2] && g[2] > o[0] && g[1] < o[3] && g[3] > o[1])) out.push(g);
  }
  return out;
}

export function highlightOf(index: NetIndex, sel: Selection | null): Highlight | null {
  if (!sel) return null;
  if (sel.kind === "net") {
    const m = index.map;
    const units = new Map<string, NetSymbol>();
    for (const p of index.pinsOf(sel.net)) {
      const u = index.unitOfPin(p);
      const s = index.symbolsOf(p.ref).find((x) => x.unit === u);
      if (s) units.set(`${p.ref}|${u}`, s);
    }
    return {
      holes: disjointBoxes([...units.values()].map((s) => s.bbox)),
      segments: m.wires[sel.net] ?? [],
      pins: index.pinsOf(sel.net).map((p) => ({ x: p.x, y: p.y, hot: !!sel.pin && sel.pin.ref === p.ref && sel.pin.pin === p.pin })),
      boxes: [...(m.labels[sel.net] ?? []), ...(m.powers[sel.net] ?? [])],
    };
  }
  return {
    holes: disjointBoxes(index.symbolsOf(sel.ref).filter((s) => s.unit === sel.unit).map((s) => s.bbox)),
    segments: [],
    pins: index.pinsOfRef(sel.ref, sel.unit).map((p) => ({ x: p.x, y: p.y, hot: false })),
    boxes: index.symbolsOf(sel.ref).filter((s) => s.unit === sel.unit).map((s) => s.bbox),
  };
}

export interface ChipData {
  title: string;
  /** Second line: the part under the pointer ("R128 · 10k") or the count. */
  sub: string;
  /** `R128.1` style pin names, at most `MAX_CHIP_PINS`. */
  pins: string[];
  more: number;
}

export const MAX_CHIP_PINS = 12;

export function chipOf(index: NetIndex, sel: Selection | null): ChipData | null {
  if (!sel) return null;
  if (sel.kind === "net") {
    const all = index.pinsOf(sel.net);
    const isHot = (p: NetPin) => !!sel.pin && sel.pin.ref === p.ref && sel.pin.pin === p.pin;
    // the pin under the pointer first, so it is always in the list
    const ordered = sel.pin ? [...all.filter(isHot), ...all.filter((p) => !isHot(p))] : all;
    const hot = all.find(isHot);
    const sym = sel.pin ? index.symbolsOf(sel.pin.ref)[0] : undefined;
    const count = `${all.length} pin${all.length === 1 ? "" : "s"}`;
    return {
      title: sel.net,
      sub: hot && sym ? `${index.pinLabel(hot)}${sym.value ? ` · ${sym.value}` : ""} · ${count}` : count,
      pins: ordered.slice(0, MAX_CHIP_PINS).map((p) => index.pinLabel(p)),
      more: Math.max(0, all.length - MAX_CHIP_PINS),
    };
  }
  const sym = index.symbolsOf(sel.ref).find((s) => s.unit === sel.unit);
  const pins = index.pinsOfRef(sel.ref, sel.unit);
  return {
    title: index.name(sel.ref, sel.unit),
    sub: sym?.value ?? "",
    pins: pins.slice(0, MAX_CHIP_PINS).map((p) => `${p.pin} ${p.net}`),
    more: Math.max(0, pins.length - MAX_CHIP_PINS),
  };
}

/** The mm area to show when a search result is picked: the net, or the part with room around it. */
export function selectionRect(index: NetIndex, sel: Selection): Rect | null {
  return sel.kind === "net" ? index.netRect(sel.net) : index.symbolRect(sel.ref, sel.unit);
}
