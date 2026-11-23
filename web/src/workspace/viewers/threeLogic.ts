// Pure logic of the 3D viewer: no three.js import, so it is unit-tested without WebGL and stays out of the 3D chunk.

import { parseCsv } from "./csv";

/** A designator such as R128, C201, U3, TP12, SW1, J5A; KiCad names the glTF node of a footprint by its reference. */
const REF_RE = /^[A-Za-z]{1,5}[0-9]{1,5}[A-Za-z0-9]{0,3}$/;

/**
 * The reference designator behind a glTF node name, or null when the node is not a component. Tolerates what loaders add:
 * `.001` / `_1` duplicate suffixes, surrounding spaces, and the `=>[0:1:1:3]` names of KiCad's shape nodes (not a reference).
 */
export function extractRef(name: string | null | undefined): string | null {
  if (!name) return null;
  const n = name.trim().replace(/[._]\d{1,3}$/, "");
  return REF_RE.test(n) ? n : null;
}

/** Metres or millimetres? A PCB larger than 2 m (or smaller than 2 mm) does not exist, so the longest side decides. */
export function unitToMm(longestSide: number): number {
  return longestSide > 0 && longestSide <= 2 ? 1000 : 1;
}

export interface BoardSizeMm {
  /** Along the glTF X axis. */
  w: number;
  /** Along the glTF Z axis (the board's "height" on the sheet). */
  h: number;
  /** Thickness along Y. */
  t: number;
}

export function boardSizeMm(size: { x: number; y: number; z: number }): BoardSizeMm {
  const k = unitToMm(Math.max(size.x, size.z));
  return { w: size.x * k, h: size.z * k, t: size.y * k };
}

/** "92.0 × 61.5 × 1.6 mm", one decimal below 100 mm and none above. */
export function formatDims(d: BoardSizeMm): string {
  const f = (v: number) => (v >= 100 ? v.toFixed(0) : v.toFixed(1));
  return `${f(d.w)} × ${f(d.h)} × ${d.t.toFixed(1)} mm`;
}

export type Vec3 = [number, number, number];

const sub = (a: Vec3, b: Vec3): Vec3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const dot = (a: Vec3, b: Vec3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a: Vec3, b: Vec3): Vec3 => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const unit = (a: Vec3): Vec3 => {
  const l = Math.hypot(...a) || 1;
  return [a[0] / l, a[1] / l, a[2] / l];
};

/** The 8 corners of an axis-aligned box. */
export function boxCorners(min: Vec3, max: Vec3): Vec3[] {
  const out: Vec3[] = [];
  for (const x of [min[0], max[0]]) for (const y of [min[1], max[1]]) for (const z of [min[2], max[2]]) out.push([x, y, z]);
  return out;
}

/**
 * Distance from `target` along `dir` (unit vector, target towards the camera) at which all points fit a perspective view
 * (vertical fov in degrees). `pad` scales the extent on screen (1.15 leaves a 15 % margin).
 */
export function fitDistance(points: Vec3[], target: Vec3, dir: Vec3, fovDeg: number, aspect: number, pad = 1.15): number {
  const d = unit(dir);
  const up: Vec3 = Math.abs(d[1]) > 0.999 ? [0, 0, -1] : [0, 1, 0];
  const right = unit(cross(up, d));
  const camUp = cross(d, right);
  const tv = Math.tan((fovDeg * Math.PI) / 360);
  const th = tv * Math.max(aspect, 0.1);
  let dist = 0;
  for (const p of points) {
    const q = sub(p, target);
    const z = dot(q, d); // towards the camera
    dist = Math.max(dist, z + (Math.abs(dot(q, right)) * pad) / th, z + (Math.abs(dot(q, camUp)) * pad) / tv);
  }
  return dist;
}

/** Unit vector from the target to the camera for an azimuth (around Y, 0 = from +Z) and a polar angle (0 = from +Y). */
export function dirFromAngles(azimuth: number, polar: number): Vec3 {
  const s = Math.sin(polar);
  return [s * Math.sin(azimuth), Math.cos(polar), s * Math.cos(azimuth)];
}

export interface SurfaceFinish {
  metalness: number;
  roughness: number;
}

/**
 * A finish from a linear base colour. KiCad's glTF has flat colours and no metalness (glTF would default to fully
 * metallic and rough), so pale unsaturated colours become polished metal (leads, pins), warm bright ones copper or gold,
 * the rest plastic.
 */
export function surfaceFor(r: number, g: number, b: number): SurfaceFinish {
  const max = Math.max(r, g, b);
  const min = Math.min(r, g, b);
  const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  const sat = max > 0 ? (max - min) / max : 0;
  let hue = 0;
  if (max > min) {
    const c = max - min;
    hue = max === r ? ((g - b) / c) % 6 : max === g ? (b - r) / c + 2 : (r - g) / c + 4;
    hue = (hue * 60 + 360) % 360;
  }
  if (lum > 0.45 && sat < 0.3) return { metalness: 1, roughness: 0.26 };
  if (hue >= 15 && hue <= 52 && max >= 0.55 && sat >= 0.3) return { metalness: 1, roughness: 0.3 };
  if (lum < 0.05) return { metalness: 0, roughness: 0.36 };
  return { metalness: 0, roughness: 0.5 };
}

/** Rank of every value in 0..1 (the smallest 0, the largest 1; ties keep the input order). */
export function heightRanks(heights: number[]): number[] {
  const n = heights.length;
  const order = heights.map((_, i) => i).sort((a, b) => heights[a] - heights[b] || a - b);
  const ranks = new Array<number>(n).fill(0);
  order.forEach((idx, r) => {
    ranks[idx] = n > 1 ? r / (n - 1) : 0;
  });
  return ranks;
}

export interface ExplodeInput {
  /** Slider value, 0 (assembled) to 1 (fully exploded). */
  amount: number;
  /** Longest side of the board, in scene units. */
  boardSize: number;
  /** `heightRanks` entry of the component: taller parts rise higher, so the layers stay readable. */
  rank: number;
  /** Component height above its board face, in scene units. */
  height: number;
  /** +1 top face (lifts up), -1 bottom face (lifts down). */
  side: 1 | -1;
}

/** Signed offset along the board normal, in scene units: a base lift, a staggered part by height rank, and the part's own height. */
export function explodeOffset(i: ExplodeInput): number {
  const a = Math.min(1, Math.max(0, i.amount));
  return i.side * a * (i.boardSize * (0.05 + 0.2 * i.rank) + i.height * 0.6);
}

/** Top or bottom face from the component's centre against the board's mid-plane. */
export function faceOf(centerY: number, boardMidY: number): 1 | -1 {
  return centerY >= boardMidY ? 1 : -1;
}

export const PRESET_IDS = ["iso", "top", "bottom", "front"] as const;
export type PresetId = (typeof PRESET_IDS)[number];

export const PRESET_LABELS: Record<PresetId, string> = { iso: "Iso", top: "Top", bottom: "Bottom", front: "Front" };

/** Camera angles: azimuth around Y (0 = looking from +Z, the PCB editor's view) and polar from +Y (0 = straight down). */
export const PRESET_ANGLES: Record<PresetId, { azimuth: number; polar: number }> = {
  iso: { azimuth: (-32 * Math.PI) / 180, polar: (56 * Math.PI) / 180 },
  top: { azimuth: 0, polar: 0 },
  bottom: { azimuth: 0, polar: Math.PI },
  front: { azimuth: 0, polar: (86 * Math.PI) / 180 },
};

/** `1`-`4` select a preset. */
export function presetForKey(key: string): PresetId | null {
  const i = Number(key) - 1;
  return Number.isInteger(i) && i >= 0 && i < PRESET_IDS.length && key.length === 1 ? PRESET_IDS[i] : null;
}

export const easeInOut = (t: number) => {
  const x = Math.min(1, Math.max(0, t));
  return x < 0.5 ? 4 * x * x * x : 1 - Math.pow(-2 * x + 2, 3) / 2;
};

/** Shortest signed angular difference b - a, in (-PI, PI]. */
export function angleDelta(a: number, b: number): number {
  const d = (((b - a) % (2 * Math.PI)) + 3 * Math.PI) % (2 * Math.PI) - Math.PI;
  return d === -Math.PI ? Math.PI : d;
}

export interface PartInfo {
  value?: string;
  part?: string;
  footprint?: string;
}

const COLUMNS = {
  ref: ["designator", "designators", "reference", "references", "ref", "refs"],
  value: ["comment", "value", "val"],
  part: ["mpn", "manufacturer part", "manufacturer part number", "part number", "partnumber", "part", "lcsc", "lcsc part"],
  footprint: ["footprint", "package"],
};

/**
 * Reference -> value and part number from a BOM CSV (the JLCPCB / KiCad layouts: `Comment,Designator,Footprint,MPN,LCSC`;
 * the designator cell may hold a group such as "C2,C3" or "C2 C3"). Unknown layouts give an empty map.
 */
export function partsByRef(csv: string): Map<string, PartInfo> {
  const out = new Map<string, PartInfo>();
  const rows = parseCsv(csv);
  if (rows.length < 2) return out;
  const head = rows[0].map((h) => h.trim().toLowerCase());
  const find = (names: string[]) => head.findIndex((h) => names.includes(h));
  const iRef = find(COLUMNS.ref);
  if (iRef < 0) return out;
  const iVal = find(COLUMNS.value);
  const iFp = find(COLUMNS.footprint);
  // the first matching part column wins (MPN before the LCSC number)
  const iPart = COLUMNS.part.map((n) => head.indexOf(n)).find((i) => i >= 0) ?? -1;
  const iLcsc = head.indexOf("lcsc");
  for (const r of rows.slice(1)) {
    const info: PartInfo = {
      value: iVal >= 0 ? r[iVal]?.trim() || undefined : undefined,
      part: (iPart >= 0 ? r[iPart]?.trim() : "") || (iLcsc >= 0 ? r[iLcsc]?.trim() : "") || undefined,
      footprint: iFp >= 0 ? r[iFp]?.trim() || undefined : undefined,
    };
    for (const ref of (r[iRef] ?? "").split(/[\s,;]+/)) {
      const k = extractRef(ref);
      if (k) out.set(k, info);
    }
  }
  return out;
}

export type ViewerMode = "pending" | "viewer" | "png" | "no-webgl" | "missing";

/**
 * What the tab shows. A GLB with WebGL gives the viewer; without WebGL (or without the GLB) the static render if the run
 * has one; `pending` until the run ends (artifacts are recorded then), `missing` when it ended without a model.
 */
export function viewerMode(o: { hasGlb: boolean; hasPng: boolean; webgl: boolean; runEnded: boolean }): ViewerMode {
  if (o.hasGlb) return o.webgl ? "viewer" : o.hasPng ? "png" : "no-webgl";
  if (o.hasPng) return "png";
  return o.runEnded ? "missing" : "pending";
}

/** A BOM describes this model when it names at least half of the model's references (a BOM of another design must not label parts). */
export function bomMatches(bom: Map<string, PartInfo>, refs: string[]): boolean {
  if (!bom.size || !refs.length) return false;
  return refs.filter((r) => bom.has(r)).length / refs.length >= 0.5;
}
