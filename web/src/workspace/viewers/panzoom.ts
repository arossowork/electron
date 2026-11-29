// Pan and zoom maths for the 2D viewers. A view maps content coordinates (px of the content box) to the viewport:
// screen = content * scale + (x, y). All functions are pure.

export interface View {
  scale: number;
  x: number;
  y: number;
}

export interface Size {
  w: number;
  h: number;
}

export const clamp = (v: number, lo: number, hi: number): number => Math.min(hi, Math.max(lo, v));

export interface Insets {
  l: number;
  t: number;
  r: number;
  b: number;
}
export const NO_INSETS: Insets = { l: 0, t: 0, r: 0, b: 0 };

/**
 * The view that shows the whole content centred in the viewport minus `inset` (room for overlays), with `pad` px
 * around it. Never zooms in past `maxFit`.
 */
export function fitView(vp: Size, content: Size, pad = 24, maxFit = Infinity, inset: Insets = NO_INSETS): View {
  if (vp.w <= 0 || vp.h <= 0 || content.w <= 0 || content.h <= 0) return { scale: 1, x: 0, y: 0 };
  const aw = vp.w - inset.l - inset.r;
  const ah = vp.h - inset.t - inset.b;
  if (aw <= 2 * pad || ah <= 2 * pad) {
    if (inset.l || inset.r || inset.t || inset.b) {
      return fitView(vp, content, Math.min(pad, 4), maxFit); // overlays leave no room: ignore them
    }
    const s = Math.min(maxFit, Math.max(1e-4, Math.min(vp.w / content.w, vp.h / content.h)));
    return { scale: s, x: (vp.w - content.w * s) / 2, y: (vp.h - content.h * s) / 2 };
  }
  const s = Math.min(maxFit, Math.max(1e-4, Math.min((aw - 2 * pad) / content.w, (ah - 2 * pad) / content.h)));
  return { scale: s, x: inset.l + (aw - content.w * s) / 2, y: inset.t + (ah - content.h * s) / 2 };
}

/** The content at `scale` with its centre at the viewport centre. */
export function centerView(vp: Size, content: Size, scale: number): View {
  return { scale, x: (vp.w - content.w * scale) / 2, y: (vp.h - content.h * scale) / 2 };
}

/** Multiply the scale by `factor` keeping the content point under (px, py) fixed on screen. */
export function zoomAt(v: View, factor: number, px: number, py: number, min: number, max: number): View {
  const scale = clamp(v.scale * factor, min, max);
  const k = scale / v.scale;
  return { scale, x: px - (px - v.x) * k, y: py - (py - v.y) * k };
}

/** Zoom to an absolute scale around (px, py). */
export function zoomTo(v: View, scale: number, px: number, py: number, min: number, max: number): View {
  return zoomAt(v, scale / v.scale, px, py, min, max);
}

export const panBy = (v: View, dx: number, dy: number): View => ({ ...v, x: v.x + dx, y: v.y + dy });

/** Keep at least `keep` px of the content inside the viewport on each axis, so it cannot be flung away. */
export function limitPan(v: View, vp: Size, content: Size, keep = 80): View {
  const cw = content.w * v.scale;
  const ch = content.h * v.scale;
  const kx = Math.min(keep, cw, vp.w);
  const ky = Math.min(keep, ch, vp.h);
  return { ...v, x: clamp(v.x, kx - cw, vp.w - kx), y: clamp(v.y, ky - ch, vp.h - ky) };
}

/** Two-finger gesture: scale by the change of distance, move by the change of midpoint. */
export function pinchView(
  v: View,
  from: { cx: number; cy: number; dist: number },
  to: { cx: number; cy: number; dist: number },
  min: number,
  max: number,
): View {
  const z = zoomAt(v, from.dist > 0 ? to.dist / from.dist : 1, from.cx, from.cy, min, max);
  return panBy(z, to.cx - from.cx, to.cy - from.cy);
}

/** Wheel delta to a zoom factor: smooth for pixel deltas (trackpad), steady for line/page deltas (mouse wheel). */
export function wheelFactor(deltaY: number, deltaMode: number, ctrl: boolean): number {
  const px = deltaMode === 1 ? deltaY * 16 : deltaMode === 2 ? deltaY * 400 : deltaY;
  const k = ctrl ? 0.01 : 0.0018; // pinch on a trackpad arrives as ctrl+wheel with small deltas
  return Math.exp(-clamp(px, -200, 200) * k);
}

/** The zoom percentage shown to the user; 100 % is `unit` content px per content-box px (here 1 = actual size). */
export const percent = (scale: number): number => Math.round(scale * 100);
export const formatPercent = (scale: number): string => `${percent(scale)}%`;

/** Screen position of a content point. */
export const toScreen = (v: View, cx: number, cy: number): { x: number; y: number } => ({ x: cx * v.scale + v.x, y: cy * v.scale + v.y });
/** Content position of a screen point. */
export const toContent = (v: View, sx: number, sy: number): { x: number; y: number } => ({ x: (sx - v.x) / v.scale, y: (sy - v.y) / v.scale });
